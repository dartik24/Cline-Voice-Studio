# Optional. Run after Setup.cmd to create the native, console-free shortcut.
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$folder = Join-Path $root 'Studio'
$program = Join-Path $root '.venv\Scripts\pythonw.exe'
if ($env:WHISPER_PYTHON) {
    $program = Join-Path (Split-Path -Parent $env:WHISPER_PYTHON) 'pythonw.exe'
}
if (-not (Test-Path -LiteralPath $program -PathType Leaf)) {
    throw 'Run Setup.cmd first or check WHISPER_PYTHON.'
}
$desktop = [System.Environment]::GetFolderPath('DesktopDirectory')
$destination = Join-Path $desktop 'Cline Voice Studio.lnk'
if (Test-Path -LiteralPath $destination) {
    throw 'Cline Voice Studio.lnk already exists. Rename it before creating a new shortcut.'
}
$link = (New-Object -ComObject WScript.Shell).CreateShortcut($destination)
$link.TargetPath = $program
$link.Arguments = '-B "' + (Join-Path $folder 'studio.py') + '"'
$link.WorkingDirectory = $folder
$link.IconLocation = (Join-Path $folder 'studio.ico') + ',0'
$link.Description = 'Cline Voice Studio with local Ollama and Whisper'
$link.Save()
Write-Output "Created $destination"
