; Publisher Pro for Windows: builds PublisherPro-Setup-<version>.exe with Inno Setup 6.
;   iscc /DAppVersion=0.24.0 installer\windows\setup.iss      (scripts\build.ps1 does this)
;
; Installs the programs in C:\Program Files\Publisher Pro, then runs
;   server\publisher-pro-server.exe install-windows
; which sets up the database and the services (server/windows_setup.py). Uninstalling runs
;   server\publisher-pro-server.exe uninstall-windows
; first, which deletes ALL the data (as on Linux Mint), after a warning.

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif
#define AppName "Publisher Pro"
#define AppExe "client\PublisherPro.exe"
#define ServerExe "server\publisher-pro-server.exe"

[Setup]
AppId={{6E3C2B1A-8F7D-4C59-9A41-2B7E5D0C9F13}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher=O'niel Cole
AppPublisherURL=https://github.com/Wolfman-OG/publisher-pro
AppSupportURL=https://github.com/Wolfman-OG/publisher-pro/issues
VersionInfoVersion={#AppVersion}
DefaultDirName={autopf}\{#AppName}
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
PrivilegesRequired=admin
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
OutputDir=..\..\dist
OutputBaseFilename=PublisherPro-Setup-{#AppVersion}
SetupIconFile=publisher-pro.ico
UninstallDisplayIcon={app}\{#AppExe}
UninstallDisplayName={#AppName}
LicenseFile=..\..\LICENSE_AGREEMENT.txt
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes
RestartApplications=no
SetupLogging=yes

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Put a Publisher Pro icon on the desktop"; GroupDescription: "Shortcuts:"

[Files]
Source: "..\..\dist\windows\client\*"; DestDir: "{app}\client"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\..\dist\windows\server\*"; DestDir: "{app}\server"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\..\redist\pgsql\*"; DestDir: "{app}\pgsql"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\..\redist\PublisherProAPI.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "PublisherProAPI.xml"; DestDir: "{app}"; Flags: ignoreversion
Source: "publisher-pro.ico"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\..\LICENSE_AGREEMENT.txt"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\..\THIRD_PARTY_NOTICES.txt"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\{#AppExe}"; IconFilename: "{app}\publisher-pro.ico"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; IconFilename: "{app}\publisher-pro.ico"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppExe}"; Description: "Open Publisher Pro"; Flags: nowait postinstall skipifsilent

[Registry]
; The installing person's app settings (server address, last company): removed with the app.
Root: HKCU; Subkey: "Software\publisher-pro"; Flags: uninsdeletekey dontcreatekey

[UninstallDelete]
Type: filesandordirs; Name: "{localappdata}\PublisherPro"
Type: filesandordirs; Name: "{commonappdata}\Publisher Pro"
Type: filesandordirs; Name: "{app}"

[Code]
function RunHidden(const Exe, Params: String): Integer;
var
  Code: Integer;
begin
  if not Exec(Exe, Params, '', SW_HIDE, ewWaitUntilTerminated, Code) then
    Code := -1;
  Result := Code;
end;

function ServiceExists(const Name: String): Boolean;
begin
  Result := RunHidden(ExpandConstant('{sys}\sc.exe'), 'query ' + Name) = 0;
end;

{ Upgrading: the running services hold their program files open, so stop them first.
  install-windows starts them again. }
function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  Result := '';
  if ServiceExists('PublisherProAPI') then
    RunHidden(ExpandConstant('{sys}\net.exe'), 'stop PublisherProAPI');
  if ServiceExists('PublisherProDB') then
    RunHidden(ExpandConstant('{sys}\net.exe'), 'stop PublisherProDB');
end;

var
  SetupFailed: Boolean;

procedure CurStepChanged(CurStep: TSetupStep);
var
  Code: Integer;
begin
  if CurStep = ssPostInstall then
  begin
    WizardForm.StatusLabel.Caption := 'Setting up the database and the Publisher Pro service...';
    Code := RunHidden(ExpandConstant('{app}\{#ServerExe}'), 'install-windows --app-dir "' + ExpandConstant('{app}') + '"');
    if Code <> 0 then
    begin
      SetupFailed := True;
      SuppressibleMsgBox('Publisher Pro was copied, but setting up its database didn''t finish (code ' + IntToStr(Code) + ').' + #13#10 +
             'Details are in ' + ExpandConstant('{commonappdata}') + '\Publisher Pro\logs\setup.log.' + #13#10 +
             'Run this installer again to retry; your data is kept.', mbError, MB_OK, IDOK);
    end;
  end;
end;

function GetCustomSetupExitCode: Integer;
begin
  Result := 0;
  if SetupFailed then
    Result := 100;
end;

function InitializeUninstall(): Boolean;
begin
  Result := True;
  if not UninstallSilent then
    Result := MsgBox('Removing Publisher Pro deletes ALL of its data: every company, its backups, logs and settings.' + #13#10#13#10 +
                     'To keep your data, first use Company > Backup and Restore > Save a copy in Publisher Pro ' +
                     'and keep the copy somewhere safe, such as a USB drive.' + #13#10#13#10 +
                     'Remove Publisher Pro and all its data now?', mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if CurUninstallStep = usUninstall then
    RunHidden(ExpandConstant('{app}\{#ServerExe}'), 'uninstall-windows --app-dir "' + ExpandConstant('{app}') + '"');
end;
