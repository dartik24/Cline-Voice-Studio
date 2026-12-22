"""Studio's pixel lettering and reusable, monochrome agent patterns."""
from functools import lru_cache

from PyQt5.QtCore import Qt
from PyQt5.QtGui import QBrush, QColor, QFont, QFontMetrics, QIcon, QImage, QPainter, QPixmap
from PyQt5.QtWidgets import QStyledItemDelegate

INK = QColor("#211c15")
PAPER = QColor("#faf2dc")
MUTED = QColor("#473827")
RULE = QColor("#bfac86")
ACCENT = QColor("#735334")


def elide(metrics, text, width, mode=Qt.ElideRight):
    # Fixedsys lacks the single-character ellipsis used by Qt.
    if metrics.horizontalAdvance(text)<=width:
        return text
    return metrics.elidedText(text,mode,width-metrics.horizontalAdvance("..")).replace("…","...")


class PixelListDelegate(QStyledItemDelegate):
    def initStyleOption(self,option,index):
        super().initStyleOption(option,index)
        padding = 28 if option.icon.isNull() else 48
        if option.rect.width()>padding:
            option.text = elide(option.fontMetrics,option.text,option.rect.width()-padding)


def pixel_title(label, text, brand=False):
    # Render the Windows bitmap font at its native size, then double the pixels.
    font = QFont("Small Fonts" if brand else "Terminal")
    font.setPixelSize(12)
    font.setStyleStrategy(QFont.NoAntialias)
    metrics = QFontMetrics(font)
    pixels = QPixmap(metrics.horizontalAdvance(text)+2, metrics.height()+2)
    pixels.fill(Qt.transparent)
    painter = QPainter(pixels)
    painter.setFont(font)
    painter.setPen(INK)
    painter.drawText(1, metrics.ascent()+1, text)
    painter.end()
    label.setAccessibleName(text)
    label.setPixmap(pixels.scaled(min(156 if brand else 140, pixels.width()*2), pixels.height()*2,
                                  Qt.KeepAspectRatio, Qt.FastTransformation))


# Ordered thresholds for the first agent. Pattern coordinates are in screen
# pixels, so the number of dots changes with lighting as the mesh rotates.
BAYER = ((0,8,2,10),(12,4,14,6),(3,11,1,9),(15,7,13,5))
PATTERNS = 6


@lru_cache(maxsize=PATTERNS*17*2)
def pattern(index, level, small):
    size = 4 if small or index==0 else 6
    tile = QImage(size,size,QImage.Format_RGB32)
    tile.fill(PAPER)
    for y in range(size):
        for x in range(size):
            if index==0:
                threshold = (BAYER[y][x]+.5)/16
            elif index==2:
                diagonal = min((x+y)%size,(x-y)%size)
                threshold = 1-(1-(diagonal+.4)/size)**2
            else:
                stripe = {1:x+y,3:y,4:x-y,5:x}[index]
                threshold = (stripe%size+.5)/size
            if threshold<level/16:
                tile.setPixelColor(x,y,INK)
    return QBrush(tile)


def agent_icon(agent):
    pixels = QPixmap(13,13)
    painter = QPainter(pixels)
    painter.fillRect(pixels.rect(),pattern((agent-1)%PATTERNS,8,True))
    painter.setPen(INK)
    painter.drawRect(0,0,12,12)
    painter.end()
    icon = QIcon(pixels)
    icon.addPixmap(pixels,QIcon.Selected)
    return icon
