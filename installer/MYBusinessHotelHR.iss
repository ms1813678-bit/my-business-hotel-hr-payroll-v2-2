; M.Y. Business Hotel HR/Payroll 2.2
; Draft Inno Setup definition. Must be compiled and tested on Windows 10 before release.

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
Source: "{#SourceRoot}\scripts\*"; DestDir: "{app}\scripts"; Excludes: "__pycache__\*,*.pyc"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "{#SourceRoot}\docs\*"; DestDir: "{app}\docs"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "{#SourceRoot}\alembic.ini"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#SourceRoot}\pyproject.toml"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#SourceRoot}\requirements.lock"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#SourceRoot}\.env.example"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#SourceRoot}\README.md"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#SourceRoot}\USER_GUIDE.md"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
; Start menu only. The desktop icons (start and stop) are created by setup.ps1, so there is one set.
Name: "{group}\{#AppName}"; Filename: "{app}\.venv\Scripts\pythonw.exe"; Parameters: "-m app.launcher"; WorkingDir: "{app}"; IconFilename: "{app}\app\static\hony.ico"
Name: "{group}\Stop {#AppName}"; Filename: "{sys}\WindowsPowerShell\v1.0\powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File ""{app}\scripts\windows\stop.ps1"""; WorkingDir: "{app}"; IconFilename: "{app}\app\static\hony.ico"

[Run]
; skipifsilent: an unattended (/VERYSILENT) install must not wait on setup.ps1's questions. The CI install
; test writes .env first and then runs setup.ps1 itself; a normal interactive install still runs it here.
Filename: "{sys}\WindowsPowerShell\v1.0\powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -File ""{app}\scripts\windows\setup.ps1"""; Description: "Configure Python, PostgreSQL, the local database, and the first administrator"; Flags: waituntilterminated skipifsilent

[UninstallRun]
; Stop the running program first so uninstall is not blocked by files in use. stop.ps1 changes no data.
Filename: "{sys}\WindowsPowerShell\v1.0\powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File ""{app}\scripts\windows\stop.ps1"""; Flags: runhidden waituntilterminated skipifdoesntexist; RunOnceId: "StopMYBusinessHotelHR"

; Intentionally no UninstallDelete entries: runtime .env, .venv, var data and reports
; must not be recursively removed by an application uninstall or upgrade.
