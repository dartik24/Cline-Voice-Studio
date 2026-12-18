"""Install a plain, local Python wheel as source files without importing any of it."""
from pathlib import Path
import re
import shutil
import stat
import sys
from zipfile import ZipFile


LIMIT = 64 * 1024 * 1024


def safe_parts(name):
    parts = name.split("/")
    for part in parts:
        if (not re.fullmatch(r"[\w.+-]+", part) or part.endswith(".")
                or re.match(r"(?i)^(?:con|prn|aux|nul|com\d|lpt\d)(?:\.|$)", part)):
            raise ValueError("Unsupported wheel path")
    return parts


def check_path(root, parts):
    path = root
    for part in parts:
        path = path / part
        try:
            info = path.lstat()
        except FileNotFoundError:
            continue
        if (stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
                or (stat.S_ISREG(info.st_mode) and info.st_nlink != 1)):
            raise ValueError("Linked paths are unavailable")
    return path


def install(root, name):
    if not root.is_absolute() or root.resolve(strict=True) != root:
        raise ValueError("Invalid sandbox")
    source = check_path(root, safe_parts(name.replace("\\", "/")))
    if not source.name.endswith("-none-any.whl") or source.stat().st_size > LIMIT:
        raise ValueError("Expected a small pure Python wheel")
    with ZipFile(source) as wheel:
        entries = wheel.infolist()
        if len(entries) > 4096 or sum(item.file_size for item in entries) > LIMIT:
            raise ValueError("Wheel is too large")
        metadata = [item for item in entries if item.filename.endswith(".dist-info/WHEEL")]
        if len(metadata) != 1 or b"root-is-purelib: true" not in wheel.read(metadata[0]).lower().splitlines():
            raise ValueError("Expected a pure Python wheel")
        files = {}
        for item in entries:
            if item.is_dir():
                continue
            parts = safe_parts(item.filename)
            if (parts[0].lower().endswith(".data") or stat.S_ISLNK(item.external_attr >> 16)
                    or parts[-1].lower().endswith((".pth",".pyd",".dll",".exe",".so"))):
                raise ValueError("Unsupported wheel content")
            dst = check_path(root, ["vendor", *parts])
            if dst in files or dst.exists():
                raise ValueError("Package file already exists")
            files[dst] = item
        created = []
        try:
            for dst, item in files.items():
                dst.parent.mkdir(parents=True, exist_ok=True)
                with wheel.open(item) as src, dst.open("xb") as output:
                    created.append(dst)
                    shutil.copyfileobj(src, output)
        except Exception:
            for path in created:
                path.unlink(missing_ok=True)
            raise


if __name__ == "__main__":
    install(Path(sys.argv[1]), sys.argv[2])
