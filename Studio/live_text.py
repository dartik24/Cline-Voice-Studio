"""An ephemeral, animated reply at the end of the visible transcript."""
from math import sin
from time import perf_counter

from PyQt5.QtCore import Qt, QTimer
from PyQt5.QtGui import QColor, QPainter, QTextBlockFormat, QTextCharFormat, QTextCursor
from PyQt5.QtWidgets import QTextBrowser


class LiveLog(QTextBrowser):
    def __init__(self):
        super().__init__()
        self.start_pos = None
        self.pending = ""
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.advance)

    def tail(self):
        cursor = QTextCursor(self.document())
        cursor.movePosition(QTextCursor.End)
        return cursor

    def stream(self, author, color, text, *, immediate=False):
        if not text:
            return
        first = self.start_pos is None
        if first:
            bar = self.verticalScrollBar()
            follow = bar.value() >= bar.maximum()-4
            cursor = self.tail()
            self.start_pos = cursor.position()
            header = QTextBlockFormat()
            header.setTopMargin(12)
            style = QTextCharFormat()
            style.setForeground(color)
            style.setFontWeight(75)
            cursor.insertBlock(header,style)
            cursor.insertText(author)
            cursor.insertBlock(QTextBlockFormat(),QTextCharFormat())
            if follow:
                bar.setValue(bar.maximum())
        self.pending += text
        if immediate:
            self.flush()
        elif first:
            self.advance()
        elif self.timer.interval()!=22:
            self.timer.start(22)

    def advance(self):
        # Smooth bursts without building a long typing backlog. A timer also
        # repaints the caret during pauses between model tokens.
        count = max(2,(len(self.pending)+3)//4)
        self.flush(count)

    def flush(self,count=None):
        if self.start_pos is None:
            return
        if self.pending:
            bar = self.verticalScrollBar()
            follow = bar.value() >= bar.maximum()-4
            self.tail().insertText(self.pending[:count],QTextCharFormat())
            self.pending = self.pending[count:] if count else ""
            if follow:
                bar.setValue(bar.maximum())
        self.timer.start(22 if self.pending else 60)
        self.viewport().update(self.cursorRect(self.tail()).adjusted(-2,-1,10,1))

    def discard(self):
        if self.start_pos is None:
            return
        self.timer.stop()
        self.pending = ""
        cursor = self.tail()
        cursor.setPosition(self.start_pos,QTextCursor.KeepAnchor)
        cursor.removeSelectedText()
        self.start_pos = None
        self.viewport().update()

    def paintEvent(self,event):
        super().paintEvent(event)
        if self.start_pos is None:
            return
        rect = self.cursorRect(self.tail())
        tint = QColor("#83e8e7")
        tint.setAlpha(int(168+80*sin(perf_counter()*6)))
        painter = QPainter(self.viewport())
        painter.setPen(Qt.NoPen)
        painter.setBrush(tint)
        painter.drawRoundedRect(rect.left()+2,rect.top()+2,4,max(4,rect.height()-4),2,2)
        painter.end()
