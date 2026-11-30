"""A device push of insurance years, date entered or birth date is refused for every role (writer default). Synthetic data."""
import pytest
from sqlalchemy import select

from app.models import Employee
from app.sync_apply_writer import INSURANCE_MAIN_ONLY_FIELDS, INSURANCE_MAIN_ONLY_MESSAGE, may_edit, precheck
from app.i18n import translate_text
from test_sync_stage4_push import Dev, env, push  # noqa: F401  (env is a fixture)

FIELDS = ("prior_insurance_years", "insurance_years_entered_on", "birth_date")
NEW = {"prior_insurance_years": "12", "insurance_years_entered_on": "2026-11-01", "birth_date": "1990-01-01"}


@pytest.mark.parametrize("role", ["system_admin", "assistant_manager", "finance"])
def test_no_role_may_edit_the_three_fields(role):
    assert INSURANCE_MAIN_ONLY_FIELDS == {("employees", f) for f in FIELDS}
    for f in FIELDS:
        assert not may_edit(role, "employees", f)
    assert may_edit("system_admin", "employees", "full_name")  # other fields keep their old policy


@pytest.mark.parametrize("who", ["adm", "asst", "fin"])
@pytest.mark.parametrize("field", FIELDS)
def test_push_of_each_field_is_refused_and_nothing_changes(env, who, field):  # noqa: F811
    dev = getattr(env, who)
    r = push(env, dev, [Dev(dev).row("set", "employees", env.emp_uid, field, None, NEW[field])])
    assert r.status_code == 422 and r.json()["reason"] == "insurance_fields_main_only"
    assert r.json()["detail"] == INSURANCE_MAIN_ONLY_MESSAGE
    with env.factory() as db:
        e = db.scalars(select(Employee).where(Employee.sync_uid == env.emp_uid)).one()
        assert getattr(e, field) is None


def test_message_is_translated():
    assert translate_text(INSURANCE_MAIN_ONLY_MESSAGE, 'en') != INSURANCE_MAIN_ONLY_MESSAGE
    assert translate_text(INSURANCE_MAIN_ONLY_MESSAGE, 'zh') != INSURANCE_MAIN_ONLY_MESSAGE


def test_precheck_leaves_other_employee_fields_alone():
    rows = [{"uid": "u", "op": "set", "entity": "employees", "field": "full_name", "origin_counter": 1, "new_value": None}]
    assert precheck("system_admin", rows) is None
