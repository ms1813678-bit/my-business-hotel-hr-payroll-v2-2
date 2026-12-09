from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_windows_setup_assets_exist():
    assert (ROOT / "scripts" / "windows" / "setup.ps1").is_file()
    assert (ROOT / "scripts" / "windows" / "start.ps1").is_file()
    assert (ROOT / "scripts" / "generate_monthly_report.py").is_file()
    assert (ROOT / "docs" / "WINDOWS_INSTALL.md").is_file()


def test_windows_setup_preserves_existing_env_and_uses_secure_database_password_prompt():
    setup = (ROOT / "scripts" / "windows" / "setup.ps1").read_text(encoding="utf-8")
    assert 'if (-not (Test-Path ".env"))' in setup
    assert 'Read-Host "Database password" -AsSecureString' in setup
    assert "secrets.token_urlsafe(48)" in setup
    assert "scripts.initialize_database" in setup
    assert "scripts.seed_departments" in setup
    assert "scripts.seed_shifts" in setup
    assert "Database port must be a number between 1 and 65535." in setup
    assert "scripts.create_admin --skip-if-exists" in setup
    assert "APP_ENV=production" in setup and "APP_ENV=development" not in setup
    assert "ALLOW_INSECURE_LOCAL_COOKIES=false" in setup


def test_windows_launcher_is_local_and_manual():
    launcher = (ROOT / "scripts" / "windows" / "start.ps1").read_text(encoding="utf-8")
    assert "--host 127.0.0.1" in launcher
    assert "--port 8000" in launcher
    assert "uvicorn app.main:app" in launcher
    assert "Start-Process" in launcher
    assert "schtasks" not in launcher.lower()




def test_windows_setup_has_balanced_powershell_blocks():
    setup = (ROOT / "scripts" / "windows" / "setup.ps1").read_text(encoding="utf-8")
    # Catch the most common accidental corruption: an unfinished conditional or here-string.
    assert "if (-not [int]::TryParse($DbPortInput, [ref]$ParsedPort)" in setup
    assert '$EnvContent = @"' in setup
    assert setup.count('$EnvContent = @"') == 1
    assert setup.count('"@') == 1


def test_monthly_reports_remain_manual_and_no_scheduled_report_task_is_installed():
    setup = (ROOT / "scripts" / "windows" / "setup.ps1").read_text(encoding="utf-8")
    docs = (ROOT / "docs" / "WINDOWS_INSTALL.md").read_text(encoding="utf-8")
    task_scripts = list((ROOT / "scripts" / "windows").glob("*report*task*.ps1"))

    assert not task_scripts
    assert "generated manually by the administrator" in setup
    assert "no automatic report email or scheduled report job" in docs.lower()
    assert "register_monthly_report_task.ps1" not in setup

def test_windows_setup_rejects_non_local_database_hosts():
    setup = (ROOT / "scripts" / "windows" / "setup.ps1").read_text(encoding="utf-8")
    assert '$DbHost -notin @("127.0.0.1", "localhost", "::1")' in setup
    assert "PostgreSQL must run on this computer." in setup


def test_the_silent_install_writes_the_same_production_env_as_the_interactive_one():
    """The hotel device runs the silent branch, so that branch must write APP_ENV=production too (reviewer3 M13)."""
    setup = (ROOT / "scripts" / "windows" / "setup.ps1").read_text(encoding="utf-8")
    silent = setup.split('if (-not (Test-Path ".env") -and $Silent) {', 1)[1].split("elseif", 1)[0]
    for line in ('APP_NAME="M.Y. Business Hotel HR"', "APP_ENV=production", "ALLOW_INSECURE_LOCAL_COOKIES=false",
                 "APP_HOST=127.0.0.1", "APP_PORT=8000", "DATABASE_URL=", "SESSION_SECRET="):
        assert line in silent, line
    # A silent install with no session secret is refused, not completed with the development default.
    assert 'Write-SetupFailure "session_secret"' in silent
    assert "التثبيت الصامت ناقص" in setup
    assert "The silent install is incomplete" in setup


def test_the_install_job_runs_the_silent_branch_and_checks_the_env_it_writes():
    workflow = (ROOT / ".github" / "workflows" / "windows-installer-compile.yml").read_text(encoding="utf-8")
    assert "MYHOTEL_SETUP_DATABASE_URL=" in workflow
    assert "MYHOTEL_SETUP_SESSION_SECRET=" in workflow
    assert 'if (-not $envText.Contains("APP_ENV=production"))' in workflow


def test_setup_from_inside_the_hotel_folder_stops_with_a_sentence_when_not_elevated():
    r"""Mo, 22 Nov 2026 19:27: C:\HotelHR is admin-only. Running setup there without elevation must say so and exit,
    not fail on the first write with a Windows access-denied error."""
    setup = (ROOT / "scripts" / "windows" / "setup.ps1").read_text(encoding="utf-8-sig")
    assert 'if ($ProjectRoot -like "C:\\HotelHR\\*")' in setup
    assert "IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)" in setup
    assert 'if (-not $IsAdmin) { Write-SetupFailure "elevation" }' in setup
    assert "الإعداد يحتاج صلاحيات المسؤول لأن مجلد C:\\HotelHR محمي." in setup
    assert "Setup needs administrator rights because C:\\HotelHR is a protected folder." in setup
    # the sentence pair goes through the shared failure path, which prints both languages and exits non-zero
    assert 'Write-SetupFailure "elevation"' in setup and setup.count("exit 1") >= 1


def test_the_installer_judges_setup_ps1_by_its_exit_code():
    """Main, 9 Dec 2026: the configuration step was a [Run] entry, and Inno Setup does not treat a non-zero exit code
    there as a failure - setup.ps1 could die and the wizard still closed with "Setup completed successfully", leaving
    the laptop with no administrator and no desktop icon. It runs from [Code] now, where the exit code decides."""
    iss = (ROOT / "installer" / "MYBusinessHotelHR.iss").read_text(encoding="utf-8")
    # A real section header, not the word inside a comment: the first version of this test passed while the Pascal sat
    # with no header above it, because a comment happened to contain "[Code]" (Main, 9 Dec 2026).
    assert "\n[Code]\n" in iss and "\n[UninstallRun]\n" in iss
    assert "\n[Run]\n" not in iss, "the configuration step must not be a [Run] entry: Inno ignores its exit code"
    assert "ewWaitUntilTerminated" in iss
    assert "ResultCode <> 0" in iss
    # Abort does not stop Setup from CurStepChanged(ssPostInstall): the Inno documentation lists the event functions it
    # works in and ssPostInstall is not one of them (Main, 9 Dec 2026). ExitProcess ends the installer with a code.
    assert "procedure ExitProcess(exitCode: integer); external 'ExitProcess@kernel32.dll stdcall';" in iss
    assert "ExitProcess(1)" in iss
    assert "Abort;" not in iss, "Abort does not stop Setup from ssPostInstall"
    assert "scripts\\windows\\setup.ps1" in iss
    # A silent install skips the step, so it says so where a person will find it afterwards.
    assert "SETUP-NOT-RUN.txt" in iss and "/VERYSILENT" in iss
    # The note is deleted once the configuration step succeeds, so it cannot outlive the problem it reports.
    assert "DeleteFile(SetupNotePath())" in iss
    # The silent path passes the same two variables setup.ps1 now requires.
    assert "MYHOTEL_SETUP_ADMIN_USER" in iss and "MYHOTEL_SETUP_ADMIN_PASSWORD" in iss


def test_the_ci_proves_a_failed_configuration_ends_the_installer():
    """Main, 9 Dec 2026: without a failure run in CI the installer fix is not verified - the happy path alone cannot
    show that a failed configuration stops the installer. The job installs silently with the administrator variables
    removed and requires a non-zero exit, no "Setup completed successfully" in the log, and the note file."""
    workflow = (ROOT / ".github" / "workflows" / "windows-installer-compile.yml").read_text(encoding="utf-8")
    assert "hony-negative-install" in workflow
    assert "Setup completed successfully" in workflow
    assert "SETUP-NOT-RUN.txt" in workflow
    assert "Remove-Item Env:\\MYHOTEL_SETUP_ADMIN_PASSWORD" in workflow


def test_the_installer_file_is_structurally_sound():
    """Main, 9 Dec 2026: the .iss cannot be compiled here, so it gets a structural read before anyone calls it done.

    The Pascal block has to sit under its own [Code] header - ISCC reads everything after a header as that section's
    entries - the headers have to be the expected ones in order, and begin/end have to balance.
    """
    iss = (ROOT / "installer" / "MYBusinessHotelHR.iss").read_text(encoding="utf-8")
    lines = iss.splitlines()
    headers = [line.strip() for line in lines if line.strip().startswith("[") and line.strip().endswith("]")]
    assert headers == ["[Setup]", "[Languages]", "[Dirs]", "[Files]", "[Icons]", "[UninstallRun]", "[Code]"]
    code_index = next(index for index, line in enumerate(lines) if line.strip() == "[Code]")
    before, body = "\n".join(lines[:code_index]), "\n".join(lines[code_index:])
    for keyword in ("procedure ", "function ", "begin", "ExitProcess", "const"):
        assert keyword not in before, f"{keyword!r} sits outside the [Code] section"
    # Count `end`, not `end;`: Pascal requires `end` without a semicolon before `else` (the silent/interactive Exec
    # branches do this), so counting only `end;` reports a balanced script as unbalanced.
    import re as _re
    assert len(_re.findall(r"\bbegin\b", body)) == len(_re.findall(r"\bend\b", body)), "begin/end do not balance"
    assert "Abort;" not in body
