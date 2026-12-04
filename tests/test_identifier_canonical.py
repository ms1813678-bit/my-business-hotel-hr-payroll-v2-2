"""Mo, 5 Dec 2026 00:39 (through Main): fingerprint numbers are Western digits only, and one number has one form.

Arabic-Indic and Persian digits convert to 0123456789, "7.0" from a spreadsheet is "7", and leading zeros go: "007" is the
same fingerprint as "7". A code that is not all digits (HK-007) keeps its letters and case. A second employee that would
carry the same fingerprint is refused by name.
"""
import pytest
from sqlalchemy import delete, select

from app.attendance_aliases import StrongAliasClash, build_aliases
from app.attendance_import import canonical_id, canonical_key
from app.db import SessionLocal
from app.employee_identifier_guard import fingerprint_clash
from app.models import Department, Employee
from tests.test_attendance_fingerprint_identity import add_employee, extra  # noqa: F401
from tests.test_attendance_punch_review_routes import seeded  # noqa: F401


def test_one_number_has_one_form():
    assert {canonical_id(v) for v in ("7", "007", "٧", "7.0", " 07 ", 7, 7.0)} == {"7"}
    assert canonical_id("٠٠٧") == "7"
    assert canonical_id("000") == "0" and canonical_id("0") == "0"
    assert canonical_id("") == "" and canonical_id(None) == ""


def test_a_code_that_is_not_all_digits_is_untouched():
    assert canonical_id("HK-007") == "HK-007"
    assert canonical_key("HK-007") == canonical_key("hk-007") == "hk-007"
    assert canonical_id("HK-007") != canonical_id("HK-07")   # leading zeros only go from a number


def test_the_second_employee_with_the_same_fingerprint_is_refused(extra):  # noqa: F811
    # The seeded employees hold fingerprints 7 and 8; every other spelling of 7 is that same number now.
    with SessionLocal() as db:
        for spelling in ("7", "007", "٧", "7.0", " 07 "):
            assert fingerprint_clash(db, spelling) is not None, spelling
        assert fingerprint_clash(db, "9107") is None
        assert fingerprint_clash(db, "HK-007") is None


def test_aliases_see_one_owner_for_7_and_007():
    employees = [(1, 'E1', '7', 'Synthetic One'), (2, 'E2', '8', 'Synthetic Two')]
    aliases, clashes = build_aliases(employees)
    assert clashes == []
    assert aliases[canonical_key('007')] == 1 and aliases[canonical_key('٧')] == 1
    with pytest.raises(StrongAliasClash):
        build_aliases([(1, 'E1', '007', 'One'), (2, 'E2', '7', 'Two')])
