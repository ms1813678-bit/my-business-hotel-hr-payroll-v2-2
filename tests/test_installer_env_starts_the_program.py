"""The settings the installer writes must start the program, on both install paths (Main, 9 Dec 2026).

Two installer defects reached the hotel laptop in one hour: setup.ps1 wrote SYNC_DEVICE_ID=hotel-main while the
settings refused any main-device id but "main", and the interactive branch wrote no sync lines at all, so the program
opened with sync_enabled=False and no /sync routes. Nothing tested the values the installer actually writes.

This test reads both branches of scripts/windows/setup.ps1, loads each one through the real settings validator, and
fails if a written variable is not a setting (a typo in a name is silently ignored by the settings loader), if the
two branches write different keys, or if sync comes out off.
"""
import re
from pathlib import Path

SETUP = Path(__file__).resolve().parents[1] / "scripts" / "windows" / "setup.ps1"
SOURCE = SETUP.read_text(encoding="utf-8-sig")
PASSED_IN = {"DATABASE_URL": "postgresql+psycopg://postgres@127.0.0.1:5432/hotel"}


# Variables setup.ps1 computes rather than defaulting to a literal; only their shape matters here.
COMPUTED = {"DatabaseUrl": PASSED_IN["DATABASE_URL"], "SessionSecret": "x" * 40}


def _variable_default(name: str) -> str:
    """The literal setup.ps1 falls back to when the environment variable is not set."""
    if name in COMPUTED:
        return COMPUTED[name]
    match = re.search(r"\$" + name + r"\s*=\s*if\s*\(.*?\)\s*\{.*?\}\s*else\s*\{\s*'([^']*)'\s*\}", SOURCE)
    assert match, f"no literal default for ${name} in setup.ps1"
    return match.group(1)


def _value(key: str, expression: str) -> str:
    expression = expression.strip()
    if expression.startswith('"') and expression.endswith('"'):
        return expression[1:-1]
    if expression.startswith("$env:MYHOTEL_SETUP_"):
        return PASSED_IN.get(key, "x" * 40)
    if not expression.startswith("$"):
        return expression
    return _variable_default(expression.lstrip("$"))


def silent_branch() -> dict[str, str]:
    block = SOURCE.split("$EnvLines = @(", 1)[1].split("\n    )", 1)[0]
    values = {}
    for line in block.strip().splitlines():
        line = line.strip().rstrip(",")
        # An element built with + is parenthesised, because PowerShell splits 'KEY=' + $value into two elements
        # inside an array literal (CI run #127).
        if line.startswith("(") and line.endswith(")"):
            line = line[1:-1].strip()
        literal = re.fullmatch(r"'([A-Z_]+)=(.*)'", line)
        if literal:
            values[literal.group(1)] = literal.group(2)
            continue
        concatenated = re.fullmatch(r"'([A-Z_]+)='\s*\+\s*(.+)$", line)
        assert concatenated, f"unreadable installer line: {line}"
        key, expression = concatenated.groups()
        values[key] = _value(key, expression)
    return values


def interactive_branch() -> dict[str, str]:
    block = SOURCE.split('$EnvContent = @"', 1)[1].split('\n"@', 1)[0]
    values = {}
    for line in block.strip().splitlines():
        key, _, expression = line.partition("=")
        assert key.isupper(), f"unreadable installer line: {line}"
        values[key] = _value(key, expression)
    return values


def _settings(values, tmp_path):
    from app.config import Settings

    env_file = tmp_path / ".env"
    env_file.write_text("\n".join(f"{k}={v}" for k, v in values.items()) + "\n", encoding="utf-8")
    return Settings(_env_file=str(env_file))


def test_both_install_paths_write_the_same_variables():
    assert silent_branch().keys() == interactive_branch().keys()


def test_every_variable_the_installer_writes_is_a_setting():
    from app.config import Settings

    unknown = sorted(k for k in silent_branch() if k.lower() not in Settings.model_fields)
    assert unknown == [], f"installer writes variables the program never reads: {unknown}"


def test_silent_install_settings_start_the_program(tmp_path):
    settings = _settings(silent_branch(), tmp_path)
    assert settings.sync_enabled is True
    assert settings.sync_device_role == "main"
    assert settings.sync_device_id == silent_branch()["SYNC_DEVICE_ID"]


def test_interactive_install_settings_start_the_program(tmp_path):
    settings = _settings(interactive_branch(), tmp_path)
    assert settings.sync_enabled is True
    assert settings.sync_device_role == "main"
    assert settings.sync_device_id == interactive_branch()["SYNC_DEVICE_ID"]


def test_secondary_device_may_not_take_the_main_name():
    import pytest

    from app.config import Settings

    with pytest.raises(ValueError, match="secondary device must not be main"):
        Settings(database_url="postgresql+psycopg://postgres@127.0.0.1:5432/hotel",
                 session_secret="x" * 40, sync_enabled=True, sync_device_role="secondary",
                 sync_device_id="main")


def test_a_mistyped_key_in_the_env_file_is_named_at_startup(tmp_path, capsys):
    """extra="ignore" means a wrong name changes nothing silently. It must be said out loud instead (Main, 9 Dec 2026)."""
    from app.config import env_file_keys, unknown_env_keys, warn_unknown_env_keys

    values = dict(silent_branch())
    assert unknown_env_keys_for(values, tmp_path) == []
    values["SYNC-DEVICE-ROLE"] = "main"          # a dash instead of an underscore: read by nothing
    env_file = tmp_path / "mistyped.env"
    env_file.write_text("\n".join(f"{k}={v}" for k, v in values.items()) + "\n", encoding="utf-8")
    assert "SYNC-DEVICE-ROLE" in env_file_keys(str(env_file))
    assert unknown_env_keys(str(env_file)) == ["SYNC-DEVICE-ROLE"]
    warn_unknown_env_keys(str(env_file))
    printed = capsys.readouterr().err
    assert "SYNC-DEVICE-ROLE" in printed and "غير معروف" in printed


def unknown_env_keys_for(values, tmp_path):
    from app.config import unknown_env_keys

    env_file = tmp_path / "known.env"
    env_file.write_text("\n".join(f"{k}={v}" for k, v in values.items()) + "\n", encoding="utf-8")
    return unknown_env_keys(str(env_file))


def test_every_installer_step_shows_what_it_printed():
    """Main, 9 Dec 2026: initialize_database exited non-zero with no output and the script answered with a guess about
    the Windows service. A step's own output is the only evidence of the real cause, so every step shows it."""
    assert "& $VenvPython -m scripts.initialize_database" not in SOURCE
    for step in ("scripts.initialize_database", "scripts.seed_departments", "scripts.seed_shifts"):
        assert f"Invoke-PythonStep @('-m', '{step}')" in SOURCE, step
    assert "Invoke-PythonStep @('-m', 'scripts.create_admin', '--skip-if-exists', '--silent')" in SOURCE
    # The helper keeps stdout and stderr and prints them before any sentence is chosen.
    # The capture lives in Invoke-NativeOutput, which Invoke-PythonStep calls; reading the wrong function made this
    # assertion pass over nothing.
    helper = SOURCE.split("function Invoke-NativeOutput", 1)[1].split("\n}", 1)[0]
    assert "2>&1" in helper and "Write-Host $Output" in helper
    assert "return Invoke-NativeOutput { & $VenvPythonPath @StepArguments }" in SOURCE
    assert "initialize_database exit code: " in SOURCE


def test_the_silent_install_probes_the_port_like_the_interactive_one():
    """The silent path skipped the probe, so a cluster started by pg_ctl (not a Windows service) got "the PostgreSQL
    service is not running" while its own log said it was ready. One helper answers for all three install paths."""
    silent = SOURCE.split("if (-not (Test-Path \".env\") -and $Silent) {", 1)[1].split("elseif (-not (Test-Path \".env\"))", 1)[0]
    assert "$ParsedPort, $PortListening = Get-DatabasePortState $env:MYHOTEL_SETUP_DATABASE_URL" in silent
    assert "$ParsedPort, $PortListening = Get-DatabasePortState $ExistingUrl.Matches[0].Groups[1].Value" in SOURCE
    # "the service is not running" is only reachable when nothing answered on the port; when something answered, the
    # sentence is about credentials, because a server started any other way still answers.
    tail = SOURCE.split("$DbExit = Invoke-PythonStep @('-m', 'scripts.initialize_database')", 1)[1]
    guard = tail.split("$Service = Get-Service", 1)[0]
    assert "if (-not $PortListening) { Write-SetupFailure \"port\" $ParsedPort }" in guard
    assert 'Write-SetupFailure "credentials"' in guard
    service_check = tail.split("$Service = Get-Service", 1)[1].split("Write-SetupFailure \"credentials\"", 1)[0]
    assert 'Write-SetupFailure "postgresql"' in service_check


def test_the_installer_prints_the_env_it_wrote_with_the_password_masked():
    """Main, 9 Dec 2026: whether the port and the password reached the .env is the question, and the log gets copied off
    the machine when an install fails, so the URL is printed with the password replaced by its length."""
    assert "function Show-EnvSummary" in SOURCE
    silent = SOURCE.split("if (-not (Test-Path \".env\") -and $Silent) {", 1)[1].split("elseif (-not (Test-Path \".env\"))", 1)[0]
    assert "Show-EnvSummary $env:MYHOTEL_SETUP_DATABASE_URL $SilentSecretLength" in silent
    interactive = SOURCE.split("$EnvContent = @\"", 1)[1]
    assert "Show-EnvSummary $DatabaseUrl $SessionSecret.Length" in interactive
    body = SOURCE.split("function Show-EnvSummary", 1)[1].split("\n}", 1)[0]
    assert "DATABASE_URL in .env: \" + $Shown" in body and "password of " in body and "characters>" in body
    assert "SESSION_SECRET length: " in body
