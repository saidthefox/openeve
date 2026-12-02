"""Settings: one small JSON file (paths.CONFIG_FILE).

  hub           optional: address of a private server of your own, for the pilots and log panels
  token         HUD upload token (events, tags)
  survey_token  upload token for customs-office reads; without it offices are read but not uploaded
  public_url    address of the public record (OpenEVE); empty = nothing is shared, nothing public shown
  panels        "public" or "hub": which pages the panels show; empty = hub when one is set, else public
  screen_read   false switches every picture-of-the-window read off (logs and clipboard only)"""
import json
import os

from . import paths

# The public record everybody shares with and reads from (OpenEVE).
PUBLIC = "https://openeve.space"
DEFAULTS = {"hub": "", "token": "", "survey_token": "", "screen_read": True, "save_captures": False,
            "public_url": PUBLIC, "panels": ""}


def load():
    try:
        with open(paths.CONFIG_FILE, encoding="utf-8") as f:
            cfg = json.load(f)
    except (OSError, ValueError):
        cfg = {}
    if not isinstance(cfg, dict):
        cfg = {}
    return {**DEFAULTS, **cfg}


def save(**kw):
    paths.ensure()
    cfg = {**load(), **{k: v for k, v in kw.items() if v is not None}}
    tmp = paths.CONFIG_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=2)
    os.replace(tmp, paths.CONFIG_FILE)
    return cfg


def options():
    """What the options menu has switched on: {"offices", "citadels", "route", "timers"} -> bool.
    A missing file or key means on."""
    try:
        with open(paths.OPTIONS_FILE, encoding="utf-8") as f:
            got = json.load(f)
        return got if isinstance(got, dict) else {}
    except (OSError, ValueError):
        return {}


def panel_source():
    """Which pages the panels show: "hub" (a private server), "public" (OpenEVE), or "" (neither set)."""
    cfg = load()
    want = str(cfg.get("panels") or "")
    if want == "hub" and cfg["hub"]:
        return "hub"
    if want == "public" and cfg["public_url"]:
        return "public"
    return "hub" if cfg["hub"] else "public" if cfg["public_url"] else ""
