"""The interactive branch of setup.ps1 is the only one a person ever runs.

Mo types five answers at his own laptop. CI proved the silent path and left this one
proven by reading, which is backwards for the path that matters to the person installing.
A test-only answers file lets the install job run the real branch with nobody at the
console; this pins the wiring so the proof cannot drift away from the code.
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SETUP = ROOT / "scripts" / "windows" / "setup.ps1"
WORKFLOW = ROOT / ".github" / "workflows" / "windows-installer-compile.yml"


def _setup():
    return SETUP.read_text(encoding="utf-8-sig")


def test_the_answers_parameter_exists_and_is_inert_unless_passed():
    text = _setup()
    assert "param([switch]$Silent, [string]$AnswersFile)" in text
    assert "$Answers = $null" in text
    assert "if ($AnswersFile) {" in text
    assert text.count("Get-Content -LiteralPath $AnswersFile") == 1


def test_every_database_answer_can_come_from_the_file():
    text = _setup()
    for key in ("host", "port", "name", "user"):
        assert 'Read-Answer "%s"' % key in text
    assert "$DbPassword = [string]$Answers.password" in text
    # Two Read-Host calls remain: the fallback inside Read-Answer, and the hidden password prompt.
    assert text.count("Read-Host") == 2


def test_an_interactive_install_still_prompts_when_no_file_is_passed():
    text = _setup()
    assert "return (Read-Host $Prompt)" in text
    assert 'Read-Host "Database password" -AsSecureString' in text


def test_the_install_job_runs_the_three_interactive_cases():
    workflow = WORKFLOW.read_text(encoding="utf-8")
    assert "Prove the interactive branch end to end (answers file)" in workflow
    assert "'-AnswersFile'" in workflow
    for label in ("dead-port", "wrong-password", "correct-answers"):
        assert '"%s"' % label in workflow
    assert "A dead port still wrote .env." in workflow
    assert "A dead port was reported as a credentials failure." in workflow
    assert "The interactive branch runs end to end" in workflow


def test_the_installer_ships_no_answers_file():
    iss = (ROOT / "installer" / "MYBusinessHotelHR.iss").read_text(encoding="utf-8", errors="replace")
    assert "AnswersFile" not in iss
    assert ".json" not in iss.lower()


def test_the_proof_leaves_nothing_behind_and_cannot_reach_the_real_install():
    workflow = WORKFLOW.read_text(encoding="utf-8")
    assert "Remove-Item -Recurse -Force $scratch" in workflow
    assert "The scratch copy of the install survived the proof." in workflow
    assert "The proof changed the real install's .env." in workflow
    assert "Something is listening on 55999 after the proof." in workflow
    assert "Expected the CI PostgreSQL to be the only listener on port $pgPort" in workflow
