"""The recorder: follows the running EVE clients from the outside and posts what it sees to the
OpenEVE server (`POST /api/hud/ingest`).

  * Local chat logs  -> which system each character is in, and who speaks in Local
  * game logs        -> who shoots at, or is shot by, each character (once a minute per pilot)
  * the clipboard    -> a d-scan, the Local list, overview rows or a name, copied while EVE is in front
  * the screen       -> the customs offices and structures on the overview on entering a system; the
                        Route box, the system heading and reinforcement timers every few seconds
                        ("screen_read": false in the settings turns all of this off)

It only reads: files EVE writes itself, the clipboard, and a picture of the EVE window. It never
reads the client's memory and never sends the client any input.

Runs as a thread of the app (start_in_thread) or by itself (`python -m openeve recorder`)."""
import hashlib
import json
import os
import re
import sys
import threading
import time
import urllib.request
from datetime import datetime, timezone

from . import config, paths, share, zkill
from . import platform as plat

SPOOL = paths.SPOOL

LINE = re.compile(r"^\[ (\d{4})\.(\d\d)\.(\d\d) (\d\d:\d\d:\d\d) \] (.*)$")
LOCAL_FILE = re.compile(r"^Local_\d{8}_\d{6}(_\d+)?\.txt$")
GAME_FILE = re.compile(r"^\d{8}_\d{6}(_\d+)?\.txt$")
SYSTEM_CHANGE = re.compile(r"^Channel changed to Local : (.+)$")
# The game log's own word that a jump has begun: "(None) Jumping from Jita to Perimeter"
JUMP = re.compile(r"^\(None\) Jumping from (.+?) to (.+?)\s*$")
JUMP_FRESH = 15            # seconds: an older jump line is history (the log can be written late), not news
JUMP_SETTLE = 20           # seconds after it that the screen still showing the system left is not believed
TAG = re.compile(r"<[^>]*>")
# "123 from Pilot Name[TICK](Rifter) - Weapon - Hits"; NPCs have no ship in brackets
DAMAGE = re.compile(r"^(\d+) (to|from) (.+?)(?: - .*)?$")
EWAR = re.compile(r"attempt</b>.*?from</font>.*?<color=0xFF00FF97>(.*?)</color></fontsize>\s*<color=0xFFFFFFFF><b>(.*?)</b>", re.I)
SPOKE_FOR = 1800        # seconds a pilot who spoke in Local is kept in the Pilots panel
PILOT_NAME = re.compile(r"^[A-Za-z0-9 '\-.]{3,37}$")
DSCAN_ROW = re.compile(r"^\d+\t[^\t]*\t[^\t]*\t[^\t]*$")

MAX_PASTE = 200_000
FRESH = 12 * 3600          # log files touched within this are followed
J_SPACE = re.compile(r"^(J\d{6}|Thera)$")
NEAR_FRESH = 30            # seconds the wormhole a pilot sat on is remembered for a jump
SCAN_SETTLE = 40           # seconds an all-new signature list is held back, waiting for the system change
SHIPS_FRESH = 45           # seconds a read of the Overview or the Directional Scanner stays the current picture
SHIPS_SAME = 900           # seconds within which a hull seen again in a system is the same sighting
CAPS_AGAIN = 300           # seconds after which a capital still on grid is told to the public record again
SHIPS_KEPT = 400           # sightings kept in the list of hulls seen
MIXED = ("08", "0O", "0D", "0Q", "OQ", "OD", "5S", "1I", "6G", "8B", "2Z", "38", "69", "UV", "CG")
LOG_KEPT = 300             # rows of the Log panel kept, in memory only: they are for this screen and go nowhere
GONE_READS = 3             # reads in a row a signature must be missing from its place before it is reported gone
GONE_AGAIN = 12            # ... and for one that was reported gone and then showed again: that report was a misreading
INFO_KEPT = 2 * 3600        # seconds a wormhole's info is kept for a later jump through that signature
RESTART_GAP = 300          # seconds: a stop shorter than this is a restart, and what was known is taken back
HOLE_RANGE = 8000          # metres: a wormhole this near on the probe scanner is the one being jumped
SCAN_FRESH = 45            # seconds a probe-scanner read stays good for that
HOLE_WINDOW = 150          # seconds between having a wormhole selected and being in the next system
SURVEY_RETRIES = 3         # more looks when a read finds no offices where there are planets
SURVEY_AGAIN = 8           # seconds between those looks
SURVEY_SETTLE = 6          # seconds after entering a system before the read (the overview refills)
COMBAT_EVERY = 60          # one combat event per (character, pilot) per this many seconds


def log(*a):
    line = " ".join(str(x) for x in (datetime.now().strftime("%m-%d %H:%M:%S"), *a))
    try:
        if os.path.exists(paths.LOG_FILE) and os.path.getsize(paths.LOG_FILE) > 5_000_000:
            os.replace(paths.LOG_FILE, paths.LOG_FILE + ".1")
        with open(paths.LOG_FILE, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except OSError:
        pass
    if sys.stdout:                    # a windowed program on Windows has none
        try:
            print(line, flush=True)
        except (OSError, ValueError):
            pass


def iso(y, mo, d, hms):
    return f"{y}-{mo}-{d}T{hms}Z"


def epoch(at):
    """Seconds since 1970 of "2026-11-26T18:00:05Z", or 0 when it is not a time."""
    try:
        return datetime.strptime(at, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp()
    except ValueError:
        return 0


def now_iso():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class Tail:
    """One log file, read from where we left off. Chat logs are UTF-16-LE, game logs UTF-8."""

    def __init__(self, path, utf16):
        self.path, self.utf16 = path, utf16
        self.offset, self.rest, self.listener = 0, "", None

    def read_new(self):
        try:
            size = os.path.getsize(self.path)
            if size < self.offset:       # replaced
                self.offset, self.rest = 0, ""
            if size == self.offset:
                return []
            with open(self.path, "rb") as f:
                f.seek(self.offset)
                raw = f.read(size - self.offset)
        except OSError:
            return []
        if self.utf16 and len(raw) % 2:
            raw = raw[:-1]
        self.offset += len(raw)
        text = self.rest + raw.decode("utf-16-le" if self.utf16 else "utf-8", "replace")
        lines = text.replace("\r", "").split("\n")
        self.rest = lines.pop()          # a line still being written
        out = []
        for ln in lines:
            ln = ln.replace("\ufeff", "").strip()
            if self.listener is None:
                m = re.match(r"^Listener:\s+(.+)$", ln)
                if m:
                    self.listener = m.group(1).strip()
            if ln:
                out.append(ln)
        return out


def log_text(e):
    """What the Log panel says about an event, or "" when it has nothing to say about it."""
    kind = e.get("kind")
    if kind == "system":
        return f"entered {e.get('system')}" if e.get("system") else ""
    if kind == "local_chat":
        return f"{e.get('speaker')}: {e.get('text')}"
    if kind == "combat":
        other = e.get("other") or "?"
        ship = f" ({e['ship']})" if e.get("ship") else ""
        way = e.get("direction")
        return f"attacked by {other}{ship}" if way == "from" else f"attacking {other}{ship}" if way == "to" else str(e.get("line") or "")
    if kind == "timer":
        ends = str(e.get("ends") or "")
        return f"timer: {e.get('structure')} comes out {ends[5:16].replace('T', ' ') if len(ends) >= 16 else ends}"
    if kind == "dest":
        return f"route: {e.get('text')}" if e.get("text") else ""
    if kind == "survey":
        if e.get("note"):
            return ""
        n, want, hooks = e.get("read", 0), e.get("expected"), e.get("skyhooks", 0)
        what = "skyhooks" if hooks and hooks >= n else "customs offices and skyhooks" if hooks else "customs offices"
        return f"read {n}{' of ' + str(want) if want else ''} {what} in {e.get('system')}"
    if kind == "paste":
        return f"copied list read ({len((e.get('text') or '').splitlines())} lines)"
    return ""


class Recorder:
    def __init__(self, cfg):
        self.hub, self.token = cfg["hub"].rstrip("/"), cfg["token"]
        self.tails = {}                  # path -> Tail
        self.pending = []
        self.last_send_fail = 0.0
        self.combat_seen = {}
        self.clip_hash = None
        self.last_char = ""              # the character whose logs moved last
        self.active = {}                 # character -> last log activity (epoch)
        self.eve_running = False
        self.started = False
        self.screen_read = bool(cfg.get("screen_read", True)) and plat.NAME != "none"
        self.stop = threading.Event()
        self.logs = plat.eve_logs_dir()
        self.survey_tries = {}           # (character, system) -> reads that came back empty
        self.survey_due = {}             # character -> (system, when to read)
        self.survey_proc = None          # (thread, character, system, started, [result])
        self.survey_note = None
        self.screen_here = {}            # character -> when the watcher last read its system off the screen
        self.sig_known = {}              # system -> signature ids believed to be there (ours and the public record's)
        self.sig_asked = set()           # systems whose signatures the public record was asked for
        self.sig_missing = {}            # system -> {signature id: reads in a row it was missing from}
        self.journal = []                # the Log panel's rows: {at, character, kind, text}, oldest first
        self.sig_gone = set()            # (system, signature id) reported gone by this program
        self.sig_back = set()            # ... that then showed again: slow to be believed gone a second time
        self.sig_info = {}               # (system, signature id) -> (what its info window said, when)
        self.hole_info = {}              # character -> (system, what the wormhole's info window said, when)
        self.ships = {}                  # character -> {"overview" | "dscan": (system, {hull: how many}, note, when)}
        self.ships_seen = self._load_ships()     # hulls seen in space, newest last: {system, hull, group, source, first, last, most}
        self.ships_saved = 0.0
        self.caps_shared = {}            # (system, hull) -> (how many, when): capitals on grid as last told to the public record
        self.capital_new = {}            # character -> when a capital last came on grid that was not there before
        self.scan_held = {}              # character -> (signatures, when, since when): a list that may be the next system's
        self.near = {}                   # character -> (system, signature id, when): the wormhole they are sitting on
        self.scan = {}                   # character -> (system, [{id, group, metres}], when): the probe scanner
        self.sig_told = {}               # (system, signature id) -> group already shared
        self.hole = {}                   # character -> (system, wormhole type, when) last seen selected
        self.dest = {}                   # character -> destination system, as the public record matched it
        self.counts = {}                 # system -> (pilots in Local, when shared)
        self.local_list = {}             # character -> (system, [names], when): the Local list they copied
        self.local_spoke = {}            # system -> {name: when}: who spoke in Local (this computer only)
        self.where = {}                  # character -> system now (the watcher asks for this)
        self.jumped = {}                 # character -> (system left, system entered, when): from the game log
        self.wake = threading.Event()    # set by the screen watch when it has news that should not wait a second
        self.watch_proc = None           # the watcher's thread
        self.watch_error = ""
        self.watch_lines = []            # what the watcher reported, not yet handled
        self.watch_next = 0.0
        self.clip_again = False
        self.clip_sent = 0.0
        self.front_char = ""             # character of the client in front, as the watcher sees it
        self.scan_error = set()
        paths.ensure()
        if os.path.exists(SPOOL):
            try:
                with open(SPOOL, encoding="utf-8") as f:
                    self.pending = [json.loads(x) for x in f if x.strip()]
                os.remove(SPOOL)
                log(f"spool: {len(self.pending)} undelivered events loaded")
            except (OSError, ValueError) as e:
                log("spool unreadable:", e)

    # ---- log files

    def discover(self):
        now = time.time()
        for sub, pat, utf16 in (("Chatlogs", LOCAL_FILE, True), ("Gamelogs", GAME_FILE, False)):
            d = os.path.join(self.logs, sub)
            try:
                entries = [e for e in os.scandir(d) if pat.match(e.name)]
            except OSError as err:
                if sub not in self.scan_error:      # e.g. macOS has not allowed python to read Documents
                    self.scan_error.add(sub)
                    log(f"cannot read the EVE {sub}:", err)
                continue
            if sub in self.scan_error:
                self.scan_error.discard(sub)
                log(f"EVE {sub} readable")
            for e in entries:
                if e.path in self.tails:
                    continue
                try:
                    mtime = e.stat().st_mtime
                except OSError:
                    continue
                if now - mtime > FRESH:
                    continue
                t = self.tails[e.path] = Tail(e.path, utf16)
                if not self.started:
                    # Already there when we started: skip its history, but a Local log's last
                    # system change says where that character is now.
                    lines = t.read_new()
                    if utf16:
                        self.handle_chat(t, lines, only_last_system=True)
                    if t.listener:
                        self.active[t.listener] = max(self.active.get(t.listener, 0), mtime)
                else:
                    log("following", e.name)
        for path in [p for p, t in self.tails.items() if not os.path.exists(p)]:
            del self.tails[path]
        if self.active and not self.last_char:
            self.last_char = max(self.active, key=self.active.get)

    def poll_logs(self):
        for t in list(self.tails.values()):
            lines = t.read_new()
            if not lines:
                continue
            if t.listener:
                self.active[t.listener] = time.time()
                self.last_char = t.listener
            if t.utf16:
                self.handle_chat(t, lines)
            else:
                self.handle_game(t, lines)

    def handle_chat(self, t, lines, only_last_system=False):
        last = None
        for ln in lines:
            m = LINE.match(ln)
            if not m or not t.listener:
                continue
            at = iso(*m.group(1, 2, 3, 4))
            speaker, sep, text = m.group(5).partition(" > ")
            if not sep:
                continue
            speaker = speaker.strip()
            sc = SYSTEM_CHANGE.match(text.strip()) if speaker == "EVE System" else None
            if sc:
                last = {"at": at, "kind": "system", "character": t.listener, "system": sc.group(1).strip().rstrip("*").strip()}
                # The chat log is written up to half a minute late. While the system is being read off
                # the client's screen, that read is the answer and a late log line must not undo it.
                if not only_last_system and time.time() - self.screen_here.get(t.listener, 0) < 90:
                    continue
                # Nor may it undo a jump the game log has told of since: a line from before that jump is history.
                j = self.jumped.get(t.listener)
                if j and not only_last_system and last["system"] != j[1] and epoch(at) < j[3]:
                    continue
                self.set_where(t.listener, last["system"])
                if not only_last_system:
                    self.put(last)
                    if self.screen_read:
                        self.survey_due[t.listener] = (last["system"], time.time() + SURVEY_SETTLE)
            elif not only_last_system and speaker != "EVE System":
                self.put({"at": at, "kind": "local_chat", "character": t.listener,
                                     "speaker": speaker, "text": text.strip()[:400]})
                here = self.where.get(t.listener)
                if here and speaker != t.listener:
                    self.local_spoke.setdefault(here, {})[speaker] = time.time()
        if only_last_system and last:
            self.put(last)
            if self.screen_read and time.time() - os.path.getmtime(t.path) < 1800:
                # started mid-session: read the system the character is sitting in
                self.survey_due[t.listener] = (last["system"], time.time() + SURVEY_SETTLE)

    def handle_game(self, t, lines):
        for ln in lines:
            m = LINE.match(ln)
            if not m or not t.listener:
                continue
            j = JUMP.match(m.group(5))
            if j:
                self.game_jump(t.listener, j.group(1).strip(), j.group(2).strip(), iso(*m.group(1, 2, 3, 4)))
                continue
            if not m.group(5).startswith("(combat)"):
                continue
            raw = m.group(5)[len("(combat)"):].strip()
            plain = re.sub(r"\s+", " ", TAG.sub("", raw)).strip()
            direction = other = ship = None
            e = EWAR.search(raw)
            if e:                         # "Warp scramble attempt from <ship> <pilot> to ..."
                ship, other = e.group(1).strip(), e.group(2).strip()
                if other == t.listener:   # our own point on someone else
                    continue
                # the log also shows tackle between other pilots on grid: only "from" if it is on us
                names = re.findall(r"<color=0xFFFFFFFF><b>(.*?)</b>", raw)
                target = names[-1].strip() if len(names) > 1 else ""
                direction = "from" if target == t.listener else "saw"
                plain = f"{plain.split(' attempt')[0]} on {target}" if target else plain
            else:
                d = DAMAGE.match(plain)
                if not d:
                    continue
                direction, who = d.group(2), d.group(3).strip()
                b = re.match(r"^(.*?)\[.*\((.+)\)$", who)   # players (and structures) show [TICKER](Ship)
                if not b:
                    continue              # an NPC
                other, ship = b.group(1).strip(), b.group(2).strip()
            key, now = (t.listener, other), time.time()
            if now - self.combat_seen.get(key, 0) < COMBAT_EVERY:
                continue
            self.combat_seen[key] = now
            self.put({"at": iso(*m.group(1, 2, 3, 4)), "kind": "combat", "character": t.listener,
                                 "direction": direction, "other": other, "ship": ship, "line": plain[:300]})

    # ---- screen read of the customs-office list (the surveyor does the looking)

    def poll_survey(self):
        now = time.time()
        if self.survey_proc:
            job, char, system, started, box = self.survey_proc
            if job.is_alive():
                if now - started > 90 and (char, "slow") != self.survey_note:
                    self.survey_note = (char, "slow")
                    log(f"screen read of {system} is taking long")
                return
            self.survey_proc = None
            res = box[0] if box else {}
            if not res or res.get("error"):
                log(f"screen read of {system} failed:", res.get("error") if res else "no answer")
                return
            note = res.get("reason")
            if note:
                if (char, note) != self.survey_note:
                    log(f"screen read of {system} for {char}: {note}"
                        + (" (macOS: allow OpenEVE under Privacy & Security > Screen Recording, then restart it)"
                           if note == "no_screen_permission" else ""))
                self.survey_note = (char, note)
                if note in ("no_screen_permission", "no_window", "window_not_found", "window_hidden", "unmapped", "switched_off"):
                    return
            else:
                self.survey_note = None
            log(f"screen read of {system} for {char}: {res.get('read', 0)}/{res.get('expected', '?')} offices"
                + (f" ({res['skyhooks']} of them skyhooks)" if res.get("skyhooks") else "")
                + (f", {len(res['structures'])} structures" if res.get("structures") else "")
                + (f" [{res['via']}]" if res.get("via") else "")
                + (f", changes: {res['changes']}" if res.get("changes") else ""))
            # Nothing read where there are planets: the overview had not filled in yet (the system is
            # known the moment the client shows it, before the overview catches up), or the pilot was
            # mid-jump. Look again a few times while they are still there.
            tries = self.survey_tries.get((char, system), 0)
            if not res.get("read") and res.get("expected") and self.where.get(char) == system and tries < SURVEY_RETRIES:
                self.survey_tries[(char, system)] = tries + 1
                self.survey_due[char] = (system, time.time() + SURVEY_AGAIN)
                return
            self.survey_tries.pop((char, system), None)
            shared = share.offer(share.from_read(system, res))
            if shared:
                log(f"shared {shared} sightings of {system} with the public record")
            self.put({"at": now_iso(), "kind": "survey", "character": char, "system": system,
                                 "read": res.get("read", 0), "expected": res.get("expected"), "skyhooks": res.get("skyhooks", 0),
                                 "missing": res.get("missing") or [], "changes": res.get("changes") or [],
                                 "note": note or "", "structures": res.get("structures") or []})
            return
        for char, (system, due) in list(self.survey_due.items()):
            if now < due:
                continue
            del self.survey_due[char]
            box = []

            def read(system=system, char=char, box=box):
                try:
                    from .reader import once
                    box.append(once.read_once(system, char))
                except Exception as e:
                    box.append({"error": f"{type(e).__name__}: {e}"})

            job = threading.Thread(target=read, daemon=True, name="office-read")
            job.start()
            self.survey_proc = (job, char, system, now, box)
            return

    # ---- the Selected Item watcher (surveyor `watch`): reinforced timers of whatever is selected

    def game_jump(self, char, left, entered, at):
        """The game log says this character began a jump. It names the system they will arrive in
        before the screen shows it, so the HUD can follow at once. Believed only when it is fresh
        and starts where we think they are: a line written late must not move them back."""
        age = time.time() - epoch(at)
        if not self.started or not -5 < age < JUMP_FRESH or self.where.get(char) != left or not entered or entered == left:
            return
        log(f"{char} is jumping from {left} to {entered} (game log)")
        self.jumped[char] = (left, entered, time.time(), epoch(at))
        self.set_where(char, entered)
        self.put({"at": at, "kind": "system", "character": char, "system": entered})
        if self.screen_read:
            self.survey_due[char] = (entered, time.time() + SURVEY_SETTLE)

    def set_where(self, char, system):
        was = self.where.get(char)
        if was == system:
            return
        self.where[char] = system
        if not self.started:
            return                      # reading old log lines at start-up: where they are, not a jump seen now
        # Moments ago this character had a wormhole selected in the system they just left: they
        # went through it. That connection is the same for everybody, so it is shared.
        # Which wormhole it was, by its signature: the one the probe scanner showed them sitting on
        # (within jump range) in the seconds before. Its id is what others match on their scanners.
        near = self.near_hole(char, was)
        sel = self.hole.get(char)
        picked = bool(was and sel and sel[0] == was and time.time() - sel[2] < HOLE_WINDOW)
        got = self.hole_info.pop(char, None)
        info = got[1] if got and got[0] == was and time.time() - got[2] < HOLE_WINDOW else None
        if info is None and near:       # read earlier, while sitting on this same signature
            kept = self.sig_info.get((was, near))
            info = kept[0] if kept and time.time() - kept[1] < INFO_KEPT else None
        # Into wormhole space there is no other way than a wormhole, so that needs no more proof.
        # (Out of it there is one: losing the ship and waking up in a clone. That needs the proof.)
        certain = bool(was) and bool(J_SPACE.match(system))
        if picked or near or certain:
            self.hole.pop(char, None)
            code = sel[1] if picked else ""
            if share.offer(share.link(was, system, code, near, info)):
                log(f"shared: wormhole {code or '(type not seen)'} {near or '(no signature)'} from {was} to {system}")
            self.jot(char, "wormhole", f"through a wormhole{' ' + code if code else ''} from {was} to {system}")
        # The scanner showed the next system's signatures before the system change was known: they
        # were held back, and belong to the system just entered.
        held = self.scan_held.pop(char, None)
        self.near.pop(char, None)
        if held and time.time() - held[1] < SCAN_FRESH:
            self.take_scan(char, system, held[0])

    def near_hole(self, char, system):
        """The signature id of the wormhole a character was sitting on in `system` a moment ago, or ""."""
        got = self.near.get(char)
        return got[1] if got and got[0] == system and time.time() - got[2] < NEAR_FRESH else ""

    @staticmethod
    def same_sig(x, y):
        """Two ids that differ in one place by characters a screen reader mixes up (0 and 8, 5 and
        S, ...): one signature read two ways."""
        if x == y or len(x) != len(y):
            return False
        diff = [(a, b) for a, b in zip(x, y) if a != b]
        return len(diff) == 1 and (diff[0][0] + diff[0][1] in MIXED or diff[0][1] + diff[0][0] in MIXED)

    # ---- ships seen in space: kept on this computer only, shared with nobody

    @staticmethod
    def _load_ships():
        try:
            with open(paths.SHIPS_SEEN, encoding="utf-8") as f:
                rows = json.load(f)
            return [r for r in rows if isinstance(r, dict) and r.get("hull") and r.get("system")][-SHIPS_KEPT:]
        except (OSError, ValueError):
            return []

    def take_ships(self, char, system, source, found, note=""):
        """What one client's Overview ("overview": on grid) or Directional Scanner ("dscan": in scan
        range) lists now. Kept as the current picture, and added to the list of hulls seen."""
        from .reader import ships as known
        if not char or self.where.get(char) != system or source not in ("overview", "dscan"):
            return
        now = time.time()
        found = {str(h): int(n) for h, n in found.items() if h in known.GROUP_OF and int(n) > 0}
        before = self.ships.get(char, {}).get(source)
        had = before[1] if before and before[0] == system and now - before[3] < SHIPS_FRESH else {}
        self.ships.setdefault(char, {})[source] = (system, found, note, now)
        for hull, n in found.items():
            row = next((r for r in reversed(self.ships_seen) if r["system"] == system and r["hull"] == hull
                        and r["source"] == source and now - r["last"] < SHIPS_SAME), None)
            if row:
                row["last"], row["most"] = now, max(row["most"], n)
            else:
                self.ships_seen.append({"system": system, "hull": hull, "group": known.GROUP_OF[hull], "source": source,
                                        "first": now, "last": now, "most": n})
            if known.is_capital(hull) and n > had.get(hull, 0):
                where = "on grid" if source == "overview" else "on scan"
                log(f"capital {where} in {system}: {n} x {hull}")
                self.jot(char, "capital", f"capital {where} in {system}: {n} x {hull}" if n > 1 else f"capital {where} in {system}: {hull}")
                if source == "overview":
                    self.capital_new[char] = now
        if source == "overview":
            # Capitals on grid go to the public record, by hull and number: told when they arrive or
            # their number changes, and again every few minutes while they stay, since the record
            # shows a sighting for a quarter of an hour.
            for hull, n in found.items():
                told = self.caps_shared.get((system, hull))
                if known.is_capital(hull) and (not told or told[0] != n or now - told[1] > CAPS_AGAIN):
                    self.caps_shared[(system, hull)] = (n, now)
                    if share.offer(share.capital(system, hull, n)):
                        log(f"shared: {n} x {hull} on grid in {system}")
            for key in [k for k, v in self.caps_shared.items() if now - v[1] > 3600]:
                del self.caps_shared[key]
        del self.ships_seen[:-SHIPS_KEPT]
        if found and now - self.ships_saved > 15:
            self.ships_saved = now
            try:
                tmp = paths.SHIPS_SEEN + ".tmp"
                with open(tmp, "w", encoding="utf-8") as f:
                    json.dump(self.ships_seen, f)
                os.replace(tmp, paths.SHIPS_SEEN)
            except OSError:
                pass

    def ships_now(self, char, system):
        """{"overview": {hull: n}, "dscan": {...}, "notes": {source: why nothing can be read}} for a
        character, from reads no older than SHIPS_FRESH seconds in the system they are in."""
        out, now = {"overview": {}, "dscan": {}, "notes": {}}, time.time()
        for source, (where, found, note, at) in list(self.ships.get(char, {}).items()):
            if where == system and now - at < SHIPS_FRESH:
                out[source] = dict(found)
                if note:
                    out["notes"][source] = note
        return out

    def take_scan(self, char, system, found, listed=None, by_id=False, gaps=()):
        """A read of the Probe Scanner window that belongs to `system`: remember it, remember the
        wormhole the pilot is sitting on, and share what is new."""
        # An id that is a misreading of one already known here is that one (it would otherwise be
        # shared as new, and the real one reported gone).
        known = self.sig_known.get(system) or set()
        listed = list(listed or [x["id"] for x in found])
        fix = {}
        for i in listed:
            if i not in known:
                twin = next((k for k in known if k not in listed and self.same_sig(k, i)), None)
                if twin:
                    fix[i] = twin
        if fix:
            found = [{**x, "id": fix.get(x["id"], x["id"])} for x in found]
            listed = [fix.get(i, i) for i in listed]
        self.scan[char] = (system, found, time.time())
        steady = {x["id"] for x in found}        # read twice in a row: ids to go by
        for i in steady:
            if (system, i) in self.sig_gone:     # reported gone, and here it is
                self.sig_gone.discard((system, i))
                self.sig_back.add((system, i))
                log(f"signature {i} in {system} was reported gone and is on show again")
        close = [x for x in found if x["metres"] <= HOLE_RANGE and x.get("group") in ("Wormhole", "")]
        named = [x for x in close if x.get("group") == "Wormhole"] or close
        if len(named) == 1:
            self.near[char] = (system, named[0]["id"], time.time())
        elif len(named) > 1:            # two this close cannot be told apart: no guess, and the earlier one no longer holds
            self.near.pop(char, None)
        found = share.worth_sharing(found)       # from here on: only what the public record wants
        new = [x for x in found if self.sig_told.get((system, x["id"])) != (x.get("group") or "", x.get("name") or "")]
        for x in new:
            self.sig_told[(system, x["id"])] = (x.get("group") or "", x.get("name") or "")
        if new and share.offer(share.sigs(system, new)):
            log(f"shared: {len(new)} signatures in {system} (probe scanner)")
        self.find_gone(char, system, found, listed or [x["id"] for x in found], by_id, gaps, steady)

    def find_gone(self, char, system, found, listed, by_id=False, gaps=(), steady=None):
        """Signatures on record for this system that the scanner no longer lists are gone: completed,
        despawned, or a wormhole that closed.

        The window may be scrolled or small, so "not on show" proves nothing by itself. It does when
        the list is sorted by id (click the ID column): an id that belongs BETWEEN two ids on show
        and is not there cannot be hidden by scrolling. Three reads in a row must agree.

        It can still be hidden by a row the reader could not make out (while scanning, rows are
        highlighted and redrawn all the time). So the two ids it belongs between must stand on rows
        right under each other (`gaps`: where they do not) and both be ids read twice in a row
        (`steady`): a misread id sits in the real one's place."""
        known = self.sig_known.get(system)
        if known is None:
            if system not in self.sig_asked:        # once per system: what the public record holds
                self.sig_asked.add(system)

                def ask():
                    got = share.known_sigs(system)
                    if got is not None:
                        self.sig_known[system] = got | self.sig_known.get(system, set())
                threading.Thread(target=ask, daemon=True, name="known-sigs").start()
            known = self.sig_known.setdefault(system, set()) if system in self.sig_known else set()
        known |= {x["id"] for x in found}
        self.sig_known[system] = known
        # In id order: said by the header's sort arrow, or plain from five or more ids in a row
        # (fewer could be in order by chance when the list is sorted by distance).
        ordered = (listed == sorted(listed) or listed == sorted(listed, reverse=True)) and (
            len(listed) >= 5 or (by_id and len(listed) >= 2))
        missing = set()
        if ordered:
            up = listed if listed == sorted(listed) else listed[::-1]
            n = len(listed) - 1
            loose = set(gaps) if up is listed else {n - 1 - i for i in gaps}
            for k in known:
                if k in listed or not up[0] < k < up[-1]:
                    continue
                i = max(j for j in range(n) if up[j] < k)            # it belongs between up[i] and up[i + 1]
                if i not in loose and (steady is None or (up[i] in steady and up[i + 1] in steady)):
                    missing.add(k)
        count = self.sig_missing.setdefault(system, {})
        for k in list(count):
            if k not in missing:
                del count[k]                         # it is back on show: not gone
        out = []
        for k in missing:
            count[k] = count.get(k, 0) + 1
            if count[k] >= (GONE_AGAIN if (system, k) in self.sig_back else GONE_READS):
                out.append(k)
        for k in out:
            known.discard(k)
            del count[k]
            self.sig_gone.add((system, k))
            self.sig_told.pop((system, k), None)
        if out and share.offer(share.gone(system, sorted(out))):
            log(f"shared: {len(out)} signatures gone from {system}: {', '.join(sorted(out))}")

    def resolve_dest(self, char, text):
        """Which system the Route box names, asked of the public record (it knows the map). The
        answer is for this computer's own panels; the question names no character."""
        url = str(config.load().get("public_url") or "").rstrip("/")
        if not url or not char:
            return

        def ask(here=self.where.get(char) or ""):
            try:
                import requests
                r = requests.get(url + "/v1/route", params={"text": text, "from": here}, timeout=15,
                                 headers={"User-Agent": "openeve"})
                got = r.json() if r.ok else {}
            except Exception:
                return
            if got.get("cleared"):
                self.dest.pop(char, None)
            elif got.get("dest"):
                self.dest[char] = got["dest"]

        threading.Thread(target=ask, daemon=True, name="route").start()

    def poll_watch(self):
        p = self.watch_proc
        if p and not p.is_alive():
            log("screen watch stopped:", self.watch_error or "no reason given")
            self.watch_proc, self.watch_next = None, time.time() + 60
        if not self.watch_proc and self.eve_running and time.time() >= self.watch_next:
            self.watch_error = ""

            def watch():
                try:
                    from .reader import watch as w
                    def heard(event):           # where the pilot is and where they are going do not wait for the next beat
                        self.watch_lines.append(event)
                        if event.get("kind") in ("here", "dest"):
                            self.wake.set()
                    w.main(lambda: dict(self.where), heard, self.stop)
                except Exception as e:
                    self.watch_error = f"{type(e).__name__}: {e}"

            self.watch_proc = threading.Thread(target=watch, daemon=True, name="screen-watch")
            self.watch_proc.start()
            log("screen watch started")
        while self.watch_lines:
            e = self.watch_lines.pop(0)
            if e.get("kind") == "copied":
                self.clip_again = True       # a fresh copy, even if the text is what was copied before
            elif e.get("kind") == "front":
                self.front_char = e.get("character") or ""
            elif e.get("kind") == "debug":
                log(f"selected item ({e.get('character')}): {e.get('text')}")
            elif e.get("kind") == "here":       # the system, read off the info panel
                char, system = e.get("character") or "", e.get("system") or ""
                if not char or not system:
                    continue
                j = self.jumped.get(char)
                if j and system == j[0] and time.time() - j[2] < JUMP_SETTLE:
                    continue                        # mid-jump: the screen still shows the system being left
                self.screen_here[char] = time.time()
                if self.where.get(char) != system:
                    log(f"{char} is in {system} (read off the screen)")
                    self.set_where(char, system)
                    self.put({"at": now_iso(), "kind": "system", "character": char, "system": system})
                    if self.screen_read:
                        self.survey_due[char] = (system, time.time() + SURVEY_SETTLE)
            elif e.get("kind") == "local_count":    # pilots in Local: a number, shared; never who they are
                char, system, n = e.get("character") or "", e.get("system") or "", e.get("count")
                if self.where.get(char) != system or not isinstance(n, int):
                    continue                    # read while jumping: it may belong to the other system
                was = self.counts.get(system)
                if not was or was[0] != n or time.time() - was[1] > 300:
                    self.counts[system] = (n, time.time())
                    if share.offer(share.pilots(system, n)):
                        log(f"shared: {n} in Local in {system}")
            elif e.get("kind") == "hole_info":      # a wormhole's Show Info window, read off the screen
                char, system = e.get("character") or "", e.get("system") or ""
                if self.where.get(char) != system:
                    continue
                self.hole_info[char] = (system, e, time.time())
                if e.get("code"):               # looking at its info counts as having picked it
                    self.hole[char] = (system, e["code"], time.time())
                near = self.near_hole(char, system)
                log(f"wormhole info for {char} in {system}: {e.get('code') or '?'} to {e.get('dest') or '?'}, "
                    f"{e.get('size') or '?'}, {e.get('life_text') or '?'}, mass {e.get('mass') or '?'}"
                    + (f" [{near}]" if near else ""))
                if near:                        # which hole it is: a connection on record can be brought up to date now,
                    self.sig_info[(system, near)] = (e, time.time())    # and a jump through it later still carries this
                    share.offer(share.hole(system, near, e.get("code") or "", e))
            elif e.get("kind") == "scan":           # the Probe Scanner window, read off the screen
                char, system, found = e.get("character") or "", e.get("system") or "", e.get("sigs") or []
                if self.where.get(char) != system:
                    continue
                # On a jump the scanner lists the NEW system's signatures a few seconds before the
                # system change is known here. A list that shares no id with the one before is
                # that: held back until the change comes (or until it has stayed for a while, when
                # it was this system's list after all).
                prev = self.scan.get(char)
                ids = {x["id"] for x in found}
                if prev and prev[0] == system and prev[1] and not ids & {x["id"] for x in prev[1]}:
                    first = self.scan_held.get(char, (None, time.time(), time.time()))[2]
                    if time.time() - first < SCAN_SETTLE:
                        self.scan_held[char] = (found, time.time(), first)
                        continue
                self.scan_held.pop(char, None)
                self.take_scan(char, system, found, e.get("listed"), bool(e.get("by_id")), e.get("gaps") or ())
            elif e.get("kind") == "ships":          # hulls in the Overview / Directional Scanner (never who flies them)
                self.take_ships(e.get("character") or "", e.get("system") or "", e.get("source") or "",
                                e.get("ships") or {}, e.get("note") or "")
            elif e.get("kind") == "hole":
                self.hole[e.get("character") or ""] = (e.get("system") or "", e.get("code") or "", time.time())
            elif e.get("kind") == "dest":
                log(f"route read for {e.get('character')}: {e.get('text')}")
                self.resolve_dest(e.get("character") or "", e.get("text") or "")
                self.put({"at": now_iso(), **e})
            elif e.get("kind") == "timer":
                log(f"timer read for {e['character']}: {e['structure']} comes out {e['ends']}")
                self.put({"at": now_iso(), **e})

    # ---- clipboard

    @staticmethod
    def looks_like_eve(text):
        lines = [x for x in text.replace("\r", "").split("\n") if x.strip()]
        if not lines or len(lines) > 3000:
            return False
        if all(DSCAN_ROW.match(x) for x in lines):
            return True                                    # a d-scan
        if all("\t" in x and len(x) < 600 for x in lines):
            return True                                    # overview rows
        if all(PILOT_NAME.match(x.strip()) for x in lines):
            return True                                    # the Local list
        return len(lines) == 1 and 3 <= len(lines[0].strip()) <= 80   # one name (a corp, a structure)

    def poll_clipboard(self):
        raw = plat.clipboard_text().encode("utf-8", "replace")
        h = hashlib.sha1(raw).hexdigest()
        again, self.clip_again = self.clip_again, False
        if h == self.clip_hash and not (again and self.clip_hash is not None and time.time() - self.clip_sent > 6):
            return                                         # (the watcher's "copied" trails the copy by a few seconds)
        first, self.clip_hash = self.clip_hash is None, h
        if first or not raw or len(raw) > MAX_PASTE:
            return                                         # what was there before we started is not ours
        text = raw.decode("utf-8", "replace")
        who = (self.front_char if self.watch_proc else "") or self.last_char
        sigs = share.from_scan(self.where.get(who) or "", text) if plat.front_is_eve() else []
        if sigs and share.offer(sigs):
            log(f"shared: {len(sigs)} signatures in {self.where.get(who)}")
        if not self.looks_like_eve(text):
            return
        if not plat.front_is_eve():
            log("clipboard changed while another program was in front: ignored")
            return
        self.clip_sent = time.time()
        names = zkill.local_list(text)
        if names and who and self.where.get(who):
            self.local_list[who] = (self.where[who], names, time.time())
        self.put({"at": now_iso(), "kind": "paste", "character": (self.front_char if self.watch_proc else "") or self.last_char, "text": text})
        log(f"clipboard: {len(text)} chars sent ({self.pending[-1]['character'] or 'no character yet'})")

    def local_names(self, char, system):
        """Who is known to be in Local with this character: the member list they last copied in this
        system, and whoever spoke there in the last half hour. Never this computer's own characters.
        It is for the Pilots panel of the zKillboard add-on and is not put in any report."""
        got = self.local_list.get(char)
        names = list(got[1]) if got and got[0] == system else []
        have = {n.lower() for n in names}
        spoke = self.local_spoke.get(system) or {}
        for name, at in sorted(spoke.items(), key=lambda kv: -kv[1]):
            if time.time() - at < SPOKE_FOR and name.lower() not in have:
                names.append(name)
                have.add(name.lower())
        mine = {c.lower() for c in list(self.where)}
        return [n for n in names if n.lower() not in mine]

    # ---- delivery

    def check_eve(self):
        n = plat.eve_clients()
        if bool(n) != self.eve_running:
            log("EVE client running" if n else "no EVE client running")
        self.eve_running, self.clients = bool(n), n

    def heartbeat(self):
        now = time.time()
        self.put({"at": now_iso(), "kind": "heartbeat", "clients": getattr(self, "clients", 0),
                             "characters": sorted(c for c, ts in self.active.items() if now - ts < 900)})

    def put(self, e):
        """An event: held for the private server when there is one, and written in the Log panel's
        list either way (that list stays on this computer)."""
        self.pending.append(e)
        self.jot(e.get("character") or "", e.get("kind") or "", log_text(e), e.get("at"))

    def jot(self, char, kind, text, at=None):
        """A row for the Log panel."""
        if not text:
            return
        try:
            when = epoch(at) if at else time.time()
        except (TypeError, ValueError):
            when = time.time()
        last = self.journal[-1] if self.journal else None
        if last and (last["character"], last["kind"], last["text"]) == (char, kind, text) and when - last["at"] < 60:
            return                      # said twice (the chat log and the game log both tell of a jump)
        self.journal.append({"at": when, "character": char, "kind": kind, "text": text[:200]})
        del self.journal[:-LOG_KEPT]

    def log_rows(self, char, most=60):
        """The newest rows of the Log panel for one character, newest first."""
        return [dict(r) for r in reversed(self.journal) if r["character"] in (char, "")][:most]

    def send(self):
        if not self.hub:                # no private server: these events stay on this computer
            self.pending.clear()
            return
        if not self.pending or time.time() - self.last_send_fail < 10:
            return
        batch = self.pending[:500]
        req = urllib.request.Request(self.hub + "/api/hud/ingest", method="POST",
                                     data=json.dumps({"client": f"openeve-{plat.NAME}", "events": batch}).encode(),
                                     headers={"Content-Type": "application/json", "X-Hud-Token": self.token,
                                              "User-Agent": "openeve"})
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                r.read()
            del self.pending[:len(batch)]
        except Exception as e:                             # hub away: keep the events, try again shortly
            if not self.last_send_fail:
                log("hub not reachable, holding events:", e)
            self.last_send_fail = time.time()
            # heartbeats are worthless late; keep the rest (bounded)
            self.pending = [x for x in self.pending if x["kind"] != "heartbeat"][-20000:]
            return
        if self.last_send_fail:
            log("hub reachable again")
        self.last_send_fail = 0.0

    def save_spool(self):
        keep = [x for x in self.pending if x["kind"] != "heartbeat"]
        if keep:
            with open(SPOOL, "w", encoding="utf-8") as f:
                for x in keep:
                    f.write(json.dumps(x) + "\n")
            log(f"spool: {len(keep)} events saved")

    # ---- across a restart

    def save_state(self):
        """What is known right now, written every few seconds. A restart (an update, a crash) reads
        it back, so a jump made while the program was down is still noticed and tied to its wormhole."""
        state = {"at": time.time(), "where": self.where, "near": self.near, "hole": self.hole,
                 "hole_info": self.hole_info, "scan": self.scan,
                 "sig_info": [[k[0], k[1], v[0], v[1]] for k, v in self.sig_info.items()],
                 "sig_known": {k: sorted(v) for k, v in self.sig_known.items()}}
        try:
            with open(paths.RECORDER_STATE + ".tmp", "w", encoding="utf-8") as f:
                json.dump(state, f)
            os.replace(paths.RECORDER_STATE + ".tmp", paths.RECORDER_STATE)
        except (OSError, TypeError, ValueError):
            pass

    def load_state(self):
        """After a restart: take back what was known, and where each pilot was. Returns
        {character: system} as of the shutdown, or {} when there is nothing recent."""
        try:
            with open(paths.RECORDER_STATE, encoding="utf-8") as f:
                st = json.load(f)
            away = time.time() - float(st["at"])
        except (OSError, ValueError, KeyError, TypeError):
            return {}
        if not 0 <= away < RESTART_GAP:
            return {}
        # Times are moved forward by how long the program was away: what was fresh when it stopped
        # is treated as fresh now, since nothing could have been seen in between.
        try:
            self.near = {c: (v[0], v[1], v[2] + away) for c, v in (st.get("near") or {}).items()}
            self.hole = {c: (v[0], v[1], v[2] + away) for c, v in (st.get("hole") or {}).items()}
            self.hole_info = {c: (v[0], v[1], v[2] + away) for c, v in (st.get("hole_info") or {}).items()}
            self.scan = {c: (v[0], v[1], v[2] + away) for c, v in (st.get("scan") or {}).items()}
            self.sig_info = {(a, b): (info, at + away) for a, b, info, at in st.get("sig_info") or []}
            self.sig_known = {k: set(v) for k, v in (st.get("sig_known") or {}).items()}
            self.sig_asked = set(self.sig_known)
        except (TypeError, ValueError, IndexError):
            return {}
        log(f"picked up where it left off {away:.0f} s ago")
        return {str(c): str(s_) for c, s_ in (st.get("where") or {}).items() if s_}

    def run(self):
        self.check_eve()
        self.discover()
        before = self.load_state()
        self.started = True
        # A pilot who is somewhere else than when the program stopped jumped while it was away.
        for char, system in list(self.where.items()):
            was = before.get(char)
            if was and was != system:
                self.where[char] = was
                self.set_where(char, system)
        log(f"started: following {len(self.tails)} log files; characters: {sorted(self.active) or 'none yet'}"
            f"; screen read {'on' if self.screen_read else 'off'}")
        self.heartbeat()
        tick = 0
        while not self.stop.is_set():
            tick += 1
            if tick % 5 == 0:
                self.discover()
                self.save_state()
            if tick % 20 == 0:
                self.check_eve()
            if tick % 60 == 0:
                self.heartbeat()
            self.poll_logs()
            if self.screen_read:
                self.poll_survey()
                self.poll_watch()
            if self.eve_running:
                self.poll_clipboard()
            else:
                self.clip_hash = None                      # nothing copied while EVE is closed counts
            self.send()
            if not self.stop.is_set():
                self.wake.wait(1)               # a beat a second, or at once when the screen watch has news
                self.wake.clear()
        self.save_spool()


class Handle:
    """A running recorder: stop() ends it and saves what was not delivered."""

    def __init__(self, rec, thread):
        self.recorder, self.thread = rec, thread

    def stop(self, wait=5):
        self.recorder.stop.set()
        self.recorder.wake.set()                    # do not sit out the rest of the beat
        self.thread.join(wait)


def start_in_thread():
    """Start recording in the background. Raises ValueError when no server address is set."""
    cfg = config.load()
    if not cfg["hub"] and not cfg["public_url"]:
        raise ValueError("no server address set")
    rec = Recorder(cfg)

    def run():
        try:
            rec.run()
        except Exception as e:                      # say why, do not die silently
            log("recorder stopped:", f"{type(e).__name__}: {e}")

    t = threading.Thread(target=run, daemon=True, name="recorder")
    t.start()
    return Handle(rec, t)


def main():
    """Record without the panels, until Ctrl-C."""
    try:
        h = start_in_thread()
    except ValueError as e:
        sys.exit(f"{e}: put it in {paths.CONFIG_FILE}")
    try:
        while h.thread.is_alive():
            h.thread.join(1)
    except KeyboardInterrupt:
        h.stop()


if __name__ == "__main__":
    main()
