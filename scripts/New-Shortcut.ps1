# Optional. Run after Setup.cmd to create the native, console-free shortcut.
param([switch]$Refresh)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$folder = Join-Path $root 'Studio'
$installer = Join-Path $root '.venv\Scripts\python.exe'
$program = Join-Path $root '.venv\Scripts\pythonw.exe'
if ($env:WHISPER_PYTHON) {
    $program = Join-Path (Split-Path -Parent $env:WHISPER_PYTHON) 'pythonw.exe'
}
if (-not (Test-Path -LiteralPath $installer -PathType Leaf)) {
    throw 'Run Setup.cmd first or check WHISPER_PYTHON.'
}
$desktop = [System.Environment]::GetFolderPath('DesktopDirectory')
$destination = Join-Path $desktop 'Liminal Studio.lnk'
$arguments = '-B "' + (Join-Path $folder 'studio.py') + '"'
$shell = New-Object -ComObject WScript.Shell
# Preserve the interpreter, working directory and hotkey of this checkout's shortcut.
$previous = Join-Path $desktop 'Cline Voice Studio.lnk'
if ($Refresh -and !(Test-Path -LiteralPath $destination) -and (Test-Path -LiteralPath $previous -PathType Leaf)) {
    $oldLink = $shell.CreateShortcut($previous)
    if ($oldLink.Arguments -eq $arguments) {
        Rename-Item -LiteralPath $previous -NewName (Split-Path -Leaf $destination)
    }
}
$exists = Test-Path -LiteralPath $destination
$link = $shell.CreateShortcut($destination)
if ($exists) {
    if (-not $Refresh -or $link.Arguments -ne $arguments) {
        throw 'The shortcut already exists. Use -Refresh only for this checkout.'
    }
} else {
    if (-not (Test-Path -LiteralPath $program -PathType Leaf)) {
        throw 'Check the path to pythonw.exe.'
    }
    $link.TargetPath = $program
    $link.Arguments = $arguments
    $link.WorkingDirectory = $folder
}
$link.Description = 'Liminal Studio with local Ollama and Whisper'
$link.Save()
# Apply the same versioned icon and Windows ID used by the running app.
& $installer -B (Join-Path $folder 'identity.py') $destination
if ($LASTEXITCODE -ne 0) { throw 'Could not set the taskbar identity.' }
Write-Output "Shortcut ready at $destination"
