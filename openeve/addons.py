"""Add-ons: parts of the program that talk to somebody other than OpenEVE, so they are left out
until the pilot installs them.

A tick box in the options menu is for what the program does on its own or with the public record.
An add-on makes this computer ask another service, which then learns something (which pilots are in
your Local, say). Each one says who it asks and what it tells them, and does nothing until installed.

Which ones are installed is one small file, addons.json in the settings folder: ["zkill"].
"""
import json
import os

from . import paths

FILE = os.path.join(paths.CONFIG_DIR, "addons.json")

# key, name, what it does, who it asks, what they are told
CATALOG = [
    {"key": "zkill",
     "name": "Pilots (zKillboard)",
     "what": "A Pilots panel: who is in Local with you, their corporation and alliance, and what zKillboard "
             "knows of them (kills, losses, how dangerous, what they flew this week). Copy the Local member "
             "list in the game (click in it, select all, copy) and the panel fills in.",
     "asks": "EVE's own API (esi.evetech.net) and zKillboard (zkillboard.com), straight from this computer.",
     "told": "The names in the list you copied, and of pilots who speak in Local. Both services see this "
             "computer's internet address. OpenEVE's servers are told nothing: the names never go to the "
             "public record.",
     "note": "Pilots are looked up about one a second and remembered for a day, so a full Local takes a "
             "minute the first time."},
]


_memo = {}          # path -> (when the file last changed, what it said)


def known(key):
    return next((a for a in CATALOG if a["key"] == key), None)


def installed(path=None):
    """The keys of the installed add-ons. No file, or a spoiled one: none. Asked several times a
    second, so the file is only read again when it has changed."""
    path = path or FILE
    try:
        st = os.stat(path)
    except OSError:
        return set()
    stamp = (st.st_mtime_ns, st.st_size)
    if _memo.get(path, (None,))[0] != stamp:
        try:
            with open(path, encoding="utf-8") as f:
                got = json.load(f)
        except (OSError, ValueError):
            got = None
        _memo[path] = (stamp, {k for k in got if isinstance(k, str) and known(k)} if isinstance(got, list) else set())
    return set(_memo[path][1])


def has(key, path=None):
    return key in installed(path)


def _write(keys, path=None):
    paths.ensure()
    tmp = (path or FILE) + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(sorted(keys), f)
    os.replace(tmp, path or FILE)
    _memo.pop(path or FILE, None)       # two changes can carry the same time (Windows keeps it coarsely)


def install(key, path=None):
    if not known(key):
        return False
    _write(installed(path) | {key}, path)
    return True


def remove(key, path=None):
    _write(installed(path) - {key}, path)
