"""Every test file carries a weight in the CI timing map, on the head, not after the push.

`scripts/run_ci_suite.py` refuses to plan a Linux run when a tracked test file has no measured weight, and that refusal
killed two CI runs in a row in the first minute: two files the first time, six the next (Main, 10 Dec 2026). The check
lived inside the planner, so it only showed up after the push. This test runs the same check at the head.
"""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MAP = ROOT / "scripts" / "ci_linux_seconds.json"


def _seconds():
    return json.loads(MAP.read_text(encoding="utf-8"))["seconds"]


def test_every_test_file_has_a_measured_weight():
    weights = _seconds()
    files = sorted(str(path.relative_to(ROOT)) for path in (ROOT / "tests").glob("test_*.py"))
    assert files, "no test files found"
    missing = [name for name in files if name not in weights]
    assert missing == [], (
        "add these to scripts/ci_linux_seconds.json under 'seconds' with their measured time, or the Linux plan "
        "refuses to distribute:\n" + "\n".join(missing)
    )


def test_every_weight_is_a_positive_whole_number_of_seconds():
    bad = {name: value for name, value in _seconds().items() if type(value) is not int or value <= 0}
    assert bad == {}, bad
