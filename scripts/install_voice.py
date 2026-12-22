"""Install the CPU Piper voice once. Speech playback never downloads files."""
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1] / "models" / "piper"
URL = "https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_US/lessac/medium/"
FILES = {
    "en_US-lessac-medium.onnx": "5efe09e69902187827af646e1a6e9d269dee769f9877d17b16b1b46eeaaf019f",
    "en_US-lessac-medium.onnx.json": "efe19c417bed055f2d69908248c6ba650fa135bc868b0e6abb3da181dab690a0",
}


def install(folder=ROOT):
    folder.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=folder) as tmp:
        for name, expected in FILES.items():
            target = folder / name
            if target.is_file() and sha256(target.read_bytes()).hexdigest() == expected:
                continue
            print("Downloading", name, flush=True)
            digest = sha256()
            pending = Path(tmp) / name
            with urlopen(URL + name, timeout=60) as source, pending.open("wb") as out:
                while chunk := source.read(256 * 1024):
                    digest.update(chunk)
                    out.write(chunk)
            if digest.hexdigest() != expected:
                raise ValueError(f"Unexpected checksum for {name}")
            pending.replace(target)
    print("Local Piper voice ready.")


if __name__ == "__main__":
    install()
