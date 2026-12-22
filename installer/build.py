"""Build the Windows installer using a clean staging directory and pinned downloads."""
import argparse
import hashlib
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
from urllib.request import urlopen
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / "build/installer"
CACHE = WORK / "cache"
VERSION = "0.0.1"
PYTHON = ("https://www.python.org/ftp/python/3.11.9/python-3.11.9-embed-amd64.zip",
          "009d6bf7e3b2ddca3d784fa09f90fe54336d5b60f0e0f305c37f400bf83cfd3b")
NODE = ("https://nodejs.org/dist/v24.15.0/win-x64/node.exe",
        "3331e1ffe19874215472217c5e94f5a0c6d8e18c4ac7111d3937aa0ad5e9b4a5")
FFMPEG = ("https://github.com/GyanD/codexffmpeg/releases/download/8.0.1/ffmpeg-8.0.1-essentials_build.zip",
          "e2aaeaa0fdbc397d4794828086424d4aaa2102cef1fb6874f6ffd29c0b88b673")
INNO = ("https://github.com/jrsoftware/issrc/releases/download/is-6_5_4/innosetup-6.5.4.exe",
        "fa73bf47a4da250d185d07561c2bfda387e5e20db77e4570004cf6a133cc10b1")


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def verified(url, checksum):
    CACHE.mkdir(parents=True, exist_ok=True)
    path = CACHE / url.split("/")[-1]
    if not path.is_file() or digest(path) != checksum:
        pending = path.with_suffix(".part")
        with urlopen(url, timeout=120) as source, pending.open("wb") as out:
            shutil.copyfileobj(source, out)
        if digest(pending) != checksum:
            raise ValueError(f"Checksum failed for {path.name}")
        pending.replace(path)
    return path


def runtimes(dest):
    scripts = dest / ".venv/Scripts"
    scripts.mkdir(parents=True, exist_ok=True)
    with ZipFile(verified(*PYTHON)) as archive:
        archive.extractall(scripts)
    # Keep imports independent of global Python, the working directory and user site.
    (scripts/"python311._pth").write_text(
        "python311.zip\n.\n../Lib/site-packages\n../Lib/site-packages/win32\n"
        "../Lib/site-packages/win32/lib\n../Lib/site-packages/Pythonwin\n"
        "../../Studio\n../../Avatar\n../../scripts\nimport site\n")
    (scripts/"sitecustomize.py").write_text("import pywin32_bootstrap\n")
    # The older Qt DLLs break ONNX Runtime. Use a consistent app-local VC runtime.
    for dll in (dest/".venv/Lib/site-packages/Scripts").glob("*140*.dll"):
        shutil.copyfile(dll, scripts/dll.name)
    if not (scripts/"msvcp140.dll").is_file():
        raise RuntimeError("Missing private VC runtime")
    shutil.copyfile(verified(*NODE), scripts/"node.exe")
    with ZipFile(verified(*FFMPEG)) as archive:
        for filename, suffix in (("ffplay.exe","/bin/ffplay.exe"),("FFmpeg-LICENSE.txt","/LICENSE")):
            entry, = [n for n in archive.namelist() if n.endswith(suffix)]
            with archive.open(entry) as src, (scripts/filename).open("wb") as out:
                shutil.copyfileobj(src, out)


def sources(dest, version):
    for folder in ("Studio","Avatar","scripts"):
        (dest/folder).mkdir(exist_ok=True)
    for item in (ROOT/"Studio").iterdir():
        if (item.name in {"package.json","package-lock.json","toolbox.json"} or
                (item.suffix in {".mjs",".py",".qss",".ico",".svg"}
                 and not item.name.startswith(("test_", "mock_")))):
            shutil.copyfile(item, dest/"Studio"/item.name)
    for name in ("conversation","orb","piper_worker","segments","services","speech_meter",
                 "spoken","voice_server","whisper_model","whisper_worker"):
        shutil.copyfile(ROOT/f"Avatar/{name}.py", dest/f"Avatar/{name}.py")
    for name in ("LICENSE","requirements.lock","scripts/install_voice.py","installer/NOTICE.txt"):
        shutil.copyfile(ROOT/name, dest/("NOTICE.txt" if name.startswith("installer/") else name))
    (dest/"Studio/release.txt").write_text(version, encoding="ascii")


def dependencies(dest):
    subprocess.run([sys.executable,"-m","pip","install","--isolated","--ignore-installed",
                    "--no-compile","--disable-pip-version-check","--require-hashes","--only-binary=:all:",
                    "--target",dest/".venv/Lib/site-packages","-r",ROOT/"requirements.lock",
                    "-r",ROOT/"installer/runtime.txt"],check=True)
    subprocess.run([shutil.which("npm.cmd"),"ci","--ignore-scripts","--no-audit","--no-fund"],
                   cwd=dest/"Studio",check=True)


def compile_exe(dest, version):
    compiler = WORK/"compiler/ISCC.exe"
    if not compiler.is_file():
        subprocess.run([verified(*INNO),"/PORTABLE=1","/VERYSILENT","/SUPPRESSMSGBOXES",
                        "/NORESTART",f"/DIR={compiler.parent}"],check=True)
    out = ROOT/"dist"
    out.mkdir(exist_ok=True)
    setup = out/"LiminalStudio-Setup.exe"
    # Only replace an existing installer when the entire build has succeeded.
    with tempfile.TemporaryDirectory(dir=WORK) as pending:
        subprocess.run([compiler,"/Q",f"/DVersion={version}",f"/DPayload={dest}",f"/O{pending}",
                        ROOT/"installer/Studio.iss"],check=True)
        (Path(pending)/setup.name).replace(setup)
    print(setup, digest(setup))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--version",default=VERSION)
    parser.add_argument("--test-upgrade",action="store_true")
    args = parser.parse_args()
    version = args.version
    if not re.fullmatch(r"\d{1,4}\.\d{1,4}\.\d{1,4}", version):
        parser.error("Use a numeric version like 1.0.0")
    if sys.version_info[:2] != (3,11) or sys.maxsize < 2**32 or sys.platform != "win32":
        parser.error("Build with Windows x64 Python 3.11")
    WORK.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=WORK) as stage:
        dest = Path(stage)
        sources(dest, version)
        dependencies(dest)
        runtimes(dest)
        if args.test_upgrade:
            from test_upgrade import verify
            verify(dest, version)
        compile_exe(dest, version)
