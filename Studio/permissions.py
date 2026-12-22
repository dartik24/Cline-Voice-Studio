"""Explicit tool permissions for Studio. The SDK still checks every request."""
import json
from pathlib import Path
from typing import NamedTuple

from PyQt5.QtWidgets import (QCheckBox, QComboBox, QDialog, QGridLayout, QHBoxLayout,
                             QLabel, QLineEdit, QMessageBox, QPushButton, QScrollArea, QVBoxLayout, QWidget)

LIBRARY = json.loads(Path(__file__).with_name("toolbox.json").read_text(encoding="utf-8"))
EXTRA = {row[0]:row[1] for rows in LIBRARY.values() for row in rows}
KINDS = {row[0]:row[4] if len(row)>4 else "read" for rows in LIBRARY.values() for row in rows}
HOST = {key for key,value in KINDS.items() if value=="run"}
MANUAL = HOST | {key for key,value in KINDS.items() if value in ("capture","manual","restore")}
MANUAL.update(("fetch_web_content","verify_citation","citation_graph"))
ONLINE_REVIEW = {"run_commands","editor","apply_patch"} | {
    key for key,kind in KINDS.items() if kind in ("write","restore","run")}
ONLINE_NOTICE = ("This chat is protected after online research. Global commands and file changes "
                 "require approval for the rest of the chat.")
GROUPS = {group:{row[0] for row in rows} for group,rows in LIBRARY.items()}
GROUPS["Development"].update(("read_files","search_codebase","editor","apply_patch"))
GROUPS["Research"].update(("web_search","fetch_web_content","read_pdf","read_document","read_spreadsheet"))
GROUPS["Agents"].update(("delegate_tasks","load_skill"))
GROUPS["Commands"] = {"sandbox_command","run_commands"}

TOOLS = {
    "load_skill": "Load skill",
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
    **EXTRA,
}
READ_ONLY = {"load_skill", "read_files", "read_pdf", "read_document", "read_spreadsheet", "search_codebase", "web_search"}
READ_ONLY.update(key for key,value in KINDS.items() if value not in ("run","write","restore"))


def load_defaults(path):
    try:
        tools = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(tools, list):
            return {t for t in tools if isinstance(t, str) and t in TOOLS}
    except (OSError, ValueError):
        pass
    return set()


def allowed(session, defaults, settings=None, *, protected=False):
    settings = settings or {}
    available = READ_ONLY if session.mode == "plan" else TOOLS
    return {t for t in available if not ((protected or session.used_online) and t in ONLINE_REVIEW)
            and auto_approved(t,settings,session.auto_approve,defaults)}


def tool_enabled(tool,settings):
    default = "off" if tool in EXTRA or tool in ("run_commands","delegate_tasks") else "inherit"
    return not settings.get(tool,default).startswith("off")


def auto_approved(tool,settings,overrides,defaults):
    if tool in MANUAL or not tool_enabled(tool,settings):
        return False
    mode = settings.get(tool)
    auto = tool in defaults if mode in (None,"inherit") else mode == "auto"
    return overrides.get(tool,auto)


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
        self.resize(880,660)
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
        self.sections = {}
        sections = QGridLayout()
        sections.setHorizontalSpacing(22)
        sections.setVerticalSpacing(4)
        for name,tools in GROUPS.items():
            if tools.isdisjoint(catalog):
                continue
            line = QHBoxLayout()
            line.setSpacing(4)
            label = QLabel()
            line.addWidget(label,1)
            enable = QPushButton("All",objectName="section")
            disable = QPushButton("None",objectName="section")
            for button,state in ((enable,True),(disable,False)):
                action = ("Enable" if state else "Disable")+" all tools in "+name
                button.setAccessibleName(action)
                button.setToolTip(action+", including tools hidden by filters.")
                button.setAutoDefault(False)
                button.clicked.connect(lambda _,on=state,keys=tools: self.toggle_all(on,keys))
                line.addWidget(button)
            sections.addLayout(line,*divmod(len(self.sections),3))
            self.sections[name] = label,enable,disable
        layout.addLayout(sections)
        filters = QHBoxLayout()
        self.search = QLineEdit(placeholderText="Search tools")
        self.search.setClearButtonEnabled(True)
        self.category = QComboBox()
        self.category.addItems(["All categories",*GROUPS])
        filters.addWidget(self.search,1)
        filters.addWidget(self.category)
        layout.addLayout(filters)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.NoFrame)
        content = QWidget()
        scroll.setWidget(content)
        grid = QGridLayout(content)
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
            agent.setCurrentIndex({"ask":1,"auto":2}.get(settings.get(tool,"").removeprefix("off:"),0))
            chat.setCurrentIndex((None,False,True).index(session.auto_approve.get(tool)))
            if tool in MANUAL and (tool in defaults or agent.currentIndex()==2 or chat.currentIndex()==2):
                global_auto.setChecked(False)
                agent.setCurrentIndex(0)
                chat.setCurrentIndex(0)
            effective = QLabel()
            effective.setMinimumWidth(94)
            self.rows[tool] = ToolRow(check,agent,global_auto,chat,effective)
            for col, widget in enumerate((check,global_auto,agent,chat,effective)):
                grid.addWidget(widget,len(self.rows),col)
            for widget in (check,global_auto):
                widget.toggled.connect(self.refresh)
            for combo in (agent,chat):
                combo.currentIndexChanged.connect(self.refresh)
        grid.setRowStretch(len(self.rows)+1,1)
        layout.addWidget(scroll,1)
        self.search.textChanged.connect(self.filter_rows)
        self.category.currentTextChanged.connect(self.filter_rows)
        self.search_notice = QLabel(ONLINE_NOTICE,objectName="warning")
        self.search_notice.setWordWrap(True)
        layout.addWidget(self.search_notice)
        self.refresh()
        warning = QLabel("Tests and profiling require Global commands and can access Windows outside the copy. "
                         "Searches go online. Only ordinary terms up to 120 characters can be auto-approved. "
                         "Window capture always asks you to choose and share.",objectName="warning")
        warning.setWordWrap(True)
        layout.addWidget(warning)
        layout.addWidget(QLabel("Save updates pending approvals immediately. Newly enabled tools are available next turn.",objectName="soft"))
        buttons = QHBoxLayout()
        for title,action in (("Enable shown",lambda: self.toggle_all(True)),
                             ("Disable shown",lambda: self.toggle_all(False)),
                             ("Reset shown approvals",self.reset),("Cancel",self.reject),("Save",self.accept)):
            if title == "Cancel":
                buttons.addStretch()
            button = QPushButton(title,objectName="accent" if title=="Save" else "")
            button.setAutoDefault(False)
            button.clicked.connect(action)
            buttons.addWidget(button)
        layout.addLayout(buttons)

    def filter_rows(self):
        query = self.search.text().strip().casefold()
        group = GROUPS.get(self.category.currentText(),TOOLS)
        for key,row in self.rows.items():
            show = key in group and query in (TOOLS[key]+" "+key).casefold()
            for widget in row:
                widget.setVisible(show)

    def refresh(self):
        settings,overrides,defaults = self.choices()
        self.search_notice.setVisible(self.session.used_online)
        auto = 0
        for tool,row in self.rows.items():
            enabled = row.enabled.isChecked()
            row.agent.setEnabled(enabled and tool not in MANUAL)
            row.chat.setEnabled(enabled and tool not in MANUAL)
            row.global_auto.setEnabled(tool not in MANUAL)
            if tool in ONLINE_REVIEW:
                # Global and agent preferences still apply to other chats.
                row.chat.model().item(2).setEnabled(not self.session.used_online)
            if not enabled:
                text,color = "Disabled","#6c5e48"
            elif self.session.mode == "plan" and tool not in READ_ONLY:
                text,color = "Act only","#6c5e48"
            elif tool in HOST and not tool_enabled("run_commands",settings):
                text,color = "Needs global","#735334"
            elif tool in MANUAL or (tool in ONLINE_REVIEW and self.session.used_online):
                text,color = "Always ask","#735334"
            elif auto_approved(tool,settings,overrides,defaults):
                reads = tool=="sandbox_command" and self.session.used_online
                text,color = ("Auto reads" if reads else "Auto-approve"),"#211c15"
                auto += 1
            else:
                text,color = "Ask first","#735334"
            row.effective.setText(text)
            row.effective.setStyleSheet("color:"+color)
        enabled = sum(row.enabled.isChecked() for row in self.rows.values())
        self.count.setText(f"{enabled} of {len(self.rows)} enabled   /   {auto} auto-approved")
        for name,(label,enable,disable) in self.sections.items():
            tools = GROUPS[name] & self.rows.keys()
            count = sum(self.rows[key].enabled.isChecked() for key in tools)
            label.setText(f"{name}  {count}/{len(tools)}")
            enable.setEnabled(count<len(tools))
            disable.setEnabled(count>0)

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
        if not self.session.used_online and ((overrides.get(shell) is True and self.session.auto_approve.get(shell) is not True) or
                (auto_approved(shell,settings,overrides,defaults) and
                 not auto_approved(shell,self.settings,self.session.auto_approve,self.defaults))):
            scopes.append("this chat")
        if enabling or scopes:
            detail = "Each command requires approval."
            if scopes:
                detail = "Auto-approval applies to " + ", ".join(scopes) + ". "
                detail += ("This protected chat will still ask for approval." if self.session.used_online else
                           "Pending commands in this chat may run immediately.")
            title = "Auto-approve global commands?" if scopes else "Enable global commands?"
            if QMessageBox.question(self,title,
                    f"Global commands can run outside the sandbox with your Windows permissions. {detail}",
                    QMessageBox.Yes | QMessageBox.No,QMessageBox.No) != QMessageBox.Yes:
                return
        super().accept()

    def toggle_all(self, enabled, section=None):
        keys = (self.rows.keys() & section if section is not None else
                (key for key,row in self.rows.items() if not row.enabled.isHidden()))
        for key in keys:
            row = self.rows[key]
            row.enabled.blockSignals(True)
            row.enabled.setChecked(enabled)
            row.enabled.blockSignals(False)
        self.refresh()

    def reset(self):
        for row in self.rows.values():
            if row.enabled.isHidden():
                continue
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
            if row.chat.currentIndex():
                overrides[tool] = row.chat.currentIndex()==2
            mode = ("inherit","ask","auto")[row.agent.currentIndex()]
            if not row.enabled.isChecked():
                if mode != "inherit":
                    settings[tool] = "off:"+mode
                elif tool not in EXTRA:
                    settings[tool] = "off"
            elif mode != "inherit" or tool in EXTRA or tool in ("run_commands","delegate_tasks"):
                settings[tool] = mode
        return settings,overrides,defaults
