"""OpenEVE: the window side of the EVE heads-up display, for Windows and macOS (PySide6).

One small app that:
  * runs the recorder (openeve.recorder) on a thread for as long as it is open;
  * shows the HUD while an EVE client is running, in one of two ways (tray / menu-bar item, the OpenEVE mark):
      detached  one floating panel with the whole page;
      attached  the HUD's parts as separate frameless panels laid over ONE client's window.
                They can be dragged and resized, snap to the window's edges and to each other, keep
                their place relative to that window, follow it when it moves, and go away when it
                is minimised or gone.
It reads nothing from the EVE client and sends it nothing: it only asks the operating system where
the client's window is (openeve.platform.eve_windows). None of its windows over the game take the
keyboard focus, so the game keeps its input while a panel is clicked or dragged.

On Windows the game must run in "Fixed Window" or "Windowed" mode. In exclusive Fullscreen the game
owns the whole screen and no other window, always-on-top or not, is drawn over it.

This is a port of the macOS app (hud-recorder/app/main.swift). Qt measures the screen from the top
left, like the window list does, so the Swift code's flipping between the two is gone.
"""
from __future__ import annotations

import json
import logging
import os
import signal
import sys
import threading
import time
import zlib
from dataclasses import dataclass

# QtWebEngine has to be imported before the QApplication exists, or it cannot set up its graphics.
from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtCore import QCoreApplication, QEvent, QObject, QPoint, QRect, QRectF, QTimer, QUrl, Qt, Signal
from PySide6.QtGui import QColor, QCursor, QDesktopServices, QFont, QFontMetrics, QGuiApplication, QIcon, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QApplication, QCheckBox, QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout, QLabel,
                               QLineEdit, QMenu, QPushButton, QSystemTrayIcon, QVBoxLayout, QWidget)

from openeve import addons, buddy, config, logo, paths, plugins, update, zkill

log = logging.getLogger("openeve.app")

try:
    from openeve import platform as plat
except Exception as e:      # a missing system library must not stop the settings and the tray from opening
    plat = None
    _plat_error = e

MAC = sys.platform == "darwin"
WIN = sys.platform == "win32"

# key, title on the strip, size the first time it is shown
PARTS = [
    ("system", "SYSTEM", (340, 96)),
    ("offices", "OFFICES & SKYHOOKS", (340, 150)),
    ("pilots", "PILOTS", (340, 300)),
    ("log", "LOG", (340, 190)),
    ("thera", "THERA", (340, 170)),
    ("wormhole", "WORMHOLE", (300, 200)),
    ("map", "MAP", (360, 300)),
    ("chain", "WORMHOLE CHAIN", (360, 260)),
    ("ships", "SHIPS", (340, 220)),
]
HUB_ONLY = ("pilots",)              # this comes from a private server, which looks pilots up; or from the
                                    # zKillboard add-on, which looks them up from this computer
PUBLIC_ONLY = ("map", "chain", "ships", "log")      # these exist only as pages of the public record (ships and log
                                                    # are filled in by this program: the record is told nothing)
SAME_FOR_ALL = ("system",)                 # shown from the public record wherever it is set, private server or not:
                                           # every program shows the same system panel
BAR = 18                    # height of the drag strip
SNAP = 10                   # a part dropped this close to an edge is pulled onto it
MIN_W, MIN_H = 180, 60      # smallest a part can be dragged to
GRIP = 6                    # width of the resize strips
CORNER = 16                 # length of the corner resize strips
DOCK_W, DOCK_H = 34, 20
MENU_LINGER = 1.0       # seconds the HUD button's menu stays after the pointer has left it
THUMB_W = 220           # width of a preview of another client (store key thumb.width changes it)
THUMB_NAME = 15         # height of the strip under it with the pilot's name
THUMB_SHAPE = 9 / 16    # every preview is this shape; a client of another shape is shown whole inside it
THUMB_ZOOM = 1.6        # how much a preview grows under the pointer
THUMB_SIZES = [("small", 160), ("medium", 220), ("large", 320)]
THUMB_FPS = 5           # pictures a second on macOS; Windows draws its own live copy
MENU_SLACK = 8          # pixels round the menu and the button that still count as on it (the gap between them is 3)

# What the options menu lists. "show" = a panel or the highlight boxes; "look" = something the reader does.
SHOW = [("system", "System"), ("offices", "Customs offices and skyhooks"), ("pilots", "Pilots"), ("log", "Log"),
        ("thera", "Thera"), ("wormhole", "Wormhole"), ("map", "Map"), ("chain", "Wormhole chain"), ("ships", "Ships"), ("boxes", "Highlight boxes"),
        ("clients", "Other clients"), ("buddy", "Helper")]
OFF_AT_FIRST = ("map", "chain", "ships", "clients")     # shown only once switched on: large, or not for everyone
LOOK = [("offices", "Customs offices and skyhooks"), ("citadels", "Citadels in the overview"),
        ("timers", "Reinforcement timers"), ("route", "Destination"), ("pilots", "Pilots in Local (a count)"),
        ("wormholes", "Wormholes I go through"), ("ships", "Ships in the overview and scanner"),
        ("share", "Share with the public record")]

PILOTS_SHOWN = 250          # rows the Pilots panel is handed (the most dangerous come first)
BOXES_WATCH_MAX_AGE = 10    # seconds; older highlight boxes are no longer true
BOXES_OFFICES_MAX_AGE = 12

PAGE_DARK = QColor(8, 10, 13)
# A web page drawn see-through inside a see-through window is how the Mac app looks. On Windows that
# combination has a history of drawing black or stale pixels, and nobody has tried it there yet, so
# Windows gets solid dark panels. Flip this once it has been seen working.
SEE_THROUGH = MAC

# Windows laid over the game: never take the focus, never show in the task bar, stay above the game.
OVER_GAME = Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.WindowDoesNotAcceptFocus


def left_button_down() -> bool:
    """Is the left mouse button down right now, asked of the operating system (not of Qt, which only
    knows about the events it was sent)."""
    try:
        if MAC:
            import Quartz
            return bool(Quartz.CGEventSourceButtonState(Quartz.kCGEventSourceStateCombinedSessionState, Quartz.kCGMouseButtonLeft))
        if WIN:
            import ctypes
            return bool(ctypes.windll.user32.GetAsyncKeyState(0x01) & 0x8000)      # UNTESTED ON WINDOWS
    except Exception:
        pass
    return bool(QGuiApplication.mouseButtons() & Qt.LeftButton)


def over_game(w: QWidget, extra=Qt.WindowType(0)):
    w.setWindowFlags(OVER_GAME | extra)
    w.setAttribute(Qt.WA_ShowWithoutActivating, True)
    if MAC:
        # macOS hides an app's tool windows whenever another app (the game) is in front
        w.setAttribute(Qt.WA_MacAlwaysShowToolWindow, True)


def pixel_font(px: float, weight=QFont.Normal) -> QFont:
    # sizes in pixels, not points: a point is a different size on Windows and on a Mac
    f = QFont()
    f.setPixelSize(max(1, round(px)))
    f.setWeight(weight)
    return f


def write_json(path: str, obj) -> bool:
    """Whole file or nothing: the reader may be opening it at the same moment."""
    tmp = path + ".tmp"
    try:
        paths.ensure()
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(obj, f, sort_keys=True, indent=1)
        os.replace(tmp, path)
        return True
    except OSError as e:        # on Windows the swap fails while another program holds the file open
        log.warning("could not write %s: %s", path, e)
        return False


def read_json(path: str):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


class Store:
    """Everything the Mac app kept in UserDefaults, in one JSON file (paths.LAYOUT_FILE). Keys:
    attached, show.<part>, look.<thing>, layout.<character>, rolled.<character>, dock.<character>,
    panel (the detached panel's place)."""

    def __init__(self, path: str):
        self.path = path
        got = read_json(path)
        self.data = got if isinstance(got, dict) else {}

    def get(self, key: str, default=None):
        return self.data.get(key, default)

    def flag(self, key: str) -> bool:
        """Options are on until switched off."""
        v = self.data.get(key)
        return True if v is None else bool(v)

    def set(self, key: str, value):
        if self.data.get(key, self) == value:
            return
        self.data[key] = value
        write_json(self.path, self.data)

    def remove(self, *keys: str):
        # every key, not just up to the first one found (any() stops there)
        if [k for k in keys if self.data.pop(k, self) is not self]:
            write_json(self.path, self.data)


def encode(text: str) -> str:
    """Percent-encode everything but plain letters and digits (what the Mac app did)."""
    return "".join(chr(b) if (48 <= b <= 57 or 65 <= b <= 90 or 97 <= b <= 122) else "%%%02X" % b
                   for b in text.encode("utf-8"))


def hud_url(part: str | None = None, character: str | None = None) -> QUrl | None:
    """The HUD page; with `part` and `character`, one part of it for one client. The token rides in
    the fragment, which a browser never sends to the server or writes in its access log."""
    cfg = config.load()
    hub = str(cfg.get("hub") or "").strip().rstrip("/")
    if not hub:
        return None
    query = ""
    if part and character is not None:
        query = "?part=%s&c=%s" % (part, encode(character))
    return QUrl(hub + "/hud" + query + "#k=" + encode(str(cfg.get("token") or "")))


def ship_summary(now: dict) -> list:
    """Lines for the System panel from what the Overview ("on grid") and the Directional Scanner
    ("on scan") list: capitals first and by name, then a count with the commonest hulls."""
    from .reader import ships as known

    def named(found, limit):
        top = sorted(found.items(), key=lambda kv: (-kv[1], kv[0]))
        said = ", ".join(f"{n} {hull}" if n > 1 else hull for hull, n in top[:limit])
        return said + (f", +{sum(n for _h, n in top[limit:])}" if len(top) > limit else "")

    out = []
    grid, scan = now.get("overview") or {}, now.get("dscan") or {}
    for found, loud, quiet, tone in ((grid, "CAPITAL ON GRID", "On grid", "danger"), (scan, "Capital on scan", "On scan", "warn")):
        caps = {h: n for h, n in found.items() if known.is_capital(h)}
        if found is scan:
            caps = {h: n for h, n in caps.items() if n > grid.get(h, 0)}      # not the ones already called out on grid
        if caps:
            out.append({"text": f"{loud}: {named(caps, 4)}"[:80], "tone": tone})
        rest = {h: n for h, n in found.items() if h not in caps}
        if rest:
            total = sum(rest.values())
            out.append({"text": f"{quiet}: {total} {'ship' if total == 1 else 'ships'} ({named(rest, 3)})"[:80], "tone": "plain"})
    if (now.get("notes") or {}).get("overview") and not grid:
        out.append({"text": "Ships not read: the overview has no Type column", "tone": "plain"})
    return out[:4]


def part_url(key: str, character: str, system: str = "", dest: str = "") -> QUrl | None:
    """The page for one part: from the public record, or from a private server. None when the part
    has no page in this setup (pilots needs a private server or the zKillboard add-on; the map needs
    the public record). With the add-on the pilots page is a page of the public record like Ships and
    Log: an empty frame this program fills in, which asks the record nothing and tells it nothing."""
    cfg = config.load()
    public = str(cfg.get("public_url") or "").strip().rstrip("/")
    local_pilots = key == "pilots" and config.panel_source() != "hub" and addons.has("zkill")
    if key in PUBLIC_ONLY or local_pilots or (key in SAME_FOR_ALL and public) or (config.panel_source() == "public" and key not in HUB_ONLY):
        if not public:
            return hud_url(part=key, character=character) if key == "log" and config.panel_source() != "public" else None
        q = "?part=%s&system=%s" % (key, encode(system))
        if dest:
            q += "&dest=" + encode(dest)
        return QUrl(public + "/" + q)
    return hud_url(part=key, character=character)


def is_public(url: QUrl | None) -> bool:
    public = str(config.load().get("public_url") or "").strip().rstrip("/")
    return bool(url is not None and public and url.toString().startswith(public))


@dataclass
class EveWindow:
    id: int
    character: str          # from the title "EVE - Name"; empty at the login / character screen
    onscreen: bool
    bounds: dict


def to_qt_rect(bounds: dict) -> QRect:
    """Window bounds from openeve.platform, as a rectangle in Qt's own (logical) screen coordinates.

    macOS already reports points measured from the top-left of the main display, which is what Qt
    uses. Windows reports physical pixels; Qt there works in pixels divided by each screen's scale
    (125 %, 150 % ...), so the numbers have to be brought down per screen.

    UNTESTED ON WINDOWS. It assumes what Qt 6 does by default: each screen keeps its physical
    top-left corner as its logical one, and only its size is divided by the scale."""
    left, top = float(bounds.get("left", 0)), float(bounds.get("top", 0))
    width, height = float(bounds.get("width", 0)), float(bounds.get("height", 0))
    if not WIN:
        return QRect(round(left), round(top), round(width), round(height))
    cx, cy = left + width / 2, top + height / 2
    chosen = None
    for s in QGuiApplication.screens():
        g, dpr = s.geometry(), s.devicePixelRatio() or 1.0
        if g.x() <= cx < g.x() + g.width() * dpr and g.y() <= cy < g.y() + g.height() * dpr:
            chosen = s
            break
    chosen = chosen or QGuiApplication.primaryScreen()
    if chosen is None:
        return QRect(round(left), round(top), round(width), round(height))
    g, dpr = chosen.geometry(), chosen.devicePixelRatio() or 1.0
    return QRect(round(g.x() + (left - g.x()) / dpr), round(g.y() + (top - g.y()) / dpr),
                 round(width / dpr), round(height / dpr))


def clamp(v: float, lo: float, hi: float) -> float:
    return min(max(lo, v), hi)


class HudView(QWebEngineView):
    """One web page of the HUD. A page that could not load (server restarting) is tried again."""

    def __init__(self, profile: QWebEngineProfile | None, parent: QWidget, see_through: bool = False):
        super().__init__(parent)
        if profile is not None:
            # the page belongs to the view, so it is always gone before the profile it uses
            self.setPage(QWebEnginePage(profile, self))
        # dark before anything has loaded, or every panel flashes white when it opens
        self.page().setBackgroundColor(QColor(0, 0, 0, 0) if see_through else PAGE_DARK)
        if see_through:
            self.setAttribute(Qt.WA_TranslucentBackground, True)
            self.setStyleSheet("background: transparent;")
        self.setContextMenuPolicy(Qt.NoContextMenu)     # no "Back / Reload / View source" over the game
        self._url: QUrl | None = None
        self._retry = QTimer(self)
        self._retry.setSingleShot(True)
        self._retry.setInterval(10_000)
        self._retry.timeout.connect(self._again)
        self.loadFinished.connect(self._finished)

    def open(self, url: QUrl):
        self._url = url
        self._retry.stop()
        self.load(url)

    def _finished(self, ok: bool):
        if not ok and self._url is not None:
            self._retry.start()

    def _again(self):
        if self._url is not None:
            self.load(self._url)


class BoxView(QWidget):
    """The see-through layer over the client that boxes what the reader is looking at."""

    COLORS = {"ok": QColor.fromRgbF(0.35, 0.92, 0.55), "unsure": QColor.fromRgbF(1.0, 0.72, 0.25)}
    OTHER = QColor.fromRgbF(0.45, 0.80, 1.0)        # "watch", and anything not known

    def __init__(self):
        super().__init__()
        # clicks fall straight through to the game
        over_game(self, Qt.WindowTransparentForInput)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.boxes: list[tuple[str, str, list[float]]] = []

    def set_boxes(self, boxes):
        if boxes != self.boxes:
            self.boxes = boxes
            self.update()

    def paintEvent(self, _event):
        if not self.boxes:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        font = pixel_font(9, QFont.DemiBold)
        p.setFont(font)
        fm = QFontMetrics(font)
        W, H = self.width(), self.height()
        pad, t = 4.0, 6.0
        for label, state, r in self.boxes:
            color = QColor(self.COLORS.get(state, self.OTHER))
            rect = QRectF(r[0] * W - pad, r[1] * H - pad, r[2] * W + 2 * pad, r[3] * H + 2 * pad)
            line = QColor(color)
            line.setAlphaF(0.55 if state == "watch" else 0.9)
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(line, 1))
            p.drawRoundedRect(rect, 2, 2)
            # corner ticks, so a box reads as a marker and not as part of the game
            p.setPen(QPen(color, 2))
            for cx, cy, dx, dy in ((rect.left(), rect.top(), t, t), (rect.right(), rect.top(), -t, t),
                                   (rect.left(), rect.bottom(), t, -t), (rect.right(), rect.bottom(), -t, -t)):
                p.drawLine(QPoint(round(cx + dx), round(cy)), QPoint(round(cx), round(cy)))
                p.drawLine(QPoint(round(cx), round(cy)), QPoint(round(cx), round(cy + dy)))
            # the label sits above its box, or below when there is no room above
            tw, th = fm.horizontalAdvance(label), fm.height()
            x, y = rect.left(), rect.top() - th - 2
            if y < 0:
                y = rect.bottom() + 2
            if x + tw + 6 > W:
                x = W - tw - 6
            back = QRectF(x, y, tw + 6, th)
            p.fillRect(back, QColor(0, 0, 0, 153))
            p.setPen(color)
            p.drawText(back.adjusted(3, 0, 0, 0), Qt.AlignLeft | Qt.AlignVCenter, label)
        p.end()


class DragBar(QWidget):
    """The strip at the top of a part: drag it to move the part, double-click it to roll the part up."""

    def __init__(self, panel: "PartPanel", title: str):
        super().__init__(panel)
        self.panel = panel
        self.title = title
        self.grab = QPoint()
        self.skip_up = False
        self.dragging = False

    def paintEvent(self, _event):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(255, 255, 255, 15))
        p.setFont(pixel_font(10, QFont.DemiBold))
        p.setPen(QColor(184, 184, 184))
        p.drawText(self.rect().adjusted(7, 0, -7, 0), Qt.AlignLeft | Qt.AlignVCenter, self.title)
        p.end()

    def mousePressEvent(self, e):
        if e.button() != Qt.LeftButton:
            return
        self.grab = self.panel.pos() - QCursor.pos()
        self.dragging = True
        self.panel.hud.busy = self.panel

    def mouseMoveEvent(self, _e):
        if self.dragging:
            self.panel.move(QCursor.pos() + self.grab)

    def mouseReleaseEvent(self, e):
        if e.button() != Qt.LeftButton:
            return
        self.dragging = False
        if self.skip_up:            # the release of a double-click must not save the old height
            self.skip_up = False
            return
        self.panel.hud.dropped(self.panel)
        self.panel.hud.busy = None

    def mouseDoubleClickEvent(self, e):
        if e.button() != Qt.LeftButton:
            return
        self.dragging = False
        self.skip_up = True
        self.panel.hud.busy = None
        self.panel.hud.toggle_rolled(self.panel)


class Grip(QWidget):
    """A thin strip along a part's left, right or bottom edge (or a bottom corner): drag it to resize.
    The window has no frame, so the operating system gives it no resize handles of its own."""

    def __init__(self, panel: "PartPanel", left=False, right=False, bottom=False):
        super().__init__(panel)
        self.panel = panel
        self.left, self.right, self.bottom = left, right, bottom
        self.start = QRect()
        self.origin = QPoint()
        self.dragging = False
        self.timer = None
        if bottom and left:
            self.setCursor(Qt.SizeBDiagCursor)
        elif bottom and right:
            self.setCursor(Qt.SizeFDiagCursor)
        elif bottom:
            self.setCursor(Qt.SizeVerCursor)
        else:
            self.setCursor(Qt.SizeHorCursor)

    def mousePressEvent(self, e):
        if e.button() != Qt.LeftButton:
            return
        self.start = self.panel.geometry()
        self.origin = QCursor.pos()
        self.dragging = True
        self.panel.hud.busy = self.panel
        log.info("resize of %s begins at %dx%d", self.panel.key, self.start.width(), self.start.height())
        # From here the drag is followed on a timer, asking the system itself where the pointer is
        # and whether the button is still down. A window that never becomes the active one is not
        # reliably sent the moves and the release (macOS): with those alone the resize did not hold.
        if self.timer is None:
            self.timer = QTimer(self)
            self.timer.setInterval(16)
            self.timer.timeout.connect(self.track)
        self.timer.start()

    def track(self):
        if not self.dragging:
            self.timer.stop()
            return
        if not left_button_down():
            self.finish()
            return
        d = QCursor.pos() - self.origin
        s = self.start
        x, y, w, h = s.x(), s.y(), s.width(), s.height()
        if self.right:
            w = max(MIN_W, s.width() + d.x())
        if self.left:
            w = max(MIN_W, s.width() - d.x())
            x = s.x() + s.width() - w
        if self.bottom:
            h = max(MIN_H, s.height() + d.y())
        if self.panel.geometry() != QRect(x, y, w, h):
            self.panel.setGeometry(x, y, w, h)
        self.panel.hud.resizing(self.panel)     # remembered as it goes

    def finish(self):
        if not self.dragging:
            return
        self.dragging = False
        if self.timer is not None:
            self.timer.stop()
        g = self.panel.geometry()
        log.info("resize of %s ends at %dx%d", self.panel.key, g.width(), g.height())
        self.panel.hud.resize_done(self.panel)

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.finish()


class PartPanel(QWidget):
    """One part of the HUD as its own frameless window over the client."""

    def __init__(self, hud: "Hud", key: str, title: str, size: tuple[int, int]):
        super().__init__()
        self.hud = hud
        self.key = key
        over_game(self)
        if SEE_THROUGH:
            self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.web = HudView(hud.profile, self, see_through=SEE_THROUGH)
        self.bar = DragBar(self, title)
        self.grips = [Grip(self, left=True), Grip(self, right=True), Grip(self, bottom=True),
                      Grip(self, left=True, bottom=True), Grip(self, left=True, bottom=True),
                      Grip(self, right=True, bottom=True), Grip(self, right=True, bottom=True)]
        self.rolled = False
        self.resize(*size)

    def set_rolled(self, rolled: bool):
        if rolled != self.rolled:
            self.rolled = rolled
            self.web.setVisible(not rolled)
            for g in self.grips:
                g.setVisible(not rolled)

    def resizeEvent(self, _event):
        # The page keeps clear of the resize strips rather than lying under them: widgets stacked on
        # top of a web view are one more thing that can go wrong, and the strips must get the mouse.
        W, H, g, c = self.width(), self.height(), GRIP, CORNER
        self.bar.setGeometry(0, 0, W, BAR)
        self.web.setGeometry(g, BAR, max(0, W - 2 * g), max(0, H - BAR - g))
        side = max(0, H - BAR - c)
        left, right, bottom, bl_side, bl, br_side, br = self.grips
        left.setGeometry(0, BAR, g, side)
        right.setGeometry(W - g, BAR, g, side)
        bottom.setGeometry(c, H - g, max(0, W - 2 * c), g)
        bl_side.setGeometry(0, H - c, g, c)
        bl.setGeometry(0, H - g, c, g)
        br_side.setGeometry(W - g, H - c, g, c)
        br.setGeometry(W - c, H - g, c, g)
        # A size the program did not set itself is the user's doing. macOS resizes a frameless
        # window by its edges on its own, without a word to our resize strips: that size has to be
        # adopted here, or the next beat puts the panel back to the size on record.
        hud = self.hud
        if (not getattr(hud, "placing", False) and self in getattr(hud, "parts", ()) and self.isVisible()
                and not self.rolled and H >= MIN_H):
            hud.resizing(self)

    def paintEvent(self, _event):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(8, 10, 13, 204 if SEE_THROUGH else 255))
        p.setPen(QColor(255, 255, 255, 36))
        p.drawRect(self.rect().adjusted(0, 0, -1, -1))
        if not self.rolled:             # three short strokes in the bottom-right corner: drag here to resize
            p.setPen(QColor(255, 255, 255, 90))
            W, H = self.width(), self.height()
            for k in (4, 8, 12):
                p.drawLine(W - 2, H - 2 - k, W - 2 - k, H - 2)
        p.end()


class DockButton(QWidget):
    """The small HUD button that lives inside the client: drag it anywhere (it sticks to an edge when
    dropped near one), click it to open the options."""

    def __init__(self, hud: "Hud"):
        super().__init__()
        self.hud = hud
        over_game(self)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.resize(DOCK_W, DOCK_H)
        self.grab = QPoint()
        self.origin = QPoint()
        self.moved = False
        self.down = False

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        p.setBrush(QColor(13, 18, 23, 224))
        p.setPen(QPen(QColor(115, 204, 255, 230) if self.hud.menu is not None else QColor(255, 255, 255, 56), 1))
        p.drawRoundedRect(r, 3, 3)
        f = pixel_font(10, QFont.Bold)
        f.setLetterSpacing(QFont.AbsoluteSpacing, 0.6)
        p.setFont(f)
        p.setPen(QColor(217, 217, 217))
        p.drawText(self.rect(), Qt.AlignCenter, "HUD")
        p.end()

    def mousePressEvent(self, e):
        if e.button() != Qt.LeftButton:
            return
        self.origin = QCursor.pos()
        self.grab = self.pos() - self.origin
        self.moved = False
        self.down = True
        self.hud.busy = self

    def mouseMoveEvent(self, _e):
        if not self.down:
            return
        m = QCursor.pos()
        if (m - self.origin).manhattanLength() > 4:     # a click with a shaky hand is still a click
            self.moved = True
        if self.moved:
            self.move(m + self.grab)

    def mouseReleaseEvent(self, e):
        if e.button() != Qt.LeftButton or not self.down:
            return
        self.down = False
        if self.moved:
            self.hud.dock_dropped()
        else:
            self.hud.toggle_menu()
        self.hud.busy = None
        self.update()


class ClientThumb(QWidget):
    """A small live picture of one client: click it to bring that client to the front, drag it to
    where it should sit, right-click it for the options. It only shows and switches; it sends the
    game nothing."""

    def __init__(self, previews: "Previews", name: str):
        super().__init__()
        self.previews = previews
        self.name = name
        over_game(self)
        self.image: QImage | None = None
        self.live = None                    # Windows: the system's own live copy, drawn inside this window
        self.live_for = None
        self.home = QRect()                 # where it sits at its ordinary size
        self.zoomed = False                 # grown, while the pointer is on it
        self.shape = 0.0                    # the client window's height over its width (0 = not known yet)
        self.active = False                 # this is the client in front
        self.grab = QPoint()
        self.origin = QPoint()
        self.drag_from = QPoint()
        self.moved = False
        self.down = False
        self.setCursor(Qt.PointingHandCursor)

    def set_home(self, r: QRect):
        self.home = QRect(r)
        self.apply()

    def set_zoom(self, on: bool):
        if on != self.zoomed and not self.down:
            self.zoomed = on
            self.apply()
            if on:
                self.raise_()

    def apply(self):
        """Take the frame that goes with home and zoomed. Grown, it spreads about its middle and is
        then moved just far enough to stay on its own screen: one against the right edge ends up
        growing to the left, and none runs over the edge or onto the next monitor."""
        r = QRect(self.home)
        if self.zoomed:
            w = round(r.width() * THUMB_ZOOM)
            h = round((r.height() - THUMB_NAME - 2) * THUMB_ZOOM) + THUMB_NAME + 2
            screen = QGuiApplication.screenAt(r.center()) or QGuiApplication.primaryScreen()
            a = screen.geometry() if screen else desktop_area()
            r = QRect(round(clamp(r.center().x() - w / 2, a.left(), max(a.left(), a.right() + 1 - w))),
                      round(clamp(r.center().y() - h / 2, a.top(), max(a.top(), a.bottom() + 1 - h))), w, h)
        if self.geometry() != r:
            self.setGeometry(r)

    def picture_rect(self) -> QRect:
        return self.rect().adjusted(1, 1, -1, -1 - THUMB_NAME)

    def fitted(self) -> QRect:
        """Where the picture goes: as large as fits, in the client's own shape, in the middle. Every
        preview is one size, whatever the size and shape of the client's window."""
        r = self.picture_rect()
        if self.shape <= 0:
            return r
        w = min(r.width(), round(r.height() / self.shape))
        h = min(r.height(), round(w * self.shape))
        return QRect(r.x() + (r.width() - w) // 2, r.y() + (r.height() - h) // 2, w, h)

    def set_shape(self, win: dict):
        b = win.get("bounds") or {}
        if b.get("width") and b.get("height"):
            shape = float(b["height"]) / float(b["width"])
            if abs(shape - self.shape) > 0.005:
                self.shape = shape
                self.place_live()
                self.update()

    def set_image(self, image: QImage):
        self.image = image
        self.update()

    def set_active(self, on: bool):
        if on != self.active:
            self.active = on
            self.update()

    def use_live(self, win: dict) -> bool:
        """Windows: have the system draw the client here. False when it will not (pictures are used then)."""
        if self.live is not None and self.live_for == win.get("id"):
            return True
        self.drop_live()
        self.live = plat.live_thumbnail(int(self.winId()), win)
        self.live_for = win.get("id") if self.live is not None else None
        self.place_live()
        return self.live is not None

    def place_live(self):
        if self.live is not None:
            r, d = self.fitted(), self.devicePixelRatioF()
            self.live.place(r.left() * d, r.top() * d, (r.right() + 1) * d, (r.bottom() + 1) * d)

    def drop_live(self):
        if self.live is not None:
            try:
                self.live.close()
            except Exception:
                pass
        self.live = self.live_for = None

    def resizeEvent(self, _event):
        self.place_live()

    def paintEvent(self, _event):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(8, 10, 13))
        if self.image is not None and self.live is None:
            p.setRenderHint(QPainter.SmoothPixmapTransform, True)
            p.drawImage(self.fitted(), self.image)
        strip = QRect(1, self.height() - 1 - THUMB_NAME, self.width() - 2, THUMB_NAME)
        p.fillRect(strip, QColor(13, 18, 23))
        p.setFont(pixel_font(10, QFont.DemiBold))
        p.setPen(QColor(255, 255, 255) if self.active else QColor(217, 217, 217))
        p.drawText(strip.adjusted(5, 0, -5, 0), Qt.AlignLeft | Qt.AlignVCenter,
                   QFontMetrics(p.font()).elidedText(self.name, Qt.ElideRight, strip.width() - 10))
        # the client in front: a warm border; under the pointer: the HUD's blue; otherwise barely there
        p.setPen(QColor(240, 120, 70) if self.active else QColor(115, 204, 255, 230) if self.zoomed or self.underMouse()
                 else QColor(255, 255, 255, 56))
        p.drawRect(self.rect().adjusted(0, 0, -1, -1))
        p.end()

    def enterEvent(self, _e):
        self.update()

    def leaveEvent(self, _e):
        self.update()

    def mousePressEvent(self, e):
        if e.button() != Qt.LeftButton:
            return
        self.origin = QCursor.pos()
        self.grab = self.pos() - self.origin
        self.drag_from = self.pos()
        self.moved = False
        self.down = True

    def mouseMoveEvent(self, _e):
        if not self.down:
            return
        m = QCursor.pos()
        if (m - self.origin).manhattanLength() > 4:     # a click with a shaky hand is still a click
            self.moved = True
        if self.moved:
            self.move(m + self.grab)

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.RightButton:
            self.previews.open_menu(self)
            return
        if e.button() != Qt.LeftButton or not self.down:
            return
        self.down = False
        if self.moved:
            # dragged while grown: it goes back to its own size at the same place under the pointer
            moved = self.geometry().topLeft() - self.drag_from
            self.home = self.home.translated(moved) if self.zoomed else QRect(self.geometry())
            self.previews.dropped(self)
        else:
            self.previews.switch(self.name)


def desktop_area() -> QRect:
    """Every screen together, in Qt's coordinates."""
    s = QGuiApplication.primaryScreen()
    return s.virtualGeometry() if s else QRect(0, 0, 1440, 900)


class ThumbMenu(QWidget):
    """What a right-click on a preview opens. Like the HUD button's menu it is a window of our own
    that never takes the keyboard from the game, and it closes a second after the pointer leaves."""

    def __init__(self, previews: "Previews", thumb: ClientThumb):
        super().__init__()
        self.previews, self.thumb = previews, thumb
        over_game(self)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setStyleSheet(OptionsMenu.STYLE + "QPushButton[on=\"true\"] { color: #73ccff; font-weight: 600; }")
        box = QVBoxLayout(self)
        box.setContentsMargins(8, 8, 8, 8)
        box.setSpacing(0)

        def button(title: str, act, into=box, on=False):
            b = QPushButton(title, self)
            b.setFocusPolicy(Qt.NoFocus)
            b.setProperty("on", on)
            # an action may rebuild or close this menu: let the click finish first
            b.clicked.connect(lambda _=False: QTimer.singleShot(0, act))
            into.addWidget(b)

        def row(title: str, choices, now, act):
            box.addSpacing(6)
            box.addWidget(QLabel(title, self))
            line = QHBoxLayout()
            line.setSpacing(2)
            for text, value in choices:
                button(text, lambda value=value: act(value), into=line, on=value == now)
            line.addStretch(1)
            box.addLayout(line)

        def check(key: str, title: str):
            b = QCheckBox(title, self)
            b.setChecked(previews.opt(key))
            b.setFocusPolicy(Qt.NoFocus)
            b.toggled.connect(lambda on, key=key: previews.set_opt(key, on))
            box.addWidget(b)

        button("Hide %s" % thumb.name, lambda: previews.hide_pilot(thumb.name))
        if previews.hidden():
            button("Show hidden pilots", previews.show_all)
        button("Arrange in a column", previews.arrange)
        row("SIZE", THUMB_SIZES, previews.width(), previews.set_width)
        row("SEE-THROUGH", [("none", 1.0), ("a little", 0.85), ("more", 0.7), ("most", 0.5)], previews.opacity(), previews.set_opacity)
        box.addSpacing(6)
        check("zoom", "Grow under the pointer")
        check("front", "The client in front too")
        check("only_eve", "Hide while EVE is not in front")
        self.setFixedWidth(210)
        self.adjustSize()
        area, m = desktop_area(), QCursor.pos()
        self.move(round(clamp(m.x() - 12, area.left(), max(area.left(), area.right() - self.width()))),
                  round(clamp(m.y() - 12, area.top(), max(area.top(), area.bottom() - self.height()))))

    def paintEvent(self, _event):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(10, 13, 18, 240))
        p.setPen(QColor(255, 255, 255, 46))
        p.drawRect(self.rect().adjusted(0, 0, -1, -1))
        p.end()


class PreviewFeed(QObject):
    """Looks at the client windows a few times a second on a thread of its own, so the pictures never
    hold up the panels: which clients there are, which is in front, whether EVE is in front at all,
    and (where the system does not draw live copies itself) a small picture of each one wanted."""

    state = Signal(str, object, bool)   # character in front, {character: window}, an EVE client is the front window
    frame = Signal(str, QImage)         # character, small picture

    def __init__(self):
        super().__init__()
        self.on = False
        self.pictures = not WIN
        self.front_too = False          # a picture of the client in front as well
        self.skip: set[str] = set()     # pilots whose preview is hidden: no picture taken
        self.width = THUMB_W
        self._stop = threading.Event()
        self._said = ""
        self._shown: dict[str, tuple] = {}      # character -> (what its last picture was, when it was sent)
        threading.Thread(target=self._run, daemon=True, name="previews").start()

    def stop(self):
        self._stop.set()

    def _run(self):
        while not self._stop.is_set():
            if not self.on:
                self._stop.wait(0.5)
                continue
            began = time.monotonic()
            try:
                with plat.pool():
                    self._look()
            except Exception as e:
                if str(e) != self._said:                # once per kind of failure
                    self._said = str(e)
                    log.error("previews: %s", e)
            self._stop.wait(max(0.05, 1 / THUMB_FPS - (time.monotonic() - began)))

    def _look(self):
        named: dict[str, dict] = {}
        for w in plat.eve_windows() or []:
            title = str(w.get("title") or "")
            if title.startswith("EVE - ") and title[6:] not in named:
                named[title[6:]] = w
        front = plat.front_character()
        self.state.emit(front, named, bool(plat.eve_in_front()))
        if not self.pictures or len(named) < 2:
            return
        for name, w in named.items():
            if (name == front and not self.front_too) or name in self.skip or self._stop.is_set():
                continue
            img = plat.small_picture(w, round(self.width * 2))      # twice the width: sharp on a Retina screen, and when grown
            if img is None:
                continue
            data = img.convert("RGB").tobytes()
            # a client that shows the same as a moment ago is not drawn again (said once every two
            # seconds all the same, for a preview that was only just made)
            sig, now = zlib.crc32(data), time.monotonic()
            was = self._shown.get(name)
            if was and was[0] == sig and now - was[1] < 2:
                continue
            self._shown[name] = (sig, now)
            self.frame.emit(name, QImage(data, img.width, img.height, img.width * 3, QImage.Format_RGB888).copy())


class Previews(QObject):
    """Previews of the clients (HUD menu > Show > Other clients): one small window per logged-in
    client, the one in front marked by its border (or left out, when switched off). Purely local: nothing here is
    read, recorded or shared. Options (right-click a preview) are kept under thumb.* in the store."""

    # "front": a preview for the client in front as well, so every client has one and none comes and
    # goes when the front changes (with clients on two monitors "in front" means little anyway)
    DEFAULTS = {"zoom": True, "front": True, "only_eve": False}

    def __init__(self, hud: "Hud"):
        super().__init__(hud)
        self.hud = hud
        self.thumbs: dict[str, ClientThumb] = {}
        self.windows: dict[str, dict] = {}
        self.front = ""
        self.eve_front = True
        self.menu: ThumbMenu | None = None
        self._menu_left = None
        self.feed = PreviewFeed()
        self.feed.state.connect(self.on_state)
        self.feed.frame.connect(self.on_frame)

    # ---- options

    def opt(self, key: str) -> bool:
        v = self.hud.store.get("thumb." + key)
        return self.DEFAULTS[key] if v is None else bool(v)

    def set_opt(self, key: str, on: bool):
        self.hud.store.set("thumb." + key, bool(on))
        self.refresh()

    def width(self) -> int:
        try:
            return int(clamp(int(self.hud.store.get("thumb.width") or THUMB_W), 100, 640))
        except (TypeError, ValueError):
            return THUMB_W

    def set_width(self, w: int):
        self.hud.store.set("thumb.width", int(w))
        for i, (n, t) in enumerate(sorted(self.thumbs.items())):
            r = self.frame_for(n, self.windows.get(n) or {}, i)
            t.set_home(QRect(t.home.x(), t.home.y(), r.width(), r.height()))
        self.reopen_menu()

    def opacity(self) -> float:
        v = self.hud.store.get("thumb.opacity")
        return float(clamp(v, 0.3, 1.0)) if isinstance(v, (int, float)) and not isinstance(v, bool) else 1.0

    def set_opacity(self, v: float):
        self.hud.store.set("thumb.opacity", float(v))
        self.reopen_menu()

    def hidden(self) -> list[str]:
        v = self.hud.store.get("thumb.hidden")
        return [str(n) for n in v] if isinstance(v, list) else []

    def hide_pilot(self, name: str):
        self.hud.store.set("thumb.hidden", sorted(set(self.hidden()) | {name}))
        self.close_menu()
        self.refresh()

    def show_all(self):
        self.hud.store.remove("thumb.hidden")
        self.close_menu()
        self.refresh()

    def arrange(self):
        """Line them up in a column down the right edge of a monitor: the one the preview that was
        right-clicked is on. Measured from the monitor, not from a game window, so the column is in
        the same place whichever client is in front and however its window is sized."""
        at = self.menu.thumb.home.center() if self.menu is not None else None
        self.close_menu()
        area = self.monitor(at)
        for i, (n, t) in enumerate(sorted(self.thumbs.items())):
            r = self.column_spot(area, i)
            t.set_home(r)
            self.hud.store.set("thumb." + n, [r.x(), r.y()])

    def monitor(self, at: QPoint | None = None) -> QRect:
        """The usable area of the monitor a point is on; with no point, the one the HUD's client is on."""
        if at is None and self.hud.last_target is not None:
            at = self.hud.last_target.center()
        screen = (QGuiApplication.screenAt(at) if at is not None else None) or QGuiApplication.primaryScreen()
        return screen.availableGeometry() if screen else desktop_area()

    def column_spot(self, area: QRect, i: int) -> QRect:
        """Place i in a column down the right edge of `area`; a full column starts another to its left."""
        w = self.width()
        h = round(w * THUMB_SHAPE) + THUMB_NAME + 2
        gap, edge = 8, 12
        rows = max(1, (area.height() - 2 * edge + gap) // (h + gap))
        return QRect(area.right() + 1 - edge - w - (i // rows) * (w + gap), area.top() + edge + (i % rows) * (h + gap), w, h)

    # ---- which previews there are

    def wanted(self) -> bool:
        return bool(self.hud.attached) and not self.hud.quitting and self.hud.shows("clients")

    def refresh(self):
        self.on_state(self.front, self.windows, self.eve_front)

    def on_state(self, front: str, named: dict, eve_front: bool = True):
        if not self.wanted():
            return
        self.front, self.windows, self.eve_front = front, dict(named), bool(eve_front)
        gone = set(self.hidden())
        self.feed.front_too, self.feed.skip, self.feed.width = self.opt("front"), gone, self.width()
        want = [n for n in sorted(named) if n not in gone and (n != front or self.opt("front"))] if len(named) > 1 else []
        for n in [n for n in self.thumbs if n not in want]:
            self._drop(n)
        for i, n in enumerate(want):
            t = self.thumbs.get(n)
            if t is None:
                t = self.thumbs[n] = ClientThumb(self, n)
                t.set_home(self.frame_for(n, named[n], i))
            t.set_shape(named[n])
            t.set_active(n == front)
            if WIN and not t.use_live(named[n]):
                self.feed.pictures = True       # Windows would not give a live copy: fall back to pictures

    def frame_for(self, name: str, win: dict, i: int) -> QRect:
        w = self.width()
        h = round(w * THUMB_SHAPE) + THUMB_NAME + 2
        area = desktop_area()
        spot = self.hud.store.get("thumb." + name)
        if isinstance(spot, list) and len(spot) == 2 and all(isinstance(v, (int, float)) for v in spot):
            x, y = spot
        else:                           # never placed by hand: the column down the right edge of the monitor
            r = self.column_spot(self.monitor(), i)
            x, y = r.x(), r.y()
        return QRect(round(clamp(x, area.left(), max(area.left(), area.right() - w))),
                     round(clamp(y, area.top(), max(area.top(), area.bottom() - h))), w, h)

    def on_frame(self, name: str, image: QImage):
        t = self.thumbs.get(name)
        if t is not None and t.live is None:
            t.set_image(image)

    # ---- every beat of follow()

    def out_of_sight(self) -> bool:
        return self.opt("only_eve") and not self.eve_front

    def sync(self):
        """Switch the looking on or off with the option; grow the preview under the pointer; fade the
        others; close the menu once the pointer has left it."""
        on = self.wanted()
        self.feed.on = on
        if not on:
            if self.thumbs or self.menu is not None:
                self.clear()
            return
        if self.out_of_sight():
            self.close_menu()
            for t in self.thumbs.values():
                if t.isVisible():
                    t.hide()
            return
        self.hover(QCursor.pos())

    def hover(self, m: QPoint):
        """Which preview the pointer is on. One at a time: a grown preview lies over its neighbours,
        and they must not grow as well. It stays the one until the pointer leaves it; the next is
        whichever preview's own place the pointer is then on."""
        fade, grow = self.opacity(), self.opt("zoom") and self.menu is None
        thumbs = list(self.thumbs.values())
        on = next((t for t in thumbs if t.zoomed), None)
        if on is not None and not (grow and on.geometry().contains(m)) and not on.down:
            on.set_zoom(False)
            on = None
        if on is None:
            on = next((t for t in thumbs if t.home.contains(m)), None)
            if on is not None and grow:
                on.set_zoom(True)
        for t in thumbs:
            want = 1.0 if t is on or t.down else fade
            if abs(t.windowOpacity() - want) > 0.01:
                t.setWindowOpacity(want)
        if self.menu is not None:
            near = lambda w: w.geometry().adjusted(-MENU_SLACK, -MENU_SLACK, MENU_SLACK, MENU_SLACK).contains(m)
            now = time.monotonic()
            if near(self.menu) or (self.menu.thumb in self.thumbs.values() and near(self.menu.thumb)):
                self._menu_left = None
            elif self._menu_left is None:
                self._menu_left = now
            elif now - self._menu_left >= MENU_LINGER:
                self.close_menu()

    def widgets(self) -> list[QWidget]:
        """What follow() shows and raises with the rest of the HUD."""
        if self.out_of_sight():
            return []
        return [*self.thumbs.values(), *([self.menu] if self.menu is not None else [])]

    def all_windows(self) -> list[QWidget]:
        return [*self.thumbs.values(), *([self.menu] if self.menu is not None else [])]

    # ---- what the user does

    def dropped(self, t: ClientThumb):
        """Let go after a drag: pulled onto a screen edge or another preview's edge when close, and remembered."""
        r, screen = QRect(t.home), QGuiApplication.screenAt(t.home.center()) or QGuiApplication.primaryScreen()
        a = screen.availableGeometry() if screen else desktop_area()
        xs = [a.left(), a.right() + 1 - r.width()]
        ys = [a.top(), a.bottom() + 1 - r.height()]
        for o in self.thumbs.values():
            if o is not t:
                h = o.home
                xs += [h.left(), h.right() + 1, h.left() - r.width(), h.right() + 1 - r.width()]
                ys += [h.top(), h.bottom() + 1, h.top() - r.height(), h.bottom() + 1 - r.height()]
        x = min(xs, key=lambda v: abs(v - r.x()))
        y = min(ys, key=lambda v: abs(v - r.y()))
        r.moveTo(x if abs(x - r.x()) <= SNAP else r.x(), y if abs(y - r.y()) <= SNAP else r.y())
        t.set_home(r)
        self.hud.store.set("thumb." + t.name, [r.x(), r.y()])

    def switch(self, name: str):
        win = self.windows.get(name)
        if win is None:
            return
        try:
            if not plat.focus_window(win):
                log.warning("could not bring %s to the front", name)
        except Exception as e:
            log.error("could not bring %s to the front: %s", name, e)

    def open_menu(self, thumb: ClientThumb):
        self.close_menu()
        for t in self.thumbs.values():
            t.set_zoom(False)               # the menu opens beside a preview of ordinary size
        self.menu = ThumbMenu(self, thumb)
        self._menu_left = None
        self.menu.show()
        self.menu.raise_()

    def reopen_menu(self):
        """After a choice that changes what the menu shows as chosen."""
        if self.menu is not None and self.menu.thumb in self.thumbs.values():
            at, thumb = self.menu.pos(), self.menu.thumb
            self.close_menu()
            self.menu = ThumbMenu(self, thumb)
            self.menu.move(at)
            self.menu.show()
            self.menu.raise_()

    def close_menu(self):
        if self.menu is not None:
            self.menu.hide()
            self.menu.deleteLater()
            self.menu = None
        self._menu_left = None

    def _drop(self, name: str):
        t = self.thumbs.pop(name, None)
        if t is not None:
            if self.menu is not None and self.menu.thumb is t:
                self.close_menu()
            t.drop_live()
            t.hide()
            t.deleteLater()

    def clear(self):
        self.close_menu()
        for n in list(self.thumbs):
            self._drop(n)

    def stop(self):
        self.feed.on = False
        self.feed.stop()
        self.clear()


class OptionsMenu(QWidget):
    """What the HUD button opens: which panels to show, what the reader looks for, and the other
    pilots to move the HUD to."""

    STYLE = """
        QLabel { color: #999; font-size: 9px; font-weight: 600; padding: 2px 0 1px 0; }
        QCheckBox { color: #ddd; font-size: 11px; spacing: 6px; min-height: 19px; }
        QPushButton { color: #ddd; font-size: 11px; text-align: left; border: none; padding: 2px 4px;
                      min-height: 15px; background: transparent; }
        QPushButton:hover { background: rgba(115, 204, 255, 60); }
    """

    def __init__(self, hud: "Hud", others: list[str]):
        super().__init__()
        self.hud = hud
        over_game(self)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setStyleSheet(self.STYLE)
        box = QVBoxLayout(self)
        box.setContentsMargins(8, 8, 8, 8)
        box.setSpacing(0)

        def check(key: str, title: str):
            b = QCheckBox(title, self)
            # a panel that starts switched off must not show a tick before it was ever switched on
            b.setChecked(hud.shows(key[5:]) if key.startswith("show.") else hud.store.flag(key))
            b.setFocusPolicy(Qt.NoFocus)
            b.toggled.connect(lambda on, key=key: hud.option_toggled(key, on))
            box.addWidget(b)

        if hud.update_to:
            up = QPushButton("Get the update: %s" % hud.update_to, self)
            up.setFocusPolicy(Qt.NoFocus)
            up.setStyleSheet("color: #73ccff; font-weight: 600;")
            up.clicked.connect(lambda _=False: QTimer.singleShot(0, hud.get_update))
            box.addWidget(up)
            box.addSpacing(6)
        box.addWidget(QLabel("SHOW", self))
        for key, title in SHOW:
            check("show." + key, title)
        box.addSpacing(6)
        box.addWidget(QLabel("LOOK FOR", self))
        for key, title in LOOK:
            check("look." + key, title)
        if others:
            box.addSpacing(6)
            box.addWidget(QLabel("ATTACH TO", self))
            for name in others:
                b = QPushButton(name, self)
                b.setFocusPolicy(Qt.NoFocus)
                # attaching rebuilds every window, this menu included: let the click finish first
                b.clicked.connect(lambda _=False, name=name: QTimer.singleShot(0, lambda: hud.attach(name)))
                box.addWidget(b)
        self.setFixedWidth(196)
        self.adjustSize()

    def paintEvent(self, _event):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(10, 13, 18, 240))
        p.setPen(QColor(255, 255, 255, 46))
        p.drawRect(self.rect().adjusted(0, 0, -1, -1))
        p.end()


class DetachedPanel(QWidget):
    """Detached mode: one ordinary floating window with the whole page."""

    def __init__(self, hud: "Hud"):
        super().__init__()
        self.hud = hud
        self.setWindowTitle("OpenEVE")
        # an ordinary titled window: it floats over the game but, unlike the parts, it takes the
        # keyboard when the user clicks into it (their own act, never ours)
        self.setWindowFlags(Qt.Tool | Qt.WindowStaysOnTopHint | Qt.WindowTitleHint | Qt.WindowCloseButtonHint)
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        if MAC:
            self.setAttribute(Qt.WA_MacAlwaysShowToolWindow, True)
        self.web = HudView(hud.profile, self)
        # the mark and the name, as the window's own first line (a tool window's title bar takes no picture)
        head = QWidget(self)
        head.setFixedHeight(30)
        head.setStyleSheet("background: #141a23;")
        mark = QLabel(head)
        mark.setPixmap(logo.pixmap(44, bold=1.2))
        mark.setScaledContents(True)
        mark.setFixedSize(22, 22)
        name = QLabel("HUD", head)
        name.setStyleSheet("color: #e6e9ee; font-size: 13px; font-weight: 700; letter-spacing: 1px;")
        row = QHBoxLayout(head)
        row.setContentsMargins(10, 0, 10, 0)
        row.setSpacing(8)
        row.addWidget(mark)
        row.addWidget(name)
        row.addStretch(1)
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(0)
        box.addWidget(head)
        box.addWidget(self.web)
        self.setGeometry(self._place())

    def _place(self) -> QRect:
        saved = self.hud.store.get("panel")
        if isinstance(saved, list) and len(saved) == 4 and all(isinstance(v, (int, float)) for v in saved):
            r = QRect(*(round(v) for v in saved))
            # only if a screen still shows it: the monitor it was on may be unplugged
            if r.width() >= 200 and r.height() >= 150 and any(
                    s.availableGeometry().intersects(r) for s in QGuiApplication.screens()):
                return r
        s = QGuiApplication.primaryScreen()
        a = s.availableGeometry() if s else QRect(0, 0, 1440, 900)
        h = min(820, a.height() - 80)
        return QRect(a.right() - 440, a.bottom() - 40 - h, 420, h)

    def remember(self):
        g = self.geometry()
        self.hud.store.set("panel", [g.x(), g.y(), g.width(), g.height()])

    def closeEvent(self, event):
        # closed by hand: stays away until EVE is started again
        self.remember()
        if not self.hud.quitting:
            self.hud.dismissed = True
        event.accept()


def app_bundle() -> str:
    """The .app this program runs from on macOS, or "" (run from source, or another system)."""
    exe = os.path.realpath(sys.executable)
    cut = exe.find(".app/Contents/MacOS/")
    return exe[:cut + 4] if cut > 0 else ""


class ScreenAccessDialog(QDialog):
    """macOS, first start: the program can do nothing until the user allows Screen Recording, and
    macOS only lets a restarted program use it. Says so, asks, and offers both steps as buttons."""

    def __init__(self, hud: "Hud"):
        super().__init__()
        self.hud = hud
        self.setWindowTitle("OpenEVE needs Screen Recording")
        self.setWindowFlag(Qt.WindowStaysOnTopHint, True)
        self.setAttribute(Qt.WA_DeleteOnClose, True)
        box = QVBoxLayout(self)
        text = QLabel(
            "<b>Allow OpenEVE to see your EVE windows</b><br><br>"
            "OpenEVE reads the picture of the game window: which character is in it, the system, "
            "the lists you have open. macOS calls that Screen Recording and asks you first.<br><br>"
            "1. Open System Settings &rsaquo; Privacy &amp; Security &rsaquo; Screen &amp; System Audio Recording "
            "and switch OpenEVE on.<br>"
            "2. Restart OpenEVE. macOS only lets a restarted program use it.<br><br>"
            "<b>Already switched on, and still asked?</b> After an update the switch you see can belong to "
            "the old version. <i>Reset and ask again</i> makes macOS forget it and ask afresh: allow it, "
            "then restart OpenEVE.<br><br>"
            "Nothing is recorded or sent as a picture. It is read as text on this computer.", self)
        text.setWordWrap(True)
        text.setMinimumWidth(420)
        box.addWidget(text)
        self.note = QLabel("", self)
        self.note.setWordWrap(True)
        box.addWidget(self.note)
        row = QHBoxLayout()
        for label, act in (("Open System Settings", plat.open_capture_settings), ("Reset and ask again", self.reset),
                           ("Restart OpenEVE", self.restart), ("Later", self.close)):
            b = QPushButton(label, self)
            b.clicked.connect(lambda _=False, act=act: act())
            row.addWidget(b)
        box.addLayout(row)

    def reset(self):
        """The switch is on and macOS still says no: it is an older build's. Forget it and ask again."""
        if plat.reset_capture():
            self.note.setText("Done. macOS has forgotten the old switch and is asking again: allow OpenEVE, then choose Restart OpenEVE.")
        else:
            self.note.setText("That could not be done from here. In System Settings, select OpenEVE in the Screen Recording list, "
                              "remove it with the minus button, then start OpenEVE again.")

    def restart(self):
        bundle = app_bundle()
        if bundle:                      # opened again once this one has gone
            import subprocess
            subprocess.Popen(["/bin/sh", "-c", 'while kill -0 "$0" 2>/dev/null; do sleep 0.2; done; open "$1"',
                              str(os.getpid()), bundle], start_new_session=True)
        self.hud.quit()


class AddOnsDialog(QDialog):
    """The add-ons there are, and for each who it asks and what it tells them, with one button:
    Install or Remove. An add-on does nothing until it is installed here."""

    def __init__(self, hud: "Hud"):
        super().__init__()
        self.hud = hud
        self.setWindowTitle("OpenEVE add-ons")
        self.setWindowFlag(Qt.WindowStaysOnTopHint, True)
        self.setAttribute(Qt.WA_DeleteOnClose, True)
        box = QVBoxLayout(self)
        head = QLabel("An add-on makes this computer ask a service other than OpenEVE, so it is left out until "
                      "you install it. Each one says who it asks and what they are told.", self)
        head.setWordWrap(True)
        head.setMinimumWidth(460)
        box.addWidget(head)
        self.buttons = {}
        for a in addons.CATALOG:
            text = QLabel("<br><b>%s</b><br>%s<br><br><b>Asks:</b> %s<br><b>They are told:</b> %s<br><i>%s</i>"
                          % (a["name"], a["what"], a["asks"], a["told"], a.get("note") or ""), self)
            text.setWordWrap(True)
            box.addWidget(text)
            b = QPushButton("", self)
            b.clicked.connect(lambda _=False, key=a["key"]: self.toggle(key))
            row = QHBoxLayout()
            row.addWidget(b)
            row.addStretch(1)
            box.addLayout(row)
            self.buttons[a["key"]] = b
        self.note = QLabel("", self)
        self.note.setWordWrap(True)
        box.addWidget(self.note)
        done = QPushButton("Close", self)
        done.clicked.connect(self.close)
        last = QHBoxLayout()
        last.addStretch(1)
        last.addWidget(done)
        box.addLayout(last)
        self.fill()

    def fill(self):
        have = addons.installed()
        for key, b in self.buttons.items():
            b.setText("Remove" if key in have else "Install")

    def toggle(self, key: str):
        name = addons.known(key)["name"]
        if addons.has(key):
            addons.remove(key)
            self.note.setText("%s is removed. It asks nobody anything from now on." % name)
        else:
            addons.install(key)
            self.note.setText("%s is installed." % name + (
                " With a private server set for the panels, its own Pilots panel is the one shown."
                if key == "zkill" and config.panel_source() == "hub" else ""))
        self.fill()
        self.hud.addons_changed()


class SettingsDialog(QDialog):
    """Where the server is and the tokens it gave. Anyone but the author needs this to start at all."""

    def __init__(self, hud: "Hud"):
        super().__init__()
        self.hud = hud
        self.setWindowTitle("OpenEVE settings")
        self.setWindowFlag(Qt.WindowStaysOnTopHint, True)       # not lost behind the game
        self.setAttribute(Qt.WA_DeleteOnClose, True)
        cfg = config.load()
        form = QFormLayout(self)
        self.hub = QLineEdit(str(cfg.get("hub") or ""), self)
        self.hub.setPlaceholderText("optional: https://hud.example.com")
        self.hub.setMinimumWidth(320)
        self.token = QLineEdit(str(cfg.get("token") or ""), self)
        self.survey = QLineEdit(str(cfg.get("survey_token") or ""), self)
        self.survey.setPlaceholderText("optional: uploads customs-office reads")
        self.public = QLineEdit(str(cfg.get("public_url") or ""), self)
        self.public.setPlaceholderText("empty = share nothing, show nothing public")
        form.addRow("Public record", self.public)
        form.addRow(QLabel("A private server is optional. It adds the pilots panel.", self))
        form.addRow("Private server", self.hub)
        form.addRow("HUD token", self.token)
        form.addRow("Survey token", self.survey)
        self.note = QLabel("", self)
        self.note.setStyleSheet("color: #c0392b;")
        form.addRow(self.note)
        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel, self)
        buttons.accepted.connect(self.save)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)

    def save(self):
        hub = self.hub.text().strip().rstrip("/")
        public = self.public.text().strip().rstrip("/")
        if not hub and not public:
            self.note.setText("Give the public record's address, a private server, or both.")
            return
        if hub and "://" not in hub:
            hub = "https://" + hub
        if public and "://" not in public:
            public = "https://" + public
        try:
            config.save(hub=hub, public_url=public, token=self.token.text().strip(), survey_token=self.survey.text().strip())
        except OSError as e:
            self.note.setText("Could not save: %s" % e)
            return
        self.accept()
        self.hud.settings_changed()


def tray_icon() -> QIcon:
    """The OpenEVE mark (openeve/logo.py), drawn here so the app ships no picture files."""
    from . import logo
    if MAC:
        # a black shape the menu bar recolours itself for light and dark
        pm = logo.pixmap(44, mono=QColor(0, 0, 0), bold=1.25)
        pm.setDevicePixelRatio(2.0)
        icon = QIcon(pm)
        icon.setIsMask(True)
        return icon
    icon = QIcon()
    for px in (16, 24, 32, 48, 64):
        icon.addPixmap(logo.pixmap(px, bold=1.5 if px <= 24 else 1.15))
    return icon


class Hud(QObject):
    """The app: the tray item, the two ways of showing the HUD, and the recorder."""

    extra_ready = Signal(str, object)       # a system, and the lines the user's own plugins gave for it

    def __init__(self, app: QApplication):
        super().__init__(app)
        self.app = app
        self.store = Store(paths.LAYOUT_FILE)
        self.profile = self._make_profile()
        self.recorder = None
        self.panel: DetachedPanel | None = None     # the detached HUD
        self.dismissed = False                      # detached panel closed by hand
        self.loaded = False
        self.parts: list[PartPanel] = []            # the attached HUD
        self.overlay: BoxView | None = None         # click-through layer: boxes around what is being read
        self.dock: DockButton | None = None         # the little HUD button inside the client
        self.menu: OptionsMenu | None = None        # its options, when open
        self.buddy: buddy.Buddy | None = None       # Hub, the helper: the tour, and notes while attached
        self.attached: str | None = None            # character the parts belong to
        self.placing = False                        # True while follow() itself is setting a part's frame
        self._resized = None                        # (part being resized, when it last changed)
        self.busy: QWidget | None = None            # window being dragged or resized by hand: leave its frame alone
        self.last_target: QRect | None = None
        self.names: list[str] = []                  # characters seen in the last look at the window list
        self.settings: SettingsDialog | None = None
        self.quitting = False
        self._next_list = 0.0
        self._next_boxes = 0.0
        self._menu_left = None                      # when the pointer left the open menu, or None while it is on it
        self.previews: Previews | None = None       # small live pictures of the other clients
        self._extra: tuple[str, dict] = ("", {})    # the system the plugins were last asked about, and their lines
        self._extra_asked = ("", 0.0, 0)            # that system, when, and how many times so far
        self._extra_busy = False
        self._capital_called = time.time()          # capitals that came on grid before this are not called out again
        self.lookup: zkill.Lookup | None = None     # the zKillboard add-on's pilot lookup, once it is installed
        self.addons_window = None
        self.extra_ready.connect(self._got_extra)
        self._list_error = ""
        self.tray = QSystemTrayIcon(tray_icon(), self)
        self.tray_menu = QMenu()
        self.update_to = ""                 # a newer version's number, once the daily question found one
        self._update_due = time.time() + update.FIRST
        self._update_said = ""
        self.slow = QTimer(self)
        self.fast = QTimer(self)

    # ---- start and stop

    def _make_profile(self) -> QWebEngineProfile | None:
        """A named profile keeps the page's own storage between runs, as the Mac app's web view did.
        Qt's default profile forgets everything on quit."""
        try:
            profile = QWebEngineProfile("openeve", self)
            profile.setPersistentStoragePath(os.path.join(paths.DATA_DIR, "web"))
            profile.setCachePath(os.path.join(paths.DATA_DIR, "web-cache"))
            return profile
        except Exception as e:
            log.warning("no web profile of our own, using Qt's: %s", e)
            return None

    def start(self):
        if plat is None:
            log.error("the window list is not available: %s", _plat_error)
        else:
            self.previews = Previews(self)
        self.start_recorder()
        self.write_options()
        self.panel = DetachedPanel(self)
        self.buddy = buddy.Buddy(self, over_game)
        self.tray.setToolTip("OpenEVE")
        self.tray_menu.aboutToShow.connect(self.build_tray_menu)
        self.build_tray_menu()
        self.tray.setContextMenu(self.tray_menu)
        self.tray.activated.connect(self._tray_clicked)
        self.tray.show()
        if not QSystemTrayIcon.isSystemTrayAvailable():
            log.warning("this desktop has no system tray: the HUD menu cannot be reached")
        who = self.store.get("attached")
        if isinstance(who, str) and who:
            self.attach(who)
        self.slow.setInterval(10_000)
        self.slow.timeout.connect(self.tick)
        self.slow.start()
        self.fast.setInterval(33)
        self.fast.timeout.connect(self.follow)
        self.fast.start()
        self._told = {}
        self.local = QTimer(self)
        self.local.setInterval(250)         # cheap (two lookups), and it is the last wait between a jump and the panels
        self.local.timeout.connect(self.tell_pages)
        self.local.start()
        self.tick()
        if not config.panel_source():
            self.open_settings()        # nothing to show until it knows a server

    def start_recorder(self):
        """The recorder runs on a thread of this program. It is brought in here, not at the top, so
        the HUD still opens when the recorder cannot start on this machine."""
        if self.recorder is not None:
            return
        try:
            from openeve import recorder
            self.recorder = recorder.start_in_thread()
        except Exception as e:
            log.error("recorder did not start: %s", e)
            self.recorder = None

    def stop_recorder(self):
        handle, self.recorder = self.recorder, None
        if handle is None:
            return
        try:
            handle.stop()
        except Exception as e:
            log.error("recorder did not stop cleanly: %s", e)

    def quit(self):
        self.shutdown()
        self.app.quit()

    def shutdown(self):
        if self.quitting:
            return
        self.quitting = True
        self.slow.stop()
        self.fast.stop()
        self.stop_recorder()
        if self.lookup is not None:
            self.lookup.stop()
        self.detach(keep_choice=True)
        if self.buddy is not None:
            self.buddy.close_all()
            self.buddy = None
        if self.previews is not None:
            self.previews.stop()
        if self.settings is not None:
            self.settings.close()
        if self.panel is not None:
            if self.panel.isVisible():
                self.panel.remember()
            self.panel.hide()
            self.panel.deleteLater()
            self.panel = None
        self.tray.hide()
        # every page has to be gone before the profile it uses, or Chromium complains on the way out
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        if self.profile is not None:
            self.profile.deleteLater()
            self.profile = None
            QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)

    # ---- options: what is shown and what the reader looks for

    def shows(self, key: str) -> bool:
        if key in OFF_AT_FIRST and self.store.get("show." + key) is None:
            return False
        return self.store.flag("show." + key)

    def looks(self, key: str) -> bool:
        return self.store.flag("look." + key)

    def write_options(self):
        """The reader checks this file before each look."""
        write_json(paths.OPTIONS_FILE, {key: self.looks(key) for key, _ in LOOK})

    def option_toggled(self, key: str, on: bool):
        self.store.set(key, bool(on))
        if key.startswith("look."):
            self.write_options()
        if key == "show.buddy" and self.buddy is not None:
            if on:
                self.buddy.area = None      # follow() hands it the client's window again on its next beat
                self.guide()
            else:
                self.buddy.away()
        if key == "show.boxes":
            if on:
                if self.overlay is None:
                    self.build_overlay()
            else:
                self.drop_overlay()

    # ---- the options button and its menu

    def dock_spot(self, who: str) -> list[float]:
        """Where the button sits: [from the right edge (1) or left (0), from the bottom (1) or top (0), dx, dy]."""
        s = self.store.get("dock." + who)
        if isinstance(s, list) and len(s) == 4 and all(isinstance(v, (int, float)) for v in s):
            return s
        return [1, 1, 64, 6]

    def dock_frame(self, t: QRect, who: str) -> QRect:
        s = self.dock_spot(who)
        tx, ty, tw, th = t.x(), t.y(), t.width(), t.height()
        dx = clamp(s[2], 0, max(0, tw - DOCK_W))
        dy = clamp(s[3], 0, max(0, th - DOCK_H))
        x = tx + tw - DOCK_W - dx if s[0] == 1 else tx + dx
        y = ty + th - DOCK_H - dy if s[1] == 1 else ty + dy
        return QRect(round(x), round(y), DOCK_W, DOCK_H)

    def dock_dropped(self):
        """The button was let go: remember it against the two nearest edges, flush when dropped close to one."""
        if not self.attached or self.dock is None or self.last_target is None:
            return
        t, f = self.last_target, self.dock.geometry()
        left, right = f.x() - t.x(), (t.x() + t.width()) - (f.x() + f.width())
        top, bottom = f.y() - t.y(), (t.y() + t.height()) - (f.y() + f.height())

        def stick(v):
            return 0 if v <= SNAP * 1.6 else v

        self.store.set("dock." + self.attached, [1 if right < left else 0, 1 if bottom < top else 0,
                                                 stick(max(0, min(left, right))), stick(max(0, min(top, bottom)))])

    def toggle_menu(self):
        self._menu_left = None
        if self.menu is not None:
            self.menu.hide()
            self.menu.deleteLater()
            self.menu = None
        else:
            self.menu = OptionsMenu(self, [n for n in self.names if n != self.attached])
        if self.dock is not None:
            self.dock.update()      # its outline shows whether the menu is open

    def menu_frame(self, d: QRect, t: QRect, w: int, h: int) -> QRect:
        """The menu opens toward the inside of the client from wherever the button is."""
        tx, ty, tw, th = t.x(), t.y(), t.width(), t.height()
        dcx, dcy = d.x() + d.width() / 2, d.y() + d.height() / 2
        x = d.x() + d.width() - w if dcx > tx + tw / 2 else d.x()
        y = d.y() + d.height() + 3 if dcy < ty + th / 2 else d.y() - h - 3
        x = clamp(x, tx, max(tx, tx + tw - w))
        y = clamp(y, ty, max(ty, ty + th - h))
        return QRect(round(x), round(y), w, h)

    # ---- detached: one floating panel

    def tick(self):
        """Every ten seconds: is EVE there at all, and should the detached panel be up."""
        if self.quitting or self.panel is None:
            return
        self.ask_for_update(time.time())
        self.say_update()
        wins = self.list_windows()
        eve_up = bool(wins)
        QTimer.singleShot(0, self.guide)        # after this look has had its say about attaching
        # One client and nothing chosen yet: its panels go on without being asked for. With several
        # clients the pilot picks one (the window that is shown says how); and whoever chose
        # "Detach" stays detached until they attach again themselves.
        if self.attached is None and len(self.names) == 1 and not self.store.get("detached"):
            self.attach(self.names[0])
        if self.attached is not None:
            if self.panel.isVisible():
                self.panel.hide()
            return                  # follow() shows and hides the parts
        if eve_up:
            if not self.loaded:
                url = hud_url() if config.panel_source() == "hub" else QUrl(str(config.load().get("public_url") or "").rstrip("/") + "/?app") if config.panel_source() else None
                if url is not None:
                    self.panel.web.open(url)
                    self.loaded = True
            if self.loaded and not self.dismissed and not self.panel.isVisible():
                self.panel.show()
        else:
            self.dismissed = False
            if self.panel.isVisible():
                self.panel.remember()
                self.panel.hide()

    # ---- the window list

    def list_windows(self) -> list[EveWindow]:
        """Every EVE client window the system knows of, front to back as the platform module gives them."""
        if plat is None:
            return []
        try:
            raw = plat.eve_windows()
            self._list_error = ""
        except Exception as e:
            if str(e) != self._list_error:      # once per kind of failure, not thirty times a second
                self._list_error = str(e)
                log.error("could not list the EVE windows: %s", e)
            return []
        out, names = [], []
        for w in raw or []:
            try:
                title = str(w.get("title") or "")
                who = title[6:] if title.startswith("EVE - ") else ""
                out.append(EveWindow(int(w.get("id") or 0), who, bool(w.get("onscreen")), dict(w.get("bounds") or {})))
            except Exception:
                continue
            if who and who not in names:
                names.append(who)
        self.names = sorted(names)
        return out

    # ---- attached: parts laid over one client

    def attach(self, who: str):
        if self.quitting:
            return
        self.detach(keep_choice=True)
        self.attached = who
        self.store.set("attached", who)
        self.store.remove("detached")
        system, dest = self.local_state(who)
        self._told = {}
        for key, title, size in PARTS:
            url = part_url(key, who, system, dest)
            if url is None:
                continue                # no page for this part in this setup
            w = PartPanel(self, key, title, size)
            w.web.open(url)
            self.parts.append(w)
        if self.shows("boxes"):
            self.build_overlay()
        self.dock = DockButton(self)
        self.write_options()
        self.last_target = None
        self._next_list = 0.0
        self.tick()
        if not self.parts:
            self.open_settings()

    def local_state(self, who: str) -> tuple[str, str]:
        """(system, destination) of a character as this computer's own recorder knows them."""
        rec = getattr(self.recorder, "recorder", None)
        if rec is None or not who:
            return "", ""
        return str(rec.where.get(who) or ""), str(rec.dest.get(who) or "")

    def tell_pages(self):
        """Four times a second: tell the public pages in the panels where the pilot is now, so they follow
        without reloading. Said again every few seconds, in case a page loaded after the last time."""
        who = self.attached
        if self.quitting or not who or not self.parts:
            return
        system, dest = self.local_state(who)
        if not system:
            return
        now = time.monotonic()
        self.ask_plugins(who, system, dest, now)
        call = "window.OpenEVE&&window.OpenEVE.setLocal&&window.OpenEVE.setLocal(%s)" % json.dumps(
            {"system": system, "dest": dest, "character": who})
        # what the user's own plugins said about this system goes to the page with it (never anywhere else)
        # ...and so does what this program read of the ships around the pilot: also for this screen only
        lines = dict(self._extra[1]) if self._extra[0] == system else {}
        own, ships = self.ship_lines(who, system)
        rows = self.log_rows(who)
        pilots, pilots_at = self.pilot_rows(who, system)
        if own:
            lines["system"] = own + list(lines.get("system") or [])
        mine = "window.OpenEVE&&window.OpenEVE.setExtra&&window.OpenEVE.setExtra(%s)" % json.dumps(
            {"system": system, "lines": lines, "ships": ships, "log": rows, "pilots": pilots})
        said = (system, dest, json.dumps(own), rows[0]["at"] if rows else 0, pilots_at)
        for p in self.parts:
            if not is_public(p.web._url):
                continue
            was = self._told.get(p.key)
            if was and was[0] == said and now - was[1] < 5:
                continue
            self._told[p.key] = (said, now)
            p.web.page().runJavaScript(call)
            p.web.page().runJavaScript(mine)

    def pilot_rows(self, who: str, system: str):
        """The zKillboard add-on's Pilots panel: (what the page is handed, something that changes when
        it does). (None, 0) while the add-on is not installed: then nobody is looked up at all."""
        if not addons.has("zkill"):
            if self.lookup is not None:
                self.lookup.stop()
                self.lookup = None
            return None, 0
        rec = getattr(self.recorder, "recorder", None)
        try:
            names = rec.local_names(who, system) if rec else []
        except Exception:               # the recorder's own thread is changing them: next time
            return None, 0
        if self.lookup is None:
            self.lookup = zkill.Lookup()
        got = self.lookup.ask(names)
        got["system"], got["total"] = system, len(got["rows"])
        got["rows"] = got["rows"][:PILOTS_SHOWN]
        return got, (self.lookup.version, len(names), got["busy"])

    def log_rows(self, who: str) -> list:
        """The Log panel's rows for a character: what this program noticed, newest first. They are
        handed to the page on this screen and go nowhere else."""
        rec = getattr(self.recorder, "recorder", None)
        try:
            return rec.log_rows(who) if rec else []
        except Exception:               # the recorder's own thread is changing them: next time
            return []

    def ship_lines(self, who: str, system: str):
        """What to say in the System panel about the ships around the pilot, and the fuller picture
        for a page that wants it: ([{text, tone}], {"now": ..., "seen": [...]}). A capital that comes
        on grid is also called out with the system's alert sound, once."""
        rec = getattr(self.recorder, "recorder", None)
        if not rec or not self.looks("ships"):
            return [], None
        try:
            now = rec.ships_now(who, system)
            seen = [dict(r) for r in rec.ships_seen[-60:]]
            called = rec.capital_new.get(who, 0)
        except Exception:               # the recorder's own thread is changing them: next time
            return [], None
        if called > self._capital_called:
            self._capital_called = called
            QApplication.beep()
        return ship_summary(now), {"now": now, "seen": seen}

    def ask_plugins(self, who: str, system: str, dest: str, now: float):
        """The user's own plugins (plugins.json) are asked about a system on arrival, once more a
        quarter of a minute later (a service may need a moment to look something up), and then
        every five minutes. On a thread: a slow service must not hold up the panels."""
        asked, at, times = self._extra_asked
        if system != asked:
            self._extra = ("", {})
        elif not (times == 1 and now - at > 15) and now - at < 300:
            return
        if self._extra_busy:
            return
        self._extra_asked = (system, now, 1 if system != asked else times + 1)
        listed = plugins.load()
        if not listed:
            return
        self._extra_busy = True

        def work():
            try:
                lines = plugins.ask(system, dest, who, listed)
            except Exception as e:
                log.warning("plugins: %s", e)
                lines = {}
            self.extra_ready.emit(system, lines)

        threading.Thread(target=work, daemon=True, name="plugins").start()

    def _got_extra(self, system: str, lines):
        self._extra_busy = False
        if system == self._extra_asked[0]:
            self._extra = (system, lines if isinstance(lines, dict) else {})
            self._told = {}                 # tell the pages on the next beat

    def build_overlay(self):
        self.overlay = BoxView()

    def drop_overlay(self):
        if self.overlay is not None:
            self.overlay.hide()
            self.overlay.deleteLater()
            self.overlay = None

    def read_boxes(self, who: str) -> list[tuple[str, str, list[float]]]:
        """What the reader on this machine says it is looking at for `who` (the watcher and the
        office read). Each file carries the time it was written; an old one is ignored, because the
        thing it boxed has probably moved."""
        now = time.time()
        out: list[tuple[str, str, list[float]]] = []

        def take(items):
            for b in items if isinstance(items, list) else []:
                if not isinstance(b, dict):
                    continue
                label, state, r = b.get("label"), b.get("state"), b.get("r")
                if (isinstance(label, str) and isinstance(state, str) and isinstance(r, list) and len(r) == 4
                        and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in r)):
                    out.append((label, state, [float(v) for v in r]))

        def fresh(j, limit):
            return (isinstance(j, dict) and isinstance(j.get("at"), (int, float))
                    and now - j["at"] < limit)

        j = read_json(paths.BOXES_WATCH)
        if fresh(j, BOXES_WATCH_MAX_AGE) and isinstance(j.get("boxes"), dict):
            take(j["boxes"].get(who))
        j = read_json(paths.BOXES_OFFICES)
        if fresh(j, BOXES_OFFICES_MAX_AGE):
            boxes = j.get("boxes")
            if isinstance(boxes, dict):             # per character, like the watcher's file
                take(boxes.get(who))
            elif j.get("character") == who:         # the Mac recorder's form: one character, a plain list
                take(boxes)
        return out

    def detach(self, keep_choice: bool = False):
        for w in self.parts:
            w.hide()
            w.deleteLater()
        self.drop_overlay()
        if self.menu is not None:
            self.toggle_menu()
        if self.dock is not None:
            self.dock.hide()
            self.dock.deleteLater()
            self.dock = None
        self.parts = []
        self.attached = None
        self.busy = None
        if self.buddy is not None:
            self.buddy.set_area(None)
        if self.previews is not None:
            self.previews.sync()            # nothing attached: the previews go too
        if not keep_choice:
            self.store.remove("attached")
            self.store.set("detached", True)        # the pilot's own choice: a lone client is not attached to again
            self.dismissed = False
            self.tick()

    def layout(self, who: str) -> dict:
        """Where a part sits inside the client window: [dx, dy, w, h], from the window's top-left."""
        got = self.store.get("layout." + who)
        return dict(got) if isinstance(got, dict) else {}

    @staticmethod
    def good_spot(spot) -> bool:
        return (isinstance(spot, list) and len(spot) == 4
                and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in spot))

    @staticmethod
    def default_spot(key: str, t: QRect) -> list[float]:
        y = 70
        for k, _title, (w, h) in PARTS:
            if k == key:
                return [12, min(y, max(0, t.height() - h)), w, h]
            y += h + 6
        return [12, 70, 340, 160]

    @staticmethod
    def frame_for(spot: list[float], t: QRect) -> QRect:
        """Screen rectangle for a spot inside the client window, kept inside that window."""
        w, h = min(spot[2], t.width()), min(spot[3], t.height())
        x = t.x() + clamp(spot[0], 0, t.width() - w)
        y = t.y() + clamp(spot[1], 0, t.height() - h)
        return QRect(round(x), round(y), round(w), round(h))

    def rolled(self, who: str) -> list[str]:
        """Parts rolled up to their title strip (double-click the strip), per character."""
        got = self.store.get("rolled." + who)
        return [k for k in got if isinstance(k, str)] if isinstance(got, list) else []

    def toggle_rolled(self, w: PartPanel):
        if not self.attached:
            return
        r = self.rolled(self.attached)
        if w.key in r:
            r.remove(w.key)
        else:
            r.append(w.key)
        self.store.set("rolled." + self.attached, r)

    def save(self, w: PartPanel):
        who, t = self.attached, self.last_target
        if not who or t is None:
            return
        f = w.geometry()
        every = self.layout(who)
        old = every.get(w.key) if self.good_spot(every.get(w.key)) else self.default_spot(w.key, t)
        # a rolled-up part keeps the height it will open back to
        h = old[3] if w.key in self.rolled(who) else f.height()
        if h < MIN_H:       # never remember a strip as the open size
            h = self.default_spot(w.key, t)[3]
        every[w.key] = [f.x() - t.x(), f.y() - t.y(), f.width(), h]
        self.store.set("layout." + who, every)

    def resizing(self, w: PartPanel):
        """A part is being resized by hand: keep its frame alone and remember the size as it changes."""
        self.busy = w
        self._resized = (w, time.monotonic())
        self.save(w)

    def resize_done(self, w: PartPanel):
        self.save(w)
        self._resized = None
        if self.busy is w:
            self.busy = None

    def dropped(self, w: PartPanel, snap: bool = True):
        """A part was let go: pull it to a nearby edge of the client window or of another part, then remember it."""
        t = self.last_target
        if t is None:
            return
        if not snap:
            self.save(w)
            return
        f = w.geometry()
        fw, fh = f.width(), f.height()
        xs = [t.x(), t.x() + t.width() - fw]
        ys = [t.y(), t.y() + t.height() - fh]
        for o in self.parts:
            if o is w or not o.isVisible():
                continue
            g = o.geometry()
            l, r, top, bot = g.x(), g.x() + g.width(), g.y(), g.y() + g.height()
            xs += [l, r, l - fw, r - fw]
            ys += [top, bot, top - fh, bot - fh]
        x, y = f.x(), f.y()
        nx = min(xs, key=lambda v: abs(v - x))
        if abs(nx - x) <= SNAP:
            x = nx
        ny = min(ys, key=lambda v: abs(v - y))
        if abs(ny - y) <= SNAP:
            y = ny
        x = clamp(x, t.x(), max(t.x(), t.x() + t.width() - fw))
        y = clamp(y, t.y(), max(t.y(), t.y() + t.height() - fh))
        w.move(round(x), round(y))
        self.save(w)

    def layers(self) -> list[QWidget]:
        """Everything laid over the client, bottom to top."""
        out: list[QWidget] = [self.overlay] if self.overlay is not None else []
        out += [p for p in self.parts if self.shows(p.key)]
        if self.previews is not None:
            out += self.previews.widgets()
        if self.dock is not None:
            out.append(self.dock)
        if self.buddy is not None and self.buddy.on() and self.buddy.isVisible():
            out += [w for w in self.buddy.windows() if w.isVisible()]
        if self.menu is not None:
            out.append(self.menu)
        return out

    def hide_layers(self):
        for w in [self.overlay, self.dock, self.menu, *self.parts, *(self.previews.all_windows() if self.previews is not None else [])]:
            if w is not None and w.isVisible():
                w.hide()

    def follow(self):
        """About 30 times a second while attached: keep the parts on the client's window."""
        who = self.attached
        if self.quitting or not who or not self.parts:
            return
        # The Mac app asked for the window list on every beat and so does this, as long as asking is
        # cheap. If the system is slow to answer, ask less often rather than stall the whole app.
        now = time.monotonic()
        if now < self._next_list:
            return
        wins = self.list_windows()
        cost = time.monotonic() - now
        self._next_list = now + cost * 4 if cost > 0.008 else 0.0

        target = None
        for w in wins:
            if w.character == who and w.onscreen:
                r = to_qt_rect(w.bounds)
                if r.width() >= 300 and r.height() >= 200:
                    target = r
                    break
        if target is None:          # minimised, closed, or not on this desktop
            self.hide_layers()
            if self.buddy is not None:
                self.buddy.set_area(None)
            return
        t = target
        if self.buddy is not None and self.buddy.area != t:
            self.buddy.set_area(t)

        # A resize whose end was never heard: half a second without movement ends it.
        if self._resized is not None and now - self._resized[1] > 0.5:
            self.resize_done(self._resized[0])

        # place
        if self.busy is None:
            saved, up = self.layout(who), self.rolled(who)
            for p in self.parts:
                spot = saved.get(p.key)
                spot = list(spot) if self.good_spot(spot) else self.default_spot(p.key, t)
                if p.key in up:
                    spot[3] = BAR
                elif spot[3] < MIN_H:
                    spot[3] = self.default_spot(p.key, t)[3]
                p.set_rolled(p.key in up)
                f = self.frame_for(spot, t)
                if p.geometry() != f:
                    self.placing = True         # our own doing, not the user's (see PartPanel.resizeEvent)
                    try:
                        p.setGeometry(f)
                    finally:
                        self.placing = False
        if self.dock is not None:
            if self.busy is not self.dock:
                f = self.dock_frame(t, who)
                if self.dock.geometry() != f:
                    self.dock.setGeometry(f)
            if self.menu is not None:
                f = self.menu_frame(self.dock.geometry(), t, self.menu.width(), self.menu.height())
                if self.menu.geometry() != f:
                    self.menu.setGeometry(f)
                # Like the game's own menus: it closes a second after the pointer leaves it (and its button).
                m, near = QCursor.pos(), lambda w: w.geometry().adjusted(-MENU_SLACK, -MENU_SLACK, MENU_SLACK, MENU_SLACK).contains(m)
                if self.busy is not None or near(self.menu) or near(self.dock):
                    self._menu_left = None
                elif self._menu_left is None:
                    self._menu_left = now
                elif now - self._menu_left >= MENU_LINGER:
                    self.toggle_menu()
        self.last_target = t
        if self.previews is not None:
            self.previews.sync()
        if self.overlay is not None:
            if self.overlay.geometry() != t:
                self.overlay.setGeometry(t)
            if now >= self._next_boxes:         # three times a second is plenty for two small files
                self._next_boxes = now + 0.33
                self.overlay.set_boxes(self.read_boxes(who))

        # Show and stack. The Mac app slotted its windows just above the client in the window stack;
        # here they are simply always-on-top, and all hidden when the client is not on screen.
        for p in self.parts:
            if not self.shows(p.key) and p.isVisible():
                p.hide()
        layers = self.layers()
        opened = False
        for w in layers:
            if not w.isVisible():
                w.show()            # shown without activating: the game keeps the keyboard
                opened = True
        if opened:
            for w in layers:        # bottom to top, so the boxes never cover a panel
                w.raise_()

    # ---- tray / menu-bar item

    def _tray_clicked(self, reason):
        # macOS opens the menu on any click by itself; Windows only on a right click, so open it on
        # a left click too. UNTESTED ON WINDOWS.
        if not MAC and reason == QSystemTrayIcon.Trigger:
            self.tray_menu.popup(QCursor.pos())

    def build_tray_menu(self):
        m = self.tray_menu
        m.clear()
        if self.update_to:
            m.addAction("Get the update: OpenEVE %s" % self.update_to).triggered.connect(lambda _=False: self.get_update())
            m.addSeparator()
        wins = self.list_windows()
        names = list(self.names)
        unnamed = sum(1 for w in wins if not w.character)
        if self.attached and self.attached not in names:
            names = sorted(names + [self.attached])
        for n in names:
            a = m.addAction("Attach to " + n)
            a.setCheckable(True)
            a.setChecked(n == self.attached)
            a.triggered.connect(lambda _=False, n=n: self.attach(n))
        if not names:
            if unnamed and MAC:
                hint = "Allow Screen Recording for OpenEVE to see the clients"
            elif unnamed:
                hint = "No character logged in yet"
            else:
                hint = "No EVE client with a character open"
            m.addAction(hint).setEnabled(False)
        m.addSeparator()
        one = m.addAction("Detached panel")
        one.setCheckable(True)
        one.setChecked(self.attached is None)
        one.triggered.connect(lambda _=False: self.detach())
        if self.attached is not None:
            show = m.addAction("Show what it is reading")
            show.setCheckable(True)
            show.setChecked(self.overlay is not None)
            show.triggered.connect(lambda _=False: self.toggle_boxes())
            m.addAction("Reset layout").triggered.connect(lambda _=False: self.reset_layout())
        m.addSeparator()
        m.addAction("Show the tour again").triggered.connect(lambda _=False: self.restart_guide())
        m.addAction("Add-ons…").triggered.connect(lambda _=False: self.open_addons())
        m.addAction("Settings…").triggered.connect(lambda _=False: self.open_settings())
        m.addAction("Quit").triggered.connect(lambda _=False: self.quit())

    def toggle_boxes(self):
        if self.overlay is not None:
            self.drop_overlay()
            self.store.set("show.boxes", False)
        else:
            self.build_overlay()
            self.store.set("show.boxes", True)
        if self.menu is not None:       # open again so its ticks are right
            self.toggle_menu()
            self.toggle_menu()

    def reset_layout(self):
        who = self.attached
        if who:
            self.store.remove("layout." + who, "rolled." + who, "dock." + who)

    # ---- Hub, the helper: the tour for a new user

    def guide(self):
        """Where the tour stands, looked at every ten seconds and whenever a pilot is attached to.
        Store key "guide": absent = not begun, 0 = waiting for a client, 1.. = that step, "done"."""
        b = self.buddy
        if b is None or self.quitting or not b.on():
            return
        stage = self.store.get("guide")
        if stage == "done":
            return
        if self.attached is None:
            if isinstance(stage, int) and stage >= 1:
                return                      # mid-tour and detached: it carries on at the next attach
            n = len(self.names)
            where = "menu bar" if MAC else "system tray"
            text = buddy.WELCOME + " " + (buddy.PICK_A_PILOT.format(n=n, menu=where) if n > 1 else buddy.WAIT_FOR_EVE)
            self.store.set("guide", 0)
            s = QGuiApplication.primaryScreen()
            b.set_area(s.availableGeometry() if s else QRect(0, 0, 1440, 900))
            if not b.said or b.said[0] != text:
                b.hush()
                b.queue = []
                b.say(text, sticky=True, buttons=[("Skip the tour", self.end_guide)])
            return
        if not isinstance(stage, int) or stage < 1:
            self.tour_step(1)
        elif not b.said and not b.queue:
            self.tour_step(stage)           # interrupted (a restart, another notice): pick the step up again

    def tour_step(self, n: int):
        b = self.buddy
        if b is None or n > len(buddy.TOUR):
            self.end_guide()
            return
        self.store.set("guide", n)
        last = n == len(buddy.TOUR)
        b.hush()
        b.say(buddy.TOUR[n - 1].format(pilot=self.attached or "your pilot"), sticky=True, front=True,
              buttons=[("Got it", self.end_guide)] if last else [("Next", lambda: self.tour_step(n + 1)), ("Skip the tour", self.end_guide)])

    def end_guide(self):
        self.store.set("guide", "done")
        if self.buddy is not None:
            self.buddy.hush()
            if self.attached is None:
                self.buddy.set_area(None)

    def restart_guide(self):
        self.store.remove("guide")
        self.store.set("show.buddy", True)
        self.guide()

    def ask_for_update(self, now: float):
        """Once a day, off the main thread: is there a newer version? The answer is picked up by tick()."""
        if now < self._update_due:
            return
        self._update_due = now + update.EVERY

        def work():
            found = update.check()
            if found:
                self.update_to = found
        threading.Thread(target=work, daemon=True, name="update").start()

    def say_update(self):
        """Tell the user once per version, with a notice from the tray; the menus carry the line after that."""
        if not self.update_to or self._update_said == self.update_to or self.quitting:
            return
        self._update_said = self.update_to
        log.info("a newer version is out: %s", self.update_to)
        if self.buddy is not None:
            self.buddy.say("OpenEVE %s is out." % self.update_to, tone="good", sticky=True,
                           buttons=[("Get the update", self.get_update), ("Later", self.buddy.hush)])
        if self.store.get("update.told") != self.update_to:
            self.store.set("update.told", self.update_to)
            try:
                self.tray.showMessage("OpenEVE %s is out" % self.update_to, "Choose \"Get the update\" in the OpenEVE menu to open the download page.",
                                      QSystemTrayIcon.Information, 12000)
            except Exception:
                pass

    def get_update(self):
        """Open the download page in the browser. The program never fetches or replaces itself."""
        url = update.page()
        if url:
            QDesktopServices.openUrl(QUrl(url))

    def open_settings(self):
        if self.quitting:
            return
        if self.settings is None:
            self.settings = SettingsDialog(self)
            self.settings.destroyed.connect(self._settings_closed)
        # the one window that asks for the keyboard, and only because the user asked for it
        self.settings.show()
        self.settings.raise_()
        self.settings.activateWindow()

    def _settings_closed(self, *_):
        self.settings = None

    def open_addons(self):
        if self.quitting:
            return
        if self.addons_window is None:
            self.addons_window = AddOnsDialog(self)
            self.addons_window.destroyed.connect(lambda *_: setattr(self, "addons_window", None))
        self.addons_window.show()
        self.addons_window.raise_()
        self.addons_window.activateWindow()

    def addons_changed(self):
        """An add-on was installed or removed: the panels are laid out again, with or without its own."""
        if "zkill" in addons.installed():
            self.store.set("show.pilots", True)
        if self.attached:
            self.attach(self.attached)

    def settings_changed(self):
        """New server or tokens: load every page again and give the recorder the new settings."""
        self.stop_recorder()
        self.start_recorder()
        self.loaded = False
        if self.attached:
            self.attach(self.attached)
        else:
            self.dismissed = False
            self.tick()


def main(argv=None) -> int:
    argv = list(sys.argv if argv is None else argv)
    # force: a library may have set up logging first, and then nothing of ours reached the log
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s", datefmt="%m-%d %H:%M:%S", force=True)
    from openeve import __version__
    log.info("OpenEVE %s starting", __version__)
    paths.ensure()
    # QtWebEngine asks for this before the application exists
    QCoreApplication.setAttribute(Qt.AA_ShareOpenGLContexts, True)
    app = QApplication.instance() or QApplication(argv)
    app.setApplicationName("OpenEVE")
    from . import logo
    app.setWindowIcon(logo.app_icon())          # its windows and the taskbar; the bundle's own icon is made at build time
    app.setQuitOnLastWindowClosed(False)
    hud = Hud(app)
    hud.start()
    if MAC and plat and not plat.capture_ready():
        log.info("Screen Recording is not allowed yet: asking")
        plat.capture_allowed()              # macOS shows its own question, the first time
        hud.screen_ask = ScreenAccessDialog(hud)
        hud.screen_ask.show()
    for name in ("SIGINT", "SIGTERM"):      # Windows has no real SIGTERM; setting the handler is harmless
        try:
            signal.signal(getattr(signal, name), lambda *_: hud.quit())
        except (AttributeError, ValueError, OSError):
            pass
    code = app.exec()
    hud.shutdown()
    return int(code)


if __name__ == "__main__":
    sys.exit(main())
