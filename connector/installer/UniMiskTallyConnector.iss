; UniMisk Tally Connector installer (test build: NOT code-signed).
#ifndef Source
  #define Source "..\publish"
#endif
; The website this installer connects to. deploy/build.sh sets it from PUBLIC_URL.
#ifndef ServerUrl
  #define ServerUrl "http://localhost:8720"
#endif

[Setup]
AppId={{6E0B8C3A-5A3C-4E39-9C1E-4B7B7B2F9A11}
AppName=UniMisk Tally Connector
AppVersion=0.1.0
AppPublisher=UniMisk
DefaultDirName={autopf}\UniMisk\TallyConnector
DisableProgramGroupPage=yes
PrivilegesRequired=admin
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputBaseFilename=UniMiskTallyConnector-Setup
Compression=lzma2
SolidCompression=yes
; The tray icon and service are stopped in PrepareToInstall, so no "close applications" question.
CloseApplications=no
DisableDirPage=yes
DisableReadyPage=yes

[Files]
Source: "{#Source}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs

[Dirs]
; The service runs as LocalService and writes its status here.
Name: "{commonappdata}\UniMisk\TallyConnector"; Permissions: service-modify

[Registry]
Root: HKLM; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "UniMiskTallyTray"; ValueData: """{app}\UniMiskTallyTray.exe"""; Flags: uninsdeletevalue

[Run]
Filename: "{app}\UniMiskTallyTray.exe"; Description: "Show the status icon"; Flags: nowait postinstall runasoriginaluser skipifsilent

[UninstallRun]
Filename: "{sys}\taskkill.exe"; Parameters: "/f /im UniMiskTallyTray.exe"; Flags: runhidden; RunOnceId: "tray"
Filename: "{sys}\sc.exe"; Parameters: "stop UniMiskTallyConnector"; Flags: runhidden; RunOnceId: "stop"
Filename: "{app}\UniMiskTallyService.exe"; Parameters: "unpair"; Flags: runhidden; RunOnceId: "unpair"
Filename: "{sys}\sc.exe"; Parameters: "delete UniMiskTallyConnector"; Flags: runhidden; RunOnceId: "delete"

[Code]
var
  PairPage: TInputQueryWizardPage;

// The website names the download UniMisk-Tally-Setup-XXXX-XXXX-XXXX.exe, so nothing has to be typed.
function CodeFromFileName: String;
var
  Name, Code: String;
  P, I: Integer;
begin
  Result := '';
  Name := ExtractFileName(ExpandConstant('{srcexe}'));
  P := Pos('Setup-', Name);
  if P = 0 then exit;
  Code := Uppercase(Copy(Name, P + 6, 14));
  if Length(Code) <> 14 then exit;
  for I := 1 to 14 do
    if (I = 5) or (I = 10) then
    begin
      if Code[I] <> '-' then exit;
    end
    else if Pos(Code[I], 'ABCDEFGHJKMNPQRSTUVWXYZ23456789') = 0 then exit;
  Result := Code;
end;

// Only ask when the code could not be read from the file name (for example after renaming it).
function ShouldSkipPage(PageID: Integer): Boolean;
begin
  Result := (PageID = PairPage.ID) and (CodeFromFileName <> '');
end;

procedure InitializeWizard;
begin
  PairPage := CreateInputQueryPage(wpSelectDir, 'Connect to your account',
    'Enter the details shown on the website (Connectors > Add computer).',
    'Leave the code empty to connect later from the status icon.');
  PairPage.Add('Website address:', False);
  PairPage.Add('Connection code:', False);
  PairPage.Values[0] := ExpandConstant('{param:SERVER|{#ServerUrl}}');
  PairPage.Values[1] := ExpandConstant('{param:CODE|}');
  if PairPage.Values[1] = '' then PairPage.Values[1] := CodeFromFileName;
end;

function Sc(Params: String): Integer;
var
  Code: Integer;
begin
  if not Exec(ExpandConstant('{sys}\sc.exe'), Params, '', SW_HIDE, ewWaitUntilTerminated, Code) then
    Code := -1;
  Result := Code;
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  Code: Integer;
begin
  // Upgrades: release the files before copying.
  Sc('stop UniMiskTallyConnector');
  Exec(ExpandConstant('{sys}\taskkill.exe'), '/f /im UniMiskTallyTray.exe', '', SW_HIDE,
    ewWaitUntilTerminated, Code);
  Sleep(2000);
  Result := '';
end;

function Clean(Value: String): String;
begin
  StringChangeEx(Value, '"', '', True);
  Result := Trim(Value);
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  Code: Integer;
  Exe, Server, PairCode: String;
begin
  if CurStep <> ssPostInstall then exit;
  Exe := ExpandConstant('{app}\UniMiskTallyService.exe');
  Server := Clean(PairPage.Values[0]);
  PairCode := Clean(PairPage.Values[1]);
  if PairCode <> '' then
    if (not Exec(Exe, 'pair --server "' + Server + '" --code "' + PairCode + '"', '', SW_HIDE,
      ewWaitUntilTerminated, Code)) or (Code <> 0) then
      SuppressibleMsgBox('The computer could not be connected. Make sure you can open the website on this '
        + 'computer, then download the installer again and run it.', mbInformation, MB_OK, IDOK);

  if Sc('query UniMiskTallyConnector') <> 0 then
    Sc('create UniMiskTallyConnector binPath= "\"' + Exe + '\"" start= delayed-auto '
      + 'obj= "NT AUTHORITY\LocalService" DisplayName= "UniMisk Tally Connector"');
  Sc('failure UniMiskTallyConnector reset= 86400 actions= restart/60000/restart/60000/restart/300000');
  Sc('start UniMiskTallyConnector');
end;
