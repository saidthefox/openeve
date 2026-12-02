"""Where OpenEVE keeps its files, per operating system.

  macOS / Linux: ~/.config/openeve (settings) and ~/.local/share/openeve (state)
  Windows:       %APPDATA%\\OpenEVE for both
OPENEVE_HOME overrides both (used by the tests).

The program was called Fox HUD until 0.3.0 and kept its files under other names. The first start
of this version moves those folders to the new names, so nothing is lost or set up twice."""
import os
import sys

_home = os.environ.get("OPENEVE_HOME") or os.environ.get("FOXHUD_HOME")
if _home:
    CONFIG_DIR = DATA_DIR = _home
    _BEFORE = ()
elif sys.platform == "win32":
    _base = os.environ.get("APPDATA") or os.path.expanduser("~")
    CONFIG_DIR = DATA_DIR = os.path.join(_base, "OpenEVE")
    _BEFORE = ((os.path.join(_base, "FoxHUD"), CONFIG_DIR),)
else:
    CONFIG_DIR = os.path.expanduser("~/.config/openeve")
    DATA_DIR = os.path.expanduser("~/.local/share/openeve")
    _BEFORE = ((os.path.expanduser("~/.config/eve-hud"), CONFIG_DIR), (os.path.expanduser("~/.local/share/eve-hud"), DATA_DIR))


def moved_in(before=None):
    """Move the folders an earlier version used to the names this one uses. Only when the new one is
    not there yet: never over something. Returns what was moved. A folder that cannot be moved
    (still open in a copy of the old program) is left, and this version starts fresh."""
    done = []
    for old, new in (_BEFORE if before is None else before):
        try:
            if os.path.isdir(old) and not os.path.exists(new):
                os.makedirs(os.path.dirname(new), mode=0o700, exist_ok=True)
                os.rename(old, new)
                done.append((old, new))
        except OSError:
            continue
        old_log = os.path.join(new, "fox-hud.log")
        if os.path.exists(old_log) and not os.path.exists(os.path.join(new, "openeve.log")):
            try:
                os.rename(old_log, os.path.join(new, "openeve.log"))
            except OSError:
                pass
    return done


moved_in()          # before anything reads a setting

CONFIG_FILE = os.path.join(CONFIG_DIR, "config.json")      # {"hub": url, "token": ..., "survey_token": ...}
OPTIONS_FILE = os.path.join(CONFIG_DIR, "options.json")    # what the options menu has switched on (reader obeys)
LAYOUT_FILE = os.path.join(CONFIG_DIR, "layout.json")      # panel positions per character (the app)
DEBUG_WATCH = os.path.join(CONFIG_DIR, "debug-watch")      # touch: log what the watcher reads
DEBUG_CAPTURE = os.path.join(CONFIG_DIR, "debug-capture")  # touch: keep the last pictures taken

WATCH_STATE = os.path.join(DATA_DIR, "watch-state.json")   # character -> system now
RECORDER_STATE = os.path.join(DATA_DIR, "recorder-state.json")   # what the recorder knew a moment ago, for a restart
BOXES_WATCH = os.path.join(DATA_DIR, "boxes-watch.json")   # what the watcher is looking at (highlight boxes)
BOXES_OFFICES = os.path.join(DATA_DIR, "boxes-offices.json")
SHIPS_SEEN = os.path.join(DATA_DIR, "ships-seen.json")     # hulls seen in space, newest last (this computer only)
SPOOL = os.path.join(DATA_DIR, "spool.jsonl")              # events not yet delivered to the server
PENDING = os.path.join(DATA_DIR, "pending.jsonl")          # office reads not yet delivered
CAPTURE_DIR = os.path.join(DATA_DIR, "captures")
LOG_FILE = os.path.join(DATA_DIR, "openeve.log")


def ensure():
    for d in (CONFIG_DIR, DATA_DIR):
        os.makedirs(d, mode=0o700, exist_ok=True)
