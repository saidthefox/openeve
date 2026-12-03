"""One read of the customs-office list (and the structures) of a known system, off a picture of the
client. The recorder runs this each time a character enters a system. A planet in sovereign null has
an Orbital Skyhook in its customs office's place; it is read the same way and marked as one.

Nobody is watching, so it is careful: it uploads only what it actually read, marks the pass complete
only when every planet was read, and never records a system as empty."""
# Rules for a reading: at least two of the three captures read the planet, all agree, and the owner
# is a corp on record, a cut-off name that starts exactly one corp on record, or a name EVE confirms.
import difflib
import json
import os
import re
import time
from collections import Counter
from datetime import datetime, timezone

import requests
from PIL import Image

from .. import config, paths
from .. import platform as vision
from . import hub, parse


STAR = re.compile(r"(?:^|\t|\d\s*(?:AU|km|m)\s+)([A-Za-z0-9][\w' -]{1,30}?)\s*[-\u2013\u2014]\s*Sta[rn]\b")
_TYPE_TAIL = re.compile(r"\s*(?:[CG]ustoms?\s*Off\w*|Orb\w*\s*Sk\w*)\.?\s*$", re.I)


def _trusted(e, corps):
    """The owner of one reading if it can be trusted with nobody watching, else None: a name that
    snapped to a corp on record, or a cut-off name ("[Emergency Evacua" when the overview's Name
    column is narrow) that is the start of exactly one corp on record."""
    if e["how"] in ("known", "fuzzy"):
        return e["corp"]
    head = _TYPE_TAIL.sub("", e["corp"]).strip(" .[]|")      # the Type column runs into a cut-off name
    if len(head) < 8:
        return None
    hits = [n for n in corps if n.lower().startswith(head.lower())]
    if len(hits) == 1:
        return hits[0]
    # A name not on record: a candidate, kept only if EVE confirms such a corporation (see _real_corp).
    return NEW + e["corp"].strip() if 3 <= len(e["corp"].strip()) <= 50 else None


NEW = "\x00new:"


def _real_corp(name):
    """The exact name of an existing EVE corporation called `name` (ESI /universe/ids, exact match,
    case-insensitive), or None. This is what lets an office that changed hands to a corp never seen
    on the map be recorded unattended: OCR garble does not name a real corporation."""
    try:
        r = requests.post("https://esi.evetech.net/latest/universe/ids/", json=[name], timeout=15,
                          headers={"User-Agent": "openeve", "Accept": "application/json"})
        r.raise_for_status()
        for row in r.json().get("corporations") or []:
            if row["name"].lower() == name.lower():
                return row["name"]
    except Exception:
        pass
    return None


UPWELL = ("Astrahus", "Fortizar", "Keepstar", "Raitaru", "Azbel", "Sotiyo", "Athanor", "Tatara", "Metenox",
          "Ansiblex", "Pharolux", "Tenebrex")


def _structures(full, system):
    """Upwell structures in one capture: {name: (type or "", box)}. Every one is named
    "<System> - <its name>", which nothing else in space is (stations are "<System> IV - Moon 2 - ...",
    gates carry the next system's name). The type is taken from the row if the Type column shows."""
    out = {}
    head = re.compile(r"^\W*(\S.{1,30}?)\s+[-\u2013\u2014]\s+(\S.*)$")
    for t, _, segs in full:
        pieces = t.split("\t")
        kind = next((u for u in UPWELL for p in pieces if u.lower() in p.lower()), "")
        for seg, box in zip(pieces, segs):
            m = head.match(seg.strip())
            if not m or difflib.SequenceMatcher(None, m.group(1).lower(), system.lower()).ratio() < 0.85:
                continue
            rest = re.sub(r"\s+", " ", m.group(2)).strip(" .|\u2026")
            rest = re.sub(r"\s+(?:%s)\b.*$" % "|".join(UPWELL), "", rest, flags=re.I)     # a Type column that ran into the name
            if len(rest) >= 3 and not re.match(r"(Moon|Star|Asteroid Belt|Planet)\b", rest, re.I):
                out[f"{system} - {rest}"] = (kind, list(box))
    return out


PADS = (0.45, 0.85)          # how much around a row is cut out with it, in row heights: two cuts, two readings


def _closer(img, full, target, planets, pads=PADS):
    """The office and skyhook rows of one capture, each cut out alone and read again three times the
    size: rows like `full`'s, boxes as fractions of the whole picture. [] where the system's reader
    needs no such help (`target` is the row height in px it reads surely, 0 for none) or the rows
    are tall enough. `planets(texts)` says which planets some lines name.

    Windows' reader loses the end of a small row: "(UDVW-O IV)" at 19 px came back as "(IJDVW".
    Enlarged it reads more, and not always right: the same row came back as "(UDVW-O Ill)", another
    planet, depending on how much of the picture around it went in. So a row is read twice, cut
    two ways, and kept only when both readings name the same planet, and no other row names it too."""
    hit = [(t, b, segs) for t, b, segs in full if parse.what_of(t)]
    if not target or not hit:
        return []
    W, H = img.size
    tall = max(1.0, sorted(b[3] for _, b, _ in hit)[len(hit) // 2] * H)
    if tall * 2 > target:
        return []
    kept = []
    for t, b, segs in hit:
        # from where the row first names an office or a skyhook (not a panel left of the overview) to its end
        left = next((sb[0] for seg, sb in zip(t.split("	"), segs) if parse.what_of(seg)), b[0])
        reads = []
        for pad in pads:
            p = round(pad * tall)
            x0, y0 = max(0, int(left * W) - p), max(0, int(b[1] * H) - p)
            x1, y1 = min(W, int((b[0] + b[2]) * W) + p), min(H, int((b[1] + b[3]) * H) + p)
            w, h = x1 - x0, y1 - y0
            if w < 1 or h < 1:
                break
            big = img.crop((x0, y0, x1, y1)).resize((w * 3, h * 3), Image.LANCZOS)
            reads.append([(t2, [(x0 + b2[0] * w) / W, (y0 + b2[1] * h) / H, b2[2] * w / W, b2[3] * h / H],
                           [[(x0 + sb[0] * w) / W, (y0 + sb[1] * h) / H, sb[2] * w / W, sb[3] * h / H] for sb in s2])
                          for t2, b2, s2 in vision.read_lines(big, min_height=1, pieces=True)])
        named = [planets([t2 for t2, _, _ in r]) for r in reads]
        if len(named) == len(pads) and named[0] and all(n == named[0] for n in named):
            kept.append((named[0], reads[0]))
    # each row is another planet: two rows read as the same one means one of them was misread
    told = Counter(p for ps, _ in kept for p in ps)
    return [line for ps, lines in kept if all(told[p] == 1 for p in ps) for line in lines]


def read_once(system_name, character=None, attempts=3, client="openeve"):
    if not vision.capture_allowed():
        return {"ok": False, "reason": "no_screen_permission"}
    cfg, opt = config.load(), config.options()
    systems = hub.systems()
    s = next((x for x in systems if x["name"].lower() == system_name.strip().lower()), None)
    name = s["name"] if s else system_name.strip()
    want_offices = bool(s and s["planets"]) and opt.get("offices", True)
    want_structures = opt.get("citadels", True)
    if not want_offices and not want_structures:
        return {"ok": False, "reason": "unmapped" if not s else "switched_off", "system": name}
    corps = hub.corp_names() if want_offices else []
    shown, sshown = [], []
    votes, raws, boxes, img, via = {}, {}, [], None, ""     # planet -> Counter of owners read, one vote per capture
    whats = {}                                              # planet -> Counter of "office" / "skyhook", one vote per capture
    seen = Counter()                                        # structure name -> captures it was read in
    stars = 0                                               # captures in which the system's star was listed
    kinds = {}
    for attempt in range(attempts):
        if attempt:
            time.sleep(2)
        win, why = vision.pick_window(character)
        if not win:
            return {"ok": False, "reason": why, "system": name}
        img, how = vision.grab_window(win)
        if img is None:         # minimised or on another desktop, and the system kept no picture of it
            return {"ok": False, "reason": "window_hidden", "system": name}
        via = f"{how}:{win['title'] or 'untitled'}"
        if os.path.exists(paths.DEBUG_CAPTURE):     # look at what was read
            img.save(os.path.join(paths.DATA_DIR, f"last-capture-{attempt}.png"))
        full = vision.read_lines(img, pieces=True)
        lines = [(t, b) for t, b, _ in full]
        # The system's star in the list ("Shenda - Star") shows the overview was up and listing
        # the system's own things. Only then does "no customs office among them" mean anything.
        if any(STAR.search(t) and difflib.SequenceMatcher(None, STAR.search(t).group(1).strip().lower(), name.lower()).ratio() >= 0.85
               for t, _ in lines):
            stars += 1
        if want_structures:
            got = _structures(full, name)
            for n, (kind, box) in got.items():
                seen[n] += 1
                kinds[n] = kind or kinds.get(n, "")
            sshown = [(n, box) for n, (_, box) in got.items()] or sshown
        if not want_offices:
            continue
        # The enlarged second read of the rows is the better one; the first stands for a planet it missed.
        near = _closer(img, full, getattr(vision, "ROW_TEXT", 0) if want_offices else 0,
                       lambda texts: sorted(e["planet"] for e in parse.parse(texts, systems, corps, expected=s)))
        got = parse.parse([t for t, _, _ in near], systems, corps, expected=s)
        got += [e for e in parse.parse([t for t, _ in lines], systems, corps, expected=s)
                if e["planet"] not in {g["planet"] for g in got}]
        for e in got:
            corp = _trusted(e, corps)
            votes.setdefault(e["planet"], Counter())[corp] += 1
            whats.setdefault(e["planet"], Counter())[e["what"]] += 1
            if corp:
                raws.setdefault((e["planet"], corp), e["raw"])
        boxes = [b for t, b in lines if parse.what_of(t)] or boxes
        rows = []                # each overview row read as an office or a skyhook, for the HUD's highlight boxes
        for t, _, segs in near + full:
            for seg, box in zip(t.split("\t"), segs):
                got = parse.parse([seg], systems, corps, expected=s) if parse.what_of(seg) else []
                if got and got[0]["planet"] not in {p for p, _ in rows}:
                    rows.append((got[0]["planet"], list(box)))
        shown = rows or shown
    # A structure counts when two captures read its name letter for letter the same.
    structures = [{"name": n, "type": kinds.get(n, "")} for n, c in sorted(seen.items()) if c >= 2]
    # Keep a planet only when every capture that read it agrees, at least two did, and the name is a
    # corp already on record. Anything else (garbled mid-warp, a name not seen before) is left unread.
    reads = {}
    for planet, c in votes.items():
        if len(c) == 1 and None not in c and sum(c.values()) >= 2:
            corp = first = next(iter(c))
            if corp.startswith(NEW):
                corp = _real_corp(corp[len(NEW):])
                if not corp:
                    continue
            # which of the two it is: the words differ too much to be mistaken, so the captures' majority
            reads[planet] = {"planet": planet, "corp": corp, "raw": raws[(planet, first)],
                             "what": whats[planet].most_common(1)[0][0]}
    unsure = sorted(p for p in votes if p not in reads)
    skyhooks = sum(e["what"] == "skyhook" for e in reads.values())
    try:
        with open(paths.BOXES_OFFICES, "w", encoding="utf-8") as f:
            json.dump({"at": time.time(), "character": character or "", "boxes": [
                {"label": f"{p.rsplit(' ', 1)[-1]} {'skyhook: ' if reads[p]['what'] == 'skyhook' else ''}{reads[p]['corp']}"
                 if p in reads else f"{p.rsplit(' ', 1)[-1]}: not sure",
                 "state": "ok" if p in reads else "unsure", "r": r} for p, r in shown] + [
                {"label": "structure" + (f": {kinds[n]}" if kinds.get(n) else "") if seen[n] >= 2 else "structure: not sure",
                 "state": "ok" if seen[n] >= 2 else "unsure", "r": r} for n, r in sshown]}, f)
    except OSError:
        pass
    extra = {"structures": structures, "via": via, "overview_seen": stars >= 2, "skyhooks": skyhooks,
             "entries": [{"planet": e["planet"], "corp": e["corp"], "what": e["what"]} for e in reads.values()]}
    if not reads:       # docked, another overview tab, or no offices: says nothing about the system
        return {"ok": True, "system": name, "expected": s["planets"] if s else 0, "read": 0, "unsure": unsure, **extra}
    if cfg["save_captures"] and boxes and img is not None:
        d = os.path.join(paths.CAPTURE_DIR, datetime.now().strftime("%Y-%m-%d"))
        os.makedirs(d, exist_ok=True)
        vision.crop_to(img, boxes).save(os.path.join(d, f"{datetime.now():%H%M%S} {s['name']}.png"))
    # A private server's survey knows customs offices only, so skyhooks are not sent to it: they go
    # to the public record (share.from_read) and show in the panels.
    offices = [e for e in reads.values() if e["what"] == "office"]
    body = {"system_id": s["id"], "at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "character": character, "complete": len(reads) >= s["planets"], "client": client,
            "entries": [{"planet": e["planet"], "corp": e["corp"], "raw": e["raw"]} for e in offices]}
    if not cfg["survey_token"] or not offices:      # reads are shown and reported, not uploaded
        return {"ok": True, "system": name, "expected": s["planets"], "read": len(reads), "unsure": unsure,
                "not_uploaded": True, **extra}
    try:
        res = hub.visit(body)
    except Exception as e:
        hub.queue_pending(body)
        return {"ok": False, "reason": f"hub unreachable, visit saved for later ({e})", "system": name,
                "read": len(reads), "expected": s["planets"], "structures": structures}
    if skyhooks:                     # the server counted the offices it was sent; the skyhooks were read too
        res = {**res, "read": len(reads), "expected": s["planets"]}
    return {"ok": True, **res, "unsure": unsure, **extra}
