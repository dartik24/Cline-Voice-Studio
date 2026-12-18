"""Explicit tool permissions for Studio. The SDK still checks every request."""
import json

from PyQt5.QtWidgets import (QCheckBox, QComboBox, QDialog, QGridLayout, QHBoxLayout,
                             QLabel, QPushButton, QVBoxLayout)

TOOLS = {
    "read_files": "Read files",
    "search_codebase": "Search code",
    "editor": "Edit files",
    "apply_patch": "Apply patches",
    "web_search": "Search the web",
    "fetch_web_content": "Fetch web content",
    "run_commands": "Run commands",
}
READ_ONLY = {"read_files", "search_codebase", "web_search"}


def load_defaults(path):
    try:
        tools = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(tools, list):
            return {t for t in tools if isinstance(t, str) and t in TOOLS}
    except (OSError, ValueError):
        pass
    return set()


def allowed(session, defaults):
    available = READ_ONLY if session.mode == "plan" else TOOLS
    return {t for t in available if session.auto_approve.get(t, t in defaults)}


class Permissions(QDialog):
    def __init__(self, parent, session, defaults):
        super().__init__(parent)
        self.setWindowTitle("Auto-approve tools")
        self.setMinimumWidth(500)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 20)
        layout.setSpacing(12)
        layout.addWidget(QLabel("Auto-approve", objectName="heading"))
        layout.addWidget(QLabel("Global choices apply to all agents and persist across restarts.\n"
                                "Chat overrides reset when you replace this chat or close Studio."))
        grid = QGridLayout()
        grid.setHorizontalSpacing(24)
        grid.setVerticalSpacing(8)
        for col, name in enumerate(("TOOL", "GLOBAL", session.name.upper() + "   /   THIS CHAT")):
            grid.addWidget(QLabel(name, objectName="eyebrow"), 0, col)
        self.rows = {}
        for row, (tool, name) in enumerate(TOOLS.items(), 1):
            check = QCheckBox("Allow")
            check.setAccessibleName("Global " + name)
            check.setChecked(tool in defaults)
            choice = QComboBox()
            choice.setAccessibleName("This chat " + name)
            choice.addItems(["Use global", "Always ask", "Auto-approve"])
            choice.setCurrentIndex((None, False, True).index(session.auto_approve.get(tool)))
            self.rows[tool] = check, choice
            grid.addWidget(QLabel(name), row, 0)
            grid.addWidget(check, row, 1)
            grid.addWidget(choice, row, 2)
        layout.addLayout(grid)
        warning = QLabel("Commands run with your Windows permissions. Tools can access files "
                         "outside the selected folder. Web searches send the query to DuckDuckGo. Plan mode allows reads and searches.",
                         objectName="warning")
        warning.setWordWrap(True)
        layout.addWidget(warning)
        info = QLabel("Saving also approves matching requests waiting in this chat. "
                      "Requests already waiting in other chats still require review.")
        info.setWordWrap(True)
        layout.addWidget(info)
        actions = QHBoxLayout()
        reset = QPushButton("Clear these settings")
        reset.clicked.connect(self.reset)
        actions.addWidget(reset)
        actions.addStretch()
        for name, action in (("Cancel", self.reject), ("Save", self.accept)):
            b = QPushButton(name, objectName="accent" if name == "Save" else "")
            b.setAutoDefault(False)
            b.clicked.connect(action)
            actions.addWidget(b)
        layout.addLayout(actions)

    def reset(self):
        for check, choice in self.rows.values():
            check.setChecked(False)
            choice.setCurrentIndex(0)

    def choices(self):
        defaults = {t for t, (check, _) in self.rows.items() if check.isChecked()}
        overrides = {t: choice.currentIndex() == 2 for t, (_, choice) in self.rows.items()
                     if choice.currentIndex()}
        return overrides, defaults
