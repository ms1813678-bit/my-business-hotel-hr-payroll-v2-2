"""The installer asks the port before it writes .env, and never blames the password
for a port that has nothing listening on it.

Mo's laptop already runs an old PostgreSQL, so the port he types can hold nothing
(a new server installed but not started) or a different server. The clean-runner
proof cannot reach that case; this test pins the order that makes it right.
"""
from pathlib import Path

SETUP = Path(__file__).resolve().parents[1] / "scripts" / "windows" / "setup.ps1"


def _text():
    return SETUP.read_text(encoding="utf-8-sig")


def test_the_port_is_probed_before_env_is_written_and_before_any_database_call():
    """Scoped to the interactive flow: the typed port, parsed, then probed, then .env, then the database.

    The first `Test-PortListening` in the file is the definition of the helper and its use when an existing
    DATABASE_URL is read (line ~80), which is a different path from the port a person types. Comparing bare
    first-occurrence positions measured the helper's position, not this order (Main, 10 Dec 2026, 03:47).
    """
    text = _text()
    # From the moment the port is read as an answer, so a probe placed before the parse is inside the slice and fails.
    flow = text[text.index('$DbPortInput = Read-Answer "port"'):]
    parsed = flow.index("[int]::TryParse($DbPortInput")
    probe = flow.index("Test-PortListening -TargetHost")
    env_write = flow.index('[System.IO.File]::WriteAllText(')
    database = flow.index("scripts.initialize_database")
    assert parsed < probe, "the port must be parsed before it is probed"
    assert probe < env_write, "the port probe must run before .env is written"
    assert probe < database, "the port probe must run before the database is touched"
    assert flow.index("Write-SetupFailure \"port\"") < env_write, "a dead port is named before .env is written"


def test_the_port_sentence_names_the_port_and_is_arabic_first():
    text = _text()
    assert "لا توجد خدمة PostgreSQL تعمل على المنفذ {0}." in text
    assert "No PostgreSQL service is listening on port {0}." in text
    assert text.index("لا توجد خدمة PostgreSQL تعمل على المنفذ") < text.index(
        "No PostgreSQL service is listening on port")


def test_a_connection_failure_is_only_called_credentials_when_something_answered():
    """Two ways credentials is the right sentence, and neither may be reached by a dead port.

    The first credentials failure in the file is the one inside the branch that matched an authentication error in
    the step's own output - correct there, and the server has already answered. When the port is known dead, the
    port sentence has to come first (Main, 10 Dec 2026, 03:47).
    """
    text = _text()
    failure = text[text.index("scripts.initialize_database"):]
    auth_branch = failure.index("if ($script:LastStepOutput -match 'password authentication failed")
    assert auth_branch < failure.index('Write-SetupFailure "credentials"'), "credentials is only said on an auth error"
    guard = failure.index("if ($null -ne $PortListening) {")
    after = failure[guard:]
    credentials = after.index('Write-SetupFailure "credentials"')
    assert 'Write-SetupFailure "port"' in after[:credentials], "a dead port must be named before credentials"
    assert "$null -ne $PortListening" in failure


def test_a_probed_port_never_blames_the_windows_service_list():
    """Run 47278661519: a wrong password on a pg_ctl cluster was called "service not running".

    The service lookup can only explain a failure when nothing was probed, because a server
    started without a Windows service still answers on the port.
    """
    text = _text()
    failure = text[text.index("scripts.initialize_database"):]
    guarded = failure.index("if ($null -ne $PortListening) {")
    service = failure.index('Get-Service -Name "postgresql*"')
    assert guarded < service
    block = failure[guarded:failure.index('Write-SetupFailure "credentials"', guarded)]
    assert 'Get-Service' not in block, "the probe branch must not consult the service list"
