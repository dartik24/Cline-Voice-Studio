"""Use the same pinned, verified small.en snapshot during setup and offline transcription."""
from hashlib import file_digest
from pathlib import Path

REPO = "Systran/faster-whisper-small.en"
REVISION = "d1d751a5f8271d482d14ca55d9e2deeebbae577f"
HASHES = {
    "config.json": "666a9605530ac1f61fa8177f3702b4dacec9966749e42610839fcc32661d5fae",
    "model.bin": "62b2a45b05ee59acb4a5341b33ee35e041395d378d418a18acfe4c9e768ee37a",
    "tokenizer.json": "929c5252409436dce1b38a75d1abbcb5e132d170d8e324e4e04ed915fa2d22df",
    "vocabulary.txt": "ff77588746d3a2595d32ab5b69ffd7b95ce2441ac57533cb66fc3eb575a115cf",
}


def verified_model(*, install=False):
    from huggingface_hub import hf_hub_download
    for name, expected in HASHES.items():
        for refresh in (False, True):
            path = Path(hf_hub_download(REPO, name, revision=REVISION,
                                        local_files_only=not install, force_download=refresh))
            with path.open("rb") as stream:
                if file_digest(stream, "sha256").hexdigest() == expected:
                    break
            if not install or refresh:
                raise ValueError(f"Whisper small.en checksum failed for {name}. Run Setup.cmd.")
    return str(path.parent)


if __name__ == "__main__":
    verified_model(install=True)
    print("Verified Whisper small.en.")
