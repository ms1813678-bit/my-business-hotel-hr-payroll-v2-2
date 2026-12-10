"""The installer prints what it wrote for sync, and a failing step explains itself.

Two installer runs were spent chasing the wrong cause (Main, 9 Dec 2026): the sync value it wrote was refused at
startup and printed nowhere, and an initialize_database failure was followed by "the database username or password is
wrong" even though the step had already printed its real reason.
"""
import re
from pathlib import Path

SETUP = Path(__file__).resolve().parents[1] / "scripts" / "windows" / "setup.ps1"
SOURCE = SETUP.read_text(encoding="utf-8-sig")


def test_the_installer_prints_the_sync_lines_it_wrote():
    write = SOURCE.index('[IO.File]::WriteAllText((Join-Path $ProjectRoot ".env")')
    after = SOURCE[write:write + 900]
    # The whole file is printed, so a broken .env and a sound one cannot look alike in the log.
    assert "Get-Content (Join-Path $ProjectRoot \".env\") | Write-Host" in after
    # Every element built with + is parenthesised: without the parentheses PowerShell splits 'KEY=' + $value into two
    # array elements and the value lands on its own line (CI run #127 on f7e61efb).
    assert "('SYNC_DEVICE_ROLE=' + $SyncRole)" in SOURCE
    assert "('SYNC_DEVICE_ID=' + $SyncDeviceId)" in SOURCE
    assert "if ($EnvLines.Count -ne 10)" in SOURCE


def test_a_failing_database_step_is_not_reported_as_a_credentials_problem():
    block = SOURCE.split("$DbExit = Invoke-PythonStep @('-m', 'scripts.initialize_database')", 1)[1]
    block = block.split("Write-Stage \"seed\"", 1)[0]
    # The step's own output decides: when it printed a reason, the installer stops there instead of naming
    # another cause underneath it.
    # Measured by order inside the block, not by adjacency: the regex that expected these two lines to touch broke as
    # soon as a comment and the port check were written between them, which says nothing about the installer's
    # behaviour (Main, 10 Dec 2026).
    assert 'Write-Host ("initialize_database exit code: " + $DbExit)' in block, block[:600]
    own_output = block.index("if ($script:LastStepOutput")
    credentials = block.index('Write-SetupFailure "credentials"')
    assert own_output < credentials, "the step's own output must decide before the credentials branch"
    assert 'throw "initialize_database failed (its own output is above)."' in block
    # The credentials sentence is still there for the case where the step said nothing at all.
    assert 'Write-SetupFailure "credentials"' in block


def test_every_step_output_is_kept_for_the_caller():
    assert "$script:LastStepOutput = $Output" in SOURCE


def test_a_wrong_password_still_gets_the_sentence_that_says_what_to_check():
    """The raw step output stays visible, and the person installing still reads what to do about it."""
    block = SOURCE.split("$DbExit = Invoke-PythonStep @('-m', 'scripts.initialize_database')", 1)[1]
    block = block.split('Write-Stage "seed"', 1)[0]
    auth = block.split('if ($script:LastStepOutput -and $script:LastStepOutput.Trim())', 1)[1]
    assert "password authentication failed" in auth
    assert 'Write-SetupFailure "credentials"' in auth.split('throw', 1)[0]
