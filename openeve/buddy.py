"""Hub, the helper: the OpenEVE mark with a face, a small figure over the game that rolls about,
walks a new user through setting up, and says when something worth a look has happened (a capital
on grid, somebody shooting, a wormhole taken, a new version).

Like every window laid over the client it never takes the keyboard. It only ever reads what the
program already noticed for the Log panel, and what it says is shown on this computer and nowhere
else. "Helper" in the HUD menu switches it off."""
import math
import random
import time

from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QCursor, QFont, QPainter, QPen
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from . import logo

SIZE = 64                  # the figure's window, in points
BEAT = 33                  # milliseconds between steps
SPEED = 150.0              # points a second when rolling
WANDER = (35.0, 90.0)      # seconds between rolls to somewhere new, when it has nothing to say
NOTE_SECONDS, SHOUT_SECONDS = 9.0, 14.0
TONES = {"plain": QColor(115, 204, 255), "good": QColor(90, 210, 130), "warn": QColor(224, 166, 60), "danger": QColor(240, 80, 70)}

# The tour a new user gets, one bubble at a time. {menu} is where the program's icon lives on this system.
WELCOME = "Hi, I'm Hub, OpenEVE's helper. I put small panels over your EVE window and tell you when something is worth a look."
WAIT_FOR_EVE = "Start EVE and log in. I will find the client and put the panels over it."
PICK_A_PILOT = "I can see {n} clients. Click the OpenEVE icon in the {menu} and choose “Attach to” your pilot."
TOUR = [
    "The panels are on {pilot}'s client now. Drag one by its top strip, resize it by its edges, and double-click the strip to roll it up.",
    "The small HUD button inside the game opens the menu: which panels show, what I read, and me. Untick “Helper” there and I stay out of the way.",
    "For ships and capitals, show the Type column in your Overview. For wormholes, keep the Probe Scanner open and sorted by ID.",
    "What I read that is the same for every pilot goes to the open record: structures, office owners, how many are in Local, capitals on grid. Never a name. “Share” in the menu switches it off.",
    "That is all. Drag me wherever you like; click me to hush me. Fly safe.",
]
TIPS = [
    "Double-click a panel's top strip to roll it up.",
    "The Map panel is off at first. Switch it on from the HUD button's menu.",
    "Sitting on a wormhole when you jump records the connection for everyone.",
    "Other clients can show as small live previews: “Other clients” in the menu.",
    "Capitals on your grid are called out here, and shown on the record for 15 minutes.",
]


def worth_saying(row):
    """What the helper makes of one row of the log: (text, tone, shout) or None to stay quiet."""
    kind, text = row.get("kind"), str(row.get("text") or "")
    if not text:
        return None
    if kind == "capital":
        return text[:1].upper() + text[1:] + "!", "danger", True
    if kind == "combat" and text.startswith("attacked by"):
        return "You are being " + text + "!", "danger", True
    if kind == "wormhole":
        return "Noted: " + text + ".", "good", False
    if kind == "timer":
        return text[:1].upper() + text[1:] + ".", "warn", False
    return None


class Bubble(QWidget):
    """What the helper says: a few words beside it, with a button or two when it wants an answer."""

    def __init__(self):
        super().__init__()
        self.tone = "plain"
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.text = QLabel(self)
        self.text.setWordWrap(True)
        self.text.setStyleSheet("color: #e6e9ee; font-size: 12px;")
        self.row = QHBoxLayout()
        self.row.setSpacing(6)
        box = QVBoxLayout(self)
        box.setContentsMargins(11, 9, 11, 9)
        box.setSpacing(7)
        box.addWidget(self.text)
        box.addLayout(self.row)
        self.buttons = []

    def say(self, text, tone="plain", buttons=()):
        self.tone = tone if tone in TONES else "plain"
        self.text.setText(text)
        for b in self.buttons:
            self.row.removeWidget(b)
            b.deleteLater()
        self.buttons = []
        for label, act in buttons:
            b = QPushButton(label, self)
            b.setFocusPolicy(Qt.NoFocus)
            b.setCursor(Qt.PointingHandCursor)
            b.setStyleSheet("QPushButton { color: #dfe6ee; font-size: 11px; border: 1px solid rgba(255,255,255,70); border-radius: 3px;"
                            " padding: 2px 9px; background: rgba(255,255,255,18); } QPushButton:hover { background: rgba(115,204,255,70); }")
            b.clicked.connect(lambda _=False, act=act: QTimer.singleShot(0, act))      # the click may close this bubble: let it finish
            self.row.addWidget(b)
            self.buttons.append(b)
        if buttons:
            self.row.addStretch(1)
        self.setFixedWidth(250)
        self.text.setFixedWidth(228)
        self.adjustSize()
        self.update()

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setBrush(QColor(12, 16, 22, 242))
        p.setPen(QPen(TONES[self.tone], 1.4))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), 8, 8)
        p.end()


class Buddy(QWidget):
    """The figure itself. `hud` is asked for very little: its store (where the figure sits, how far the
    tour got), the rows of the log, and whether the helper is switched on."""

    def __init__(self, hud, over_game=None):
        super().__init__()
        self.hud = hud
        self.bubble = Bubble()
        for w in (self, self.bubble):
            if over_game:
                over_game(w)
            w.setAttribute(Qt.WA_TranslucentBackground, True)
        self.resize(SIZE, SIZE)
        self.area = None                    # the rectangle it lives in: the client's window, or the screen during the tour
        spot = hud.store.get("buddy.spot")
        self.fx, self.fy = (spot if isinstance(spot, list) and len(spot) == 2 and all(isinstance(v, (int, float)) for v in spot) else (0.5, 0.86))
        self.x = None                       # where it is now along the area, in points; None until first placed
        self.goal = None                    # where it is rolling to
        self.angle = 0.0
        self.hop = 0.0                      # seconds of hopping left (a shout)
        self.said = None                    # (text, tone, until, sticky, buttons) on show
        self.queue = []
        self.seen = None                    # the newest log row already looked at
        self.next_look = 0.0
        self.next_wander = time.monotonic() + random.uniform(*WANDER)
        self.drag = None
        self.moved = False
        self.last = time.monotonic()
        self.timer = QTimer(self)
        self.timer.setInterval(BEAT)
        self.timer.timeout.connect(self.step)

    # ---- on and off

    def on(self) -> bool:
        return self.hud.store.flag("show.buddy")

    def set_area(self, rect):
        """Where it may be: the client's window while attached, the screen for the tour, None for nowhere."""
        self.area = QRect(rect) if rect is not None else None
        if self.area is None or not self.on():
            self.away()
        elif not self.timer.isActive():
            self.timer.start()

    def away(self):
        self.timer.stop()
        for w in (self, self.bubble):
            if w.isVisible():
                w.hide()

    def windows(self):
        """Its windows, for stacking with the rest of what is laid over the client."""
        return [self, self.bubble] if self.said else [self]

    def close_all(self):
        self.away()
        self.bubble.deleteLater()
        self.deleteLater()

    # ---- talking

    def say(self, text, tone="plain", shout=False, sticky=False, buttons=(), front=False):
        """Queue something to say. A shout hops and stays longer; sticky stays until answered or hushed."""
        item = (text, tone, shout, sticky, tuple(buttons))
        if any(q[0] == text for q in self.queue) or (self.said and self.said[0] == text):
            return
        if front:
            self.queue.insert(0, item)
            self.said = None
        else:
            self.queue.append(item)
        del self.queue[6:]

    def hush(self):
        self.said = None
        if self.bubble.isVisible():
            self.bubble.hide()

    def _next(self, now):
        if self.said and (self.said[3] or now < self.said[2]):
            return
        if self.said:
            self.hush()
        if not self.queue:
            return
        text, tone, shout, sticky, buttons = self.queue.pop(0)
        self.said = (text, tone, now + (SHOUT_SECONDS if shout else NOTE_SECONDS), sticky, buttons)
        if shout:
            self.hop = 1.6
        self.bubble.say(text, tone, buttons)

    def look_at_log(self, who):
        """New rows of the log since the last look: say the ones worth saying."""
        rows = self.hud.log_rows(who) if who else []
        if not rows:
            return
        newest = (rows[0].get("at"), rows[0].get("text"))
        if self.seen is None:               # just started: what is already in the log is old news
            self.seen = newest
            return
        fresh = []
        for r in rows:
            if (r.get("at"), r.get("text")) == self.seen:
                break
            fresh.append(r)
        self.seen = newest
        for r in reversed(fresh[:4]):
            got = worth_saying(r)
            if got:
                self.say(got[0], got[1], shout=got[2], front=got[2])

    # ---- moving

    def step(self):
        now = time.monotonic()
        dt, self.last = min(0.2, now - self.last), now
        a = self.area
        if a is None or not self.on():
            self.away()
            return
        if now >= self.next_look:
            self.next_look = now + 1.0
            self.look_at_log(self.hud.attached)
        self._next(now)
        lo, hi = a.left() + 4, a.right() - SIZE - 4
        home = lo + self.fx * max(1, hi - lo)
        if self.x is None:
            self.x = home
        if self.drag is None:
            if self.goal is None and not self.said and now >= self.next_wander:
                self.next_wander = now + random.uniform(*WANDER)
                self.goal = min(hi, max(lo, home + random.uniform(-0.25, 0.25) * a.width()))
            if self.goal is not None:
                d = self.goal - self.x
                move = math.copysign(min(abs(d), SPEED * dt), d)
                self.x += move
                self.angle += move / (SIZE * 0.36)          # it rolls: the turn matches the ground covered
                if abs(self.goal - self.x) < 0.5:
                    self.goal = None
                    self.fx = (self.x - lo) / max(1, hi - lo)
            self.x = min(hi, max(lo, self.x))
            y = a.top() + 4 + self.fy * max(1, a.height() - SIZE - 8)
            if self.hop > 0:
                self.hop = max(0.0, self.hop - dt)
                y -= abs(math.sin(self.hop * 9.5)) * 12
            at = QPoint(round(self.x), round(y))
            if self.pos() != at:
                self.move(at)
        if not self.isVisible():
            self.show()
            self.raise_()
        self._place_bubble(a)
        self.update()

    def _place_bubble(self, a):
        b = self.bubble
        if not self.said:
            if b.isVisible():
                b.hide()
            return
        g = self.geometry()
        x = g.right() + 6 if g.right() + 6 + b.width() <= a.right() else g.left() - 6 - b.width()
        y = min(max(a.top() + 4, g.center().y() - b.height() + 14), a.bottom() - b.height() - 4)
        at = QPoint(max(a.left() + 4, x), y)
        if b.pos() != at:
            b.move(at)
        if not b.isVisible():
            b.show()
            b.raise_()

    # ---- the pointer: drag it somewhere, or click to hush it (or for a tip when it is quiet)

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.drag = QCursor.pos() - self.pos()
            self.moved = False

    def mouseMoveEvent(self, _e):
        if self.drag is None:
            return
        at = QCursor.pos() - self.drag
        if (at - self.pos()).manhattanLength() > 3:
            self.moved = True
        if self.moved:
            self.move(at)

    def mouseReleaseEvent(self, e):
        if e.button() != Qt.LeftButton or self.drag is None:
            return
        self.drag = None
        a = self.area
        if self.moved and a is not None:
            self.x = float(min(a.right() - SIZE - 4, max(a.left() + 4, self.x_now())))
            self.fx = (self.x - a.left() - 4) / max(1, a.width() - SIZE - 8)
            self.fy = min(1.0, max(0.0, (self.y() - a.top() - 4) / max(1, a.height() - SIZE - 8)))
            self.goal = None
            self.hud.store.set("buddy.spot", [round(self.fx, 4), round(self.fy, 4)])
        elif self.said and not self.said[4]:
            self.hush()
        elif not self.said:
            self.say(random.choice(TIPS))

    def x_now(self):
        return self.pos().x()

    # ---- the figure

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        s = SIZE - 8
        k = s / 48.0
        hub = QPointF(4 + logo.HUB[0] * k, 4 + logo.HUB[1] * k)
        p.save()
        p.translate(hub)
        p.rotate(math.degrees(self.angle))
        p.translate(-hub)
        p.translate(4, 4)
        logo.paint(p, s, bold=1.1)
        p.restore()
        # the face, upright whatever way the body has rolled: the hub grown a little, two eyes that follow the pointer
        tone = TONES[self.said[1]] if self.said and self.said[1] != "plain" else logo.CORE
        p.setPen(QPen(QColor(12, 16, 22), 1.2))
        p.setBrush(tone)
        p.drawEllipse(hub, 11.5, 11.5)
        m = QCursor.pos() - self.mapToGlobal(hub.toPoint())
        far = math.hypot(m.x(), m.y()) or 1.0
        lx, ly = 1.6 * m.x() / far, 1.6 * m.y() / far
        blink = (time.monotonic() % 5.0) < 0.13
        for side in (-4.2, 4.2):
            eye = QPointF(hub.x() + side, hub.y() - 1.5)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(250, 250, 250))
            p.drawEllipse(eye, 3.1, 0.6 if blink else 3.6)
            if not blink:
                p.setBrush(QColor(12, 16, 22))
                p.drawEllipse(QPointF(eye.x() + lx, eye.y() + ly), 1.5, 1.5)
        p.setPen(QPen(QColor(12, 16, 22), 1.3, Qt.SolidLine, Qt.RoundCap))
        p.setBrush(Qt.NoBrush)
        if self.said and self.said[1] == "danger":
            p.drawEllipse(QPointF(hub.x(), hub.y() + 5.6), 1.8, 2.0)                    # a shout
        else:
            p.drawArc(QRectF(hub.x() - 3.6, hub.y() + 1.6, 7.2, 5.2), 200 * 16, 140 * 16)   # a smile
        p.end()
