"""Share the Windows app identity and a versioned icon with the Studio shortcut."""
import ctypes
import hashlib
import os
from pathlib import Path
from tempfile import TemporaryDirectory

TITLE = "Liminal Studio"
APP_ID = "LiminalStudio.Desktop"
ICON = Path(__file__).with_name("studio.ico")


def data_directory():
    """Keep existing profiles in place because sandboxes store absolute paths."""
    root = Path(os.environ["LOCALAPPDATA"])
    current = root / "LiminalStudio"
    previous = root / "ClineVoiceStudio"
    return previous if not current.exists() and previous.is_dir() else current


def shell_icon(data):
    """Give Explorer a fresh cache key when the icon changes, even after an upgrade."""
    artwork = ICON.read_bytes()
    version = hashlib.sha256(artwork).hexdigest()[:16]
    target = data / "icons" / f"studio-{version}.ico"
    if not target.exists() or target.read_bytes() != artwork:
        target.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=target.parent) as temp:
            pending = Path(temp) / target.name
            pending.write_bytes(artwork)
            pending.replace(target)
    return target


def set_taskbar_identity():
    # Windows otherwise groups pythonw applications under the interpreter.
    set_id = ctypes.OleDLL("shell32").SetCurrentProcessExplicitAppUserModelID
    set_id.argtypes = [ctypes.c_wchar_p]
    set_id(APP_ID)


def tag_shortcut(path):
    # The installer runs in the voice environment, which supplies pywin32.
    from win32com.client import Dispatch
    from win32com.propsys import propsys, pscon
    from win32com.shell import shell, shellcon

    icon = shell_icon(data_directory())
    link = Dispatch("WScript.Shell").CreateShortcut(str(path))
    link.IconLocation = f"{icon},0"
    link.Save()
    store = propsys.SHGetPropertyStoreFromParsingName(str(path), None, 2)  # GPS_READWRITE
    store.SetValue(pscon.PKEY_AppUserModel_ID, propsys.PROPVARIANTType(APP_ID))
    store.Commit()
    del store
    flags = shellcon.SHCNF_PATHW | shellcon.SHCNF_FLUSH
    for item in (icon, path):
        shell.SHChangeNotify(shellcon.SHCNE_UPDATEITEM, flags, str(item), None)
    shell.SHChangeNotify(shellcon.SHCNE_UPDATEDIR, flags, str(path.parent), None)


if __name__ == "__main__":
    import sys
    tag_shortcut(Path(sys.argv[1]))
