"""Check, install or remove the local Cline 4.1.30 avatar controls adapter."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parent
CLINE = Path.home() / ".vscode/extensions/saoudrizwan.claude-dev-4.1.30/dist/extension.js"
ORIGINAL = "bd15e87ab163e38fdc67da495a975574e21414451a1d74762aa0c7cd836fa1ff"
FACTORY = b"function TOu(t){return{"
BEGIN = b"/* Cline Avatar controls begin */"
END = b"/* Cline Avatar controls end */"


def original(data):
    if data.count(BEGIN) == data.count(END) == 1:
        start = data.index(BEGIN)
        stop = data.index(END, start) + len(END)
        data = data[:start] + data[stop:]
    if hashlib.sha256(data).hexdigest() != ORIGINAL or data.count(FACTORY) != 1:
        raise SystemExit("Unrecognized Cline build. Left it unchanged. Use visible-panel controls.")
    return data


def adapted(clean):
    source = (ROOT / "cline_adapter.js").read_text(encoding="utf-8")
    _, separator, factory = source.partition("module.exports = ")
    if not separator or not factory.startswith("function createAvatarControls("):
        raise SystemExit("Missing avatar adapter factory.")
    # Embed a fixed copy. Cline never loads JavaScript from the mutable workspace.
    property_text = ('avatarControls:(' + factory.strip().removesuffix(";") +
                     ')(t,require("vscode").workspace,' + json.dumps(str(ROOT.parent)) + '),')
    result = clean.replace(FACTORY, FACTORY + BEGIN + property_text.encode() + END)
    if original(result) != clean:
        raise SystemExit("Adapter restoration check failed.")
    return result


def check(data):
    with tempfile.TemporaryDirectory() as temp:
        candidate = Path(temp) / "extension.js"
        candidate.write_bytes(data)
        subprocess.run(["node", "--check", str(candidate)], check=True)
        if BEGIN in data:
            # Exercise only the API factory with a simulated workspace and task.
            start = data.index(FACTORY)
            stop = data.index(b"dd();var CMu=", start)
            factory = Path(temp) / "factory.js"
            factory.write_bytes(data[start:stop] + b"\nmodule.exports = TOu;\n")
            subprocess.run(["node", str(ROOT / "tests/hidden_controls.js"), str(factory)],
                           cwd=ROOT.parent, check=True)


def replace_checked(before, after):
    if before == after:
        return
    with tempfile.NamedTemporaryFile(dir=CLINE.parent, delete=False) as out:
        path = Path(out.name)
        try:
            out.write(after)
        except OSError:
            out.close()
            path.unlink(missing_ok=True)
            raise
    try:
        if CLINE.read_bytes() != before:
            raise SystemExit("Cline changed during installation. No replacement made.")
        os.replace(path, CLINE)
        if CLINE.read_bytes() != after:
            raise SystemExit("Unexpected Cline file after installation.")
    finally:
        path.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--install", action="store_true", help="Install bridge and adapter")
    action.add_argument("--restore", action="store_true", help="Restore Cline's original extension.js")
    args = parser.parse_args()
    if not CLINE.is_file():
        raise SystemExit("Cline 4.1.30 was not found. Use the visible-panel fallback.")
    before = CLINE.read_bytes()
    clean = original(before)
    if args.restore:
        replace_checked(before, clean)
        print("Original Cline 4.1.30 verified. Reload VS Code to use the visible-panel fallback.")
        return
    target = adapted(clean)
    check(target)
    print("Verified the exact Cline build, adapter syntax and byte-for-byte restoration.")
    if args.install:
        subprocess.run([sys.executable, "-B", str(ROOT / "install_bridge.py")], check=True)
        replace_checked(before, target)
        print("Installed background controls. Reload the VS Code window when the current task is safe to interrupt.")
    else:
        print("Adapter installed." if before == target else "Checked only. No changes installed.")


if __name__ == "__main__":
    main()
