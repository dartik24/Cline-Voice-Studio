"""Local, text-only skills. The library never holds executable files or source paths."""
from copy import deepcopy
from pathlib import Path
import re

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import (QComboBox, QDialog, QFileDialog, QHBoxLayout, QLabel, QLineEdit,
                             QListWidget, QMenu, QMessageBox, QPlainTextEdit, QPushButton, QVBoxLayout, QWidget)


MODES = {"off":"Off", "demand":"On demand", "always":"Always"}


def validate(name, description, instructions):
    if not isinstance(name,str) or len(name)>64 or not re.fullmatch("[a-z0-9]+(?:-[a-z0-9]+)*",name):
        raise ValueError("Use a name like code-review, up to 64 lowercase letters, numbers and hyphens.")
    for label,text,limit in (("Description",description,1024),("Instructions",instructions,32000)):
        if not isinstance(text,str) or not text.strip() or len(text)>limit or "\0" in text:
            raise ValueError(f"{label} for {name} must contain between 1 and {limit:,} characters.")


def read_library(data, numbers):
    """Isolate damaged entries and forget overrides for agents that no longer exist."""
    library = {}
    if isinstance(data,dict):
        for name,row in data.items():
            try:
                validate(name,row["description"],row["instructions"])
                agents = row["agents"]
                if row["default"] not in MODES or not isinstance(agents,dict):
                    continue
                library[name] = dict(description=row["description"],instructions=row["instructions"],
                                     default=row["default"],agents={str(n):agents[str(n)] for n in numbers
                                     if str(n) in agents and agents[str(n)] in MODES})
            except (KeyError,TypeError,ValueError):
                continue
    return library


def read_skill(path):
    import yaml
    path = Path(path)
    if path.is_dir():
        path = path/"SKILL.md"
    with path.open("rb") as file:
        raw = file.read(131073)
    if len(raw)>131072:
        raise ValueError("Choose a SKILL.md file under 128 KiB.")
    parts = re.split(r"^---[ \t]*\r?$",raw.decode("utf-8-sig"),maxsplit=2,flags=re.M)
    if len(parts)!=3 or parts[0].strip():
        raise ValueError("Start SKILL.md with a YAML header between --- lines, including name and description.")
    try:
        header = yaml.safe_load(parts[1])
    except (yaml.YAMLError,RecursionError) as exc:
        raise ValueError("Invalid YAML in the skill header.") from exc
    if not isinstance(header,dict):
        raise ValueError("Include a name and description in the skill header.")
    name,description,body = header.get("name"),header.get("description"),parts[2].strip()
    validate(name,description,body)
    return name," ".join(description.split()),body


def selected(library, agent):
    result = []
    for name,row in library.items():
        mode = row["agents"].get(str(agent),row["default"])
        if mode!="off":
            result.append(dict(name=name,description=row["description"],instructions=row["instructions"],mode=mode))
    return result


class SkillsDialog(QDialog):
    def __init__(self,parent,session,library):
        super().__init__(parent)
        self.setWindowTitle("Skills  /  "+session.name)
        self.resize(850,620)
        self.agent = str(session.agent)
        self.rows = [dict(name=name,**deepcopy(row)) for name,row in library.items()]
        self.loading = False
        outer = QVBoxLayout(self)
        outer.setContentsMargins(22,18,22,18)
        outer.setSpacing(12)
        header = QHBoxLayout()
        header.addWidget(QLabel("Skills",objectName="heading"))
        header.addWidget(QLabel(session.name,objectName="status"))
        header.addStretch()
        self.total = QLabel(objectName="soft")
        header.addWidget(self.total)
        outer.addLayout(header)
        help_text = QLabel("Always adds instructions to every request. On demand lets Plan and Act request a skill. "
                           "In any mode, start a message with /skill-name to use it for that turn.")
        help_text.setWordWrap(True)
        outer.addWidget(help_text)
        body = QHBoxLayout()
        body.setSpacing(18)
        outer.addLayout(body,1)
        left = QVBoxLayout()
        body.addLayout(left,2)
        self.search = QLineEdit(placeholderText="Search skills")
        self.listing = QListWidget()
        left.addWidget(self.search)
        left.addWidget(self.listing,1)
        actions = QHBoxLayout()
        left.addLayout(actions)
        create = QPushButton("+ Create")
        create.clicked.connect(self.create)
        import_button = QPushButton("Import")
        menu = QMenu(import_button)
        menu.addAction("SKILL.md file…",self.pick_file)
        menu.addAction("Skill folder…",self.pick_folder)
        import_button.setMenu(menu)
        for btn in (create,import_button):
            btn.setAutoDefault(False)
            actions.addWidget(btn)
        self.empty = QLabel("Create a skill or import SKILL.md\nfrom a file or folder.",objectName="soft")
        self.empty.setAlignment(Qt.AlignCenter)
        body.addWidget(self.empty,4)
        self.editor = QWidget(objectName="skillEditor")
        body.addWidget(self.editor,4)
        fields = QVBoxLayout(self.editor)
        fields.setContentsMargins(0,0,0,0)
        self.name = QLineEdit(placeholderText="code-review")
        self.description = QLineEdit(placeholderText="When should this skill be used?")
        self.instructions = QPlainTextEdit()
        self.instructions.setPlaceholderText("Describe the steps the agent should follow…")
        for title,widget in (("NAME",self.name),("DESCRIPTION",self.description)):
            fields.addWidget(QLabel(title,objectName="eyebrow"))
            fields.addWidget(widget)
        modes = QHBoxLayout()
        fields.addLayout(modes)
        self.global_mode,self.agent_mode = QComboBox(),QComboBox()
        self.agent_mode.addItem("Use global",None)
        for title,combo in (("ALL AGENTS",self.global_mode),("THIS AGENT",self.agent_mode)):
            column = QVBoxLayout()
            column.addWidget(QLabel(title,objectName="eyebrow"))
            for key,label in MODES.items():
                combo.addItem(label,key)
            column.addWidget(combo)
            modes.addLayout(column,1)
            combo.currentIndexChanged.connect(self.update_row)
        fields.addWidget(QLabel("INSTRUCTIONS",objectName="eyebrow"))
        fields.addWidget(self.instructions,1)
        details = QHBoxLayout()
        self.cost = QLabel(objectName="soft")
        details.addWidget(self.cost)
        details.addStretch()
        delete = QPushButton("Delete skill",objectName="danger")
        delete.setAutoDefault(False)
        delete.clicked.connect(self.remove)
        details.addWidget(delete)
        fields.addLayout(details)
        bottom = QHBoxLayout()
        outer.addLayout(bottom)
        note = QLabel("Review imported text before saving. Changes apply to future turns.",objectName="soft")
        note.setWordWrap(True)
        bottom.addWidget(note,1)
        for title,fn in (("Cancel",self.reject),("Save",self.accept)):
            btn = QPushButton(title,objectName="accent" if title=="Save" else "")
            btn.setAutoDefault(False)
            btn.clicked.connect(fn)
            bottom.addWidget(btn)
        self.search.textChanged.connect(self.refresh)
        self.listing.currentRowChanged.connect(self.display)
        for widget in (self.name,self.description,self.instructions):
            widget.textChanged.connect(self.update_row)
        self.listing.addItems([""]*len(self.rows))
        self.listing.setCurrentRow(0)
        self.display(self.listing.currentRow())
        self.refresh()

    def display(self,i):
        self.empty.setVisible(i<0)
        self.editor.setVisible(i>=0)
        if i<0:
            return
        self.loading = True
        row = self.rows[i]
        self.name.setText(row["name"])
        self.description.setText(row["description"])
        self.instructions.setPlainText(row["instructions"])
        self.global_mode.setCurrentIndex(self.global_mode.findData(row["default"]))
        self.agent_mode.setCurrentIndex(self.agent_mode.findData(row["agents"][self.agent]) if self.agent in row["agents"] else 0)
        self.loading = False
        self.refresh()

    def update_row(self):
        i = self.listing.currentRow()
        if self.loading or i<0:
            return
        row = self.rows[i]
        row.update(name=self.name.text().strip(),description=self.description.text().strip(),
                   instructions=self.instructions.toPlainText(),default=self.global_mode.currentData())
        if self.agent_mode.currentIndex():
            row["agents"][self.agent] = self.agent_mode.currentData()
        else:
            row["agents"].pop(self.agent,None)
        self.refresh()

    def refresh(self):
        query = self.search.text().strip().casefold()
        count = chars = 0
        for i,row in enumerate(self.rows):
            item = self.listing.item(i)
            mode = row["agents"].get(self.agent,row["default"])
            name = row["name"] or "Untitled"
            item.setText(name+"\n"+MODES[mode])
            item.setHidden(query not in (name+" "+row["description"]).casefold())
            if mode!="off":
                count += 1
                chars += len(name)+len(row["instructions" if mode=="always" else "description"])
            if i==self.listing.currentRow():
                self.cost.setText(f"About {(len(row['instructions'])+3)//4:,} tokens when loaded")
        self.total.setText(f"{count} enabled   /   ~{(chars+3)//4:,} tokens per request")

    def add_row(self,name,description,instructions):
        self.search.clear()
        self.rows.append(dict(name=name,description=description,instructions=instructions,
                              default="off",agents={self.agent:"demand"}))
        self.listing.addItem("")
        self.listing.setCurrentRow(len(self.rows)-1)
        self.name.setFocus()

    def create(self):
        self.add_row("","","")

    def pick_file(self):
        path,_ = QFileDialog.getOpenFileName(self,"Import skill","","Markdown (*.md)")
        if path:
            self.import_path(path)

    def pick_folder(self):
        path = QFileDialog.getExistingDirectory(self,"Choose a folder containing SKILL.md")
        if path:
            self.import_path(path)

    def import_path(self,path):
        try:
            self.add_row(*read_skill(path))
        except (OSError,ValueError,ImportError) as exc:
            QMessageBox.warning(self,"Could not import skill",str(exc))

    def remove(self):
        i = self.listing.currentRow()
        if i<0 or QMessageBox.question(self,"Delete skill?",
                "Remove this skill for every agent when you save? The original file stays on disk.",
                QMessageBox.Yes|QMessageBox.No,QMessageBox.No)!=QMessageBox.Yes:
            return
        self.listing.blockSignals(True)
        self.rows.pop(i)
        self.listing.takeItem(i)
        self.listing.blockSignals(False)
        self.display(self.listing.currentRow())
        self.refresh()

    def accept(self):
        self.library = {}
        for i,row in enumerate(self.rows):
            name = row["name"]
            try:
                validate(name,row["description"],row["instructions"])
                if name in self.library:
                    raise ValueError("Each skill needs a unique name.")
            except ValueError as exc:
                self.search.clear()
                self.listing.setCurrentRow(i)
                QMessageBox.warning(self,"Check skill",str(exc))
                return
            self.library[name] = {k:v for k,v in row.items() if k!="name"}
        super().accept()
