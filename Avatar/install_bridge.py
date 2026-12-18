"""Package the local VS Code bridge and install it with the user's Code CLI."""
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parent
VERSION = "0.2.0"


def package(destination):
    manifest = {
        "name": "cline-avatar", "publisher": "local-modelplayground",
        "displayName": "Cline Avatar", "version": VERSION,
        "description": "Connect this project's desktop avatar to Cline.",
        "engines": {"vscode": "^1.90.0"}, "main": "./bridge.js",
        "activationEvents": ["onStartupFinished"], "avatarRoot": str(ROOT.parent),
        "capabilities": {"untrustedWorkspaces": {"supported": False}},
    }
    xml = f"""<PackageManifest Version="2.0.0" xmlns="http://schemas.microsoft.com/developer/vsx-schema/2011">
    <Metadata>
      <Identity Language="en-US" Id="cline-avatar" Version="{VERSION}" Publisher="local-modelplayground"/>
      <DisplayName>Cline Avatar</DisplayName>
      <Description xml:space="preserve">Connect the local desktop avatar to Cline.</Description>
      <Properties>
        <Property Id="Microsoft.VisualStudio.Code.Engine" Value="^1.90.0"/>
        <Property Id="Microsoft.VisualStudio.Code.ExtensionKind" Value="workspace"/>
      </Properties>
    </Metadata>
    <Installation><InstallationTarget Id="Microsoft.VisualStudio.Code"/></Installation>
    <Dependencies/>
    <Assets><Asset Type="Microsoft.VisualStudio.Code.Manifest" Path="extension/package.json" Addressable="true"/></Assets>
    </PackageManifest>"""
    types = """<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
    <Default Extension="json" ContentType="application/json"/>
    <Default Extension="js" ContentType="application/javascript"/>
    <Default Extension="vsixmanifest" ContentType="text/xml"/>
    </Types>"""
    with zipfile.ZipFile(destination, "w") as z:
        z.writestr("[Content_Types].xml", types)
        z.writestr("extension.vsixmanifest", xml)
        z.writestr("extension/package.json", json.dumps(manifest))
        z.write(ROOT / "bridge.js", "extension/bridge.js")


if __name__ == "__main__":
    code = shutil.which("code.cmd")
    if not code:
        raise SystemExit("Add the VS Code bin directory to PATH, then retry.")
    with tempfile.TemporaryDirectory() as temp:
        filename = Path(temp) / "cline-avatar.vsix"
        package(filename)
        subprocess.run([code, "--install-extension", str(filename), "--force"], check=True)
    print(f"Open {ROOT.parent} in VS Code. Reload the window if prompted.")
