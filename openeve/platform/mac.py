"""macOS: the window list and pictures come from Quartz, text reading from Apple's Vision.

The app needs Screen Recording permission (System Settings > Privacy & Security): without it window
titles are hidden and pictures come back blank."""
import os
import re
import subprocess

import Quartz
import Vision
from AppKit import NSPasteboard
from Foundation import NSData
from PIL import Image

from . import common

NAME = "mac"
EVE_OWNERS = {"EVE", "exefile", "EVE Online"}
ACCURATE = Vision.VNRequestTextRecognitionLevelAccurate      # Vision's enum: 0 = accurate, 1 = fast


def _list(on_screen_only=False):
    opts = Quartz.kCGWindowListExcludeDesktopElements | (Quartz.kCGWindowListOptionOnScreenOnly if on_screen_only else 0)
    for w in Quartz.CGWindowListCopyWindowInfo(opts, Quartz.kCGNullWindowID) or []:      # front to back
        if w.get("kCGWindowOwnerName") in EVE_OWNERS and w.get("kCGWindowLayer", 0) == 0:
            yield w


def eve_windows(character=None):
    """Every EVE client window, including ones that are covered or on another desktop."""
    out = []
    for w in _list():
        b = w.get("kCGWindowBounds", {})
        if b.get("Width", 0) * b.get("Height", 0) <= 200 * 200 or b.get("Height", 0) < 200:
            continue
        out.append({"id": int(w["kCGWindowNumber"]), "title": str(w.get("kCGWindowName") or ""),
                    "pid": int(w.get("kCGWindowOwnerPID") or 0),
                    "onscreen": bool(w.get("kCGWindowIsOnscreen")),
                    "bounds": {"left": int(b["X"]), "top": int(b["Y"]), "width": int(b["Width"]), "height": int(b["Height"])}})
    return common.sort_windows(out, character)


def pick_window(character=None):
    return common.pick(eve_windows(character), character)


def front_character():
    for w in _list(on_screen_only=True):
        title = str(w.get("kCGWindowName") or "")
        if title.startswith(common.EVE_TITLE):
            return title[len(common.EVE_TITLE):]
    return ""


def front_is_eve():
    try:
        asn = subprocess.run(["lsappinfo", "front"], capture_output=True, text=True, timeout=3).stdout.strip()
        out = subprocess.run(["lsappinfo", "info", "-only", "name", asn], capture_output=True, text=True, timeout=3).stdout
        m = re.search(r'="(.*)"', out)
        return bool(m) and m.group(1).lower() in ("eve", "eve online", "exefile")
    except (OSError, subprocess.SubprocessError):
        return False


def eve_clients():
    """How many EVE clients are running."""
    try:
        return len(subprocess.run(["pgrep", "-f", r"EVE\.app /noconsole"], capture_output=True, text=True, timeout=5).stdout.split())
    except (OSError, subprocess.SubprocessError):
        return 0


def grab_window(win):
    """A picture of one window by itself: what the client is drawing, even when another window
    covers it. Falls back to the screen area when macOS gives nothing back."""
    try:
        cg = Quartz.CGWindowListCreateImage(Quartz.CGRectNull, Quartz.kCGWindowListOptionIncludingWindow, win["id"],
                                            Quartz.kCGWindowImageBoundsIgnoreFraming | Quartz.kCGWindowImageBestResolution)
        if cg:
            w, h, row = Quartz.CGImageGetWidth(cg), Quartz.CGImageGetHeight(cg), Quartz.CGImageGetBytesPerRow(cg)
            data = bytes(Quartz.CGDataProviderCopyData(Quartz.CGImageGetDataProvider(cg)))
            if w > 200 and h > 200 and len(data) >= row * h:
                img = Image.frombuffer("RGB", (w, h), data, "raw", "BGRX", row, 1)
                if not common.flat(img):
                    return img, "window"
    except Exception:
        pass
    if not win["onscreen"]:
        return None, "hidden"
    import mss
    with mss.mss() as s:
        shot = s.grab(win["bounds"])
        return Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX"), "screen"


def eve_in_front():
    """Is the front-most ordinary window an EVE client's? One look at the window list (front_is_eve
    asks two helper programs, which is too slow to do several times a second)."""
    opts = Quartz.kCGWindowListOptionOnScreenOnly | Quartz.kCGWindowListExcludeDesktopElements
    for w in Quartz.CGWindowListCopyWindowInfo(opts, Quartz.kCGNullWindowID) or []:      # front to back
        b = w.get("kCGWindowBounds", {})
        if w.get("kCGWindowLayer", 0) != 0 or not w.get("kCGWindowAlpha", 1) or b.get("Width", 0) < 100 or b.get("Height", 0) < 100:
            continue                    # panels, menus, our own overlays, and windows nobody can see
        return w.get("kCGWindowOwnerName") in EVE_OWNERS
    return False


def pool():
    """For a thread of our own: frees what the system hands back during one round of work."""
    import objc
    return objc.autorelease_pool()


def small_picture(win, width=240):
    """A small picture of one client for a preview, about `width` pixels wide, or None. Taken at the
    screen's nominal size, not its full Retina size, and made small by the system itself: only the
    small picture's bytes are copied out (shrinking the full one here cost forty times as much)."""
    import objc
    with objc.autorelease_pool():       # called from a thread of our own, which has no pool
        cg = Quartz.CGWindowListCreateImage(Quartz.CGRectNull, Quartz.kCGWindowListOptionIncludingWindow, win["id"],
                                            Quartz.kCGWindowImageBoundsIgnoreFraming | Quartz.kCGWindowImageNominalResolution)
        if not cg:
            return None
        w, h = Quartz.CGImageGetWidth(cg), Quartz.CGImageGetHeight(cg)
        if w < 50 or h < 50:
            return None
        tw, th = int(width), max(1, round(h * width / w))
        # in the picture's own colour space: asking for another one makes the system convert every
        # pixel of the full picture first, which costs more than the shrinking saves
        space = Quartz.CGImageGetColorSpace(cg) or Quartz.CGColorSpaceCreateDeviceRGB()
        ctx = Quartz.CGBitmapContextCreate(None, tw, th, 8, tw * 4, space,
                                           Quartz.kCGImageAlphaNoneSkipFirst | Quartz.kCGBitmapByteOrder32Little)
        if ctx is None:
            return None
        Quartz.CGContextSetInterpolationQuality(ctx, Quartz.kCGInterpolationLow)
        Quartz.CGContextDrawImage(ctx, Quartz.CGRectMake(0, 0, tw, th), cg)
        small = Quartz.CGBitmapContextCreateImage(ctx)
        row = Quartz.CGImageGetBytesPerRow(small)
        data = bytes(Quartz.CGDataProviderCopyData(Quartz.CGImageGetDataProvider(small)))
    if len(data) < row * th:
        return None
    return Image.frombuffer("RGB", (tw, th), data, "raw", "BGRX", row, 1)


def focus_window(win):
    """Bring one client to the front, as a click on its window would. Each client is a process of its
    own, so the process is what is brought forward. Sends the client nothing."""
    from AppKit import NSApplicationActivateIgnoringOtherApps, NSRunningApplication
    app = NSRunningApplication.runningApplicationWithProcessIdentifier_(int(win.get("pid") or 0))
    return bool(app is not None and app.activateWithOptions_(NSApplicationActivateIgnoringOtherApps))


def live_thumbnail(dest, win):
    return None                         # Windows only: here previews are pictures (small_picture)


def _cgimage(img):
    img = img.convert("RGBA")
    w, h = img.size
    data = img.tobytes()
    # Not CGDataProviderCreateWithData: with no release callback PyObjC keeps `data` alive forever,
    # leaking one whole image (8 MB at 1920x1080) per read. An NSData we own (alloc/init, not
    # autoreleased: the watcher thread has no pool) is freed along with the CGImage.
    provider = Quartz.CGDataProviderCreateWithCFData(NSData.alloc().initWithBytes_length_(data, len(data)))
    return Quartz.CGImageCreate(w, h, 8, 32, 4 * w, Quartz.CGColorSpaceCreateDeviceRGB(),
                                Quartz.kCGImageAlphaPremultipliedLast, provider, None, False,
                                Quartz.kCGRenderingIntentDefault)


@common.remembered
def read_lines(img, min_height=900, pieces=False):
    img = common.upscale(img, min_height)
    out = []

    def done(request, error):
        for obs in request.results() or []:
            top = obs.topCandidates_(1)
            if top and top.count():
                bb = obs.boundingBox()
                out.append((str(top[0].string()),
                            (bb.origin.x, 1 - bb.origin.y - bb.size.height, bb.size.width, bb.size.height)))

    req = Vision.VNRecognizeTextRequest.alloc().initWithCompletionHandler_(done)
    req.setRecognitionLevel_(ACCURATE)
    req.setUsesLanguageCorrection_(False)        # corp and system names are not dictionary words
    handler = Vision.VNImageRequestHandler.alloc().initWithCGImage_options_(_cgimage(img), None)
    handler.performRequests_error_([req], None)
    return common.rows(out, img.width, img.height, pieces)


def clipboard_count():
    return int(NSPasteboard.generalPasteboard().changeCount())


def clipboard_text():
    try:
        return subprocess.run(["pbpaste"], capture_output=True, timeout=3).stdout.decode("utf-8", "replace")
    except (OSError, subprocess.SubprocessError):
        return ""


def capture_ready():
    """May this program take pictures of other windows? Asks nothing."""
    return bool(Quartz.CGPreflightScreenCaptureAccess())


def capture_allowed():
    if capture_ready():
        return True
    Quartz.CGRequestScreenCaptureAccess()        # macOS asks the user (the first time), and lists the app under Screen Recording
    return False


def open_capture_settings():
    """Open System Settings at Privacy & Security > Screen Recording."""
    try:
        subprocess.Popen(["open", "x-apple.systempreferences:com.apple.preference.security?Privacy_ScreenCapture"])
    except OSError:
        pass


def reset_capture():
    """Make macOS forget what it holds about this program and Screen Recording, then ask afresh.
    For the switch that is on and does nothing: macOS ties it to one exact build of an unsigned
    program, so after an update the switch shown belongs to the old build. Returns True when the
    reset was done (the question macOS then asks is the user's to answer)."""
    try:
        from Foundation import NSBundle
        ident = str(NSBundle.mainBundle().bundleIdentifier() or "")
    except Exception:
        ident = ""
    if not re.fullmatch(r"[A-Za-z0-9.\-]+", ident) or ident.startswith(("org.python", "com.apple")):
        return False                # run from source: there is no entry of our own to forget
    try:
        done = subprocess.run(["/usr/bin/tccutil", "reset", "ScreenCapture", ident], capture_output=True, timeout=10).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False
    if done:
        Quartz.CGRequestScreenCaptureAccess()
    return done


def eve_logs_dir():
    return os.path.expanduser("~/Documents/EVE/logs")
