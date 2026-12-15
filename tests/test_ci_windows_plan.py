"""The Windows plan refuses what the Linux plan refuses.

On 15 Dec 2026 the Windows table carried 182 of 902 test files and every other file was planned at two seconds, so a
shard planned for 31 minutes ran 85 and was killed at the session cap with every test passing. The silent default is
the defect, not the numbers: the Linux plan already refuses a tracked file with no measured weight. These tests hold the
Windows plan to the same rule once measured weights exist.
"""
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts import run_ci_suite as runner  # noqa: E402


def _map(tmp_path, monkeypatch, seconds):
    path = tmp_path / "ci_windows_seconds.json"
    path.write_text(json.dumps({"qualification": "measured", "sources": [], "seconds": seconds}), encoding="utf-8")
    monkeypatch.setattr(runner, "WINDOWS_TIMING_FILE", path)
    return path


def test_a_file_with_no_measured_weight_stops_the_plan(tmp_path, monkeypatch):
    _map(tmp_path, monkeypatch, {"tests/test_known.py": 12})
    with pytest.raises(RuntimeError, match="no measured weight"):
        runner.windows_seconds(["tests/test_known.py", "tests/test_unmeasured.py"])


def test_a_weight_for_a_file_that_no_longer_exists_stops_the_plan(tmp_path, monkeypatch):
    _map(tmp_path, monkeypatch, {"tests/test_known.py": 12, "tests/test_deleted.py": 30})
    with pytest.raises(RuntimeError, match="no longer exist"):
        runner.check_windows_inventory(["tests/test_known.py"])


def test_a_complete_map_is_used_as_written(tmp_path, monkeypatch):
    _map(tmp_path, monkeypatch, {"tests/test_a.py": 7, "tests/test_b.py": 41})
    weights, measured = runner.windows_seconds(["tests/test_b.py", "tests/test_a.py"])
    assert weights == [41, 7] and measured is True


def test_without_a_map_the_measured_table_stands_and_is_still_checked(tmp_path, monkeypatch):
    monkeypatch.setattr(runner, "WINDOWS_TIMING_FILE", tmp_path / "absent.json")
    known = sorted(runner.WINDOWS_SECONDS_8E1)[0]
    weights, measured = runner.windows_seconds([known])
    assert weights == [runner.WINDOWS_SECONDS_8E1[known]] and measured is False
    # An entry for a file that is not in the inventory is refused even before a map exists.
    with pytest.raises(RuntimeError, match="no longer exist"):
        runner.check_windows_inventory(["tests/test_absent_from_every_inventory.py"])


def test_the_gap_between_two_tests_belongs_to_the_file_the_earlier_one_is_in():
    """The map is measured from the START lines, so the attribution rule has to be pinned, not assumed."""
    progress = "\n".join([
        "START tests/test_a.py::test_one 10:00:00",
        "START tests/test_a.py::test_two 10:00:30",
        "START tests/test_b.py::test_three 10:01:10",
        "START tests/test_a.py::test_four 10:01:15",
    ])
    # 30 s then 40 s of test_a's own tests, then 5 s of test_b before the next file starts.
    assert runner.measured_file_seconds(progress) == {"tests/test_a.py": 70, "tests/test_b.py": 5}


def test_a_progress_file_with_no_start_lines_measures_nothing():
    assert runner.measured_file_seconds("") == {}
    assert runner.measured_file_seconds("some other output\n") == {}


def test_the_last_test_of_a_session_is_closed_by_the_session_end():
    """Without a successor the last test would be charged nothing, and the file it is in would look free."""
    progress = "START tests/test_a.py::test_one 10:00:00\nSTART tests/test_a.py::test_two 10:00:10"
    assert runner.measured_file_seconds(progress) == {"tests/test_a.py": 10}
    assert runner.measured_file_seconds(progress, 10 * 3600 + 0 * 60 + 40) == {"tests/test_a.py": 40}


def test_a_file_seen_twice_keeps_its_slowest_appearance():
    totals = runner.merge_measurement({}, {"tests/test_a.py": 40})
    runner.merge_measurement(totals, {"tests/test_a.py": 90, "tests/test_b.py": 5})
    assert totals == {"tests/test_a.py": 90, "tests/test_b.py": 5}


def test_shards_are_balanced_on_the_platform_that_runs_them(tmp_path, monkeypatch):
    """The shard balance used the Linux map on Windows, so a shard could carry sessions Windows never spends."""
    _map(tmp_path, monkeypatch, {"tests/test_a.py": 500, "tests/test_b.py": 10})
    monkeypatch.setattr(sys, "platform", "win32")
    assert runner.session_planning_seconds(["tests/test_a.py", "tests/test_b.py"]) == 510
    monkeypatch.setattr(sys, "platform", "linux")
    linux = runner.session_planning_seconds(["tests/test_a.py", "tests/test_b.py"])
    assert linux == 30 + 30  # neither file is in the Linux map, so each takes the Linux default


def test_the_fixed_cost_of_a_session_is_what_it_paid_before_its_first_test():
    """655 of shard 2's 704 sessions ran one file, so the cost before the first test is the number that matters."""
    progress = "START tests/test_a.py::test_one 10:00:30\nSTART tests/test_a.py::test_two 10:00:40"
    assert runner.fixed_cost_seconds(10 * 3600, progress) == 30
    # A session that crosses midnight is a day, not a negative number.
    assert runner.fixed_cost_seconds(23 * 3600 + 59 * 60 + 50, "START tests/test_a.py::test_one 00:00:10") == 20
    # No test started: nothing to measure, and zero would read as a free session.
    assert runner.fixed_cost_seconds(10 * 3600, "") is None
