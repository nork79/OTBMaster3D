#define AppName "OTBMaster3D"
#define AppVersion "2.6.1"
#ifndef BuildProfile
  #define BuildProfile "commercial"
#endif

[Setup]
AppId={{5E090E3F-4FD2-4E88-B0BE-81A3C7347D19}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher=nork79
AppCopyright=Copyright (C) 2026 nork79
AppPublisherURL=https://github.com/nork79/OTBMaster3D
LicenseFile=..\EULA.txt
DefaultDirName={localappdata}\Programs\{#AppName}
DefaultGroupName={#AppName}
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
UninstallDisplayIcon={app}\OTBMaster3D.exe
SetupIconFile=..\assets\app-icon.ico
OutputDir=..\installer-output
OutputBaseFilename=OTBMaster3D-{#AppVersion}-Setup
#if BuildProfile == "standard"
Compression=zip/1
SolidCompression=no
#else
Compression=lzma2
SolidCompression=yes
#endif
WizardStyle=modern
DisableProgramGroupPage=yes
CloseApplications=yes
RestartApplications=no
VersionInfoVersion=2.6.1.0

[Types]
Name: "full"; Description: "Full installation (OTBMaster3D + standalone GPLv3 chess engines)"
Name: "core"; Description: "OTBMaster3D application only (no bundled GPLv3 engines)"
Name: "custom"; Description: "Custom installation"; Flags: iscustom

[Components]
Name: "main"; Description: "OTBMaster3D Application"; Types: full core custom; Flags: fixed
Name: "engines"; Description: "Standalone GPLv3 Chess Engines (Stockfish 19, Fairy-Stockfish 14, Rodent IV — separate GNU GPLv3 terms)"; Types: full

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Shortcuts:"; Flags: unchecked

[Files]
Source: "..\dist\OTBMaster3D\*"; DestDir: "{app}"; Excludes: "engines\*,*.pdb,*.ilk,*.exp,*.lib,*.map,*.pxd,*.pyx,*.pyc,*.pyo,*.pyi,__pycache__\*,tests\*,tools\*,docs\*,.git\*"; Components: main; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\dist\OTBMaster3D\engines\*"; DestDir: "{app}\engines"; Excludes: "*.pdb,*.ilk,*.exp,*.lib,*.map,__pycache__\*,.git\*"; Components: engines; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\OTBMaster3D.exe"; WorkingDir: "{app}"; AppUserModelID: "OTBMaster3D.Desktop"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\OTBMaster3D.exe"; WorkingDir: "{app}"; Tasks: desktopicon; AppUserModelID: "OTBMaster3D.Desktop"

[InstallDelete]
; Remove the ten previous application-local CRT copies only after the central
; prerequisite has passed PrepareToInstall. No wildcard runtime deletion.
Type: files; Name: "{app}\VCRUNTIME140.dll"
Type: files; Name: "{app}\VCRUNTIME140_1.dll"
Type: files; Name: "{app}\PySide6\MSVCP140.dll"
Type: files; Name: "{app}\PySide6\MSVCP140_1.dll"
Type: files; Name: "{app}\PySide6\MSVCP140_2.dll"
Type: files; Name: "{app}\PySide6\VCRUNTIME140.dll"
Type: files; Name: "{app}\PySide6\VCRUNTIME140_1.dll"
Type: files; Name: "{app}\shiboken6\MSVCP140.dll"
Type: files; Name: "{app}\shiboken6\VCRUNTIME140.dll"
Type: files; Name: "{app}\shiboken6\VCRUNTIME140_1.dll"

[Run]
Filename: "{app}\OTBMaster3D.exe"; Description: "Launch {#AppName}"; Flags: nowait postinstall skipifsilent

[Code]
function RuntimeInView(Root: Integer): Boolean;
var Installed, Major, Minor, Build, Revision: Cardinal;
    Key: String;
begin
  Result := False;
  Key := 'SOFTWARE\Microsoft\VisualStudio\14.0\VC\Runtimes\x64';
  if not RegQueryDWordValue(Root, Key, 'Installed', Installed) then exit;
  if Installed <> 1 then exit;
  if not RegQueryDWordValue(Root, Key, 'Major', Major) then exit;
  if not RegQueryDWordValue(Root, Key, 'Minor', Minor) then exit;
  if not RegQueryDWordValue(Root, Key, 'Bld', Build) then exit;
  if not RegQueryDWordValue(Root, Key, 'Rbld', Revision) then exit;
  // Microsoft's compatibility guarantee applies within the v14 runtime family.
  Result := (Major = 14) and ((Minor > 44) or
    ((Minor = 44) and (Build >= 35211)));
end;

function RuntimeInstalled(): Boolean;
begin
  Result := RuntimeInView(HKLM64) or RuntimeInView(HKLM32);
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  Result := '';
  if RuntimeInstalled() then begin
    Log('External Microsoft x64 runtime >= 14.44.35211.0 detected.');
    exit;
  end;
  // The runtime is obtained separately from Microsoft. This installer neither
  // bundles nor downloads it. Apply the same prerequisite check in silent mode.
  Result := 'Microsoft Visual C++ x64 Redistributable 14.44.35211.0 or newer is required.' + #13#10 +
    'Download and install the x64 package directly from Microsoft, then retry Setup:' + #13#10 +
    'https://learn.microsoft.com/en-us/cpp/windows/latest-supported-vc-redist';
end;
