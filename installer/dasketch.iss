; SPDX-License-Identifier: GPL-3.0-or-later
; Application payloads live in versioned directories. Setup never replaces
; the files the previous version needs to start after a failed upgrade.
#ifndef AppVersion
  #error Pass /DAppVersion from core/version.py
#endif
#define AppExe "DASketch.exe"
#define AppModelId "DASketch.DASketch"
#define VersionDir "{app}\versions\" + AppVersion
#define InstallKey "Software\DASketch\Installation"
#define ProjectUrl "https://github.com/taekisky-tech/DASketch"
#define ThumbnailClsid "{{07F7A9D2-3B5B-4403-8C15-B778DEAB27B3}"

[Setup]
AppId={{76EBA3F1-6295-46A6-A2EB-C47AFFEE781A}
AppName=DASketch
AppVersion={#AppVersion}
AppPublisher=DASketch contributors
AppPublisherURL={#ProjectUrl}
AppSupportURL={#ProjectUrl}/issues
AppUpdatesURL={#ProjectUrl}/releases
VersionInfoVersion={#AppVersion}
VersionInfoProductName=DASketch
VersionInfoDescription=DASketch Windows Setup
DefaultDirName={localappdata}\Programs\DASketch
DefaultGroupName=DASketch
PrivilegesRequired=lowest
MinVersion=10.0
ArchitecturesAllowed=x64os
ArchitecturesInstallIn64BitMode=x64os
DisableProgramGroupPage=yes
ChangesAssociations=yes
ShowLanguageDialog=auto
UsePreviousTasks=yes
LicenseFile=..\LICENSE
OutputDir=..\dist\installers
OutputBaseFilename=DASketch_Setup_{#AppVersion}
WizardStyle=modern
SetupIconFile=..\resources\icons\dasketch.ico
Compression=lzma2/fast
SolidCompression=yes
UninstallDisplayIcon={#VersionDir}\{#AppExe}
SetupMutex=Local\DASketch.Setup
CloseApplications=no
RestartApplications=no

[Languages]
Name: "korean"; MessagesFile: "compiler:Languages\Korean.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
Source: "..\dist\DASketch\*"; DestDir: "{#VersionDir}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\LICENSE"; DestDir: "{#VersionDir}"; Flags: ignoreversion
Source: "..\AUTHORS"; DestDir: "{#VersionDir}"; Flags: ignoreversion
Source: "..\docs\THIRD_PARTY_WINDOWS.md"; DestDir: "{#VersionDir}"; Flags: ignoreversion
Source: "thumbnail\build\dasketch\ingetrazo-thumbnail.dll"; DestDir: "{#VersionDir}"; Flags: ignoreversion restartreplace uninsrestartdelete

[Icons]
Name: "{autoprograms}\DASketch"; Filename: "{#VersionDir}\{#AppExe}"; AppUserModelID: "{#AppModelId}"
Name: "{autodesktop}\DASketch"; Filename: "{#VersionDir}\{#AppExe}"; Tasks: desktopicon; AppUserModelID: "{#AppModelId}"

[Registry]
Root: HKCU; Subkey: "Software\Classes\DASketch.Document"; ValueType: string; ValueData: "DASketch model (.igz)"; Flags: uninsdeletekey
Root: HKCU; Subkey: "Software\Classes\DASketch.Document\DefaultIcon"; ValueType: string; ValueData: "{#VersionDir}\{#AppExe},0"
Root: HKCU; Subkey: "Software\Classes\DASketch.Document\shell\open\command"; ValueType: string; ValueData: """{#VersionDir}\{#AppExe}"" ""%1"""
Root: HKCU; Subkey: "Software\Classes\DASketch.Document\ShellEx\{{E357FCCD-A995-4576-B01F-234630154E96}"; ValueType: string; ValueData: "{#ThumbnailClsid}"
Root: HKCU; Subkey: "Software\Classes\CLSID\{#ThumbnailClsid}\InprocServer32"; ValueType: string; ValueData: "{#VersionDir}\ingetrazo-thumbnail.dll"; Flags: uninsdeletekey
Root: HKCU; Subkey: "Software\Classes\CLSID\{#ThumbnailClsid}\InprocServer32"; ValueType: string; ValueName: "ThreadingModel"; ValueData: "Apartment"
Root: HKCU; Subkey: "Software\Classes\.igz\OpenWithProgids"; ValueType: string; ValueName: "DASketch.Document"; ValueData: ""; Flags: uninsdeletevalue uninsdeletekeyifempty
Root: HKCU; Subkey: "Software\Classes\.skp\OpenWithProgids"; ValueType: string; ValueName: "DASketch.Document"; ValueData: ""; Flags: uninsdeletevalue uninsdeletekeyifempty
Root: HKCU; Subkey: "Software\Classes\.dae\OpenWithProgids"; ValueType: string; ValueName: "DASketch.Document"; ValueData: ""; Flags: uninsdeletevalue uninsdeletekeyifempty
Root: HKCU; Subkey: "Software\Microsoft\DirectX\UserGpuPreferences"; ValueType: string; ValueName: "{#VersionDir}\{#AppExe}"; ValueData: "GpuPreference=2;"; Flags: createvalueifdoesntexist uninsdeletevalue
Root: HKCU; Subkey: "{#InstallKey}"; ValueType: string; ValueName: "InstallDir"; ValueData: "{app}"; Flags: uninsdeletekey
Root: HKCU; Subkey: "{#InstallKey}"; ValueType: string; ValueName: "Executable"; ValueData: "{#VersionDir}\{#AppExe}"
Root: HKCU; Subkey: "{#InstallKey}"; ValueType: string; ValueName: "Version"; ValueData: "{#AppVersion}"

[Run]
Filename: "{#VersionDir}\{#AppExe}"; Description: "{cm:LaunchProgram,DASketch}"; Flags: nowait postinstall skipifsilent
