"""Is there a newer OpenEVE? The public record is asked for the newest version's number, once a day.

Nothing is sent but the question, and nothing is ever downloaded or replaced by the program itself:
when there is a newer version it says so, and a click opens the download page in the browser."""
import re

import requests

from . import __version__, config

EVERY = 24 * 3600          # seconds between questions
FIRST = 60                 # seconds after starting before the first one


def number(text):
    """"0.3.6" -> (0, 3, 6); () for anything that is not a version number."""
    m = re.fullmatch(r"\s*v?(\d+(?:\.\d+){0,3})\s*", str(text or ""))
    return tuple(int(x) for x in m.group(1).split(".")) if m else ()


def newer(theirs, ours=__version__):
    """Is `theirs` a later version than `ours`? Anything unreadable is not."""
    a, b = number(theirs), number(ours)
    n = max(len(a), len(b))
    return bool(a and b) and a + (0,) * (n - len(a)) > b + (0,) * (n - len(b))


def page():
    """Where the download is: the Get page of the public record, or "" when none is set."""
    url = str(config.load().get("public_url") or "").rstrip("/")
    return url + "/?get" if url else ""


def check(url=None, timeout=6):
    """The newest version's number when it is later than this program's, else "". Never raises."""
    url = str(url if url is not None else config.load().get("public_url") or "").rstrip("/")
    if not url:
        return ""
    try:
        r = requests.get(url + "/v1/version", timeout=timeout, headers={"user-agent": "openeve/" + __version__})
        said = str((r.json() or {}).get("version") or "") if r.ok else ""
    except (requests.RequestException, ValueError, AttributeError):
        return ""
    return ".".join(map(str, number(said))) if newer(said) else ""
