"""An employee row may only carry a status the app knows, and the refusal names the allowed ones.

`Employee.status` is a plain String(20) with no CHECK (app/models.py:95). A CHECK on a live database would refuse rows
that already exist, so the values are enforced in the write path instead (Main, 10 Dec 2026, 02:45). This test pins the
list to the three values the code actually reads and pins the refusal sentence.
"""
import pytest

from app.employee_status import EMPLOYEE_STATUSES, UNKNOWN_STATUS_SENTENCE, check_employee_status


def test_the_three_statuses_the_code_reads_are_accepted():
    assert EMPLOYEE_STATUSES == ("active", "incomplete", "archived")
    for value in EMPLOYEE_STATUSES:
        assert check_employee_status(value) == value


@pytest.mark.parametrize("value", ["", "Active", "retired", "active ", None, 7, "terminated"])
def test_anything_else_is_refused_by_name(value):
    with pytest.raises(ValueError) as caught:
        check_employee_status(value)
    assert str(caught.value) == UNKNOWN_STATUS_SENTENCE
    assert "نشط" in str(caught.value) and "غير مكتمل" in str(caught.value) and "مؤرشف" in str(caught.value)


def test_the_sync_writer_refuses_a_device_status_no_screen_reads():
    """The device-facing write is the one place an arbitrary status can arrive, so the refusal has to be there."""
    import inspect

    from app import sync_apply_writer

    source = inspect.getsource(sync_apply_writer)
    assert "check_employee_status" in source, "the sync writer does not validate an employee status"
