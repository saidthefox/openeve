"""Windows: the window list, pictures and clipboard come from Win32 (ctypes), text reading from the
reader built into Windows 10/11 (Windows.Media.Ocr, through the `winrt` packages).

WRITTEN WITHOUT A WINDOWS MACHINE TO TRY IT ON. The parts most likely to need a fix are marked.

The game must run in Fixed Window or Windowed mode. In exclusive Fullscreen, Windows gives other
programs no picture of the game and nothing can be laid over it."""
import asyncio
import ctypes
import os
import threading
from ctypes import wintypes

from PIL import Image

from . import common

NAME = "windows"
EVE_EXE = "exefile.exe"
MAX_SIDE = 2400              # the Windows reader refuses pictures over 2600 px a side; stay under it
OVERLAP = 120                # px shared by neighbouring tiles, so no word is cut in two
ROW_TEXT = 54                # px: an overview row this tall is read surely; smaller ones are read again enlarged

user32 = ctypes.WinDLL("user32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

try:                         # physical pixels everywhere, whatever the display scaling
    user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))       # per monitor, v2
except Exception:
    pass

WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
user32.EnumWindows.argtypes = [WNDENUMPROC, wintypes.LPARAM]
user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
user32.GetClientRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
user32.ClientToScreen.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.POINT)]
user32.IsWindowVisible.argtypes = user32.IsIconic.argtypes = [wintypes.HWND]
user32.GetForegroundWindow.restype = wintypes.HWND
user32.GetDC.argtypes = [wintypes.HWND]
user32.GetDC.restype = wintypes.HDC
user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
user32.PrintWindow.argtypes = [wintypes.HWND, wintypes.HDC, wintypes.UINT]
user32.GetClipboardData.restype = wintypes.HANDLE
user32.GetClipboardData.argtypes = [wintypes.UINT]
user32.OpenClipboard.argtypes = [wintypes.HWND]
gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
gdi32.CreateCompatibleDC.restype = wintypes.HDC
gdi32.CreateCompatibleBitmap.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int]
gdi32.CreateCompatibleBitmap.restype = wintypes.HBITMAP
gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
gdi32.SelectObject.restype = wintypes.HGDIOBJ
gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
gdi32.DeleteDC.argtypes = [wintypes.HDC]
gdi32.GetDIBits.argtypes = [wintypes.HDC, wintypes.HBITMAP, wintypes.UINT, wintypes.UINT, ctypes.c_void_p,
                            ctypes.c_void_p, wintypes.UINT]
gdi32.BitBlt.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.HDC,
                         ctypes.c_int, ctypes.c_int, wintypes.DWORD]
kernel32.OpenProcess.restype = wintypes.HANDLE
kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
kernel32.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR,
                                                ctypes.POINTER(wintypes.DWORD)]
kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
kernel32.GlobalLock.restype = ctypes.c_void_p
kernel32.GlobalLock.argtypes = [wintypes.HANDLE]
kernel32.GlobalUnlock.argtypes = [wintypes.HANDLE]


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG), ("biHeight", wintypes.LONG),
                ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
                ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", wintypes.LONG), ("biYPelsPerMeter", wintypes.LONG),
                ("biClrUsed", wintypes.DWORD), ("biClrImportant", wintypes.DWORD)]


def _exe(hwnd):
    """File name of the program that owns a window, lower case, or ""."""
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    h = kernel32.OpenProcess(0x1000, False, pid.value)          # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return ""
    try:
        buf, n = ctypes.create_unicode_buffer(1024), wintypes.DWORD(1024)
        if not kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(n)):
            return ""
        return os.path.basename(buf.value).lower()
    finally:
        kernel32.CloseHandle(h)


def _title(hwnd):
    buf = ctypes.create_unicode_buffer(512)
    user32.GetWindowTextW(hwnd, buf, 512)
    return buf.value


def _top_level():
    """Top-level windows, front to back (EnumWindows goes in stacking order)."""
    out = []
    user32.EnumWindows(WNDENUMPROC(lambda hwnd, _: out.append(hwnd) or True), 0)
    return out


def _is_eve(hwnd):
    # The client's window is titled "EVE" (login, character select) or "EVE - <character>".
    t = _title(hwnd)
    return (t == "EVE" or t.startswith(common.EVE_TITLE)) and user32.IsWindowVisible(hwnd) and _exe(hwnd) == EVE_EXE


def eve_windows(character=None):
    out = []
    for hwnd in _top_level():
        if not _is_eve(hwnd):
            continue
        rc, pt = wintypes.RECT(), wintypes.POINT(0, 0)
        user32.GetClientRect(hwnd, ctypes.byref(rc))            # the game's picture, without title bar or border
        user32.ClientToScreen(hwnd, ctypes.byref(pt))
        small = bool(user32.IsIconic(hwnd))
        if not small and (rc.right * rc.bottom <= 200 * 200 or rc.bottom < 200):
            continue
        out.append({"id": int(hwnd), "title": _title(hwnd), "onscreen": not small,
                    "bounds": {"left": pt.x, "top": pt.y, "width": rc.right, "height": rc.bottom}})
    return common.sort_windows(out, character)


def pick_window(character=None):
    return common.pick(eve_windows(character), character)


def front_character():
    for hwnd in _top_level():
        if _is_eve(hwnd) and not user32.IsIconic(hwnd) and _title(hwnd).startswith(common.EVE_TITLE):
            return _title(hwnd)[len(common.EVE_TITLE):]
    return ""


def front_is_eve():
    hwnd = user32.GetForegroundWindow()
    return bool(hwnd) and _exe(hwnd) == EVE_EXE


def eve_clients():
    return sum(1 for hwnd in _top_level() if _is_eve(hwnd))


def _bitmap(hwnd, w, h, paint):
    """Run paint(memory dc, window dc) on a w x h bitmap and return it as a picture."""
    wdc = user32.GetDC(hwnd)
    mdc = gdi32.CreateCompatibleDC(wdc)
    bmp = gdi32.CreateCompatibleBitmap(wdc, w, h)
    old = gdi32.SelectObject(mdc, bmp)
    try:
        if not paint(mdc, wdc):
            return None
        hdr = BITMAPINFOHEADER(ctypes.sizeof(BITMAPINFOHEADER), w, -h, 1, 32, 0, 0, 0, 0, 0, 0)     # -h: top row first
        buf = ctypes.create_string_buffer(w * h * 4)
        gdi32.SelectObject(mdc, old)
        if gdi32.GetDIBits(mdc, bmp, 0, h, buf, ctypes.byref(hdr), 0) != h:
            return None
        return Image.frombuffer("RGB", (w, h), buf, "raw", "BGRX", 0, 1)
    finally:
        gdi32.SelectObject(mdc, old)
        gdi32.DeleteObject(bmp)
        gdi32.DeleteDC(mdc)
        user32.ReleaseDC(hwnd, wdc)


def grab_window(win):
    """A picture of one client by itself (PrintWindow), even when another window covers it; when
    Windows gives nothing back, the part of the screen where the client is.

    UNTESTED: whether PrintWindow returns the game's picture depends on how the game presents its
    frames. Flag 2 (render full content) is what makes it work for DirectX windows on Windows 8.1+."""
    hwnd, b = win["id"], win["bounds"]
    w, h = b["width"], b["height"]
    if not win["onscreen"] or w < 200 or h < 200:
        return None, "hidden"
    try:
        img = _bitmap(hwnd, w, h, lambda mdc, wdc: user32.PrintWindow(hwnd, mdc, 0x1 | 0x2))     # client only | full content
        if img is not None and not common.flat(img):
            return img, "window"
    except Exception:
        pass
    try:                     # what is on the screen there: wrong if another window covers the client
        img = _bitmap(None, w, h, lambda mdc, wdc: gdi32.BitBlt(mdc, 0, 0, w, h, wdc, b["left"], b["top"], 0x00CC0020))
        if img is not None and not common.flat(img):
            return img, "screen"
    except Exception:
        pass
    return None, "hidden"


# ---- previews of other clients, and bringing one to the front
# UNTESTED ON WINDOWS, like the rest of this file when it was written.

class _ThumbProps(ctypes.Structure):
    _fields_ = [("dwFlags", wintypes.DWORD), ("rcDestination", wintypes.RECT), ("rcSource", wintypes.RECT),
                ("opacity", ctypes.c_ubyte), ("fVisible", wintypes.BOOL), ("fSourceClientAreaOnly", wintypes.BOOL)]


class LiveThumbnail:
    """A live, scaled copy of one window drawn by Windows itself inside one of ours (the desktop
    compositor's thumbnails, which is how the task bar previews work). Costs next to nothing: no
    picture is ever copied into this program."""

    def __init__(self, dest, src):
        self._dwm = ctypes.WinDLL("dwmapi")
        self._h = wintypes.HANDLE()
        hr = self._dwm.DwmRegisterThumbnail(wintypes.HWND(dest), wintypes.HWND(src), ctypes.byref(self._h))
        if hr != 0:
            raise OSError("DwmRegisterThumbnail: %#x" % (hr & 0xFFFFFFFF))
        self.source = src

    def place(self, left, top, right, bottom):
        """Where in our window it is drawn, in that window's own physical pixels."""
        p = _ThumbProps()
        p.dwFlags = 0x1 | 0x4 | 0x8 | 0x10          # destination, opacity, visible, client area only
        p.rcDestination = wintypes.RECT(int(left), int(top), int(right), int(bottom))
        p.opacity, p.fVisible, p.fSourceClientAreaOnly = 255, True, True
        return self._dwm.DwmUpdateThumbnailProperties(self._h, ctypes.byref(p)) == 0

    def close(self):
        if self._h:
            self._dwm.DwmUnregisterThumbnail(self._h)
            self._h = wintypes.HANDLE()


def eve_in_front():
    return front_is_eve()


def pool():
    import contextlib
    return contextlib.nullcontext()


def live_thumbnail(dest, win):
    """A LiveThumbnail of the client `win` inside our window `dest` (its handle), or None."""
    try:
        return LiveThumbnail(int(dest), int(win["id"]))
    except Exception:
        return None


def small_picture(win, width=240):
    """Fallback when Windows will not give a live thumbnail: a small picture, as on macOS."""
    img, _how = grab_window(win)
    if img is None:
        return None
    return img.resize((int(width), max(1, round(img.height * width / img.width))), Image.BILINEAR)


def focus_window(win):
    """Bring one client to the front, as a click on its task-bar button would. Sends the client nothing."""
    hwnd = wintypes.HWND(int(win["id"]))
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, 9)              # SW_RESTORE
    return bool(user32.SetForegroundWindow(hwnd))


# ---- reading text (Windows.Media.Ocr)

_engine = None
# The reader takes one picture at a time: a second recognize_async on the same engine fails with
# "Another RecognizeAsync operation is already running". The office read and the screen watch run
# on their own threads, so each tile waits its turn here.
_reading = threading.Lock()


def _ocr_engine():
    global _engine
    if _engine is None:
        from winrt.windows.globalization import Language
        from winrt.windows.media.ocr import OcrEngine
        _engine = OcrEngine.try_create_from_language(Language("en-US")) or OcrEngine.try_create_from_user_profile_languages()
        if _engine is None:
            raise RuntimeError("Windows has no text-reading language installed: add English under "
                               "Settings > Time & language > Language & region")
    return _engine


async def _recognize(tile):
    from winrt.windows.graphics.imaging import BitmapAlphaMode, BitmapPixelFormat, SoftwareBitmap
    from winrt.windows.storage.streams import DataWriter
    rgba = tile.convert("RGBA")
    writer = DataWriter()
    writer.write_bytes(rgba.tobytes())
    bmp = SoftwareBitmap.create_copy_with_alpha_from_buffer(writer.detach_buffer(), BitmapPixelFormat.RGBA8,
                                                            rgba.width, rgba.height, BitmapAlphaMode.PREMULTIPLIED)
    return await _ocr_engine().recognize_async(bmp)


def _tiles(W, H):
    """Cut a big picture into pieces the reader accepts: [(crop box, the part of it this tile owns)].
    Tiles overlap; a word counts for the tile that owns its centre, so none is read twice."""
    def cuts(n):
        k = max(1, -(-n // MAX_SIDE))
        step = n / k
        return [(max(0, int(i * step) - OVERLAP), min(n, int((i + 1) * step) + OVERLAP), int(i * step), int((i + 1) * step))
                for i in range(k)]
    return [((x0, y0, x1, y1), (ox0, oy0, ox1, oy1)) for x0, x1, ox0, ox1 in cuts(W) for y0, y1, oy0, oy1 in cuts(H)]


@common.remembered
def read_lines(img, min_height=900, pieces=False):
    """The Windows reader gives words with their boxes; common.rows joins the words of one screen
    row and puts a tab where a wide gap marks the next column, as on macOS.

    UNTESTED, and the reader is not the one the Mac version was tuned on: expect it to misread
    different letters. The rules that decide what a line means are shared and can be adjusted."""
    img = common.upscale(img, min_height)
    W, H = img.size
    words = []
    for (x0, y0, x1, y1), (ox0, oy0, ox1, oy1) in _tiles(W, H):
        with _reading:
            result = asyncio.run(_recognize(img.crop((x0, y0, x1, y1))))
        for line in result.lines:
            for word in line.words:
                r = word.bounding_rect
                cx, cy = x0 + r.x + r.width / 2, y0 + r.y + r.height / 2
                if ox0 <= cx < ox1 and oy0 <= cy < oy1:
                    words.append((word.text, ((x0 + r.x) / W, (y0 + r.y) / H, r.width / W, r.height / H)))
    return common.rows(words, W, H, pieces)


# ---- clipboard

def clipboard_count():
    return int(user32.GetClipboardSequenceNumber())


def clipboard_text():
    if not user32.OpenClipboard(None):
        return ""
    try:
        h = user32.GetClipboardData(13)             # CF_UNICODETEXT
        if not h:
            return ""
        p = kernel32.GlobalLock(h)
        if not p:
            return ""
        try:
            return ctypes.wstring_at(p)
        finally:
            kernel32.GlobalUnlock(h)
    finally:
        user32.CloseClipboard()


def capture_ready():
    return True


def open_capture_settings():
    pass


def reset_capture():
    return False


def capture_allowed():
    return True              # Windows asks no permission for this


def eve_logs_dir():
    """Documents\\EVE\\logs. Documents may have been moved (OneDrive), so Windows is asked where it is."""
    try:
        import uuid
        buf = ctypes.c_wchar_p()
        fid = (ctypes.c_byte * 16).from_buffer_copy(uuid.UUID("{FDD39AD0-238F-46AF-ADB4-6C85480369C7}").bytes_le)   # FOLDERID_Documents
        if ctypes.WinDLL("shell32").SHGetKnownFolderPath(ctypes.byref(fid), 0, None, ctypes.byref(buf)) == 0 and buf.value:
            docs = buf.value
            ctypes.WinDLL("ole32").CoTaskMemFree(buf)
            return os.path.join(docs, "EVE", "logs")
    except Exception:
        pass
    return os.path.join(os.path.expanduser("~"), "Documents", "EVE", "logs")
