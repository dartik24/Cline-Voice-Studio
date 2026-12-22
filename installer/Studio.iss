#define Name "Liminal Studio"
#define Start "{app}\.venv\Scripts\pythonw.exe"

[Setup]
#ifdef TestInstall
AppId=LiminalStudio.UpgradeTest
CreateUninstallRegKey=no
UsePreviousAppDir=no
#else
AppId=LiminalStudio.Desktop
#endif
AppName={#Name}
AppVersion={#Version}
VersionInfoVersion={#Version}.0
AppPublisher=Liminal Studio
DefaultDirName={localappdata}\Programs\Liminal Studio
DisableDirPage=yes
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.19045
OutputBaseFilename=LiminalStudio-Setup
SetupIconFile=..\Studio\studio.ico
UninstallDisplayIcon={app}\Studio\studio.ico
WizardStyle=modern
Compression=lzma2/fast
SolidCompression=yes
AppMutex=Local\LiminalStudio.Desktop.Running
SetupMutex=Local\LiminalStudio.Desktop.Installing
CloseApplications=no
RestartApplications=no
ChangesAssociations=no

[Files]
Source: "{#Payload}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

#ifndef TestInstall
[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; Flags: checkedonce

[Icons]
Name: "{userprograms}\Liminal Studio"; Filename: "{#Start}"; Parameters: "-B ""{app}\Studio\studio.py"""; WorkingDir: "{app}\Studio"; IconFilename: "{app}\Studio\studio.ico"; AppUserModelID: "LiminalStudio.Desktop"
Name: "{userdesktop}\Liminal Studio"; Filename: "{#Start}"; Parameters: "-B ""{app}\Studio\studio.py"""; WorkingDir: "{app}\Studio"; IconFilename: "{app}\Studio\studio.ico"; AppUserModelID: "LiminalStudio.Desktop"; Tasks: desktopicon
[Run]
Filename: "{#Start}"; Parameters: "-B ""{app}\Studio\studio.py"""; WorkingDir: "{app}\Studio"; Description: "Open Liminal Studio"; Flags: postinstall nowait skipifsilent
#endif
