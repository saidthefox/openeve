"""Where the reader gets the lists it checks against, and where a private server's office reads go.

With no private server set, the list of systems comes from the public record and nothing here needs
one. The other calls are for a private server only."""
import json
import os

import requests

from .. import config, paths

UA = {"User-Agent": "openeve"}


def _base():
    hub = config.load()["hub"].rstrip("/")
    if not hub:
        raise RuntimeError("no server address set (Settings)")
    return hub


def get(path, **params):
    r = requests.get(_base() + path, params={k: v for k, v in params.items() if v is not None}, headers=UA, timeout=60)
    r.raise_for_status()
    return r.json()


def _public():
    return str(config.load().get("public_url") or "").rstrip("/")


def systems():
    """Every system: [{id, name, planets, region, sec_class}]. From the private server when there is
    one, else from the public record."""
    if config.load()["hub"]:
        return get("/api/systems")
    if not _public():
        raise RuntimeError("no server address set (Settings)")
    r = requests.get(_public() + "/v1/systems", params={"full": 1}, headers=UA, timeout=60)
    r.raise_for_status()
    return r.json()["systems"]


def corp_names():
    """Corporation names already on record, which a cut-off or slightly misread owner is snapped to.
    Without a private server there is no such list: every owner is then checked with EVE itself."""
    return get("/api/survey/corp-names") if config.load()["hub"] else []


def visit(body):
    r = requests.post(_base() + "/api/survey/visit", json=body, timeout=30,
                      headers={**UA, "X-Survey-Token": config.load()["survey_token"]})
    r.raise_for_status()
    return r.json()


def queue_pending(body):
    paths.ensure()
    with open(paths.PENDING, "a", encoding="utf-8") as f:
        f.write(json.dumps(body) + "\n")


def flush_pending():
    """Re-send office reads saved while the server was unreachable. Returns how many were sent."""
    if not os.path.exists(paths.PENDING):
        return 0
    with open(paths.PENDING, encoding="utf-8") as f:
        lines = f.read().splitlines()
    left, sent = [], 0
    for line in lines:
        try:
            visit(json.loads(line))
            sent += 1
        except Exception:
            left.append(line)
    with open(paths.PENDING, "w", encoding="utf-8") as f:
        f.write("".join(x + "\n" for x in left))
    return sent
