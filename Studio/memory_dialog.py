"""Manage the active chat's visible notes without sending anything to Cline."""
import sqlite3
import html
from datetime import datetime

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import (QCheckBox, QComboBox, QDialog, QHBoxLayout, QLabel, QLineEdit,
                             QListWidget, QListWidgetItem, QMessageBox, QPlainTextEdit,
                             QPushButton, QSpinBox, QVBoxLayout)

from dot_matrix import PixelListDelegate
from identity import TITLE
from memory import GLOBAL_LIMIT, SCOPES


class MemoryDialog(QDialog):
    def __init__(self, parent, query=""):
        super().__init__(parent)
        self.store, self.session = parent.memory, parent.active
        self.setWindowTitle(f"{TITLE} memory")
        self.resize(850, 565)
        box = QVBoxLayout(self)
        box.setSpacing(12)
        box.setContentsMargins(22, 20, 22, 20)
        head = QHBoxLayout()
        head.addWidget(QLabel("Memory", objectName="heading"))
        head.addWidget(QLabel(self.session.name, objectName="status"))
        head.addStretch()
        self.enabled = QCheckBox("Use memory")
        self.sharing = QCheckBox("Share project notes")
        self.sharing.setToolTip("When off, project notes stay out of requests and new learning stays with this agent.")
        self.sharing.setChecked(self.store.setting("sharing"))
        self.sharing.setEnabled(self.store.setting("enabled"))
        self.enabled.toggled.connect(self.sharing.setEnabled)
        self.sharing.toggled.connect(lambda v: self.settings(sharing=v))
        self.auto = QCheckBox("Learn from chat")
        self.auto.setToolTip("Use the local model to summarize the goal and outcome of each exchange "
                             "in one or two sentences. Also track project facts, edits and merges. "
                             "Deleting a chat clears its automatic notes.")
        self.enabled.setChecked(self.store.setting("enabled"))
        self.auto.setChecked(self.store.setting("automatic"))
        self.auto.setEnabled(self.enabled.isChecked())
        self.enabled.toggled.connect(self.auto.setEnabled)
        self.enabled.toggled.connect(lambda v: self.settings(enabled=v))
        self.auto.toggled.connect(lambda v: self.settings(automatic=v))
        head.addWidget(self.enabled)
        head.addWidget(self.sharing)
        head.addWidget(self.auto)
        box.addLayout(head)
        search = QHBoxLayout()
        self.search = QLineEdit(query)
        self.search.setPlaceholderText("Search visible memories")
        self.filter = QComboBox()
        self.filter.addItems(["All scopes", *SCOPES])
        self.pending_only = QCheckBox("Pending merge only")
        self.new = QPushButton("+ New note")
        search.addWidget(self.search,1)
        search.addWidget(self.filter)
        search.addWidget(self.pending_only)
        search.addWidget(self.new)
        box.addLayout(search)
        content = QHBoxLayout()
        self.notes = QListWidget()
        self.notes.setItemDelegate(PixelListDelegate(self.notes))
        self.notes.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.notes.setTextElideMode(Qt.ElideRight)
        content.addWidget(self.notes, 5)
        editor = QVBoxLayout()
        row = QHBoxLayout()
        self.scope = QComboBox()
        self.scope.addItems(SCOPES)
        self.pin = QCheckBox("Pin for recall")
        row.addWidget(self.scope)
        row.addStretch()
        row.addWidget(self.pin)
        editor.addLayout(row)
        self.info = QLabel(objectName="soft")
        self.info.setTextFormat(Qt.PlainText)
        self.info.setWordWrap(True)
        editor.addWidget(self.info)
        self.text = QPlainTextEdit()
        self.text.setPlaceholderText("A short preference, decision or fact. Leave out secrets.")
        editor.addWidget(self.text,1)
        actions = QHBoxLayout()
        self.remove = QPushButton("Delete", objectName="danger")
        self.save = QPushButton("Save note", objectName="accent")
        actions.addWidget(self.remove)
        actions.addStretch()
        actions.addWidget(self.save)
        editor.addLayout(actions)
        content.addLayout(editor,6)
        box.addLayout(content,1)
        self.status = QLabel(objectName="warning")
        self.status.setWordWrap(True)
        box.addWidget(self.status)
        usage = QHBoxLayout()
        self.size = QLabel(objectName="soft")
        usage.addWidget(self.size)
        compress = QPushButton("Compress now", objectName="compact")
        compress.setToolTip("Losslessly compress global notes. Runs weekly and after 20 global saves.")
        usage.addWidget(compress)
        usage.addStretch()
        usage.addWidget(QLabel("Recall budget", objectName="soft"))
        self.tokens = QSpinBox()
        self.tokens.setMinimumWidth(146)
        self.tokens.setRange(256,4096)
        self.tokens.setSuffix(" tokens")
        self.tokens.setSingleStep(128)
        self.tokens.setValue(self.store.setting("budget"))
        self.tokens.valueChanged.connect(lambda v: self.settings(budget=v))
        usage.addWidget(self.tokens)
        done = QPushButton("Close")
        done.clicked.connect(self.accept)
        usage.addWidget(done)
        box.addLayout(usage)
        for button in self.findChildren(QPushButton):
            button.setAutoDefault(False)
        compress.clicked.connect(self.compress)
        self.search.textChanged.connect(self.refresh)
        self.filter.currentIndexChanged.connect(self.refresh)
        self.pending_only.toggled.connect(self.refresh)
        self.notes.currentItemChanged.connect(self.select)
        self.scope.currentTextChanged.connect(self.describe)
        self.new.clicked.connect(self.blank)
        self.save.clicked.connect(self.save_note)
        self.remove.clicked.connect(self.delete_note)
        self.refresh()

    def settings(self, **kwargs):
        try:
            self.store.configure(**kwargs)
        except (ValueError, sqlite3.Error) as exc:
            self.status.setText(str(exc))

    def describe(self):
        self.info.setText({
            "Global":"Available to all agents across every project.",
            "Project":"Shared by agents working in the same original folder.",
            "Agent":"Private to this agent across chats. Removed with the agent."
        }[self.scope.currentText()])

    def refresh(self):
        self.notes.clear()
        scope = self.filter.currentText()
        for row in self.store.list(self.session,self.search.text()):
            if scope != "All scopes" and scope != row["scope"]:
                continue
            if self.pending_only.isChecked() and not row["dependencies"]:
                continue
            tag = row["scope"] + (" (pending merge)" if row["dependencies"] else "")
            prefix = "★ " if row["pinned"] else ""
            item = QListWidgetItem(f"{prefix}{tag}   ·   {row['text']}",self.notes)
            item.setData(Qt.UserRole,row)
            item.setToolTip("<p>"+html.escape(row["text"])+"</p>")
        self.status.setText(f"{self.notes.count()} visible notes. Automatic notes are removed with their source chat.")
        self.show_size()
        if self.notes.count():
            self.notes.setCurrentRow(0)
        else:
            self.blank()

    def show_size(self):
        self.size.setText(f"Global   {self.store.usage()/1024:.1f} / {GLOBAL_LIMIT//1024} KiB")
        last = datetime.fromtimestamp(self.store.setting("last_pack")).strftime("%b %d, %Y %H:%M")
        self.size.setToolTip(f"Last compression check on {last}. Limit applies to stored global note text.")

    def blank(self):
        self.notes.setCurrentRow(-1)
        self.select(None)
        self.text.setFocus()

    def select(self, item):
        row = item.data(Qt.UserRole) if item else None
        self.key = row["id"] if row else None
        auto = row and row["origin"] != "User"
        self.remove.setEnabled(bool(row))
        self.text.setReadOnly(bool(auto))
        self.save.setEnabled(not auto)
        self.scope.setEnabled(not auto)
        self.pin.setEnabled(not auto)
        default = self.filter.currentText()
        self.scope.setCurrentText(row["scope"] if row else default if default in SCOPES else
                                  "Project" if self.session.folder else "Agent")
        self.pin.setChecked(bool(row and row["pinned"]))
        self.text.setPlainText(row["text"] if row else "")
        self.describe()
        if auto:
            when = datetime.fromtimestamp(row["updated"]).strftime("%b %d, %Y")
            state = "Learned from your message" if row["origin"] == "Conversation" else "Learned from a reply"
            if row["dependencies"]:
                state = "Pending merge"
            self.info.setText(f"Agent {row['agent']:02}   ·   {when}   ·   {state}")

    def save_note(self):
        try:
            scope = self.scope.currentText()
            self.store.put(self.session,scope,self.text.toPlainText(),pinned=self.pin.isChecked(),key=self.key)
            self.refresh()
            self.status.setText(f"Saved to {scope.lower()} memory.")
        except (ValueError,sqlite3.Error) as exc:
            self.status.setText(str(exc))

    def delete_note(self):
        if self.key and QMessageBox.question(self, "Delete note?", "Forget this note for everyone who can see it?",
                                             QMessageBox.Yes | QMessageBox.No, QMessageBox.No) == QMessageBox.Yes:
            self.store.delete(self.key)
            self.refresh()

    def compress(self):
        self.store.maintain(force=True)
        self.show_size()
        self.status.setText("Global notes compressed. All text and pins were preserved.")
