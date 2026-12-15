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
