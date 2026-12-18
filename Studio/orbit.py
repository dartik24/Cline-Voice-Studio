"""Native animated agent selector. Motion belongs to agents, not their positions."""
import math
import time

from PyQt5.QtCore import QPoint, QPointF, Qt, QTimer, pyqtSignal
from PyQt5.QtGui import QColor, QPainter, QPen, QPolygonF
from PyQt5.QtWidgets import QAbstractButton, QWidget

import speech_meter
from geometry import accent, glow, paint_shape
from orb import tint


def thinking_orbits(p, radius, ink, t, front):
    """Two precessing light trails. Draw each half on its own side of the gem."""
    p.save()
    p.rotate(17*math.sin(.7*t))
    for n in range(2):
        p.save()
        p.rotate(-32 if n == 0 else 38)
        color = ink.lighter(137) if n == 0 else QColor("#d3bcff")
        tilt = .38 + .13*math.sin(1.1*t+n*2)
        r = radius*(1.34 + .04*math.cos(2*t+n))
        start = 0 if front else math.pi
        def point(a):
            return QPointF(r*math.cos(a), r*tilt*math.sin(a))
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(tint(color, 110 if front else 68), max(.8, radius*.018)))
        p.drawPolyline(QPolygonF([point(start+math.pi*i/32) for i in range(33)]))
        # Project a comet with the near half brighter and larger than the far half.
        speed = 1 if n == 0 else -1
        angle = speed*t*(2.55+.33*n) + 1.4*n
        for j in range(12, -1, -1):
            a = angle - speed*j*.079
            if (math.sin(a) >= 0) != front:
                continue
            depth = .79 + .21*math.sin(a)
            bead = max(2.2, radius*.059)*depth
            pos = point(a)
            if j == 0:
                glow(p, pos, bead*4, color, 200*depth)
            p.setPen(Qt.NoPen)
            strength = 1-j/13
            p.setBrush(tint(Qt.white if j == 0 else color, 255*depth*strength))
            size = bead*(1 if j == 0 else .68*strength)
            p.drawEllipse(pos, size, size)
        p.restore()
    p.restore()


class Satellite(QAbstractButton):
    def __init__(self, parent, index):
        super().__init__(parent)
        self.index = index
        self.setCursor(Qt.PointingHandCursor)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.highlight = False
        self.clicked.connect(lambda: parent.selected.emit(self.index))

    def contextMenuEvent(self, event):
        self.parent().menu_requested.emit(self.index, event.globalPos())

    def enterEvent(self, event):
        self.highlight = True
        self.parent().hovered.emit(self.index)
        super().enterEvent(event)

    def leaveEvent(self, event):
        self.highlight = False
        self.parent().hovered.emit(-1)
        super().leaveEvent(event)

    def paintEvent(self, event):
        orbit = self.parent()
        agent = orbit.sessions[self.index]
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        side = self.width()
        p.translate(side/2, side/2)
        orbit.draw_agent(p, self.index, side*(.305 if self.highlight else .275), True, self.highlight)
        ink = accent(agent.agent-1)
        badge = min(11, side*.18)
        p.translate(side*.22, side*.22)
        p.setBrush(QColor("#0c1728"))
        p.setPen(QPen(ink, 1.4))
        p.drawEllipse(QPointF(), badge, badge)
        font = p.font()
        font.setBold(True)
        font.setPixelSize(max(8, round(badge*1.16)))
        p.setFont(font)
        p.setPen(Qt.white)
        p.drawText(-15, -12, 30, 24, Qt.AlignCenter, str(agent.agent))
        p.end()


class Orbit(QWidget):
    menu_requested = pyqtSignal(int, QPoint)
    clicked = pyqtSignal()
    selected = pyqtSignal(int)
    hovered = pyqtSignal(int)

    def __init__(self):
        super().__init__()
        self.center = 0
        self.sessions = []
        self.satellites = {}
        self.motion = {}
        self.speaker = None
        self.listening = False
        self.level = self.elapsed = 0.
        self.last_frame = time.perf_counter()
        self.setMinimumHeight(300)
        self.setMaximumHeight(420)
        self.setMouseTracking(True)
        self.setToolTip("Click the center to speak. Select a smaller shape to switch agents.")
        self.clock = QTimer(self)
        self.clock.setTimerType(Qt.PreciseTimer)
        self.clock.timeout.connect(self.advance)
        self.clock.start(33)

    def contextMenuEvent(self, event):
        if self.in_center(event):
            self.menu_requested.emit(self.center, event.globalPos())

    def reset_satellites(self):
        for child in self.satellites.values():
            child.hide()
            child.deleteLater()
        self.satellites.clear()
        self.motion = {s.agent: self.motion[s.agent] for s in self.sessions if s.agent in self.motion}

    def sync(self, sessions, center, speaker, listening):
        self.sessions, self.center = sessions, center
        self.speaker, self.listening = speaker, listening
        for index in list(self.satellites):
            if index == center or index >= len(sessions):
                old = self.satellites.pop(index)
                old.hide()
                old.deleteLater()
        for index, agent in enumerate(sessions):
            self.motion.setdefault(agent.agent, ((agent.agent-1)*.83 % 3, 0.))
            if index == center:
                continue
            if index not in self.satellites:
                self.satellites[index] = Satellite(self, index)
            child = self.satellites[index]
            title = f"{agent.name}  /  {agent.status}"
            if agent.parent_id:
                title += f"  /  Child of Agent {agent.parent_agent:02}"
            if index == speaker:
                title += "  /  Speaking"
            child.setAccessibleName(title)
            child.setToolTip(title + "\n" + agent.title + "\n" + (agent.folder or "Choose a folder"))
            child.setEnabled(not listening)
        self.place()
        self.update()

    @property
    def size_unit(self):
        return min(self.width(), self.height())

    def place(self):
        cx, cy = self.width()/2, self.height()/2
        count = len(self.satellites)
        r = .368*self.size_unit
        side = min(.243*self.size_unit, 1.86*r*math.sin(math.pi/max(count, 2)))
        for n, (index, child) in enumerate(sorted(self.satellites.items())):
            if not child.highlight and not child.isDown():
                a = -.73 + math.tau*n/count + .043*math.sin(.67*self.elapsed)
                depth = math.sin(a+.3)
                width = max(24, round(side*(.94 + .06*depth)))
                child.setFixedSize(width, width)
                x = cx + r*math.cos(a)
                y = cy + r*math.sin(a) + .025*r*math.sin(self.elapsed*1.4+index)
                child.move(round(x-width/2), round(y-width/2))
            child.show()
            child.update()

    def resizeEvent(self, event):
        self.place()
        super().resizeEvent(event)

    def advance(self):
        now = time.perf_counter()
        dt = min(.08, now-self.last_frame)
        self.last_frame = now
        if not self.isVisible() or self.window().isMinimized():
            return
        self.elapsed += dt
        for index, s in enumerate(self.sessions):
            phase, energy = self.motion[s.agent]
            target = 0.
            if self.listening and index == self.center:
                target = min(1., self.level*1.45)
            elif index == self.speaker:
                target = speech_meter.level()
                if target is None:  # Windows offline speech supplies no amplitude data.
                    target = .33 + .18*math.sin(self.elapsed*12)
            speed = 32 if target > energy else 8
            energy += (target-energy)*(1-math.exp(-dt*speed))
            rate = .5 if s.busy else .26
            self.motion[s.agent] = ((phase + dt*(rate+.48*energy)) % 3, energy)
        self.level *= math.exp(-dt*8)
        self.place()
        self.update()

    def draw_agent(self, p, index, radius, small=False, highlight=False):
        s = self.sessions[index]
        ink = accent(s.agent-1)
        phase, energy = self.motion[s.agent]
        t = self.elapsed + (s.agent-1)*1.4
        speaking = index == self.speaker
        listening = index == self.center and self.listening
        if s.thinking and not speaking and not listening:
            pulse = .5 + .5*math.sin(3.1*t)
            glow(p, QPointF(), radius*1.57, ink, 36+55*pulse)
            thinking_orbits(p, radius, ink, t, False)
            paint_shape(p, radius*(.77+.105*pulse), ink, phase, t, energy, small, highlight)
            thinking_orbits(p, radius, ink, t, True)
            return
        if highlight or speaking or listening or s.busy or s.unread:
            color = QColor("#ffba66") if s.requests else QColor("#6ef9ce") if listening or s.unread else ink
            if s.parent_id and not s.busy and s.outcome in ("Failed","Completed"):
                color = QColor("#ff8692" if s.outcome=="Failed" else "#6ef9ce")
            ring = radius*1.43
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(tint(color, 150 if highlight or speaking or s.requests else 75), 1.4))
            p.drawEllipse(QPointF(), ring, ring)
            if s.busy or s.unread:
                angle = 2.6*t if s.busy and not s.requests else -.85
                p.setBrush(color)
                p.setPen(Qt.NoPen)
                p.drawEllipse(QPointF(ring*math.cos(angle), ring*math.sin(angle)), 4, 4)
            if speaking or listening:
                p.setPen(QPen(color.lighter(135), 2.2, Qt.SolidLine, Qt.RoundCap))
                for j in range(16):
                    angle = math.tau*j/16
                    axis = QPointF(math.cos(angle), math.sin(angle))
                    p.drawLine(axis*ring, axis*(ring+1+radius*.22*energy*(1+math.sin(8*t+j))))
        paint_shape(p, radius, ink, phase, t, energy, small, highlight)

    def draw_family(self, p):
        center = QPointF(self.width()/2, self.height()/2)
        points = {self.sessions[self.center].id:QPointF()}
        for i,satellite in self.satellites.items():
            points[self.sessions[i].id] = QPointF(satellite.geometry().center())-center
        for child in self.sessions:
            if child.parent_id not in points:
                continue
            start,end = points[child.parent_id],points[child.id]
            ink = (QColor("#ffba66") if child.requests else QColor("#ff8692") if child.outcome=="Failed"
                   else QColor("#6ef9ce") if child.outcome=="Completed" else accent(child.agent-1))
            p.setPen(QPen(tint(ink,95 if child.busy else 52),1.35))
            p.drawLine(start,end)
            if child.busy or child.unread:
                fraction = (self.elapsed*.68+child.agent*.16)%1
                if child.requests or not child.busy:
                    fraction = 1-fraction
                pos = start+(end-start)*fraction
                glow(p,pos,10,ink,180)
                p.setBrush(ink.lighter(150))
                p.setPen(Qt.NoPen)
                p.drawEllipse(pos,2.4,2.4)

    def paintEvent(self, event):
        if not self.sessions:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.translate(self.width()/2, self.height()/2)
        r = self.size_unit*.368
        ink = accent(self.sessions[self.center].agent-1)
        glow(p, QPointF(), 1.32*r, ink, 30)
        self.draw_family(p)
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor("#2c405b"), 1))
        p.drawEllipse(QPointF(), r, r)
        p.save()
        p.rotate(-26+6*math.sin(self.elapsed*.5))
        p.setPen(QPen(tint(ink, 43), 1))
        p.drawEllipse(QPointF(), r*1.25, r*.64)
        p.restore()
        for j in range(3):
            a = .33*self.elapsed + math.tau*j/3
            point = QPointF(r*math.cos(a), r*math.sin(a))
            glow(p, point, 10, ink, 115)
            p.setBrush(ink.lighter(145))
            p.drawEllipse(point, 2, 2)
        self.draw_agent(p, self.center, self.size_unit*.203)
        p.end()

    def in_center(self, event):
        return math.hypot(event.x()-self.width()/2, event.y()-self.height()/2) < .265*self.size_unit

    def mouseMoveEvent(self, event):
        self.setCursor(Qt.PointingHandCursor if self.in_center(event) else Qt.ArrowCursor)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and self.in_center(event):
            self.clicked.emit()
