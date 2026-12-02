"""The zKillboard add-on: who the pilots in Local are, looked up from this computer.

Names come from the Local member list the pilot copied in the game, and from who speaks in Local.
They are asked of two services, directly, and of nobody else:

  * EVE's own API: the character behind a name, their corporation and alliance;
  * zKillboard: that character's kills, losses and what they flew this week.

Nothing here is ever put in a report to the public record, and nothing is asked until the add-on is
installed (addons.py). zKillboard is a free service run by one person, so it is asked slowly: one
pilot at a time with a pause between, each answer kept for a day, and not at all for ten minutes
after it says it is busy.
"""
import json
import logging
import os
import re
import threading
import time
from collections import deque

import requests

from . import __version__, paths

log = logging.getLogger("openeve.zkill")

ESI = "https://esi.evetech.net/latest"
ZKILL = "https://zkillboard.com/api"
UA = {"User-Agent": "OpenEVE/%s (+https://openeve.space)" % __version__, "Accept": "application/json"}
FILE = os.path.join(paths.DATA_DIR, "pilots.json")       # what was looked up, kept between starts

PILOT_NAME = re.compile(r"^[A-Za-z0-9 '\-.]{3,37}$")
MAX_LIST = 2000             # more lines than this is not a Local list
PAUSE = 1.2                 # seconds between two questions to zKillboard
BUSY = 600                  # seconds it is left alone after an error or "too many requests"
ESI_AGAIN = 60              # seconds before EVE's API is tried again after an error
STATS_TTL = 86400           # a pilot's zKillboard figures are asked again after a day
AFFIL_TTL = 6 * 3600        # corporation and alliance, after six hours
MISS_TTL = 86400            # a name EVE does not know is not asked about again for a day
MAX_QUEUE = 400             # pilots waiting for zKillboard; the oldest are dropped
MAX_KEPT = 5000             # pilots remembered on disk
BATCH = 100                 # names in one question to EVE's API
CAPSULES = (670, 33328)


def local_list(text):
    """The names in a copied Local member list, or [] when the text is something else. One line
    is not taken for a list: it could be anything."""
    lines = [x.strip() for x in str(text or "").replace("\r", "").split("\n") if x.strip()]
    if not 2 <= len(lines) <= MAX_LIST or not all(PILOT_NAME.match(x) for x in lines):
        return []
    out, seen = [], set()
    for x in lines:
        if x.lower() not in seen:
            seen.add(x.lower())
            out.append(x)
    return out


def _http(method, url, body=None):
    """(status, answer) of one request; (0, None) when it could not be made."""
    try:
        r = requests.request(method, url, json=body, headers=UA, timeout=15)
    except requests.RequestException:
        return 0, None
    try:
        return r.status_code, r.json()
    except ValueError:
        return r.status_code, None


def digest(d):
    """The few figures kept of zKillboard's answer about a character. A pilot with no killmails
    is answered with something that is not a record: nothing is known, which is an answer too."""
    z = {}
    if not isinstance(d, dict):
        return z
    for k in ("shipsDestroyed", "shipsLost", "soloKills", "dangerRatio", "gangRatio"):
        if isinstance(d.get(k), (int, float)):
            z[k] = d[k]
    for t in d.get("topLists") or []:
        if not isinstance(t, dict) or not isinstance(t.get("values"), list):
            continue
        if t.get("type") == "shipType":
            z["week_ships"] = [str(v.get("shipName"))[:40] for v in t["values"]
                               if isinstance(v, dict) and v.get("shipName") and v.get("shipTypeID") not in CAPSULES][:3]
        if t.get("type") == "solarSystem":
            z["week_systems"] = [str(v.get("solarSystemName"))[:40] for v in t["values"]
                                 if isinstance(v, dict) and v.get("solarSystemName")][:3]
    ap = d.get("activepvp")
    ap = ap.get("kills") if isinstance(ap, dict) else None
    if isinstance(ap, dict) and isinstance(ap.get("count"), (int, float)):
        z["week_kills"] = ap["count"]
    return z


class Lookup:
    """Looks pilots up in the background and remembers them. `ask(names)` says what is known now
    and queues the rest; `version` goes up whenever something new is known."""

    def __init__(self, path=None, http=None, clock=time.time):
        self.path, self.http, self.clock = path or FILE, http or _http, clock
        self.lock = threading.Lock()
        self.known = {}             # name in lower case -> {"name", "id", "corp", "alliance", "at", "z", "z_at", "seen"}
        self.orgs = {}              # corporation / alliance id -> name
        self.names = deque()        # names not asked of EVE's API yet
        self.affil = deque()        # ids whose corporation is old
        self.stats = deque()        # ids waiting for zKillboard (the newest asked for go first)
        self.busy_until = self.esi_until = 0.0
        self.version = 0
        self.dirty = False
        self.saved = 0.0
        self._stop = threading.Event()
        self._thread = None
        self.read()

    # ---- what is kept

    def read(self):
        try:
            with open(self.path, encoding="utf-8") as f:
                got = json.load(f)
        except (OSError, ValueError):
            return
        if isinstance(got, dict) and isinstance(got.get("pilots"), dict):
            # one still waiting for its first answer when the program stopped is simply asked again
            self.known = {k: v for k, v in got["pilots"].items()
                          if isinstance(v, dict) and isinstance(v.get("name"), str) and v.get("id") is not None}
            self.orgs = {int(k): str(v) for k, v in (got.get("orgs") or {}).items() if str(k).isdigit()}

    def save(self):
        with self.lock:
            if len(self.known) > MAX_KEPT:      # the ones not seen for longest go
                keep = sorted(self.known.items(), key=lambda kv: kv[1].get("seen") or 0, reverse=True)[:MAX_KEPT]
                self.known = dict(keep)
            used = {p.get(k) for p in self.known.values() for k in ("corp", "alliance")}
            doc = {"pilots": dict(self.known), "orgs": {str(k): v for k, v in self.orgs.items() if k in used}}
            self.dirty = False
        try:
            paths.ensure()
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(doc, f)
            os.replace(tmp, self.path)
        except OSError:
            pass
        self.saved = self.clock()

    # ---- asked by the program

    def ask(self, names):
        """What is known of these pilots, most dangerous first, and how many are still being looked
        up: {"rows": [...], "waiting": n, "busy": bool}. Those not known yet are queued."""
        now, rows, waiting = self.clock(), [], 0
        with self.lock:
            for name in list(names)[:MAX_LIST]:
                key = str(name).strip().lower()
                if not key or not PILOT_NAME.match(key):
                    continue
                p = self.known.get(key)
                if p is None:
                    p = self.known[key] = {"name": str(name).strip(), "id": None, "at": 0}
                    self.names.append(key)
                elif not p.get("id") and p.get("id") is not None and now - (p.get("at") or 0) > MISS_TTL:
                    p["id"] = None
                    self.names.append(key)
                p["seen"] = now
                pid = p.get("id")
                if pid:
                    if now - (p.get("at") or 0) > AFFIL_TTL and pid not in self.affil:
                        self.affil.append(pid)
                    if now - (p.get("z_at") or 0) > STATS_TTL and pid not in self.stats:
                        self.stats.append(pid)
                        while len(self.stats) > MAX_QUEUE:
                            self.stats.popleft()
                rows.append(self._row(p))
                waiting += rows[-1]["state"] == "waiting"
            busy = bool(self.stats) and now < self.busy_until
        rows.sort(key=lambda r: (r["state"] != "known", -(r.get("week") or 0), -(r.get("danger") or 0),
                                 -(r.get("kills") or 0), r["name"].lower()))
        self.start()
        return {"rows": rows, "waiting": waiting, "busy": busy}

    def _row(self, p):
        if p.get("id") is None or (p.get("id") and p.get("z") is None):
            state = "waiting"
        else:
            state = "known" if p.get("id") else "unknown"       # unknown: EVE has no character of that name
        z = p.get("z") or {}
        row = {"name": p["name"], "id": p.get("id") or 0, "state": state,
               "corp": self.orgs.get(p.get("corp")) or "", "alliance": self.orgs.get(p.get("alliance")) or ""}
        if state == "known":
            row.update(kills=z.get("shipsDestroyed") or 0, losses=z.get("shipsLost") or 0, solo=z.get("soloKills") or 0,
                       danger=z.get("dangerRatio"), week=z.get("week_kills") or 0,
                       ships=z.get("week_ships") or [], systems=z.get("week_systems") or [])
        return row

    # ---- the work, one piece at a time

    def step(self):
        """Do one piece of work and say how many seconds to wait before the next."""
        now = self.clock()
        if self.dirty and now - self.saved > 30:
            self.save()
        if now >= self.esi_until:
            with self.lock:
                names = [self.names.popleft() for _ in range(min(BATCH, len(self.names)))]
                ids = [] if names else [self.affil.popleft() for _ in range(min(500, len(self.affil)))]
            if names:
                return self._resolve(names)
            if ids:
                return self._affiliations(ids)
        if now >= self.busy_until:
            with self.lock:
                pid = self.stats.pop() if self.stats else None
            if pid:
                return self._stats(pid)
        return 1.0

    def _esi_failed(self, back, queue):
        with self.lock:
            queue.extendleft(reversed(back))
        self.esi_until = self.clock() + ESI_AGAIN
        return 1.0

    def _resolve(self, keys):
        with self.lock:
            asked = [self.known[k]["name"] for k in keys if k in self.known]
        status, got = self.http("POST", ESI + "/universe/ids/", asked)
        if status != 200 or not isinstance(got, dict):
            return self._esi_failed(keys, self.names)
        found = {str(c.get("name")).lower(): int(c["id"]) for c in got.get("characters") or []
                 if isinstance(c, dict) and isinstance(c.get("id"), int)}
        now, ids = self.clock(), []
        with self.lock:
            for k in keys:
                p = self.known.get(k)
                if p is None:
                    continue
                p["id"] = found.get(k, 0)
                p["at"] = now if not p["id"] else 0         # a miss is remembered; a find still needs its corporation
                if p["id"]:
                    ids.append(p["id"])
                    self.stats.append(p["id"])
            while len(self.stats) > MAX_QUEUE:
                self.stats.popleft()
            self.affil.extend(ids)
            self._changed()
        return 0.2

    def _affiliations(self, ids):
        status, got = self.http("POST", ESI + "/characters/affiliation/", ids)
        if status != 200 or not isinstance(got, list):
            return self._esi_failed(ids, self.affil)
        by = {a.get("character_id"): a for a in got if isinstance(a, dict)}
        need = sorted({o for a in by.values() for o in (a.get("corporation_id"), a.get("alliance_id"))
                       if isinstance(o, int) and o not in self.orgs})
        if need:
            status, named = self.http("POST", ESI + "/universe/names/", need)
            if status == 200 and isinstance(named, list):
                for n in named:
                    if isinstance(n, dict) and isinstance(n.get("id"), int) and n.get("name"):
                        self.orgs[n["id"]] = str(n["name"])[:60]
        now = self.clock()
        with self.lock:
            for p in self.known.values():
                a = by.get(p.get("id"))
                if a:
                    p["corp"], p["alliance"], p["at"] = a.get("corporation_id"), a.get("alliance_id"), now
            self._changed()
        return 0.2

    def _stats(self, pid):
        status, got = self.http("GET", "%s/stats/characterID/%d/" % (ZKILL, int(pid)))
        if status != 200:
            with self.lock:
                self.stats.append(pid)
            self.busy_until = self.clock() + BUSY
            log.info("zKillboard is busy (%s): left alone for %d minutes", status or "no answer", BUSY // 60)
            return 1.0
        now = self.clock()
        with self.lock:
            for p in self.known.values():
                if p.get("id") == pid:
                    p["z"], p["z_at"] = digest(got), now
            self._changed()
        return PAUSE

    def _changed(self):
        self.version += 1
        self.dirty = True

    # ---- its own thread

    def start(self):
        if self._thread is None or not self._thread.is_alive():
            self._stop.clear()
            self._thread = threading.Thread(target=self._run, name="zkill", daemon=True)
            self._thread.start()

    def _run(self):
        idle = 0
        while not self._stop.is_set():
            try:
                wait = self.step()
            except Exception:
                log.exception("pilot lookup")
                wait = 5.0
            # nothing asked for a while: the thread ends, and ask() starts another when there is work again
            idle = idle + 1 if not (self.names or self.affil or self.stats) else 0
            if idle > 120:
                break
            self._stop.wait(wait)
        if self.dirty:
            self.save()

    def stop(self):
        self._stop.set()
        t = self._thread
        if t is not None and t.is_alive() and t is not threading.current_thread():
            t.join(2)
        if self.dirty:
            self.save()
