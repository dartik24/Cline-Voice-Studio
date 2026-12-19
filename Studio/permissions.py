"""Explicit tool permissions for Studio. The SDK still checks every request."""
import json
from typing import NamedTuple

from PyQt5.QtWidgets import (QCheckBox, QComboBox, QDialog, QGridLayout, QHBoxLayout,
                             QLabel, QMessageBox, QPushButton, QVBoxLayout)

TOOLS = {
    "read_files": "Read files",
    "read_pdf": "Read PDF",
    "read_document": "Read Word and slides",
    "read_spreadsheet": "Read spreadsheets",
    "search_codebase": "Search code",
    "editor": "Edit files",
    "apply_patch": "Apply patches",
    "web_search": "Search the web",
    "fetch_web_content": "Fetch web content",
    "sandbox_command": "Sandbox commands",
    "run_commands": "Global commands",
    "delegate_tasks": "Delegate tasks",
}
READ_ONLY = {"read_files", "read_pdf", "read_document", "read_spreadsheet", "search_codebase", "web_search"}


def load_defaults(path):
    try:
        tools = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(tools, list):
            return {t for t in tools if isinstance(t, str) and t in TOOLS}
    except (OSError, ValueError):
        pass
    return set()


def allowed(session, defaults, settings=None):
    settings = settings or {}
    available = READ_ONLY if session.mode == "plan" else TOOLS
    return {t for t in available if auto_approved(t,settings,session.auto_approve,defaults)}


def tool_enabled(tool,settings):
    return settings.get(tool,"off" if tool in ("run_commands","delegate_tasks") else "inherit") != "off"


def auto_approved(tool,settings,overrides,defaults):
    mode = settings.get(tool)
    auto = tool in defaults if mode in (None,"inherit") else mode == "auto"
    return tool_enabled(tool,settings) and overrides.get(tool,auto)


class ToolRow(NamedTuple):
    enabled: QCheckBox
    agent: QComboBox
    global_auto: QCheckBox
    chat: QComboBox
    effective: QLabel


class AgentTools(QDialog):
    def __init__(self, parent, session, catalog, settings, defaults):
        super().__init__(parent)
        self.setWindowTitle(session.name + " tools and approvals")
        self.setMinimumWidth(805)
        self.settings = settings
        self.defaults = defaults
        self.session = session
        self.rows = {}
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22,18,22,18)
        layout.setSpacing(11)
        header = QHBoxLayout()
        header.addWidget(QLabel("Tools and approvals", objectName="heading"))
        header.addWidget(QLabel(session.name, objectName="status"))
        header.addStretch()
        self.count = QLabel("", objectName="soft")
        header.addWidget(self.count)
        layout.addLayout(header)
        layout.addWidget(QLabel("Global and agent settings persist. Chat overrides reset when you replace the chat or close Studio."))
        grid = QGridLayout()
        grid.setHorizontalSpacing(17)
        grid.setVerticalSpacing(6)
        grid.setColumnStretch(0,1)
        for col, title in enumerate(("ENABLED", "GLOBAL AUTO", "THIS AGENT", "THIS CHAT", "IN EFFECT")):
            grid.addWidget(QLabel(title, objectName="eyebrow"),0,col)
        for tool,name in TOOLS.items():
            if tool not in catalog:
                continue
            info = catalog[tool]
            check = QCheckBox(name)
            check.setToolTip(info.get("source","Cline SDK")+" / "+info["description"])
            check.setChecked(tool_enabled(tool,settings))
            global_auto = QCheckBox("Auto")
            global_auto.setAccessibleName("Global auto-approval for "+name)
            global_auto.setToolTip("Applies to every agent that follows the global setting.")
            global_auto.setChecked(tool in defaults)
            agent = QComboBox()
            chat = QComboBox()
            for combo,scope,inherit in ((agent,"Agent","Use global"),(chat,"Chat","Use agent")):
                combo.setAccessibleName(scope+" approval for "+name)
                combo.addItems([inherit,"Ask first","Auto-approve"])
            agent.setCurrentIndex({"ask":1,"auto":2}.get(settings.get(tool),0))
            chat.setCurrentIndex((None,False,True).index(session.auto_approve.get(tool)))
            effective = QLabel()
            effective.setMinimumWidth(94)
            self.rows[tool] = ToolRow(check,agent,global_auto,chat,effective)
            for col, widget in enumerate((check,global_auto,agent,chat,effective)):
                grid.addWidget(widget,len(self.rows),col)
            for widget in (check,global_auto):
                widget.toggled.connect(self.refresh)
            for combo in (agent,chat):
                combo.currentIndexChanged.connect(self.refresh)
        layout.addLayout(grid)
        self.refresh()
        warning = QLabel("Sandbox commands stay in the working copy. Global commands can change files outside "
                         "it with your Windows permissions. Web tools can send data online.",objectName="warning")
        warning.setWordWrap(True)
        layout.addWidget(warning)
        layout.addWidget(QLabel("Save applies to pending requests in this chat immediately. Running operations can finish.",objectName="soft"))
        buttons = QHBoxLayout()
        for title,action in (("Enable all",lambda: self.toggle_all(True)),
                             ("Disable all",lambda: self.toggle_all(False)),
                             ("Reset approvals",self.reset),("Cancel",self.reject),("Save",self.accept)):
            if title == "Cancel":
                buttons.addStretch()
            button = QPushButton(title,objectName="accent" if title=="Save" else "")
            button.setAutoDefault(False)
            button.clicked.connect(action)
            buttons.addWidget(button)
        layout.addLayout(buttons)

    def refresh(self):
        settings,overrides,defaults = self.choices()
        auto = 0
        for tool,row in self.rows.items():
            enabled = row.enabled.isChecked()
            row.agent.setEnabled(enabled)
            row.chat.setEnabled(enabled)
            if not enabled:
                text,color = "Disabled","#8799b1"
            elif self.session.mode == "plan" and tool not in READ_ONLY:
                text,color = "Act only","#8799b1"
            elif auto_approved(tool,settings,overrides,defaults):
                text,color = "Auto-approve","#83e8e7"
                auto += 1
            else:
                text,color = "Ask first","#ffd498"
            row.effective.setText(text)
            row.effective.setStyleSheet("color:"+color)
        enabled = sum(row.enabled.isChecked() for row in self.rows.values())
        self.count.setText(f"{enabled} of {len(self.rows)} enabled   /   {auto} auto-approved")

    def accept(self):
        settings,overrides,defaults = self.choices()
        shell = "run_commands"
        enabling = tool_enabled(shell,settings) and not tool_enabled(shell,self.settings)
        # Check each scope independently. A chat override can hide a lasting change.
        scopes = []
        if shell in defaults and shell not in self.defaults:
            scopes.append("all enabled agents using the global default")
        if ((settings.get(shell) == "auto" and self.settings.get(shell) != "auto") or
                (auto_approved(shell,settings,{},defaults) and
                 not auto_approved(shell,self.settings,{},self.defaults))):
            scopes.append("this agent's chats using its default")
        if ((overrides.get(shell) is True and self.session.auto_approve.get(shell) is not True) or
                (auto_approved(shell,settings,overrides,defaults) and
                 not auto_approved(shell,self.settings,self.session.auto_approve,self.defaults))):
            scopes.append("this chat")
        if enabling or scopes:
            detail = ("Auto-approval applies to " + ", ".join(scopes) +
                      ". Pending commands in this chat may run immediately." if scopes else
                      "Each command requires approval.")
            title = "Auto-approve global commands?" if scopes else "Enable global commands?"
            if QMessageBox.question(self,title,
                    f"Global commands can run outside the sandbox with your Windows permissions. {detail}",
                    QMessageBox.Yes | QMessageBox.No,QMessageBox.No) != QMessageBox.Yes:
                return
        super().accept()

    def toggle_all(self, enabled):
        for row in self.rows.values():
            row.enabled.setChecked(enabled)

    def reset(self):
        for row in self.rows.values():
            row.global_auto.setChecked(False)
            row.agent.setCurrentIndex(0)
            row.chat.setCurrentIndex(0)

    def choices(self):
        settings = self.settings.copy()
        overrides = self.session.auto_approve.copy()
        defaults = self.defaults - self.rows.keys()
        for tool,row in self.rows.items():
            if row.global_auto.isChecked():
                defaults.add(tool)
            settings.pop(tool,None)
            overrides.pop(tool,None)
            if not row.enabled.isChecked():
                settings[tool] = "off"
                continue
            if row.agent.currentIndex():
                settings[tool] = "auto" if row.agent.currentIndex()==2 else "ask"
            elif tool in ("run_commands","delegate_tasks"):
                settings[tool] = "inherit"
            if row.chat.currentIndex():
                overrides[tool] = row.chat.currentIndex()==2
        return settings,overrides,defaults
