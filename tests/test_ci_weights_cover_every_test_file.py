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
    from scripts.run_ci_suite import CYCLE_FILES

    weights = _seconds()
    # as_posix(): str() of a relative path uses the platform separator, so on Windows every key came back as
    # "tests\\test_x.py" and every file looked missing however right the weights were (Windows shard, 10 Dec 2026).
    files = sorted(path.relative_to(ROOT).as_posix() for path in (ROOT / "tests").glob("test_*.py")
                   if path.relative_to(ROOT).as_posix() not in CYCLE_FILES)
    assert files, "no test files found"
    missing = [name for name in files if name not in weights]
    assert missing == [], (
        "add these to scripts/ci_linux_seconds.json under 'seconds' with their measured time, or the Linux plan "
        "refuses to distribute:\n" + "\n".join(missing)
    )


def test_every_weight_is_a_positive_whole_number_of_seconds():
    bad = {name: value for name, value in _seconds().items() if type(value) is not int or value <= 0}
    assert bad == {}, bad


def test_the_map_carries_no_weight_for_a_file_that_no_longer_exists():
    """A weight for a deleted file is dead weight, and dead weight hides the next real miss.

    `tests/test_return_register_cycle.py` carries 3 seconds in the map although `scripts/run_ci_suite.py` runs it in its
    own job and never plans it per file (reviewer on 4c2caace, 10 Dec 2026). The file is alive; the weight was the extra.
    A map that is allowed to keep extras stops being evidence that every live file was measured.
    """
    from scripts.run_ci_suite import CYCLE_FILES

    weights = _seconds()
    files = {path.relative_to(ROOT).as_posix() for path in (ROOT / "tests").glob("test_*.py")}
    # The cycle files run in their own job, so the per-file map carries no weight for them (scripts/run_ci_suite.py).
    files -= CYCLE_FILES
    extra = sorted(name for name in weights if name not in files)
    assert extra == [], (
        "these weights point at files that do not exist; delete them or the map stops matching the suite:\n"
        + "\n".join(extra)
    )
