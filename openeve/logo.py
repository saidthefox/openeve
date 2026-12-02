"""The OpenEVE mark, drawn here so the program ships no picture files: a hub in the middle and five
blue cords out to three desktop computers and two laptops. The same drawing as the website's.

    python -m openeve.logo icon.png      writes the app icon (a build step; PyInstaller turns it into .icns / .ico)
"""
import math
import os
import sys

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap

HUB = (24.0, 24.5)                    # everything below is on a 48 x 48 sheet
DEVICES = (("pc", 24, 5.8), ("laptop", 40.8, 17.5), ("pc", 37.5, 40.5), ("laptop", 10.5, 41.5), ("pc", 6.5, 17))
_BOX = {"pc": (5.3, -4.9, 5.6), "laptop": (6.5, -4.5, 4.8)}      # half width, top, bottom: where a cord stops short
CORD, CASE, SCREEN, CORE = QColor("#2f8fe6"), QColor("#9db0c4"), QColor("#18222e"), QColor("#e0a63c")


def _cord_end(kind, x, y):
    dx, dy = x - HUB[0], y - HUB[1]
    far = math.hypot(dx, dy)
    ux, uy = dx / far, dy / far
    half, top, bottom = _BOX[kind]
    t = 0.0
    while abs(ux * t) <= half and top <= -uy * t <= bottom:
        t += 0.1
    reach = far - t - 0.9
    return ux, uy, HUB[0] + reach * ux, HUB[1] + reach * uy


def paint(p: QPainter, size: float, mono: QColor | None = None, bold: float = 1.0):
    """Draw the mark into a size x size square at the painter's origin. `mono` draws it in one colour
    (a menu-bar shape); `bold` thickens the lines for small sizes."""
    p.save()
    p.setRenderHint(QPainter.Antialiasing, True)
    p.scale(size / 48.0, size / 48.0)
    cords = QPainterPath()
    for kind, x, y in DEVICES:
        ux, uy, ex, ey = _cord_end(kind, x, y)
        cords.moveTo(*HUB)
        cords.quadTo((HUB[0] + ex) / 2 - 1.6 * uy, (HUB[1] + ey) / 2 + 1.6 * ux, ex, ey)
    p.setBrush(Qt.NoBrush)
    p.setPen(QPen(mono or CORD, 3.0 * bold, Qt.SolidLine, Qt.RoundCap))
    p.drawPath(cords)
    p.setPen(QPen(mono or CASE, 2.2 * bold, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    p.setBrush(Qt.NoBrush if mono else SCREEN)
    for kind, x, y in DEVICES:
        if kind == "pc":
            p.drawRoundedRect(QRectF(x - 4.4, y - 4, 8.8, 6.2), 1.1, 1.1)
            p.drawLine(QPointF(x, y + 2.2), QPointF(x, y + 4.5))
            p.drawLine(QPointF(x - 2.6, y + 4.7), QPointF(x + 2.6, y + 4.7))
        else:
            p.drawRoundedRect(QRectF(x - 4, y - 3.6, 8, 5.6), 1, 1)
            p.drawLine(QPointF(x - 5.6, y + 3.9), QPointF(x + 5.6, y + 3.9))
    p.setPen(Qt.NoPen)
    p.setBrush(mono or CORE)
    p.drawEllipse(QPointF(*HUB), 5.8, 5.8)
    if not mono:
        p.setBrush(SCREEN)
        p.drawEllipse(QPointF(*HUB), 2.2, 2.2)
    p.restore()


def pixmap(px: int, mono: QColor | None = None, bold: float = 1.0, plate: bool = False) -> QPixmap:
    """The mark as a picture px wide. `plate` puts it on the dark rounded square an app icon sits on."""
    pm = QPixmap(px, px)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    if plate:
        p.setRenderHint(QPainter.Antialiasing, True)
        edge = px * 0.1                                  # the margin macOS expects around an icon's plate
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#141a23"))
        p.drawRoundedRect(QRectF(edge, edge, px - 2 * edge, px - 2 * edge), px * 0.18, px * 0.18)
        p.translate(px * 0.17, px * 0.17)
        paint(p, px * 0.66, mono, bold)
    else:
        paint(p, px, mono, bold)
    p.end()
    return pm


def app_icon() -> QIcon:
    """For windows and the taskbar: the mark on its plate, at the sizes a desktop asks for."""
    icon = QIcon()
    for px in (16, 24, 32, 48, 64, 128, 256):
        icon.addPixmap(pixmap(px, bold=1.5 if px <= 24 else 1.0, plate=px >= 48))
    return icon


if __name__ == "__main__":
    from PySide6.QtGui import QGuiApplication
    app = QGuiApplication.instance() or QGuiApplication(sys.argv[:1])
    out = sys.argv[1] if len(sys.argv) > 1 else "icon.png"
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    if not pixmap(1024, plate=True).save(out, "PNG"):
        sys.exit(f"could not write {out}")
    print(out)
