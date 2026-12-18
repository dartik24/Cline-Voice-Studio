"""One luminous outline that morphs through three shapes and responds to speech."""
import math
import time

from PyQt5.QtCore import QPointF, Qt, QTimer, pyqtSignal
from PyQt5.QtGui import (QBrush, QColor, QLinearGradient, QPainter, QPainterPath,
                         QPen, QRadialGradient)
from PyQt5.QtWidgets import QWidget

import speech_meter


# Equal perimeter samples keep the corners aligned while shapes blend.
COUNT = 24
DIRECTIONS = [QPointF(math.sin(math.tau*i/COUNT), -math.cos(math.tau*i/COUNT))
              for i in range(COUNT)]
PALETTES = {
    "idle": ("#46ecff", "#587cff"),
    "listen": ("#5effbb", "#24d4ff"),
    "work": ("#40bcff", "#975bff"),
    "speak": ("#9f8dff", "#ff72cf"),
}


def blend(a, b, fraction):
    return a + (b - a) * fraction


def outline(phase, energy, t):
    """Return the rounded outline and the locations of its lit vertices."""
    stage = int(phase) % 3
    part = max(0., min(1., (phase % 1 - .16) / .84))
    mix = part * part * (3 - 2 * part)
    weights = [0., 0., 0.]
    weights[stage], weights[(stage + 1) % 3] = 1 - mix, mix
    circle, triangle, square = weights
    points = [direction * (82 * circle) for direction in DIRECTIONS]
    lights = []

    for start, step, radius, weight in ((0, 8, 110, triangle), (3, 6, 102, square)):
        # A travelling accent emphasizes different vertices on each syllable.
        for i in range(start, COUNT, step):
            accent = .5 + .5 * math.sin(5*t + math.tau*i/COUNT)
            strength = energy * (.36 + .64*accent)
            if step == 6:
                # Four soft peaks form on the circle before it grows corners.
                for offset, falloff in ((-1, .35), (1, .35)):
                    j = (i + offset) % COUNT
                    points[j] += DIRECTIONS[j] * (circle * strength * 12 * falloff)
                points[i] += DIRECTIONS[i] * (circle * strength * 12)
            for offset in range(1-step, step):
                edge = 1 - abs(offset)/step
                # Concentrate the extra extension at the tip, keeping the sides quiet.
                distance = radius * edge + strength * (12*edge + 18*edge**6)
                points[(i+offset) % COUNT] += DIRECTIONS[i] * (weight * distance)
            lights.append((i, strength * (weight + (circle if step == 6 else 0))))

    path = QPainterPath((points[-1] + points[0]) * .5)
    for i, pt in enumerate(points):
        path.quadTo(pt, (pt + points[(i+1) % COUNT]) * .5)
    path.closeSubpath()
    spots = []
    for i, strength in lights:
        if strength > .025:
            # Midpoint of the quadratic corner, on the visible rim.
            center = points[i]*.75 + (points[i-1] + points[(i+1) % COUNT])*.125
            spots.append((center, strength))
    path.translate(0, triangle * 15)
    return path, [(pt + QPointF(0, triangle * 15), s) for pt, s in spots]


def tint(color, alpha):
    c = QColor(color)
    c.setAlpha(int(alpha))
    return c


class Orb(QWidget):
    clicked = pyqtSignal()

    def __init__(self):
        super().__init__()
        self.setMinimumHeight(195)
        self.setMaximumHeight(365)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip("Click to talk or cancel recording")
        self.state = "idle"
        self.level = self.energy = self.phase = self.elapsed = 0.
        self.last_frame = time.perf_counter()
        self.colors = [QColor(c) for c in PALETTES["idle"]]
        self.clock = QTimer(self)
        self.clock.setTimerType(Qt.PreciseTimer)
        self.clock.timeout.connect(self.advance)
        self.clock.start(20)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.clicked.emit()

    def advance(self):
        now = time.perf_counter()
        dt = min(.08, now - self.last_frame)
        self.last_frame = now
        if not self.isVisible():
            return
        self.elapsed += dt
        playback = speech_meter.level()
        state = self.state
        if state == "listen":
            target = max(0., min(1., (self.level - .025) * 1.45))
        elif playback is not None:
            state, target = "speak", playback
        else:
            target = 0.
        # Respond quickly to syllables and ease back to rest between words.
        self.level *= math.exp(-dt*8)
        speed = 32 if target > self.energy else 8
        self.energy = blend(self.energy, target, 1 - math.exp(-dt * speed))
        rate = .53 if state == "work" else .32
        self.phase = (self.phase + dt * (rate + .48*self.energy)) % 3
        for color, hex_value in zip(self.colors, PALETTES[state]):
            goal = QColor(hex_value)
            color.setRgbF(*(blend(a, b, 1 - math.exp(-dt*9))
                            for a, b in zip(color.getRgbF(), goal.getRgbF())))
        self.update()

    def paintEvent(self, event):
        t, energy = self.elapsed, self.energy
        a, b = self.colors
        path, spots = outline(self.phase, energy, t)
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.translate(self.width()/2, self.height()/2)
        scale = min(self.width(), self.height()) / 310
        scale *= 1 + .025*math.sin(2.3*t) + .035*energy
        p.scale(scale, scale)
        p.rotate(5*math.sin(.87*t))

        # Soft diffusion on either side of a single bright edge.
        direction = QPointF(math.cos(t*.7), math.sin(t*.7)) * 96
        rim = QLinearGradient(-direction, direction)
        rim.setColorAt(0, a)
        rim.setColorAt(.53, QColor("#adf5ff").lighter(105))
        rim.setColorAt(1, b)
        p.setBrush(Qt.NoBrush)
        pen = QPen(QBrush(rim), 1, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
        for width in (*range(52, 3, -2), 2.6):
            opacity = 1 if width < 3 else .4*math.exp(-width/4) + .036*math.exp(-width/19)
            p.setOpacity(min(1., opacity*(1 + energy*.6)))
            pen.setWidthF(width)
            p.setPen(pen)
            p.drawPath(path)
        p.setOpacity(1)
        p.setPen(Qt.NoPen)
        fill = QRadialGradient(direction * .33, 132)
        fill.setColorAt(0, tint(b, 9))
        fill.setColorAt(.61, tint(a, 27 + energy*15))
        fill.setColorAt(1, tint(b, 78))
        p.fillPath(path, fill)

        p.setCompositionMode(QPainter.CompositionMode_Plus)
        for pt, power in spots:
            radius = 13 + 21*power
            glow = QRadialGradient(pt, radius)
            glow.setColorAt(0, tint(Qt.white, 255*power))
            glow.setColorAt(.13, tint(a, 212*power))
            glow.setColorAt(.45, tint(b, 80*power))
            glow.setColorAt(1, tint(b, 0))
            p.setBrush(glow)
            p.drawEllipse(pt, radius, radius)
        p.end()
