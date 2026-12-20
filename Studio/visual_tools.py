"""Local analysis of bounded images, timing-independent geometry and PNG previews."""
import json
import math
import os
from pathlib import Path
import subprocess

import numpy as np
from PyQt5.QtCore import Qt, QBuffer, QIODevice
from PyQt5.QtGui import QColor, QGuiApplication, QImage, QImageReader, QPainter, QPen

IMAGES = {".png",".jpg",".jpeg",".bmp",".webp"}

# Static WinRT bridge. The helper receives only re-encoded pixels on stdin.
WINDOWS_OCR = r"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$asTask = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.IsGenericMethod -and $_.GetParameters().Length -eq 1 -and
    $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation' + [char]96 + '1'
} | Select-Object -First 1
function Wait-StudioResult($operation, $type) {
    $task = $asTask.MakeGenericMethod($type).Invoke($null,@($operation))
    return $task.GetAwaiter().GetResult()
}
$engine = [Windows.Media.Ocr.OcrEngine,Windows.Foundation,ContentType=WindowsRuntime]::TryCreateFromUserProfileLanguages()
if ($null -eq $engine) { throw 'No Windows OCR language installed.' }
$data = [System.IO.MemoryStream]::new()
[Console]::OpenStandardInput().CopyTo($data)
$data.Position = 0
$stream = [System.IO.WindowsRuntimeStreamExtensions]::AsRandomAccessStream($data)
$decoderType = [Windows.Graphics.Imaging.BitmapDecoder,Windows.Graphics,ContentType=WindowsRuntime]
$decoder = Wait-StudioResult ($decoderType::CreateAsync($stream)) $decoderType
$bitmap = Wait-StudioResult ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap,Windows.Graphics,ContentType=WindowsRuntime])
$result = Wait-StudioResult ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult,Windows.Foundation,ContentType=WindowsRuntime])
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
[Console]::Write($result.Text)
"""


def ocr(path):
    image = read_image(path)
    if max(image.width(),image.height())>2500:
        image = image.scaled(2500,2500,Qt.KeepAspectRatio,Qt.SmoothTransformation)
    buffer = QBuffer()
    buffer.open(QIODevice.WriteOnly)
    image.save(buffer,"PNG")
    shell = Path(os.environ["SystemRoot"])/"System32/WindowsPowerShell/v1.0/powershell.exe"
    proc = subprocess.run([str(shell),"-NoProfile","-NonInteractive","-Command",WINDOWS_OCR],
                          input=bytes(buffer.data()),capture_output=True,timeout=18,creationflags=subprocess.CREATE_NO_WINDOW)
    if proc.returncode==0:
        return {"text":proc.stdout.decode("utf-8-sig",errors="replace")[:9000],"engine":"Windows OCR"}
    exe = Path(os.environ["ProgramFiles"])/"Tesseract-OCR/tesseract.exe"
    if not exe.is_file():
        raise ValueError("Windows OCR unavailable. Check the Windows language pack or install Tesseract.")
    raw = subprocess.check_output([str(exe),"stdin","stdout"],input=bytes(buffer.data()),
                                  timeout=15,creationflags=subprocess.CREATE_NO_WINDOW)
    return {"text":raw.decode("utf8",errors="replace")[:9000],"engine":"Tesseract"}


def read_image(path):
    if path.suffix.lower() not in IMAGES or path.stat().st_size>32*1024*1024:
        raise ValueError("Choose a PNG, JPEG, WebP or BMP up to 32 MiB.")
    reader = QImageReader(str(path))
    size = reader.size()
    if not size.isValid() or not 0<size.width()*size.height()<=16000000:
        raise ValueError("Image unreadable or larger than 16 megapixels.")
    image = reader.read()
    if image.isNull():
        raise ValueError(reader.errorString())
    return image


def pixels(image):
    rgba = image.convertToFormat(QImage.Format_RGBA8888)
    return np.frombuffer(rgba.constBits().asstring(rgba.sizeInBytes()),dtype=np.uint8).reshape(rgba.height(),rgba.width(),4)


def compare(first,second):
    if first.size()!=second.size():
        return {"size_changed":True,"before":[first.width(),first.height()],"after":[second.width(),second.height()]}
    diff = np.any(pixels(first)!=pixels(second),axis=2)
    changed = int(diff.sum())
    result = {"size_changed":False,"changed_pixels":changed,"percent":round(100*changed/diff.size,3)}
    if changed:
        y = np.flatnonzero(diff.any(axis=1))
        x = np.flatnonzero(diff.any(axis=0))
        result["bounds_xyxy"] = [int(x[0]),int(y[0]),int(x[-1]),int(y[-1])]
    return result


def save(image,path):
    if not path or path.suffix.lower()!=".png":
        raise ValueError("Specify a new PNG output.")
    buffer = QBuffer()
    buffer.open(QIODevice.WriteOnly)
    if not image.save(buffer,"PNG"):
        raise ValueError("PNG export failed.")
    with path.open("xb") as file:
        file.write(bytes(buffer.data()))
    return {"output":path.name,"width":image.width(),"height":image.height()}


def overlap(a,b):
    x,y,w,h = a
    u,v,m,n = b
    if min(w,h,m,n)<=0:
        raise ValueError("Rectangle dimensions must be positive.")
    return max(0,min(x+w,u+m)-max(x,u))*max(0,min(y+h,v+n)-max(y,v))


def geometry(name,path):
    if path.stat().st_size>8*1024*1024:
        raise ValueError("Choose a geometry file up to 8 MiB.")
    if name=="analyze_layout":
        data = json.loads(path.read_text(encoding="utf8"))
        elements = data["elements"]
        if len(elements)>500:
            raise ValueError("Limit the layout to 500 elements.")
        boxes = [[float(row[key]) for key in ("x","y","width","height")] for row in elements]
        screen = [0,0,data["width"],data["height"]]
        return {"clipped":[i for i,a in enumerate(boxes) if overlap(a,screen)<a[2]*a[3]],
                "overlaps":[[j,i] for i,a in enumerate(boxes) for j,b in enumerate(boxes[:i]) if overlap(a,b)][:100]}
    if path.suffix.lower()!=".obj":
        raise ValueError("Select an OBJ model.")
    faces = vertices = 0
    low,high = [math.inf]*3,[-math.inf]*3
    with path.open(encoding="utf8",errors="replace") as stream:
        for raw in stream:
            row = raw.strip().split()
            if row[:1]==["v"] and len(row)>=4:
                vertices+=1
                for i,n in enumerate(map(float,row[1:4])):
                    low[i],high[i] = min(low[i],n),max(high[i],n)
            if row[:1]==["f"]:
                faces+=1
    return {"vertices":vertices,"faces":faces,"bounds":[low,high] if vertices else None}


def visual(name,args,path,other,files,target):
    if name=="collision_test":
        area = overlap(args["a"],args["b"])
        return {"collision":bool(area),"intersection_area":area}
    if name in ("inspect_3d_model","analyze_layout"):
        return geometry(name,path)
    if name=="compare_screenshots":
        return compare(read_image(path),read_image(other))
    if name=="inspect_image":
        rgba = pixels(read_image(path))
        return {"width":rgba.shape[1],"height":rgba.shape[0],"mean_rgba":rgba.mean(axis=(0,1)).round(2).tolist(),
                "transparent_pixels":int((rgba[:,:,3]<255).sum())}
    if name=="ocr_image":
        return ocr(path)
    if name=="sprite_sheet":
        cols = min(args.get("columns",math.ceil(math.sqrt(len(files)))),len(files))
        rows = math.ceil(len(files)/cols)
        width = height = 0
        for file in files:
            image = read_image(file)
            width,height = max(width,image.width()),max(height,image.height())
        if width*height*rows*cols>16000000:
            raise ValueError("Sprite sheet exceeds 16 megapixels.")
        sheet = QImage(width*cols,height*rows,QImage.Format_ARGB32)
        sheet.fill(Qt.transparent)
        painter = QPainter(sheet)
        try:
            for i,file in enumerate(files):
                painter.drawImage(i%cols*width,i//cols*height,read_image(file))
        finally:
            painter.end()
        return save(sheet,target)
    if name=="generate_preview" and path.suffix.lower() in IMAGES:
        image = read_image(path).scaled(960,640,Qt.KeepAspectRatio,Qt.SmoothTransformation)
        return save(image,target)
    app = QGuiApplication.instance() or QGuiApplication(["Preview","-platform","offscreen"])
    image = QImage(960,560,QImage.Format_RGB32)
    image.fill(QColor("#111b2c"))
    painter = QPainter(image)
    try:
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(QColor("#dfedff"))
        if name=="plot_data":
            values = args["values"]
            low,high = min(values),max(values)
            painter.drawText(20,28,"Range   "+str(low)+"   to   "+str(high)+"     /     "+str(len(values))+" samples")
            painter.drawRect(40,55,880,450)
            painter.setPen(QPen(QColor("#65e3dd"),3))
            last = None
            for i,v in enumerate(values):
                point = (42+round(876*i/max(1,len(values)-1)),503-round(446*(v-low)/(high-low or 1)))
                if last:
                    painter.drawLine(*last,*point)
                else:
                    painter.drawPoint(*point)
                last = point
        else:
            with path.open("rb") as f:
                content = f.read(5000).decode("utf8")
            painter.drawText(24,24,912,512,Qt.AlignLeft|Qt.TextWordWrap,content)
    finally:
        painter.end()
    return save(image,target)
