"""Shared 3D shape for the central agent and every smaller agent."""
import math

from PyQt5.QtCore import QPointF, Qt
from PyQt5.QtGui import QPainter, QPen, QPolygon, QRadialGradient

from dot_matrix import INK, PAPER, PATTERNS, pattern
from orb import tint


def glow(p, point, radius, color, alpha):
    field = QRadialGradient(point, radius)
    field.setColorAt(0, tint(color, alpha))
    field.setColorAt(.48, tint(color, alpha*.32))
    field.setColorAt(1, tint(color, 0))
    p.setBrush(field)
    p.setPen(Qt.NoPen)
    p.drawEllipse(point, radius, radius)


def profile(sides):
    """Corresponding points around a circle, triangle or square."""
    step = 24 // sides
    start = 3 if sides == 4 else 0
    directions = [(math.sin(i*math.tau/24), -math.cos(i*math.tau/24)) for i in range(24)]
    result = []
    for i in range(24):
        part = (i-start) % step
        a, b = directions[i-part], directions[(i-part+step) % 24]
        x, y = (v + (w-v)*part/step for v, w in zip(a, b))
        result.append((x, y))
    return result


CIRCLE, TRIANGLE, SQUARE = map(profile, (24, 3, 4))
# Each latitude has a width and depth for the sphere, triangular gem and cube.
RINGS = [(1, 0, 1, 0, 1, 0), (.95, .31, .97, .19, .99, .35),
         (.81, .59, .89, .34, .95, .53), (.59, .81, .72, .43, .83, .63),
         (.31, .95, .39, .50, .47, .68), (0, 1, 0, .54, 0, .70)]


def project(phase, t, energy, small):
    stage = int(phase) % 3
    k = max(0, (phase % 1 - .2)/.8)
    k = k*k*(3-2*k)
    weights = [0., 0., 0.]
    weights[stage], weights[(stage+1) % 3] = 1-k, k
    sphere, tri, cube = weights
    # Rotate around all three axes before applying perspective.
    yaw = .37*math.cos(t*.81) + .15
    pitch = .30*math.sin(t*.64) - .17
    roll = .17*math.sin(t*.72) + .26*math.sin(t*.31)
    cy, sy = math.cos(yaw), math.sin(yaw)
    cx, sx = math.cos(pitch), math.sin(pitch)
    cz, sz = math.cos(roll), math.sin(roll)
    perimeter, lights = [], []
    for i in range(24):
        a, b, c = CIRCLE[i], TRIANGLE[i], SQUARE[i]
        weight = (tri if i % 8 == 0 else 0) + (cube+sphere if i % 6 == 3 else 0)
        pop = weight*energy*(.65 + .35*math.sin(6*t+i*math.tau/24))
        if pop > .02:
            lights.append((i, pop))
        x = sphere*a[0] + tri*1.19*b[0] + cube*1.07*c[0]
        y = sphere*a[1] + tri*(1.19*b[1]+.14) + cube*1.07*c[1]
        perimeter.append((x*(1+.18*pop), y*(1+.18*pop)))
    vertices = []
    rings = (-5,-3,-1,0,1,3,5) if small else range(-5,6)
    for j in rings:
        rw, rz, tw, tz, cw, depth = RINGS[abs(j)]
        w = sphere*rw + tri*tw + cube*cw
        z = math.copysign(sphere*rz + tri*tz + cube*depth, j)
        for u, v in perimeter:
            x, y, d = u*w*cy + z*sy, v*w, z*cy-u*w*sy
            y, d = y*cx-d*sx, d*cx+y*sx
            x, y = x*cz-y*sz, y*cz+x*sz
            scale = 5/(5-d)
            vertices.append((x, y, d, QPointF(x*scale, y*scale)))
    return vertices, [(vertices[len(rings)//2*24+i][3], v) for i, v in lights]


def paint_shape(p, radius, agent, phase, t, energy, small=False, highlight=False):
    """Light the projected facets with a screen of dots or lines tied to the agent."""
    p.save()
    p.setRenderHint(QPainter.Antialiasing,False)
    radius *= 1 + .018*math.sin(2*t) + .036*energy
    vertices, lights = project(phase, t, energy, small)
    points = [(v[3]*radius).toPoint() for v in vertices]
    style = (agent-1)%PATTERNS
    edges = set()
    faces = []
    for i in range(len(vertices)-24):
        j = i+1 if i % 24 < 23 else i-23
        a, b, c, d = vertices[i], vertices[j], vertices[j+24], vertices[i+24]
        # Opposite diagonals give a stable normal even at a collapsed polar ring.
        dx, dy, dz = c[0]-a[0], c[1]-a[1], c[2]-a[2]
        ex, ey, ez = d[0]-b[0], d[1]-b[1], d[2]-b[2]
        x, y, z = dy*ez-dz*ey, dz*ex-dx*ez, dx*ey-dy*ex
        facing = (5-a[2])*z - a[0]*x - a[1]*y
        if facing <= 0:
            continue
        length = math.sqrt(x*x+y*y+z*z)
        x, y, z = x/length, y/length, z/length
        rim = (1-min(1, facing/(5*length)))**2
        diffuse = max(0, -.58*x-.62*y+.525*z)
        shine = max(0, -.39*x-.41*y+.823*z)**22
        bounce = max(0, .56*x+.70*y+.38*z)**6
        density = .98-.78*diffuse-.37*shine-.22*bounce-.31*rim
        level = max(0,min(16,round(density*16)))
        polygon = QPolygon([points[i],points[j],points[j+24],points[i+24]])
        faces.append((a[2]+c[2],level,polygon))
        edges.symmetric_difference_update(((i,j), (i,i+24), (j,j+24), (i+24,j+24)))

    for _, level, polygon in sorted(faces,key=lambda face: face[0]):
        brush = pattern(style,level,small)
        p.setPen(QPen(brush,1))
        p.setBrush(brush)
        p.drawPolygon(polygon)
    p.setBrush(Qt.NoBrush)
    p.setPen(QPen(INK,2 if highlight or not small else 1))
    for i,j in edges:
        p.drawLine(points[i],points[j])
    for point,strength in lights:
        if strength<.14:
            continue
        tip = (point*radius).toPoint()
        span = max(2,round(strength*radius*.15))
        for offset,color in ((1,INK),(0,PAPER)):
            half = span+offset
            p.fillRect(tip.x()-half,tip.y()-1-offset,2*half+1,3+2*offset,color)
            p.fillRect(tip.x()-1-offset,tip.y()-half,3+2*offset,2*half+1,color)
    p.restore()
