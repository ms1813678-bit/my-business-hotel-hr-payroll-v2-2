> Current verification and source identity: [CURRENT_SOURCE_STATUS.md](CURRENT_SOURCE_STATUS.md). This procedure does not certify a Windows release or hotel-device acceptance. Check current source and actual completed test outcomes before applying it.

# Windows 10 / Windows 11 installation and first administrator

This is the initial setup path for the local M.Y. Business Hotel HR application. It does not install a Windows service or configure auto-start. It is not a complete offline first-install bundle: setup upgrades pip and installs dependencies from package sources, while Python and PostgreSQL must already be installed. Offline runtime after installation is a separate acceptance test.

## Prerequisites
1. Windows 10 or Windows 11.
2. Python3.11 with the Python Launcher for Windows is the application-tested choice. The setup script tries3.11 first, then3.12/3.13 if unavailable. Those fallback versions have dependency-resolution evidence only, not full application/native acceptance.
3. PostgreSQL 16 (or a compatible supported release), installed and running locally.
4. A dedicated PostgreSQL database and database user with schema permissions, bound to this computer only (`localhost`, `127.0.0.1`, or `::1`). Remote database hosts are rejected.
5. The project repository checked out locally.

Do not use a production database until the complete application, security, backup, and restore tests are approved.

## Where the program, the database and the backups live (C:\HotelHR)

The program, the database and the backups live under one folder, `C:\HotelHR`, and only the system administrator on the main laptop may change that folder from Windows (Mo, 22 Nov 2026 19:27):

- Program: `C:\HotelHR\program`. The Windows installer defaults to this folder and needs administrator rights, because writing under `C:\` requires elevation. The installer also creates `C:\HotelHR\backups`.
- Database: `C:\HotelHR\pgdata`. **When PostgreSQL is installed, set its data directory to `C:\HotelHR\pgdata`.** The application cannot move an existing database cluster; if PostgreSQL already has its data directory elsewhere, the change is a re-install or a `pg_dump`/restore into a new cluster, not a setting.
- Backups: `C:\HotelHR\backups` is the default backup folder on a fresh installation.

The installer asks Windows for administrator rights before it copies anything, because `C:\HotelHR` is a protected folder. The Windows prompt (UAC) is shown in the language of Windows itself, and the setup wizard follows the Windows display language too, Arabic or English. If elevation is refused, setup stops before it changes anything and says so; it does not fail halfway through a copy.

The application does not block startup when a path is outside `C:\HotelHR`; it shows a visible warning instead. The Backup & Restore page warns when the database data directory reported by PostgreSQL is outside `C:\HotelHR`, and when the backup folder had to fall back to the per-user application data folder because `C:\HotelHR\backups` was not writable.


## First installation
1. Open the project folder.
2. Open PowerShell in the project folder.
3. Run:
   Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
   .\scripts\windows\setup.ps1
4. Setup creates a project-local virtual environment and installs dependencies.
5. Enter PostgreSQL connection details; the password is requested as hidden input. The setup accepts loopback database hosts only and rejects remote database servers.
6. Setup writes .env only when it does not already exist.
7. Setup applies migrations, seeds missing standard departments and configured shift patterns, and creates the first administrator.
8. A desktop shortcut named M.Y. Business Hotel HR is created after successful setup.

## Reports
Reports are generated manually by the administrator and saved locally as Excel or PDF. There is no automatic report email or scheduled report job in the initial release.

## Daily start and stop
- Double-click the M.Y. Business Hotel HR desktop icon. It opens the program in its own window (no tabs, no address bar), using Microsoft Edge (built into Windows 10) or Google Chrome. No PowerShell window is shown.
- If neither Edge nor Chrome can be opened, the program opens in the normal browser and shows a short message. In that case closing the page does not stop the program: use the stop icon.
- Closing the program window stops the whole program. This is Mo's decision (WhatsApp, 2026-11-29 12:33, his reply "2" to an explicit 1-or-2 question; `CLOSE_WINDOW_STOPS_PROGRAM = True` in `app/launcher.py`, switchable for a later background mode). A window that ends within 5 seconds is treated as a browser hand-off and does not stop it. Not yet verified on a real Windows machine.
- To stop it another way, use the "Stop" desktop icon. (The icon runs `scripts\windows\stop.ps1`: it closes this install's own program window, waits up to 20 seconds, then ends only this install's program. This is a writer proposal, not confirmed by Mo. It is checked only as text on Linux: it MUST be tested on a real Windows machine, including a folder name with spaces or square brackets and a second program copy on the same PC, before anyone relies on it.) `scripts\windows\start.ps1` is the old developer path (browser tab, Ctrl+C); the normal route is the desktop icon.
- The messages shown before login (port busy, wrong folder, could not start) follow the environment variable MYHOTEL_LANG: `ar`, `en` or `zh`, each message in one language only. Arabic is the default. This mechanism is a writer default, not confirmed by Mo.
- PostgreSQL must be running before starting the application.

The application binds only to127.0.0.1 over HTTP. This launcher does not configure TLS, LAN/mobile access or three-device synchronization. Do not expose it publicly. Mobile access is no longer planned: Mo cancelled it for good on 2026-11-28 20:37 (his own channel). Responsive small-screen layout stays.

## Automatic backup schedule (separate step)
Setup does NOT schedule automatic backups. After the first installation, and after the backup folder is set inside the app (Backup & Restore page), run once in PowerShell:
   .\scripts\windows\install_backup_tasks.ps1
This installs the Windows scheduled tasks (daily 14:00, weekly Sunday 14:30, quarterly 15:00). They run as the Windows user who installed them, with limited rights, and only while that user is signed in. The laptop must stay on and signed in at the backup hour (14:00). Backups write to a folder on the machine's own disk, so no external drive has to be connected; copy a backup to a flash drive from the backup page when a copy off the machine is wanted. If a run is missed (laptop off, or nobody signed in), it runs when the laptop next starts and the user signs in. Catch-up is one missed run per task, not one per missed day (three missed days give one daily backup). Each run is stopped after 2 hours; if the largest backup ever needs longer, raise PT2H in the script and rerun it. The 2-hour value is a guess until the first full-size backup is timed on the hotel laptop. Verify afterwards: open Task Scheduler and confirm the M.Y. Business Hotel backup tasks exist and are enabled, then create one manual backup from the app and confirm it appears as a verified success in the backup history. Until these tasks are installed and verified, backups are manual only.

## Backup encryption
Set the backup encryption passphrase from the app's Backup & Restore page before relying on backups. New backups are then stored encrypted (.zip.enc) and restore asks for the passphrase. Keep the passphrase safe: losing it makes encrypted backups unrecoverable. The recovery key file backup_encryption_key.json written beside the backups lets a fresh reinstall unlock them with the passphrase; do not delete it.

Changing the passphrase later re-wraps the same data key, so every archive - old and new - stays openable with the new passphrase, and the key file beside the backups is updated automatically. Any older copy of backup_encryption_key.json you kept elsewhere before the change still unlocks the archives with the OLD passphrase: delete such stale copies wherever they exist, exactly as you would destroy a written-down old passphrase.

Restoring an archive created BEFORE a passphrase change also restores the encryption settings stored inside it: the passphrase that was active at that backup's creation becomes the active one again. The data key never changes, so all archives remain openable. Safe next steps after restoring such an archive:

- Immediately change the passphrase on the Backup & Restore page: enter the restored archive's era passphrase as the current one, then your preferred new passphrase. Everything returns to your newest passphrase and the key file refreshes automatically.
- If you no longer remember the archive-era passphrase, preserve the newer recovery key file before restoring. On an accountless disaster restore, the exact newer recovery record that successfully opened the archive can prove possession once at first sign-in, together with the account password. Password-change and recovery-code regeneration restrictions still apply. This does not change the active backup encryption record: it remains the archive-era record. No supported encryption-reset command is shipped. Do not edit database settings or discard any recovery record to work around a forgotten phrase.
- A reset is not a passphrase change: resetting the encryption settings creates a brand-new data key (a new epoch). Future backups are encrypted with the new key, while existing archives stay tied to the old key and open only with their own epoch's passphrase and key file. Never discard an old epoch's key file and passphrase while its archives are still needed.
- Keep each epoch's key file clearly separated: rename the preserved copy with its date (for example backup_encryption_key_2026-11.json) or keep it in a dated folder, never save it over the current file and never write one epoch's file over another - losing your only copy of an epoch's key file means losing the ability to open that epoch's archives. When you actually need to restore an archive from an older epoch, copy that epoch's key file into the backup folder under the expected name backup_encryption_key.json (leaving your separated original untouched), restore with that epoch's passphrase, then put the current key file back.
- If the active passphrase is lost entirely with no suitable key file copy preserved, encrypted backups become unrecoverable, exactly as with a forgotten passphrase.

### Disaster recovery on a fresh PC

After a total loss the new installation's database is empty, so the web page has no backup entries to select. Use the recovery command instead:

1. Install the app and PostgreSQL as above. Before running the recovery command, configure backup encryption on the target installation through Backup & Restore. The command refuses an unconfigured target because it must create an encrypted pre-restore snapshot. A completely unconfigured empty database is not supported by this command. Preserve the source archive recovery record before configuring the target; do not overwrite the only source key file with the target installation's file. Normal setup creates a target administrator. Restoring with that existing account uses current-credential carry-over and archive-only account locks, not the accountless one-use proof branch.
2. Plug in the backup drive and locate the archive (for example `E:\backups\manual\mybusinesshotel_manual_....zip.enc`).
3. Stop the running application with the Stop desktop icon (or close its window). Open PowerShell in the project folder and use the interpreter where setup installed the dependencies (activation is not required):
   `& .\.venv\Scripts\python.exe -m app.restore_cli --archive "E:\backups\manual\<archive>.zip.enc"`
   The standard setup script does not provision an accountless recovery target; this command does not create one. The interface language defaults to Arabic; add `--lang en` or `--lang zh` to switch (or set MYHOTEL_LANG).
   The command applies schema migrations, saves the backup location when it is not configured yet, asks for the encryption passphrase (it unlocks the archive through the backup_encryption_key.json file beside the backups), and asks you to type RESTORE before replacing the database - with the same verified pre-restore snapshot and automatic rollback as the web page.
4. For the normal setup path, sign in with the target administrator credentials created before restore. Archive-only accounts remain locked. The current system administrator opens each one with "Reset password" next to the account (it asks for a written reason and the administrator's own password). That one action issues a one-time password, activates the account and closes its old sessions, and the account owner sets a personal password at first sign-in. Plain "Activate" is refused for these accounts, so an old archive password can never sign in. Each step is recorded in the audit log. The owner chose this one-step, administrator-only way over splitting it in two or requiring a second administrator. You do not need the archive-era backup phrase merely to sign in on that path. The active backup-encryption record still returns to archive time, so a forgotten archive-era phrase remains a separate limitation for changing backup encryption; no reset command is supplied. Do not delete accounts to try to reach the accountless path. For a separately provisioned accountless target only, sign in with the archive account password and the phrase for the exact recovery record used to open the archive. This possession check is one-use; it does not skip password changes or recovery-code regeneration. Legacy restores without this proof still require the archive-era phrase. Verify employees, attendance, and payroll data.

## Upgrades, and going back

Upgrading to a newer build is supported: the database updates are applied by the installer during install or upgrade, not when the program starts. Running the program from `start.ps1` on a database that has not been updated does not start it: the launcher compares the database revision with the program's own and, when they differ, shows one sentence saying the database needs an upgrade and to run `setup.ps1`. The startup check runs on every environment except an exact `APP_ENV=test` run, which exists for the automated tests only; no other value turns it off. Going back to a migration older than `0063` is not supported, and `alembic downgrade` refuses it by name instead of reporting a step back that did not happen. The supported way back is restoring the backup taken before the change, from the Backup & Restore page (enter the reason and type `RESTORE`), which is the approved and tested route.

The installer never reuses a previous installation folder (`UsePreviousAppDir=no`). A machine that already has an older copy must have that copy uninstalled first; the data and the backups in `C:\HotelHR` stay where they are. Moving from a per-user install to an administrator install over an existing installation needs that uninstall too, because the elevated installer cannot see the older per-user copy. A copy installed per user keeps its backups in `%LOCALAPPDATA%\M.Y. Business Hotel Backups`, and the uninstall does not delete them: the backup page still lists them from that folder, and they can be restored from there.

## Backup and restore acceptance
Before production use, verify backup creation, SHA-256/integrity validation, that no backup is ever deleted automatically, restore confirmation and audit, automatic pre-restore backup, successful restore verification, and rollback after an intentionally failed restore in a disposable test database.

## Troubleshooting
- .env contains database credentials and the session secret. Never commit or share it.
- If database connection fails, verify PostgreSQL is running and the database credentials are correct.
- If port 8000 is in use, stop the other local process.
- /health reports database connectivity only; it does not certify release readiness.

## Release limitation
This branch contains reviewed development preparations, but it is not production-accepted until the final acceptance gates in docs/PROJECT_HANDOFF.md are executed. Use synthetic records only until then.

## Unattended installs

A normal install runs `scripts\windows\setup.ps1` at the end and stops with a message if it fails. The installer reads
the script's exit code, and a failure ends the installer with a non-zero exit code instead of the "Setup completed
successfully" page: Inno Setup ignores a non-zero exit code from a `[Run]` entry, and `Abort` does not stop Setup from
`ssPostInstall`, so the step runs from `[Code]` and calls `ExitProcess(1)`.

An unattended install (`/VERYSILENT`) runs that step only when it can: with `MYHOTEL_SETUP_ADMIN_USER` and
`MYHOTEL_SETUP_ADMIN_PASSWORD` both set in the environment it runs `setup.ps1 -Silent` and fails loudly if the script
returns an error. Without them there is no way to create an administrator, so the install fails rather than skipping.
If they are not set, the installer writes `C:\HotelHR\program\SETUP-NOT-RUN.txt` next to the program and exits with a
non-zero code: a silent install with no administrator is a failed install, not a finished one. Run
`scripts\windows\setup.ps1` once, signed in as an administrator, before the program is used. The note is written only
when no administrator was created, and it is deleted when the configuration step succeeds.

## دليل التركيب بالعربي (المصدر الأساسي لمحمد)

النسخة الإنجليزية تحت زي ما هي؛ القسم ده هو اللي محمد بيقراه، ومكتوب بنفس خطوات الكود فعليًا.

### ١) لابتوب الفندق (الجهاز الرئيسي)

1. شغّل المثبّت على ويندوز وأنت داخل بحساب مدير. المثبّت بيعمل كل حاجة من غير أسئلة.
2. المثبّت بيسأل نفسه سؤالين لازم يكونوا متوفرين قبل التشغيل: رابط قاعدة البيانات (`MYHOTEL_SETUP_DATABASE_URL`) ومفتاح الجلسات (`MYHOTEL_SETUP_SESSION_SECRET`، ٣٢ حرف على الأقل). لو أي واحد منهم ناقص، التركيب بيفشل وبيتكتب ملف `SETUP-NOT-RUN.txt` جنب البرنامج، ومفيش مدير بيتعمل. **ده مقصود:** تركيب من غير مدير = تركيب فاشل، مش تركيب ناقص.
3. المثبّت بيكتب ملف `.env` جاهز على الإنتاج: `APP_ENV=production`، الكوكيز مش insecure، والبرنامج سامع على `127.0.0.1` بس.
4. المثبّت بيكتب كمان سطور المزامنة: `SYNC_ENABLED=true`، `SYNC_DEVICE_ROLE=main`، `SYNC_DEVICE_ID=main`. يعني اللابتوب بيبقى **الجهاز الرئيسي** من أول لحظة، من غير سطر يدوي.
5. بعد الكتابة، المثبّت بيطبع نتيجة فحص السطور التلاتة: `sync setting check: all three lines are present` ومعاها الدور والمعرّف اللي اتكتبوا فعلاً. ولو الجهاز عنده `.env` قديم من قبل المزامنة، المثبّت بيحتفظ بيه وبيطبع نفس الفحص: لو أي سطر ناقص بيسمّيه، وبيقول إن صفحات المزامنة مش هتكون موجودة على الجهاز ده، وبيطبع القيم اللي تتحط على الجهاز الرئيسي (`SYNC_DEVICE_ROLE=main` و`SYNC_DEVICE_ID=main`) والقيم اللي تتحط على أي جهاز تاني (`SYNC_DEVICE_ROLE=secondary` واسم الجهاز نفسه).
6. بعد التركيب: افتح البرنامج، اعمل أول مدير، وادخل. خد نسخة احتياطية قبل أي إدخال حقيقي.

> ليه الخطوة ٤ مهمة: لو المزامنة مقفولة، مسارات المزامنة مش موجودة أصلاً في البرنامج، وأي جهاز تاني مش هيلاقي حاجة يكلّمها. من غير السطور دي محمد مش هيعرف سبب المشكلة، لأن كل جهاز هيشتغل لوحده عادي.

### ٢) الجهاز التاني (بعد شهر لـ٤ شهور)

على الجهاز الرئيسي:

1. اتأكد إن `.env` فيه `SYNC_ENABLED=true` وأعد تشغيل البرنامج.
2. شغّل مستمع الشبكة للأجهزة التانية: `SYNC_LAN_ENABLED=true` مع عنوان الجهاز الرئيسي الثابت في الشبكة المحلية في `SYNC_LAN_HOST`، وأعد التشغيل، واتأكد إن الجهاز التاني بيوصل له على شبكة الفندق.
3. سجّل معرّف الجهاز الرئيسي (`SYNC_DEVICE_ID`) وكود الاقتران اللي البرنامج بيعرضه (٦ حروف).

على الجهاز الجديد:

1. ركّب بنفس المثبّت، بس **قبل** ما تشغّله حدّد: `MYHOTEL_SETUP_SYNC_ROLE=secondary` و`MYHOTEL_SETUP_SYNC_DEVICE_ID` باسم مميز (مثال `hotel-front-desk`).
2. اكتب عنوان الجهاز الرئيسي وكود الاقتران.
3. اتأكد إن سجل بتكتبه على جهاز بيظهر على التاني **قبل** ما الجهاز يشتغل شغل حقيقي.

> تحذير: جهاز بيتركب من غير `SYNC_DEVICE_ROLE` و`SYNC_DEVICE_ID` بيبقى **جهاز رئيسي تاني** بقاعدة بيانات لوحده، والاتنين مش بيتشاركوا أي بيانات. مش خطأ شكلي.

### ٣) حدود معروفة دلوقتي (لازم تتعرف قبل التلات أجهزة)

- **قرار التعارض:** لو نفس الحقل اتعدّل على جهازين، التعارض بيتحفظ للمراجعة، لكن **مفيش شاشة قرار لسه** — بيتحفظ بقيمة الجهاز الرئيسي. الشاشة بند مطلوب قبل اقتران الجهاز التاني.
- **تعديل الجهاز الخاسر:** تعديلك على الجهاز اللي خسر التعارض بيرجع لقيمة الجهاز الرئيسي، ومحتاج رسالة واضحة للمستخدم — بند مطلوب قبل اقتران الجهاز التاني.
- **صلاحيات:** جهاز بدور مساعد المدير مش بيقدر يعدّل قسم. ده صح ومقصود.
- **تعديل بيانات الموظف الأساسية من الجهاز الرئيسي بس:** الوظيفة والقسم وساعات العمل اليومية (وكذلك سنوات التأمينات وتاريخ التعيين وتاريخ الميلاد) بتتعدّل من الجهاز الرئيسي فقط. أي جهاز تاني بيقدر يعدّل الإجازات وبيانات الموظف العادية، لكن الحقول اللي بتأثر على الرواتب محجوزة للرئيسي عشان جهازين مايتعارضوش على رقم بيطلع فلوس.

## Adding the second and third device (sync)

The hotel laptop is installed first and alone. It is the main device: the installer writes
`SYNC_ENABLED=true`, `SYNC_DEVICE_ROLE=main` and `SYNC_DEVICE_ID=main` into its `.env`. With sync off
the sync routes do not exist at all, so a second device would have nothing to talk to; that is why it is
switched on at the first install rather than later by hand.

Both install paths write those three lines, and every path then prints the result of a check on the file it just
read or kept: `sync setting check: all three lines are present`, with the role and the device id actually written.
A device that already has an `.env` from before sync existed keeps that file, and the same check names the missing
lines there and prints the values the main device needs and the values every other device needs. Without those
lines the sync pages do not exist on that device at all, and nothing on the screen says why.

When the second device is added, on the main device:

1. Confirm `SYNC_ENABLED=true` in `.env` and restart the program.
2. Turn on the network listener for the other devices (`SYNC_LAN_ENABLED=true` with the main device's fixed
   LAN address in `SYNC_LAN_HOST`), restart, and confirm the other device can reach it on the hotel network.
3. Note the main device's id (`SYNC_DEVICE_ID`) and the pairing code the program shows.

### The main device's key fingerprint, before the second device pairs

Trust on the network path is manual, by fingerprint. Without it the pairing is refused at once.

1. On the main device, after `SYNC_LAN_ENABLED=true` is in `.env` (the command refuses with `lan_access_is_off` when it is not): `python -m app.sync_lan_server fingerprint`. It prints the address, for example `address: https://192.168.1.50:8443`, and `key fingerprint: C66C-8A6A-...`.
2. On the second device, at pairing time: `pair --url https://<main address>:8443 --key-fingerprint C66C-...`. Without the fingerprint the pairing is refused: `{"kind":"setup","reason":"key_fingerprint_required"}`.
3. The fingerprint is kept in the device's state file, and any later certificate with a different fingerprint is refused.

If only one of the two certificate files is present, the listener refuses to start on purpose - "sync TLS key and certificate must both exist or both be absent" - rather than make a new key, because a new key would end every pairing.

The network port does not serve the application: `/login`, `/` and `/employees` all answer 404 there. Six routes are allowed and nothing else: `pairing/redeem`, `pairing/status`, `device/ping`, `pull`, `push`, `rebaseline`. Opening the port to the hotel network does not open the program.

On the new device:

1. Install with the same installer, setting `MYHOTEL_SETUP_SYNC_ROLE=secondary` and a unique
   `MYHOTEL_SETUP_SYNC_DEVICE_ID` (for example `hotel-front-desk`) before running setup.
2. Enter the main device's address and the pairing code.
3. Check that a record written on one device appears on the other before the device is used for real work.

A secondary device does not make its own reference data or its own staff. The departments, the leave types, the employees
and the leave records all come from the main device when the new one pairs. Do not run `scripts/seed_departments.py` on a
device that will be paired: the eight standard departments would exist twice under two identities, and the program would
have to match them by name. That matching exists as a safety net for a device that already ran the script, not as the
intended setup. A secondary device must not create employees before it is paired either: two devices that each typed staff
before pairing hold real, conflicting records, and merging those automatically would show a person twice or change a code
with a salary and leave history behind it. That decision belongs to a person on the main device.

### A device that was reformatted, or whose state file was deleted

A wiped laptop cannot pair on its own: the main device must revoke the old device first. The order, verified step by step:

1. On the main device, the system administrator revokes the old device from the sync page: `POST /sync/devices/{device_id}/revoke` answers `{"status":"revoked"}`.
2. The second device runs `pair` and stops at `{"kind":"pending","fingerprint":"..."}`, waiting for approval. It prints an eight-digit fingerprint and keeps its own token in the `.pending` file beside its state file.
3. On the main device, the system administrator compares those digits with the ones on the second device's screen and presses **approve** on the «طلبات إعادة ربط الأجهزة» page: `POST /sync/pairing/{slot}/approve`. A rejection, or a request that expires, answers with one generic refusal and removes the pending file.
4. The second device finishes with `pair --finish` and repeats the command until it answers `{"kind":"applied","device_id":"...","role":"..."}`.

Revoking stops that device only; nothing it already sent is touched.

Editing an employee's structural fields - job title, department, daily work hours, insurance years,
hire date and birth date - is reserved to the main device. Another device can edit leave and ordinary
employee data, but those fields feed payroll, so two devices are not allowed to disagree about them.

A device that is installed without those two values becomes a second main device. That is not a cosmetic
mistake: it holds its own database and the two never share data.
