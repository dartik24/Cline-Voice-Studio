"""Ephemeral timings for the selected session. Never store prompt or audio data."""
from html import escape
from time import perf_counter

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import QWidget, QLabel, QPushButton, QVBoxLayout


class Turn:
    def __init__(self, number, mode, recording=None, model=""):
        self.number = number
        self.mode = mode
        self.model = model
        self.stats = {}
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
            self.details.setToolTip("")
            return
        values, stats = turn.values, turn.stats
        self.title = f"Performance / {turn.mode.title()}"
        if "First audio" in values:
            self.title += f" / audio {values['First audio']/1000:.2f}s"
        self.expand(self.toggle.isChecked())
        self.details.setToolTip(escape(turn.model)+"\nLatest turn, summed across its model calls. "
            "Output tokens divided by engine generation time. ~ uses the full model request time "
            "when generation timing is unavailable. Counts can include reasoning and tool calls. "
            "First text starts at the first model request. Audio starts at Send or the last voiced frame. "
            "Turn time includes tools, approvals and queue waits.")

        def duration(ms):
            if ms is None:
                return "-"
            return f"{ms/1000:.1f} s" if ms>=10000 else f"{round(ms):,} ms"

        def count(key):
            return f"{stats[key]:,}" if key in stats else "-"

        elapsed = stats.get("decodeMs") or stats.get("modelMs")
        rate = "-"
        if elapsed and stats.get("output"):
            prefix = "" if stats.get("decodeMs") else "~"
            rate = f"{prefix}{1000*stats['output']/elapsed:.1f} tok/s"
        name = turn.model if len(turn.model)<=22 else turn.model[:19]+"..."
        rows = [f'<tr bgcolor="#473827"><td colspan="2" style="color:#faf2dc">{escape(name)}</td>'
                f'<td colspan="2" align="right" style="color:#faf2dc">{rate}</td></tr>']

        def pair(left,a,right,b):
            rows.append(f'<tr><td>{left}</td><td align="right">{a}</td>'
                        f'<td style="padding-left:12px">{right}</td><td align="right">{b}</td></tr>')

        pair("Input",count("input"),"Output",count("output"))
        pair("Calls",count("calls"),"Model time",duration(stats.get("modelMs")))
        pair("Load",duration(stats.get("loadMs")),"Prompt",duration(stats.get("promptMs")))
        pair("Generate",duration(stats.get("decodeMs")),"Queue wait",duration(values.get("Queue wait",0)))
        if "End detection" in values:
            pair("End detect",duration(values["End detection"]),"Transcribe",duration(values["Transcription"]))
        pair("First text",duration(values.get("First text")),"Synthesis",duration(values.get("First synthesis")))
        pair("First audio",duration(values.get("First audio")),"Turn total",duration(values.get("Turn complete")))
        self.details.setText('<table width="100%" cellspacing="1" cellpadding="1">'+''.join(rows)+'</table>')
