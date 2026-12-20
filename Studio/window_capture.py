"""Native user-selected window snapshots. The helper never captures the desktop."""
import ctypes
import json
import os
from pathlib import Path
import struct
import sys
import time


def capture(handle,pid,title):
    import win32gui
    import win32process
    import win32ui
    from ctypes import wintypes
    if (not win32gui.IsWindowVisible(handle) or win32gui.IsIconic(handle)
            or win32process.GetWindowThreadProcessId(handle)[1]!=pid
            or win32gui.GetWindowText(handle)!=title):
        raise ValueError("Window changed or minimized. Choose it again.")
    left,top,right,bottom = win32gui.GetWindowRect(handle)
    width,height = right-left,bottom-top
    if min(width,height)<1 or width*height>16000000:
        raise ValueError("Choose a window up to 16 megapixels.")
    dc = win32gui.GetWindowDC(handle)
    source = win32ui.CreateDCFromHandle(dc)
    memory = source.CreateCompatibleDC()
    bitmap = win32ui.CreateBitmap()
    try:
        bitmap.CreateCompatibleBitmap(source,width,height)
        memory.SelectObject(bitmap)
        render = ctypes.windll.user32.PrintWindow
        render.argtypes = [wintypes.HWND,wintypes.HDC,wintypes.UINT]
        for flags in (2,0):
            if not render(handle,memory.GetSafeHdc(),flags):
                continue
            data = bitmap.GetBitmapBits(True)
            if len(data)!=width*height*4:
                raise ValueError("Unsupported display format.")
            if data.translate(None,b"\x00\xff") or data[0::4].strip(b"\x00") or data[1::4].strip(b"\x00") or data[2::4].strip(b"\x00"):
                return struct.pack("<II",width,height)+data
        raise OSError("Window returned a blank frame. Try windowed mode or attach a screenshot.")
    finally:
        memory.DeleteDC()
        del source
        win32gui.ReleaseDC(handle,dc)
        win32gui.DeleteObject(bitmap.GetHandle())


def helper():
    import win32gui
    import win32process
    ctypes.windll.user32.SetProcessDPIAware()
    request = json.load(sys.stdin.buffer)
    if "window" not in request:
        windows = []
        def add(handle,_):
            title = win32gui.GetWindowText(handle)
            if title and win32gui.IsWindowVisible(handle) and not win32gui.IsIconic(handle):
                pid = win32process.GetWindowThreadProcessId(handle)[1]
                if pid!=request["studio"] and win32gui.GetClassName(handle) not in ("Progman","WorkerW","Shell_TrayWnd"):
                    windows.append([handle,pid,title])
        win32gui.EnumWindows(add,None)
        print(json.dumps(windows))
        return
    for i in range(request["count"]):
        if i:
            time.sleep(.4)
        sys.stdout.buffer.write(capture(*request["window"]))
        sys.stdout.buffer.flush()


if __name__=="__main__":
    try:
        helper()
    except Exception as exc:
        print(str(exc),file=sys.stderr)
        sys.exit(1)
else:
    from PyQt5.QtCore import Qt, QRect, QProcess, QTimer
    from PyQt5.QtGui import QImage, QPixmap
    from PyQt5.QtWidgets import (QDialog, QHBoxLayout, QInputDialog, QLabel, QProgressDialog,
                                 QPushButton, QRubberBand, QVBoxLayout)


def request_frames(parent,request):
    progress = QProgressDialog("Reading selected window…" if "window" in request else "Finding windows…",
                               "Cancel",0,0,parent)
    progress.setWindowTitle("Window sharing")
    progress.setAutoClose(False)
    progress.setMinimumDuration(0)
    proc = QProcess(progress)
    proc.finished.connect(lambda *_:progress.accept())
    proc.errorOccurred.connect(lambda *_:progress.reject())
    timer = QTimer(progress)
    timer.setSingleShot(True)
    timer.timeout.connect(progress.reject)
    timer.start(12000)
    python = Path(__file__).resolve().parent.parent/".venv/Scripts/python.exe"
    proc.start(str(python),["-I","-B",str(Path(__file__).resolve())])
    proc.write(json.dumps(request).encode("ascii"))
    proc.closeWriteChannel()
    try:
        if not progress.exec_():
            proc.kill()
            proc.waitForFinished(1000)
            return b""
        if proc.exitCode()!=0:
            raise ValueError(bytes(proc.readAllStandardError()).decode(errors="replace")[:300])
        return bytes(proc.readAllStandardOutput())
    finally:
        progress.deleteLater()


if __name__!="__main__":
    class Crop(QLabel):
        def __init__(self,pixmap):
            super().__init__()
            self.setPixmap(pixmap)
            self.setFixedSize(pixmap.size())
            self.setCursor(Qt.CrossCursor)
            self.band = QRubberBand(QRubberBand.Rectangle,self)
            self.origin = None

        def mousePressEvent(self,event):
            self.origin = event.pos()
            self.band.setGeometry(QRect(self.origin,self.origin))
            self.band.show()

        def mouseMoveEvent(self,event):
            if self.origin is not None:
                self.band.setGeometry(QRect(self.origin,event.pos()).normalized().intersected(self.rect()))


def share_window(parent,s,kind):
    options = json.loads(request_frames(parent,{"studio":os.getpid()}) or b"[]")
    if not options:
        return []
    labels = [f"{i+1}. {title[:120]}  (PID {pid})" for i,(_,pid,title) in enumerate(options)]
    selection,ok = QInputDialog.getItem(parent,"Choose a window",f"Share with {s.name} using {s.model}",
                                        labels,0,False)
    if not ok:
        return []
    count = 3 if kind=="capture_sequence" else 1
    raw = request_frames(parent,{"window":options[labels.index(selection)],"count":count})
    if not raw:
        return []
    dialog = QDialog(parent)
    dialog.setWindowTitle("Review before sharing")
    layout = QVBoxLayout(dialog)
    crop = kind=="capture_region"
    message = "Drag a rectangle to share only that area." if crop else "Check every frame for private information."
    layout.addWidget(QLabel(message))
    info = QLabel()
    info.setTextFormat(Qt.PlainText)
    info.setText(f"{s.name}   /   {s.model}   /   "+("Vision input" if s.vision else "Pixel comparison only"))
    layout.addWidget(info)
    row = QHBoxLayout()
    layout.addLayout(row)
    images = []
    offset = 0
    for _ in range(count):
        w,h = struct.unpack_from("<II",raw,offset)
        offset+=8
        image = QImage(raw[offset:offset+w*h*4],w,h,QImage.Format_RGB32).copy()
        offset+=w*h*4
        images.append(image)
        preview = QPixmap.fromImage(image).scaled(840//count,430,Qt.KeepAspectRatio,Qt.SmoothTransformation)
        if crop:
            view = Crop(preview)
        else:
            view = QLabel()
            view.setPixmap(preview)
        row.addWidget(view)
    buttons = QHBoxLayout()
    buttons.addStretch()
    cancel = QPushButton("Cancel")
    cancel.clicked.connect(dialog.reject)
    cancel.setDefault(True)
    buttons.addWidget(cancel)
    share = QPushButton("Share selection" if crop else "Share",objectName="accent")
    share.clicked.connect(dialog.accept)
    buttons.addWidget(share)
    layout.addLayout(buttons)
    try:
        if not dialog.exec_():
            return []
        if crop:
            r = view.band.geometry()
            if not view.band.isVisibleTo(dialog) or min(r.width(),r.height())<3:
                raise ValueError("Select an area before sharing.")
            x,y = w/view.width(),h/view.height()
            return [image.copy(int(r.x()*x),int(r.y()*y),int(r.width()*x),int(r.height()*y))]
        return images
    finally:
        dialog.deleteLater()
