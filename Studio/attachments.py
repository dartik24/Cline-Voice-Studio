"""Prepare user-selected content locally. Only names and prepared data enter the turn."""
import json
from pathlib import Path

from PyQt5.QtCore import QBuffer, QIODevice, QProcess, Qt, QTimer
from PyQt5.QtGui import QImage, QImageReader

from engine import APP
from documents import TEXT_ATTACHMENTS


IMAGES = (".png",".jpg",".jpeg",".webp",".bmp")
DOCUMENTS = (".pdf",".docx",".pptx",".xlsx")+TEXT_ATTACHMENTS
FILTER = "Documents and images ("+" ".join("*"+ext for ext in DOCUMENTS+IMAGES)+")"
MAX_FILES = 4


def check_size(size):
    if not size.isValid() or not 0 < size.width()*size.height() <= 32_000_000:
        raise ValueError("Choose a readable image up to 32 megapixels.")


def picture(name, image):
    if not isinstance(image,QImage):
        raise ValueError("Paste an image or choose a file.")
    check_size(image.size())
    if max(image.width(),image.height())>1600:
        image = image.scaled(1600,1600,Qt.KeepAspectRatio,Qt.SmoothTransformation)
    buffer = QBuffer()
    buffer.open(QIODevice.WriteOnly)
    if not image.save(buffer,"PNG"):
        raise ValueError("Could not encode the image.")
    return dict(name=name,image="data:image/png;base64,"+bytes(buffer.data().toBase64()).decode("ascii"))


def prepare_file(parent, filename, changed):
    path = Path(filename)
    ext = path.suffix.lower()
    if ext in IMAGES:
        if not path.is_file() or path.stat().st_size>32*1024*1024:
            raise ValueError("Select an image up to 32 MiB.")
        reader = QImageReader(str(path))
        reader.setAutoTransform(True)
        check_size(reader.size())
        return picture(path.name,reader.read())
    if ext not in DOCUMENTS:
        raise ValueError("Unsupported file type. Choose a document, source file or image.")

    # Use the same isolated interpreter as the document tools. The UI may be
    # running under a separate Whisper installation without those readers.
    item = dict(name=path.name)
    proc = QProcess(parent)
    timeout = QTimer(proc)
    timeout.setSingleShot(True)
    timeout.timeout.connect(proc.kill)

    def finish():
        timeout.stop()
        try:
            item.update(json.loads(bytes(proc.readAllStandardOutput())))
        except ValueError:
            item["error"] = "Document reader unavailable or timed out. Check Setup.cmd."
        proc.deleteLater()
        changed()

    proc.finished.connect(finish)
    proc.errorOccurred.connect(lambda error: finish() if error==QProcess.FailedToStart else None)
    timeout.start(20000)
    proc.start(str(APP.parent/".venv/Scripts/python.exe"),
               ["-I","-B",str(APP/"documents.py"),"attachment",str(path),"{}"])
    return item
