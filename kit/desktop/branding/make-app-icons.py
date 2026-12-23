"""Future OS 0.4 app icons (256 px): one family, three distinct symbols on the Future OS navy tile."""
import math, os, sys
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QGuiApplication, QImage, QLinearGradient, QPainter, QPainterPath, QPen, QRadialGradient

app = QGuiApplication([])
S = 256
SUN = [QColor(255, 200, 120), QColor(255, 140, 60), QColor(230, 90, 70)]


def tile(p):
    g = QLinearGradient(0, 0, 0, S)
    g.setColorAt(0, QColor(22, 26, 64)); g.setColorAt(1, QColor(40, 28, 92))
    p.setPen(Qt.NoPen); p.setBrush(g)
    p.drawRoundedRect(QRectF(8, 8, S - 16, S - 16), 52, 52)
    glow = QRadialGradient(S / 2, S * 0.62, S * 0.45)
    glow.setColorAt(0, QColor(120, 60, 60, 120)); glow.setColorAt(1, QColor(0, 0, 0, 0))
    p.setBrush(glow); p.drawRoundedRect(QRectF(8, 8, S - 16, S - 16), 52, 52)


def sunrise(p, cx, cy, r):
    p.setPen(Qt.NoPen); p.setBrush(QColor(255, 170, 72))
    path = QPainterPath(); path.moveTo(cx - r, cy); path.arcTo(QRectF(cx - r, cy - r, 2 * r, 2 * r), 180, -180); path.closeSubpath()
    p.drawPath(path)
    for i, (w, c) in enumerate(zip((1.5, 1.15, 0.8), SUN)):
        y = cy + r * 0.18 + i * r * 0.28
        p.setBrush(c); p.drawRoundedRect(QRectF(cx - r * w, y, 2 * r * w, r * 0.14), r * 0.07, r * 0.07)


def browser(p):
    tile(p)
    c, r = QPointF(128, 128), 82
    p.setBrush(Qt.NoBrush)
    p.setPen(QPen(QColor(90, 180, 255), 11)); p.drawEllipse(c, r, r)
    p.setPen(QPen(QColor(90, 180, 255, 150), 5))
    p.drawEllipse(c, r * 0.42, r)                       # meridian
    p.drawLine(QPointF(128 - r, 128), QPointF(128 + r, 128))
    p.save(); p.setClipRect(QRectF(0, 0, S, 140)); sunrise(p, 128, 136, 40); p.restore()


def shield(p):
    tile(p)
    path = QPainterPath()
    path.moveTo(128, 44); path.cubicTo(160, 62, 190, 66, 204, 66)
    path.cubicTo(204, 140, 184, 186, 128, 214); path.cubicTo(72, 186, 52, 140, 52, 66)
    path.cubicTo(66, 66, 96, 62, 128, 44)
    g = QLinearGradient(0, 44, 0, 214); g.setColorAt(0, QColor(70, 170, 240)); g.setColorAt(1, QColor(30, 100, 190))
    p.setPen(QPen(QColor(150, 210, 255), 6)); p.setBrush(g); p.drawPath(path)
    p.setPen(QPen(QColor(255, 255, 255), 16, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)); p.setBrush(Qt.NoBrush)
    ck = QPainterPath(); ck.moveTo(94, 130); ck.lineTo(120, 156); ck.lineTo(166, 104); p.drawPath(ck)


def archive(p):
    tile(p)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(255, 170, 72)); p.drawRoundedRect(QRectF(52, 92, 152, 116), 14, 14)
    p.setBrush(QColor(255, 200, 120)); p.drawRoundedRect(QRectF(44, 64, 168, 40), 12, 12)
    p.setBrush(QColor(60, 40, 90))
    for i in range(6):                                 # zipper teeth
        p.drawRect(QRectF(122 if i % 2 else 128, 104 + i * 12, 6, 8))
    p.setBrush(QColor(230, 90, 70)); p.drawRoundedRect(QRectF(112, 176, 32, 22), 6, 6)


out = sys.argv[1] if len(sys.argv) > 1 else "."
for name, fn in (("future-browser", browser), ("future-shield", shield), ("future-archive", archive)):
    img = QImage(S, S, QImage.Format_ARGB32); img.fill(Qt.transparent)
    p = QPainter(img); p.setRenderHint(QPainter.Antialiasing); fn(p); p.end()
    img.save(os.path.join(out, f"{name}.png"))
    for small in (48, 24):
        img.scaled(small, small, Qt.KeepAspectRatio, Qt.SmoothTransformation).save(os.path.join(out, f"{name}-{small}.png"))
