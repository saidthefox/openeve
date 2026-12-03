"""Sharing with the public record (OpenEVE): what this program reads in space that is the same for
everybody (who owns a customs office or skyhook, which structures are in a system, how many pilots are in
Local, which wormholes join which systems, which signatures are in a system, which capital hulls
are on grid) is sent to a public server, where everyone's reports make one picture.

Never sent: pilot names, what you copied, chat, your route, timers, your character's name. The
server knows a program only by a random install id made here, which says nothing about who you are.

Off unless "public_url" is set in the settings; the options menu's "share" switch turns it off too."""
import json
import os
import re
import threading
import uuid
from datetime import datetime, timezone

import requests

from . import config, paths

_lock = threading.Lock()
_sending = threading.Lock()
_queue = []
_ID_FILE = os.path.join(paths.CONFIG_DIR, "install-id")


def install_id():
    try:
        with open(_ID_FILE, encoding="utf-8") as f:
            got = f.read().strip()
        if len(got) >= 16:
            return got
    except OSError:
        pass
    paths.ensure()
    got = "oe-" + uuid.uuid4().hex
    with open(_ID_FILE, "w", encoding="utf-8") as f:
        f.write(got)
    return got


def enabled():
    return bool(config.load().get("public_url")) and config.options().get("share", True)


def _now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def from_read(system, res):
    """Reports from one read of a system (reader.once.read_once's answer): offices and structures."""
    at = _now()
    # A planet has a customs office or, in sovereign null, an Orbital Skyhook: one or the other.
    out = [{"kind": "skyhook" if e.get("what") == "skyhook" else "office", "system": system, "subject": e["planet"],
            "value": e["corp"], "at": at} for e in res.get("entries") or []]
    # Only structures whose type was read too: without it, the star or a line of the route panel can
    # pass for a structure name.
    out += [{"kind": "structure", "system": system, "subject": s["name"], "value": s["type"], "at": at}
            for s in res.get("structures") or [] if s.get("type")]
    # "Somebody looked": how many offices and skyhooks showed. Zero counts only when the overview was plainly up
    # (the system's star was in the list), so a docked pilot or a closed overview never says "none".
    if out or res.get("overview_seen"):
        out.append({"kind": "checked", "system": system, "subject": "", "value": len(res.get("entries") or []), "at": at})
    return out


def pilots(system, count):
    return [{"kind": "pilots", "system": system, "subject": "", "value": int(count), "at": _now()}]


def capital(system, hull, count):
    """A capital ship on grid: its hull and how many. Never whose it is, and never a ship's given name."""
    return [{"kind": "capital", "system": system, "subject": hull, "value": int(count), "at": _now()}]


def _info(info):
    """What a wormhole's Show Info window said, as it goes to the public record."""
    return {k: info.get(k) for k in ("dest", "size", "life", "mass")} if info else None


def link(from_system, to_system, code, sig="", info=None):
    """A wormhole a pilot went through. `sig` is its signature id in the system they left, when the
    probe scanner showed which one they were sitting on; `info` what its Show Info window said."""
    return [{"kind": "link", "system": from_system, "subject": to_system, "value": code or "", "sig": sig or "",
             "info": _info(info), "at": _now()}]


def hole(system, sig, code, info):
    """A wormhole's Show Info window, read while sitting on the hole with that signature: for a
    connection already on record, how long it has, how much mass, what fits."""
    return [{"kind": "hole", "system": system, "subject": sig, "value": code or "", "info": _info(info), "at": _now()}]


def sigs(system, found):
    """Signatures read off the Probe Scanner window: [{id, group}]."""
    at = _now()
    return [{"kind": "sig", "system": system, "subject": x["id"], "value": x.get("group") or "",
             "name": x.get("name") or "", "at": at} for x in found][:60]


_ded = {"names": None, "asked": 0.0}


def worth_sharing(found):
    """Scanner rows worth putting on the public record. Everything is, except everyday combat
    anomalies: a busy system lists dozens, they come and go by the minute, and only the DED-rated
    complexes among combat sites matter to anyone else. Which names those are comes from the public
    record; until it has answered, combat sites are left out."""
    import time
    if _ded["names"] is None and time.time() - _ded["asked"] > 300:
        _ded["asked"] = time.time()
        url = str(config.load().get("public_url") or "").rstrip("/")
        try:
            r = requests.get(url + "/v1/notable", timeout=15, headers={"User-Agent": "openeve"}) if url else None
            if r is not None and r.ok:
                _ded["names"] = set(r.json().get("ded") or [])
        except (requests.RequestException, ValueError):
            pass
    plain = lambda s: re.sub(r"[^a-z0-9]+", " ", re.sub(r"['\u2019`]", "", (s or "").lower())).strip()
    return [x for x in found if x.get("group") != "Combat Site" or plain(x.get("name")) in (_ded["names"] or ())]


def gone(system, ids):
    """Signatures on record for a system that the Probe Scanner no longer lists there."""
    at = _now()
    return [{"kind": "gone", "system": system, "subject": i, "value": "", "at": at} for i in ids][:60]


def known_sigs(system):
    """The signature ids the public record holds for a system, or None when it cannot be asked."""
    url = str(config.load().get("public_url") or "").rstrip("/")
    if not url or not enabled():
        return None
    try:
        r = requests.get(url + "/v1/system/" + requests.utils.quote(system), timeout=15, headers={"User-Agent": "openeve"})
        return {x["id"] for x in r.json().get("signatures") or []} if r.ok else None
    except (requests.RequestException, ValueError):
        return None


_SCAN_ROW = re.compile(r"^([A-Z]{3}-\d{3})\tCosmic Signature\t([^\t]*)\t", re.M)


def from_scan(system, text):
    """Reports from probe-scanner results copied in the client: each cosmic signature's id and, once
    scanned far enough to tell, its group ("Wormhole", "Data Site", ...)."""
    if not system:
        return []
    at = _now()
    return [{"kind": "sig", "system": system, "subject": m.group(1), "value": m.group(2).strip(), "at": at}
            for m in _SCAN_ROW.finditer(text.replace("\r", ""))][:60]


def offer(reports):
    """Queue reports and send them in the background. Returns how many were queued."""
    if not reports or not enabled():
        return 0
    with _lock:
        _queue.extend(reports)
        del _queue[:-2000]              # a long time offline: the oldest sightings are dropped
    threading.Thread(target=flush, daemon=True, name="share").start()
    return len(reports)


def flush():
    """Send what is queued. Returns the server's answers; what could not be sent stays queued."""
    url = str(config.load().get("public_url") or "").rstrip("/")
    answers = []
    with _sending:                      # one sender at a time, or two would send the same batch
        return _send(url, answers)


def _send(url, answers):
    while url:
        with _lock:
            batch = _queue[:50]
        if not batch:
            break
        try:
            r = requests.post(url + "/v1/report", timeout=20, headers={"User-Agent": "openeve"},
                              data=json.dumps({"install": install_id(), "client": "openeve", "reports": batch}))
        except requests.RequestException:
            break                       # server away: keep them for the next read
        if r.status_code >= 500 or r.status_code == 429:
            break                       # the server is in trouble or over its limit: keep them, try later
        with _lock:
            del _queue[:len(batch)]     # sent, or refused for good: either way not sent again
        if r.ok:
            answers.append(r.json())
    return answers
