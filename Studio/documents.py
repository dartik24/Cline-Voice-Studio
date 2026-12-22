"""Extract bounded text for a Studio tool call or a user-selected attachment."""
import csv
import json
from itertools import islice
from pathlib import Path
import sys
from zipfile import ZipFile

LIMIT = 12_000
MB = 1024 * 1024
TEXT_ATTACHMENTS = (".txt",".md",".json",".csv",".tsv",".log",
                    ".html",".htm",".css",".js",".mjs",".jsx",".ts",".tsx",".py")


class DocumentError(Exception):
    pass


def interval(options, first, last, default, maximum):
    start = options.get(first,1)
    end = options.get(last,start+default-1)
    if not 1 <= start <= end or end-start >= maximum:
        raise DocumentError(f"Choose a one-based range of up to {maximum} items.")
    return start,end


def pdf(path, options, *, attachment=False):
    from pypdf import PdfReader
    start,end = (1,50) if attachment else interval(options,"start_page","end_page",3,5)
    reader = PdfReader(path)
    if reader.is_encrypted:
        raise DocumentError("This PDF is encrypted. Choose a decrypted copy.")
    total = len(reader.pages)
    if start > total:
        raise DocumentError(f"PDF has {total} pages.")
    lines = []
    length = 0
    for number in range(start,min(end,total)+1):
        text = (reader.pages[number-1].extract_text() or "").strip()
        lines.append(f"Page {number}\n"+(text or "[No embedded text. This page may require OCR.]"))
        length += len(lines[-1])
        if attachment and length>=LIMIT:
            break
    if attachment and all("\n[No embedded text." in line for line in lines):
        raise DocumentError("No embedded PDF text. Attach page images or an OCR copy.")
    return {"pages":total},lines


def paragraphs(xml):
    from defusedxml import ElementTree
    root = ElementTree.fromstring(xml)
    for paragraph in root.iter():
        if paragraph.tag.endswith("}p"):
            text = "".join(node.text or "" for node in paragraph.iter() if node.tag.endswith("}t"))
            if text.strip():
                yield text.strip()


def document(path, options):
    with ZipFile(path) as archive:
        if path.suffix.lower()==".docx":
            start,end = interval(options,"start","end",40,100)
            parts = paragraphs(archive.read("word/document.xml"))
            return {},[f"{n}. {text}" for n,text in enumerate(islice(parts,start-1,end),start)]
        start,end = interval(options,"start","end",5,15)
        # Slides keep their original archive names when the author rearranges them.
        from defusedxml import ElementTree
        deck = ElementTree.fromstring(archive.read("ppt/presentation.xml"))
        rels = ElementTree.fromstring(archive.read("ppt/_rels/presentation.xml.rels"))
        targets = {r.get("Id"):r.get("Target","") for r in rels if r.get("TargetMode") != "External"}
        slides = []
        for slide in deck.findall("./{*}sldIdLst/{*}sldId"):
            key = next(value for attr,value in slide.attrib.items() if attr.endswith("}id"))
            name = targets[key]
            slides.append(name[1:] if name.startswith("/") else "ppt/"+name)
        lines = [f"Slide {n}\n"+"\n".join(paragraphs(archive.read(name)))
                 for n,name in enumerate(slides[start-1:end],start)]
        return {"slides":len(slides)},lines


def spreadsheet(path, options):
    start,end = interval(options,"start_row","end_row",30,100)
    column = options.get("start_column",1)
    if not 1 <= column <= 16384:
        raise DocumentError("Choose a column between 1 and 16384.")

    def formatted(rows):
        return [f"Row {n}: "+json.dumps(list(row),default=str,ensure_ascii=False)
                for n,row in enumerate(rows,start)]

    if path.suffix.lower() != ".xlsx":
        with path.open(encoding="utf-8-sig",newline="") as source:
            rows = csv.reader(source,delimiter="\t" if path.suffix.lower()==".tsv" else ",")
            return {},formatted(row[column-1:column+31] for row in islice(rows,start-1,end))
    from openpyxl import load_workbook
    book = load_workbook(path,read_only=True,data_only=True,keep_links=False)
    try:
        name = options.get("sheet") or book.sheetnames[0]
        if name not in book.sheetnames:
            raise DocumentError("Choose a sheet from "+", ".join(book.sheetnames[:30]))
        sheet = book[name]
        rows = sheet.iter_rows(min_row=start,max_row=end,min_col=column,
                               max_col=min(column+31,sheet.max_column or 16384),values_only=True)
        return {"sheet":name,"sheets":book.sheetnames[:50],
                "partial":len(book.sheetnames)>1 or (sheet.max_row or end+1)>end or
                          (sheet.max_column or 33)>column+31},formatted(rows)
    finally:
        book.close()


def extract(tool, path, options):
    if not path.is_file() or path.stat().st_size > 32*MB:
        raise DocumentError("Choose a file up to 32 MiB.")
    if path.suffix.lower() in (".xlsx",".docx",".pptx"):
        with ZipFile(path) as archive:
            if len(archive.filelist)>10000 or sum(e.file_size for e in archive.filelist)>64*MB:
                raise DocumentError("Office document exceeds the extraction limit.")
    if tool=="attachment":
        ext = path.suffix.lower()
        if ext in TEXT_ATTACHMENTS:
            with path.open(encoding="utf-8-sig") as source:
                text = source.read(LIMIT+1)
            if not text.strip() or "\0" in text:
                raise DocumentError("Choose a nonempty UTF-8 text file.")
            return {"text":text[:LIMIT],"partial":len(text)>LIMIT}
        if ext==".pdf":
            info,lines = pdf(path,{},attachment=True)
            partial = info["pages"]>len(lines)
        elif ext in (".docx",".pptx"):
            info,lines = document(path,{"end":100 if ext==".docx" else 15})
            partial = info.get("slides",0)>15 or (ext==".docx" and len(lines)==100)
        elif ext==".xlsx":
            info,lines = spreadsheet(path,{"end_row":100})
            partial = info["partial"]
        else:
            raise DocumentError("Unsupported document format.")
        text = "\n".join(lines)
        if not text.strip():
            raise DocumentError("No text found in the selected document.")
        return {"text":text[:LIMIT],"partial":partial or len(text)>LIMIT}
    reader = {"read_pdf":pdf,"read_document":document,"read_spreadsheet":spreadsheet}[tool]
    info,lines = reader(path,options)
    offset = options.get("offset",0)
    text = "\n".join(lines)
    if not text or not 0 <= offset < len(text):
        raise DocumentError("No content in the selected range.")
    info["text"] = text[offset:offset+LIMIT]
    if len(text)>offset+LIMIT:
        info["next_offset"] = offset+LIMIT
    return info


if __name__ == "__main__":
    try:
        result = extract(sys.argv[1],Path(sys.argv[2]),json.loads(sys.argv[3]))
    except DocumentError as exc:
        result = {"error":str(exc)}
    except ImportError:
        result = {"error":"Reader dependencies are missing. Run Setup.cmd."}
    except Exception:
        result = {"error":"Could not read the document. Check the format and file contents."}
    print(json.dumps(result))
