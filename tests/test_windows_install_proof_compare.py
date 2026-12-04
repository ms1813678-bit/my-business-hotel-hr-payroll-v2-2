"""The reinstall comparison must be judged against what the marker step recorded.

Run 47266301949 failed "Prove the reinstall kept every row" while every row, the
marker employee and all eight departments had survived: the comparison read an
administrator count the marker step never wrote, so it compared 1 against None.
A check that fails a good reinstall is as bad as one that passes a bad one.
"""
import sys
from pathlib import Path

from scripts.windows_install_proof import MARKER_CODE, compare_after

COUNTED = {"employees": 1, "payroll_runs": 0, "payroll_items": 0, "attendance_punches": 0,
           "attendance_daily_records": 0, "attendance_months": 0, "leave_records": 0,
           "leave_balance_transactions": 0, "leave_register_entries": 0}
DEPARTMENTS = [{"name": name} for name in ("Administration", "Finance", "HR", "Housekeeping",
                                           "Maintenance", "Purchasing", "Reception", "Security")]


def _marker(counts=None, admins=1):
    return {"step": "marker", "row_counts": dict(counts or COUNTED), "admin_accounts": admins,
            "marker_code": MARKER_CODE, "marker_present": True, "departments": DEPARTMENTS}


def test_an_unchanged_reinstall_has_no_problems():
    assert compare_after(_marker(), counts=COUNTED, marker_codes=[MARKER_CODE],
                         departments=DEPARTMENTS, admins=1) == []


def test_a_marker_file_without_the_administrator_count_says_the_comparison_is_broken():
    marker = _marker()
    del marker["admin_accounts"]
    problems = compare_after(marker, counts=COUNTED, marker_codes=[MARKER_CODE],
                             departments=DEPARTMENTS, admins=1)
    assert problems == ["the marker step recorded no administrator count, so there is nothing to compare against"]


def test_a_lost_row_is_named():
    counts = dict(COUNTED, employees=0)
    problems = compare_after(_marker(), counts=counts, marker_codes=[],
                             departments=DEPARTMENTS, admins=1)
    assert any("row counts changed" in problem for problem in problems)
    assert any("marker employee" in problem for problem in problems)


def test_a_changed_department_list_is_named():
    problems = compare_after(_marker(), counts=COUNTED, marker_codes=[MARKER_CODE],
                             departments=DEPARTMENTS[:-1], admins=1)
    assert problems == ["department rows changed across the reinstall"]


def test_a_second_administrator_is_named():
    problems = compare_after(_marker(), counts=COUNTED, marker_codes=[MARKER_CODE],
                             departments=DEPARTMENTS, admins=2)
    assert problems == ["administrator accounts changed: before=1 after=2"]


def test_importing_the_proof_script_never_touches_the_callers_streams():
    """Run 47268075068/47268076936 went red after an import-time stdout reconfigure."""
    stdout, stderr = sys.stdout, sys.stderr
    import importlib
    import scripts.windows_install_proof as proof
    importlib.reload(proof)
    assert sys.stdout is stdout and sys.stderr is stderr
    source = (Path(__file__).resolve().parents[1] / "scripts" / "windows_install_proof.py").read_text(encoding="utf-8")
    main_body = source[source.index("def main(argv"):]
    assert 'reconfigure(encoding="utf-8"' in main_body
    assert 'reconfigure(encoding="utf-8"' not in source[:source.index("def main(argv")]
