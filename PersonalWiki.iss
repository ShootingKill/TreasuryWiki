[Setup]
AppId=PersonalWikiDesktop
AppName=Personal Wiki
AppVersion=1.0.0
DefaultDirName={localappdata}\Programs\Personal Wiki
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
WizardStyle=modern
UninstallDisplayIcon={app}\PersonalWiki.exe
OutputDir=dist
OutputBaseFilename=PersonalWiki-Setup
Compression=lzma2/fast
SolidCompression=yes

[Files]
Source: "dist\PersonalWiki\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{userprograms}\Personal Wiki"; Filename: "{app}\PersonalWiki.exe"

[Run]
Filename: "{app}\PersonalWiki.exe"; Description: "Launch Personal Wiki"; Flags: nowait postinstall skipifsilent
