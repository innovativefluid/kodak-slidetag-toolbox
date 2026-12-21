; Inno Setup script. Installs for the current user, no administrator rights needed.
; Build:  set APP_VERSION=0.4.0  &&  iscc packaging\windows\installer.iss
#define AppVersion GetEnv("APP_VERSION")
#define AppName "SlideTag Toolbox"

[Setup]
AppId={{6F1C2B7E-3A54-4E0B-9D2A-7B1E5C8A4F30}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher=innovativefluid
AppPublisherURL=https://github.com/innovativefluid/kodak-slidetag-toolbox
DefaultDirName={autopf}\{#AppName}
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=..\..\out
OutputBaseFilename=SlideTagToolbox-{#AppVersion}-windows-x64-setup
SetupIconFile=..\build\icon.ico
UninstallDisplayIcon={app}\SlideTagToolbox.exe
LicenseFile=..\..\LICENSE
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[InstallDelete]
; an update must not leave old libraries next to the new ones
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "..\..\dist\SlideTagToolbox\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\SlideTagToolbox.exe"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\SlideTagToolbox.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\SlideTagToolbox.exe"; Description: "{cm:LaunchProgram,{#AppName}}"; Flags: nowait postinstall skipifsilent
