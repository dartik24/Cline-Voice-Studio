"""Keep Cline's configured MCP launch path working after moving the avatar."""
from pathlib import Path
import runpy
import sys

if __name__ == "__main__":
    app = Path(__file__).resolve().parent / "Avatar"
    sys.path.insert(0, str(app))
    runpy.run_path(str(app / "voice_server.py"), run_name="__main__")
