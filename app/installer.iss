; Inno Setup script: packs the Flet Windows build into one setup.exe.
; CI calls: ISCC /DAppVersion=0.2.0 /DAppExe=football-model.exe /DSourceDir=..\app\build\windows app\installer.iss
; Installs per user (no admin prompt) and replaces an earlier version in place.

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif
#ifndef AppExe
  #define AppExe "football-model.exe"
#endif
#ifndef SourceDir
  #define SourceDir "build\windows"
#endif

[Setup]
AppId={{7ec4dc74-0d96-4ae4-ba3b-128c83ac7314}
AppName=Football model
AppVersion={#AppVersion}
AppPublisher=football-model
DefaultDirName={autopf}\Football model
DefaultGroupName=Football model
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=..\dist
OutputBaseFilename=football-model-{#AppVersion}-setup
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
UninstallDisplayIcon={app}\{#AppExe}

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Shortcuts:"

[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{group}\Football model"; Filename: "{app}\{#AppExe}"
Name: "{autodesktop}\Football model"; Filename: "{app}\{#AppExe}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppExe}"; Description: "Start Football model"; Flags: nowait postinstall skipifsilent
