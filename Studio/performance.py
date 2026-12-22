"""Ephemeral timings for the selected session. Never store prompt or audio data."""
from time import perf_counter

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import QWidget, QLabel, QPushButton, QVBoxLayout


class Turn:
    def __init__(self, number, mode, recording=None):
        self.number = number
        self.mode = mode
        self.started = perf_counter()
        self.values = {}
        self.origin = self.started
        if recording:
            end, decoded = recording
            self.origin = end
            self.values["End detection"] = round((decoded-end)*1000)
            self.values["Transcription"] = round((self.started-decoded)*1000)

    def mark(self, label, start=None):
        self.values.setdefault(label,round((perf_counter()-(start or self.started))*1000))

    def playback(self, sample):
        if "synthesis" in sample:
            self.values.setdefault("First synthesis",sample["synthesis"])
        if sample.get("first_audio"):
            self.mark("First audio",self.origin)


class Performance(QWidget):
    def __init__(self):
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0,0,0,0)
        layout.setSpacing(4)
        self.toggle = QPushButton("Performance",objectName="compact")
        self.toggle.setCheckable(True)
        self.toggle.setFocusPolicy(Qt.NoFocus)
        layout.addWidget(self.toggle)
        self.details = QLabel(objectName="soft")
        self.details.setTextFormat(Qt.RichText)
        self.details.setAlignment(Qt.AlignCenter)
        self.details.setToolTip("Latest turn only. First audio estimates the first non-silent player frame "
            "since the last voiced frame or Send. First text starts at the first model request. "
            "Waits for tools and approvals count toward completion.")
        self.details.hide()
        self.title = "Performance"
        self.toggle.toggled.connect(self.expand)
        layout.addWidget(self.details)

    def expand(self,expanded):
        self.details.setVisible(expanded)
        self.toggle.setText(("[-]  " if expanded else "[+]  ")+self.title)

    def show_turn(self, turn):
        if turn is None:
            self.title = "Performance"
            self.expand(self.toggle.isChecked())
            self.details.setText("Send a message to measure this agent.")
            return
        values = turn.values
        title = f"Performance   /   {turn.mode.title()}"
        if "First audio" in values:
            title += f"   /   {values['First audio']/1000:.2f} s to audio"
        self.title = title
        self.expand(self.toggle.isChecked())
        rows = []
        for labels in (("End detection","Transcription"),("First text","First synthesis"),("First audio","Turn complete")):
            if labels[0]=="End detection" and labels[0] not in values:
                continue
            cells = []
            for name in labels:
                number = f"{values[name]:,} ms" if name in values else "—"
                cells.append(f'<td>{name}</td><td align="right" style="color:#473827">{number}</td>')
            rows.append("<tr>"+'<td width="14"></td>'.join(cells)+"</tr>")
        if "Queue wait" in values:
            rows.append(f'<tr><td>Queue wait</td><td align="right" style="color:#473827">{values["Queue wait"]:,} ms</td></tr>')
        self.details.setText('<table width="100%" cellspacing="2">'+''.join(rows)+'</table>')
