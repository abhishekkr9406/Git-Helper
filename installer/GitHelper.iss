; GitHelper Windows Installer (Inno Setup 6+)
; Seamless in-place upgrades with strict single-AppId identity, zero duplicate icons,
; automatic graceful pre-install shutdown (--quit), and zero loss of %LOCALAPPDATA% data.

#ifndef AppVersion
  #define AppVersion "1.1.1"
#endif

#define AppName "GitHelper"
#define AppPublisher "GitHelper Contributors"
#define AppURL "https://github.com/abhishekkr9406/Git-Helper"
#define AppExeName "GitHelper.exe"
#define AppGUID "{8D7B2B1C-5E49-4F0A-91D4-4F92C51B2E01}"

[Setup]
AppId={{8D7B2B1C-5E49-4F0A-91D4-4F92C51B2E01}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
VersionInfoVersion={#AppVersion}.0
AppPublisher={#AppPublisher}
AppPublisherURL={#AppURL}
AppSupportURL={#AppURL}
AppUpdatesURL={#AppURL}/releases
DefaultDirName={autopf}\{#AppName}
DefaultGroupName={#AppName}
UsePreviousAppDir=yes
UsePreviousGroup=yes
UsePreviousTasks=yes
AppMutex=GitHelper_SingleInstance_Mutex_Key
CloseApplications=force
RestartApplications=yes
AllowNoIcons=yes
LicenseFile=..\LICENSE
OutputDir=..\dist\installer
OutputBaseFilename=GitHelper-Setup-v{#AppVersion}
SetupIconFile=..\resources\icons\githelper.ico
UninstallDisplayIcon={app}\{#AppExeName}
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog commandline
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked
Name: "autostart"; Description: "Start GitHelper automatically when Windows starts"; GroupDescription: "Startup options:"

[Files]
Source: "..\dist\{#AppExeName}"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\{#AppExeName}"
Name: "{group}\Uninstall {#AppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExeName}"; Tasks: desktopicon

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "GitHelper"; ValueData: """{app}\{#AppExeName}"" --autostart"; Flags: uninsdeletevalue; Tasks: autostart

[Run]
Filename: "{app}\{#AppExeName}"; Description: "{cm:LaunchProgram,{#StringChange(AppName, '&', '&&')}}"; Flags: nowait postinstall skipifsilent
Filename: "{app}\{#AppExeName}"; Parameters: "--autostart"; Flags: nowait skipifnotsilent; Check: ShouldRelaunchSilent

[Code]
var
  WasRunningAtStart: Boolean;

function IsGitHelperProcessRunning(): Boolean;
var
  CmdExe: String;
  ResultCode: Integer;
begin
  Result := CheckForMutexes('GitHelper_SingleInstance_Mutex_Key');
  if Result then
    Exit;

  CmdExe := ExpandConstant('{cmd}');
  if Exec(CmdExe, '/c "tasklist /FI ""IMAGENAME eq GitHelper.exe"" /NH | findstr /I ""GitHelper.exe"" >nul"', '', SW_HIDE, ewWaitUntilTerminated, ResultCode) then
  begin
    Result := (ResultCode = 0);
  end;
end;

function FindPreviousInstalledExe(): String;
var
  SubKey: String;
  InstallLoc: String;
  Candidate: String;
begin
  Result := '';
  SubKey := 'Software\Microsoft\Windows\CurrentVersion\Uninstall\' + '{#AppGUID}_is1';

  if RegQueryStringValue(HKEY_CURRENT_USER, SubKey, 'InstallLocation', InstallLoc) or
     RegQueryStringValue(HKEY_LOCAL_MACHINE, SubKey, 'InstallLocation', InstallLoc) then
  begin
    Candidate := AddBackslash(RemoveQuotes(Trim(InstallLoc))) + '{#AppExeName}';
    if FileExists(Candidate) then
    begin
      Result := Candidate;
      Exit;
    end;
  end;

  Candidate := ExpandConstant('{localappdata}\Programs\{#AppName}\{#AppExeName}');
  if FileExists(Candidate) then
  begin
    Result := Candidate;
    Exit;
  end;

  Candidate := ExpandConstant('{pf}\{#AppName}\{#AppExeName}');
  if FileExists(Candidate) then
  begin
    Result := Candidate;
    Exit;
  end;
end;

procedure CloseRunningGitHelper(PreferredExePath: String);
var
  ExeToSignal: String;
  ResultCode: Integer;
  Attempts: Integer;
begin
  if not IsGitHelperProcessRunning() then
    Exit;

  WasRunningAtStart := True;
  ExeToSignal := PreferredExePath;
  if (ExeToSignal = '') or (not FileExists(ExeToSignal)) then
    ExeToSignal := FindPreviousInstalledExe();

  if (ExeToSignal <> '') and FileExists(ExeToSignal) then
  begin
    Exec(ExeToSignal, '--quit', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
  end;

  { Wait up to 5 seconds (25 x 200ms) for graceful SQLite flush & exit }
  Attempts := 0;
  while IsGitHelperProcessRunning() and (Attempts < 25) do
  begin
    Sleep(200);
    Attempts := Attempts + 1;
  end;

  { Fallback only if unresponsive (e.g. upgrading from pre-1.1.1 without --quit) }
  if IsGitHelperProcessRunning() then
  begin
    Exec(ExpandConstant('{sys}\taskkill.exe'), '/IM {#AppExeName} /F', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
    Sleep(400);
  end;
end;

function InitializeSetup(): Boolean;
begin
  WasRunningAtStart := False;
  CloseRunningGitHelper('');
  Result := True;
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  CloseRunningGitHelper(ExpandConstant('{app}\{#AppExeName}'));
  Result := '';
end;

function ShouldRelaunchSilent(): Boolean;
begin
  Result := WasRunningAtStart or (ExpandConstant('{param:RELAUNCH|0}') = '1');
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if CurUninstallStep = usUninstall then
  begin
    // Ensure startup entry is removed even if enabled later via Settings -> General
    RegDeleteValue(HKEY_CURRENT_USER, 'Software\Microsoft\Windows\CurrentVersion\Run', 'GitHelper');
  end;
end;
