"""The instrument that names a stalled test, proved by stalling one.

A Windows session was killed at the 1500 s cap on 15 Dec 2026 and the log could not say which test it died in: pytest
collects a test's own output and loses it with the process. The runner now hands the tests a progress file, every test
appends the line it starts on, and a thread ends the process when one test overruns. This file runs that machinery on a
test that never returns, so a silent break in it is caught here instead of in another fifteen-minute kill.
"""
import os
import subprocess
import sys
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _run_probe(tmp_path, body: str, hang_seconds: int):
    """Run one probe test file under the repository conftest and return (exit code, progress file text).

    The probe lives beside the real tests, under a name ordinary collection skips, because the conftest's fixtures
    reach for the repository through its own location - a copy elsewhere looks for the migrations in the wrong place.
    """
    probe = ROOT / "tests" / f"_ci_hang_probe_{uuid.uuid4().hex[:8]}.py"
    probe.write_text(body, encoding="utf-8")
    progress = tmp_path / "progress.log"
    env = dict(os.environ, PYTHONPATH=str(ROOT), CI_TEST_PROGRESS="1",
               CI_TEST_PROGRESS_FILE=str(progress), TEST_HANG_SECONDS=str(hang_seconds), PYTHONUNBUFFERED="1")
    try:
        completed = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", str(probe)],
                                   cwd=ROOT, env=env, capture_output=True, text=True, timeout=120)
    finally:
        probe.unlink(missing_ok=True)
    return completed.returncode, progress.read_text(encoding="utf-8") if progress.exists() else ""


def test_a_stalled_test_is_named_and_the_process_ends(tmp_path):
    code, progress = _run_probe(tmp_path, "import time\n\ndef test_this_one_stalls():\n    time.sleep(120)\n", 2)
    assert code == 97, f"the watchdog did not end the process: exit {code}, progress {progress!r}"
    assert "HANG" in progress and "test_this_one_stalls" in progress


def test_every_test_writes_the_line_it_starts_on(tmp_path):
    code, progress = _run_probe(tmp_path, "def test_one():\n    pass\n\ndef test_two():\n    pass\n", 60)
    assert code == 0, f"the probe did not pass: exit {code}, progress {progress!r}"
    assert "START" in progress and "test_one" in progress and "test_two" in progress
