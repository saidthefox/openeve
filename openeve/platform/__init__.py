"""The parts that differ per operating system: finding the EVE client windows, taking a picture of
one, reading the text in a picture, and the clipboard. One module per system, same functions:

  eve_windows(character=None) -> [{id, title, named, onscreen, bounds{left, top, width, height}}]
  pick_window(character=None) -> (window, None) | (None, why)
  grab_window(win)            -> (PIL image, "window" | "screen") | (None, "hidden")
  read_lines(img, min_height=900, pieces=False) -> [(text, (x, y, w, h))] top to bottom, boxes as
                                 0-1 fractions of the picture; with pieces a third item per row
  front_character()           -> character of the front-most client, or ""
  eve_in_front()              -> front_is_eve, cheap enough to ask several times a second
  pool()                      -> a context manager for one round of work on a thread of our own
  small_picture(win, width)   -> a small PIL picture of one client for a preview, or None
  live_thumbnail(dest, win)   -> Windows: a live copy of the client drawn inside our window `dest`; else None
  focus_window(win)           -> bring that client to the front (sends it nothing); True when done
  front_is_eve()              -> is the window in front an EVE client
  eve_clients()               -> how many clients are running
  clipboard_count()           -> a number that changes whenever something is copied
  clipboard_text()            -> the text on the clipboard, or ""
  capture_allowed()           -> may this program take pictures of other windows (asks, on macOS)
  capture_ready()             -> the same, without asking
  open_capture_settings()     -> macOS: open the settings page where the user allows it
  reset_capture()             -> macOS: forget a switch left over from an older build, and ask afresh
  eve_logs_dir()              -> EVE's logs folder
  NAME                        -> "mac" | "windows" | "none"
  ROW_TEXT                    -> Windows only: the row height in px its reader reads surely (reader/once.py)

Bounds are screen points on macOS and physical pixels on Windows."""
import sys

if sys.platform == "darwin":
    from .mac import *          # noqa: F401,F403
elif sys.platform == "win32":
    from .win import *          # noqa: F401,F403
else:
    from .none import *         # noqa: F401,F403
from .common import crop_to     # noqa: F401,E402
