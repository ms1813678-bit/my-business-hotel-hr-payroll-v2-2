; M.Y. Business Hotel HR/Payroll 2.2
; Inno Setup definition for the hotel workstation. Compiled by the windows-installer-compile workflow on a
; Windows runner. A configuration step that fails exits non-zero and leaves SETUP-NOT-RUN.txt in the install folder.

#define AppName "M.Y. Business Hotel HR"
#define AppVersion "2.2.0"
#define AppPublisher "M.Y. Business Hotel"
; Relative to this .iss file (the compiler resolves Source paths from the script folder). Do not build this from __FILE__:
; on a Windows runner ISCC gave "\.." (compile failed: No files found matching \..\app\*).
#define SourceRoot ".."

[Setup]
AppId={{A6D9A82B-3D1F-4C90-9E6C-2C9B6D5A22F2}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher={#AppPublisher}
DefaultDirName=C:\HotelHR\program
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
; Mo, 22 Nov 2026 19:27: the program, the database and the backups live in C:\HotelHR, and only the system
; admin may change that folder from Windows. Writing under C:\ needs elevation, which is expected: the installer
; runs once on the hotel device. The backups folder is created here so its permissions exist from day one.
PrivilegesRequired=admin
; A previous installation folder is never reused: the old copy must be uninstalled first, which is also what moving
; from a per-user install to an administrator install needs (reviewer3 MEDIUM 2, 8 Dec 2026). The data and the backups
; in C:\HotelHR are not touched by that uninstall.
UsePreviousAppDir=no
OutputDir=..\dist
OutputBaseFilename=MYBusinessHotelHR-Setup-2.2.0
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
UninstallDisplayName={#AppName} {#AppVersion}
Uninstallable=yes

[Languages]
; Inno Setup 6.5.0 and later ship the official Arabic translation, and the hotel laptop runs Arabic Windows: the
; wizard, its error boxes and the message a declined elevation leaves behind are Arabic there. Setup picks the
; language from the Windows display language and falls back to English, so English stays first. The UAC prompt
; itself is drawn by Windows in the Windows display language; no installer can change that.
; Building this file therefore needs Inno Setup 6.5.0 or later.
Name: "english"; MessagesFile: "compiler:Default.isl"
Name: "arabic"; MessagesFile: "compiler:Languages\Arabic.isl"

[Dirs]
Name: "{app}"
Name: "C:\HotelHR\backups"

[Files]
Source: "{#SourceRoot}\app\*"; DestDir: "{app}\app"; Excludes: "__pycache__\*,*.pyc"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "{#SourceRoot}\alembic\*"; DestDir: "{app}\alembic"; Excludes: "__pycache__\*,*.pyc"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "{#SourceRoot}\scripts\*"; DestDir: "{app}\scripts"; Excludes: "__pycache__\*,*.pyc,pre_push_check.sh,pre_push_check_selftest.sh,error_codes_ast.py,prepush_pg_run.py,pre_push_check_derivation.sh,pre_push_ruff_delta.py,windows_install_proof.py"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "{#SourceRoot}\docs\*"; DestDir: "{app}\docs"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "{#SourceRoot}\alembic.ini"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#SourceRoot}\pyproject.toml"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#SourceRoot}\requirements.lock"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#SourceRoot}\.env.example"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#SourceRoot}\README.md"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#SourceRoot}\USER_GUIDE.md"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
; Start menu only. The desktop icons (start and stop) are created by setup.ps1, so there is one set.
Name: "{group}\{#AppName}"; Filename: "{app}\.venv\Scripts\pythonw.exe"; Parameters: "-m app.launcher"; WorkingDir: "{app}"; IconFilename: "{app}\app\static\hotel.ico"
Name: "{group}\Stop {#AppName}"; Filename: "{sys}\WindowsPowerShell\v1.0\powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File ""{app}\scripts\windows\stop.ps1"""; WorkingDir: "{app}"; IconFilename: "{app}\app\static\hotel.ico"

; The configuration step is not a [Run] entry: Inno ignores the exit code there, so a setup.ps1 that died still
; closed the wizard with "Setup completed successfully". It runs from the [Code] section below.
; Inno Setup does not treat a non-zero exit code from [Run] as a failure, and Abort does not stop Setup when it is
; called from CurStepChanged(ssPostInstall) - the wizard still reached "Setup completed successfully" with exit code 0
; while setup.ps1 had stopped. The Inno documentation for Abort names the event functions it works in, and
; ssPostInstall is not one of them (9 Dec 2026, with the reference). The configuration step runs here and a
; failure ends the installer with a non-zero exit code, in a silent install too.
; A /VERYSILENT install has nobody at the console to read a message, so a failure also leaves SETUP-NOT-RUN.txt
; beside the program, and that note is deleted as soon as the configuration step succeeds.

[UninstallRun]
; Stop the running program first so uninstall is not blocked by files in use. stop.ps1 changes no data.
Filename: "{sys}\WindowsPowerShell\v1.0\powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File ""{app}\scripts\windows\stop.ps1"""; Flags: runhidden waituntilterminated skipifdoesntexist; RunOnceId: "StopMYBusinessHotelHR"

; Intentionally no UninstallDelete entries: runtime .env, .venv, var data and reports
; must not be recursively removed by an application uninstall or upgrade.

[Code]

const
  SetupNotRunFile = 'SETUP-NOT-RUN.txt';

procedure ExitProcess(exitCode: integer); external 'ExitProcess@kernel32.dll stdcall';

function SetupNotePath(): String;
begin
  Result := ExpandConstant('{app}\' + SetupNotRunFile);
end;

procedure WriteSetupNotRunNote();
var
  Lines: TArrayOfString;
begin
  SetArrayLength(Lines, 3);
  Lines[0] := 'The configuration step did not finish.';
  Lines[1] := 'Run this installer again to finish it. If that does not work, run scripts\windows\setup.ps1 once, '
              + 'signed in as an administrator, before the program is used.';
  Lines[2] := 'The installer exited with an error on purpose: a silent install needs MYHOTEL_SETUP_ADMIN_USER and '
              + 'MYHOTEL_SETUP_ADMIN_PASSWORD, and setup.ps1 must report success. If this was a first install, there '
              + 'may be no uninstaller yet, and you can delete this folder by hand. If the program was already '
              + 'installed before, do not delete the folder: run the installer again.';
  SaveStringsToFile(SetupNotePath(), Lines, False);
end;

procedure ClearSetupNotRunNote();
begin
  if FileExists(SetupNotePath()) then
    DeleteFile(SetupNotePath());
end;

function SilentSetupVariablesMissing(): Boolean;
begin
  Result := (GetEnv('MYHOTEL_SETUP_ADMIN_USER') = '') or (GetEnv('MYHOTEL_SETUP_ADMIN_PASSWORD') = '');
end;

procedure FailInstall(const Reason: String);
begin
  WriteSetupNotRunNote();
  { The reason reaches the setup log even when nobody can see a message box: a silent install, or a run with /LOG=,
    otherwise ends with "The configuration step did not finish" and no word about why (Muse's review of d8f8ab6
, 9 Dec 2026). }
  Log('Setup did not finish: ' + Reason);
  if not WizardSilent then
    MsgBox(Reason, mbCriticalError, MB_OK);
  ExitProcess(1);
end;

procedure RunSetupScript();
var
  Parameters: String;
  ResultCode: Integer;
begin
  Parameters := '-NoProfile -ExecutionPolicy Bypass -File "'
                + ExpandConstant('{app}\scripts\windows\setup.ps1') + '"';
  if WizardSilent then
  begin
    if SilentSetupVariablesMissing() then
    begin
      FailInstall('The configuration step did not finish. A silent install needs MYHOTEL_SETUP_ADMIN_USER and '
                  + 'MYHOTEL_SETUP_ADMIN_PASSWORD. Run this installer again to finish it, or run '
                  + 'scripts\windows\setup.ps1 as an administrator.');
      Exit;
    end;
    Parameters := Parameters + ' -Silent';
  end;
  // The console of the child process is captured for a silent install, where nobody reads it: PowerShell's own
  // transcript keeps stdout only, and a Python traceback goes to stderr. A silent install therefore runs through cmd
  // with both streams appended to one file beside the program, which the CI job uploads (9 Dec 2026). The
  // interactive install keeps its visible window, because setup.ps1 asks the person questions there.
  if WizardSilent then
  begin
    if not Exec(ExpandConstant('{cmd}'),
                '/c ""' + ExpandConstant('{sys}\WindowsPowerShell\v1.0\powershell.exe') + '" ' + Parameters
                + ' >> "' + ExpandConstant('{app}\hotel-setup-console.log') + '" 2>&1"',
                ExpandConstant('{app}'), SW_HIDE, ewWaitUntilTerminated, ResultCode) then
    begin
      FailInstall('The configuration step could not start, so the program is not configured. Run this installer again '
                  + 'to finish it, or run scripts\windows\setup.ps1 as an administrator before using the program.');
      Exit;
    end;
  end
  else if not Exec(ExpandConstant('{sys}\WindowsPowerShell\v1.0\powershell.exe'), Parameters,
              ExpandConstant('{app}'), SW_SHOW, ewWaitUntilTerminated, ResultCode) then
  begin
    FailInstall('The configuration step could not start, so the program is not configured. Run this installer again '
                + 'to finish it, or run scripts\windows\setup.ps1 as an administrator before using the program.');
    Exit;
  end;
  if ResultCode <> 0 then
  begin
    FailInstall('The configuration step failed (exit code ' + IntToStr(ResultCode) + '). The program is installed but '
                + 'not configured. Run this installer again to finish it, or run scripts\windows\setup.ps1 as an '
                + 'administrator and read its message before using the program.');
    Exit;
  end;
  ClearSetupNotRunNote();
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssPostInstall then
    RunSetupScript();
end;
