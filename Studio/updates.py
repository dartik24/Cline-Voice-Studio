"""Stable GitHub releases only. Source checkouts never invoke this module at startup."""
from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
from urllib.request import Request, urlopen

REPOSITORY = "dartik24/Cline-Voice-Studio"
NAME = "LiminalStudio-Setup.exe"
VERSION = re.compile(r"\d{1,4}\.\d{1,4}\.\d{1,4}",re.ASCII)


@dataclass(frozen=True)
class Release:
    version: str
    size: int
    digest: str


def request(url, timeout):
    response = urlopen(Request(url,headers={"User-Agent":"LiminalStudio-Updater"}),timeout=timeout)
    if not response.geturl().startswith("https://"):
        response.close()
        raise ValueError("Insecure update redirect.")
    return response


def select(payload, current):
    if not isinstance(payload,dict) or payload.get("draft") or payload.get("prerelease"):
        return None
    tag = payload.get("tag_name")
    if not isinstance(tag,str) or not tag.startswith("v") or not VERSION.fullmatch(tag[1:]):
        return None
    if not VERSION.fullmatch(current) or tuple(map(int,tag[1:].split("."))) <= tuple(map(int,current.split("."))):
        return None
    assets = payload.get("assets")
    if not isinstance(assets,list):
        return None
    for asset in assets:
        if not isinstance(asset,dict) or asset.get("name") != NAME or asset.get("state","uploaded") != "uploaded":
            continue
        size, digest = asset.get("size"), asset.get("digest")
        if (type(size) is int and 0<size<=2**31 and isinstance(digest,str)
                and re.fullmatch(r"sha256:[a-f0-9]{64}",digest)):
            return Release(tag[1:],size,digest[7:])
    return None


def latest(current):
    try:
        with request(f"https://api.github.com/repos/{REPOSITORY}/releases/latest",3) as source:
            return select(json.loads(source.read(1024*1024)),current)
    except (OSError,ValueError):
        return None


def download(release, profile, progress, cancelled=lambda:False):
    folder = profile/"updates"
    folder.mkdir(exist_ok=True)
    target = folder/NAME
    url = f"https://github.com/{REPOSITORY}/releases/download/v{release.version}/{NAME}"
    digest = sha256()
    size = 0
    pending = None
    try:
        with request(url,30) as source, NamedTemporaryFile(dir=folder,suffix=".part",delete=False) as dest:
            pending = Path(dest.name)
            while block := source.read(512*1024):
                if cancelled():
                    raise InterruptedError
                size += len(block)
                if size > release.size:
                    raise ValueError("Unexpected installer size.")
                digest.update(block)
                dest.write(block)
                progress("Downloading Liminal Studio "+release.version, int(size*100/release.size))
        if size != release.size or digest.hexdigest() != release.digest:
            raise ValueError("Update verification failed. Check the download and try again.")
        if cancelled():
            raise InterruptedError
        pending.replace(target)
        return target
    finally:
        if pending:
            pending.unlink(missing_ok=True)
