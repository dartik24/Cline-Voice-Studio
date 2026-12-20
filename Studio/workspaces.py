"""Review agent edits and remove only Studio-owned conversation copies."""
import json
import os
import re
import shutil
import stat

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import (QDialog, QHBoxLayout, QLabel, QListWidget,
                             QListWidgetItem, QPushButton, QVBoxLayout)

from engine import write_json


def _check_directory(path):
    if os.path.lexists(path):
        info = path.lstat()
        if (not stat.S_ISDIR(info.st_mode) or info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT
                or path.resolve() != path.absolute()):
            raise OSError(f"Refusing to remove a linked or invalid folder. Check {path}")


def _cleanup(data, sid, keep):
    """Remove transient copies only after the SDK has stopped using them."""
    if not re.fullmatch(r"[a-f0-9]{32}", sid):
        raise OSError("Invalid sandbox identifier.")
    root, records = data/"sandboxes", data/"sandbox-state"
    _check_directory(root)
    _check_directory(records)
    paths = [records/sid, *root.glob(".preparing-"+sid+"-*")]
    _check_directory(root/sid)
    if not keep:
        paths.append(root/sid)
    for path in paths:
        _check_directory(path)
    for path in paths:
        if path.exists():
            shutil.rmtree(path)
    if not keep or not (root/sid).is_dir():
        (records/(sid+".json")).unlink(missing_ok=True)


def discard(data, sid):
    _cleanup(data, sid, keep=False)


def keep_copy(data, sid):
    """Keep the working files and merge baseline, but release temporary checkpoints."""
    _cleanup(data, sid, keep=True)
    if (data/"sandboxes"/sid).is_dir():
        # Shutdown can land between the worker's final rename and the ready event.
        _mark_copy(data, sid, True)


def forget_copy(data, sid):
    """Keep history order and Cline context while allowing a fresh copy next time."""
    _mark_copy(data, sid, False)


def _mark_copy(data, sid, present):
    path = data/"history"/(sid+".json")
    if path.is_file():
        info = path.stat()
        record = json.loads(path.read_text(encoding="utf-8"))
        if bool(record.get("sandboxed")) != present:
            record["sandboxed"] = present
            write_json(path, record)
            os.utime(path, ns=(info.st_atime_ns, info.st_mtime_ns))


class MergeReview(QDialog):
    def __init__(self, parent, session, result):
        super().__init__(parent)
        self.setWindowTitle("Review sandbox changes")
        self.resize(650, 460)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 20)
        layout.setSpacing(12)
        layout.addWidget(QLabel(f"{session.name}   /   Merge changes", objectName="heading"))
        target = f"Agent {session.parent_agent:02} sandbox" if session.parent_id else "Original folder"
        destination = QLabel(target+"  /  "+result["source"])
        destination.setTextFormat(Qt.PlainText)
        destination.setWordWrap(True)
        destination.setTextInteractionFlags(Qt.TextSelectableByMouse)
        layout.addWidget(destination)
        self.files = QListWidget()
        self.files.setAccessibleName("Files to merge")
        layout.addWidget(self.files)
        for change in result["files"]:
            kind = change["kind"]
            item = QListWidgetItem(f"{kind:10}   {change['path']}", self.files)
            item.setData(Qt.UserRole, change["path"])
            if kind == "Conflict":
                item.setFlags(Qt.NoItemFlags)
            else:
                item.setFlags(Qt.ItemIsEnabled | Qt.ItemIsUserCheckable)
                item.setCheckState(Qt.Unchecked if kind == "Delete" else Qt.Checked)
        note = QLabel("Selected files will change in the destination above. Check a deletion to include it. "
                      "Conflicts are blocked. Compare those files manually before ending the task.",
                      objectName="warning")
        note.setWordWrap(True)
        layout.addWidget(note)
        buttons = QHBoxLayout()
        buttons.addStretch()
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        buttons.addWidget(cancel)
        self.apply = QPushButton(objectName="accent")
        self.apply.clicked.connect(self.accept)
        buttons.addWidget(self.apply)
        layout.addLayout(buttons)
        self.files.itemChanged.connect(self.refresh)
        self.refresh()

    def selected(self):
        return [self.files.item(i).data(Qt.UserRole) for i in range(self.files.count())
                if self.files.item(i).checkState() == Qt.Checked]

    def refresh(self):
        count = len(self.selected())
        self.apply.setText(f"Merge selected ({count})")
        self.apply.setEnabled(bool(count))
