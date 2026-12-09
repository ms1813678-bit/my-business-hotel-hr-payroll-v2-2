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
    assert "Where-Object { $_ -like 'SYNC_*' }" in after
    assert "Get-Content (Join-Path $ProjectRoot \".env\")" in after


def test_a_failing_database_step_is_not_reported_as_a_credentials_problem():
    block = SOURCE.split("$DbExit = Invoke-PythonStep @('-m', 'scripts.initialize_database')", 1)[1]
    block = block.split("Write-Stage \"seed\"", 1)[0]
    # The step's own output decides: when it printed a reason, the installer stops there instead of naming
    # another cause underneath it.
    assert re.search(r"if \(\$DbExit -ne 0\) \{\s*Write-Host \(\"initialize_database exit code: \" \+ \$DbExit\)\s*"
                     r"if \(\$script:LastStepOutput", block), block[:600]
    assert 'throw "initialize_database failed (its own output is above)."' in block
    # The credentials sentence is still there for the case where the step said nothing at all.
    assert 'Write-SetupFailure "credentials"' in block


def test_every_step_output_is_kept_for_the_caller():
    assert "$script:LastStepOutput = $Output" in SOURCE
