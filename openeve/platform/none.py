"""Any other system (Linux): nothing can be read. Lets the tests and the server-side tools import."""
import os

NAME = "none"


def eve_windows(character=None):
    return []


def pick_window(character=None):
    return None, "no_window"


def grab_window(win):
    return None, "hidden"


def eve_in_front():
    return False


def pool():
    import contextlib
    return contextlib.nullcontext()


def small_picture(win, width=240):
    return None


def focus_window(win):
    return False


def live_thumbnail(dest, win):
    return None


def read_lines(img, min_height=900, pieces=False):
    raise NotImplementedError("reading text off a picture needs macOS or Windows")


def front_character():
    return ""


def front_is_eve():
    return False


def eve_clients():
    return 0


def clipboard_count():
    return 0


def clipboard_text():
    return ""


def capture_ready():
    return False


def open_capture_settings():
    pass


def reset_capture():
    return False


def capture_allowed():
    return False


def eve_logs_dir():
    return os.path.expanduser("~/Documents/EVE/logs")
