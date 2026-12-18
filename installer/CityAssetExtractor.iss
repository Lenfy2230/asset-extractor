; City Asset Extractor installer — per-user, no admin rights needed. Built by installer\build.ps1.
#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif

[Setup]
AppId={{34F0C522-B0F9-4BDE-9930-AFB8583D9D32}
AppName=City Asset Extractor
AppVersion={#AppVersion}
AppVerName=City Asset Extractor {#AppVersion}
AppPublisher=Lenfy2230
AppPublisherURL=https://github.com/Lenfy2230/asset-extractor
AppSupportURL=https://github.com/Lenfy2230/asset-extractor/issues
DefaultDirName={localappdata}\Programs\City Asset Extractor
DisableProgramGroupPage=yes
DisableDirPage=auto
PrivilegesRequired=lowest
OutputDir={#OutDir}
OutputBaseFilename=CityAssetExtractorSetup
SetupIconFile={#SourceDir}\assets\icon.ico
UninstallDisplayIcon={app}\assets\icon.ico
Compression=lzma2/max
SolidCompression=yes
LZMAUseSeparateProcess=yes
LZMADictionarySize=65536
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
CloseApplications=yes

[Tasks]
Name: "desktopicon"; Description: "Create a desktop icon"; GroupDescription: "Shortcuts:"

[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{userprograms}\City Asset Extractor"; Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\City Asset Extractor.pyw"""; WorkingDir: "{app}"; IconFilename: "{app}\assets\icon.ico"
Name: "{userdesktop}\City Asset Extractor"; Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\City Asset Extractor.pyw"""; WorkingDir: "{app}"; IconFilename: "{app}\assets\icon.ico"; Tasks: desktopicon

[Run]
Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\City Asset Extractor.pyw"""; WorkingDir: "{app}"; Description: "Open City Asset Extractor"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
; files the app adds itself later (updates, caches)
Type: filesandordirs; Name: "{app}\python"
Type: filesandordirs; Name: "{app}\cityx"
Type: filesandordirs; Name: "{app}\assets"
Type: filesandordirs; Name: "{app}\.update_staging"
