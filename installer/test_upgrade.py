"""Compile and exercise the Inno upgrade path without user shortcuts or registry entries."""
import os
from pathlib import Path
import subprocess
import tempfile
import time

from build import WORK, ROOT, VERSION

CHECK_RUNTIME = r"""
import os, shutil, subprocess, sys
from pathlib import Path
from unittest.mock import patch
from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import QApplication, QMessageBox
import studio
import installation as setup
app = QApplication([])
app.setQuitOnLastWindowClosed(False)
assert setup.DATA.name == "ClineVoiceStudio"
assert setup.RELEASE.read_text() == sys.argv[1]
assert not setup.options()
with patch.object(setup,'hardware_hint',return_value="Test GPU"):
    wizard=setup.Setup()
    wizard.setAttribute(Qt.WA_DontShowOnScreen)
    wizard.show()
    app.processEvents()
    wizard.fields['updates'].setChecked(False)
    wizard.finish(False)
assert setup.prepare(app)
assert not setup.options()['updates']
for name in ('node','ffplay'):
    assert setup.APP.parent in Path(shutil.which(name)).parents
original = setup.Work.__init__
def hidden(self,*args):
    original(self,*args)
    self.setAttribute(Qt.WA_DontShowOnScreen)
setup.Work.__init__ = hidden
with patch.object(setup.updates,'latest',return_value=setup.updates.Release("9.9.9",5,"")), \
     patch.object(QMessageBox,'question',return_value=QMessageBox.Yes), \
     patch.object(setup.updates,'download',return_value=setup.APP/"fake.exe"), \
     patch.object(subprocess,'Popen') as launch:
    assert setup.update_available("1.0.0")
    launch.assert_called_once()
for imports in ('voice_server,piper_tts','faster_whisper','sounddevice,webrtcvad','pypdf,openpyxl,win32ui'):
    subprocess.run([sys.executable,'-B','-c','import '+imports],check=True,timeout=40)
subprocess.run(['node','--input-type=module','-e','import {createSessionHost} from "@cline/sdk"'],
               check=True,timeout=30)
"""


def verify(payload, version=VERSION):
    with tempfile.TemporaryDirectory(prefix="ls-") as workspace:
        base = Path(workspace)
        profile = base/"ClineVoiceStudio"
        app = base/"Programs/Liminal Studio"
        first = base/"old"
        first.mkdir()
        (first/"Studio").mkdir()
        (first/"Studio/release.txt").write_text("0.9.0")
        files = ["history/chat.json","memory/memory.db","agents.json","engine.json","sdk/state",
                 "sandboxes/a/index.html","sandbox-state/a.json","models/piper/example"]
        def unchanged():
            for name in files:
                assert (profile/name).read_bytes()==name.encode(),name
            assert not (base/"LiminalStudio").exists()
        for source, ver in ((first,"0.9.0"),(payload,version)):
            subprocess.run([WORK/"compiler/ISCC.exe","/Q","/DTestInstall",f"/DPayload={source}",
                            f"/DVersion={ver}",f"/O{base}",ROOT/"installer/Studio.iss"],check=True)
            subprocess.run([base/"LiminalStudio-Setup.exe","/VERYSILENT","/SUPPRESSMSGBOXES",
                            "/NORESTART",f"/DIR={app}",f"/LOG={base}/install.log"],check=True,timeout=300)
            assert (app/"Studio/release.txt").read_text()==ver
            if source == first:
                for name in files:
                    path = profile/name
                    path.parent.mkdir(exist_ok=True,parents=True)
                    path.write_bytes(name.encode())
        unchanged()
        subprocess.run([app/".venv/Scripts/python.exe","-B","-c",CHECK_RUNTIME,version],cwd=app/"Studio",
                       env=dict(os.environ,LOCALAPPDATA=str(base)),check=True,timeout=120)
        unchanged()
        subprocess.run([app/"unins000.exe","/VERYSILENT","/NORESTART","/SUPPRESSMSGBOXES"],
                       check=True,timeout=180)
        for _ in range(600):
            if not (app/"unins000.exe").exists():
                break
            time.sleep(.2)
        assert not (app/"Studio/release.txt").exists()
        unchanged()
        print("Isolated upgrade, startup, update handoff, uninstall and profile checks passed.")
