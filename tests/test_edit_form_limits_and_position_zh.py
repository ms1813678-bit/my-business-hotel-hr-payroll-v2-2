"""Mo decided (23:28, option 1): the employee edit form takes the correction path's length limits with clean 400s,
and a changed position clears position_zh there too."""
import pytest

from app.models import Employee
from tests.test_salary_change_closed_month import client, _post  # noqa: F401


def _stored(client):
    with client.factory() as db:
        e = db.get(Employee, client.emp_id)
        return e.address, e.phone, e.national_id, e.position, e.position_en, e.position_zh


@pytest.mark.parametrize("field,limit", [("address", 500), ("phone", 30), ("national_id", 20)])
def test_over_limit_value_is_a_clean_400_and_nothing_changes(client, field, limit):
    before = _stored(client)
    response = _post(client, nationality="foreign", passport_number="P1", **{field: "9" * (limit + 1)})
    assert response.status_code == 400 and "أطول من الحد المسموح" in response.text
    assert _stored(client) == before


@pytest.mark.parametrize("field,limit", [("address", 500), ("phone", 30)])
def test_value_at_the_limit_is_accepted(client, field, limit):
    response = _post(client, **{field: "9" * limit})
    assert response.status_code == 303


def test_a_changed_position_clears_the_chinese_title_on_the_edit_form(client):
    with client.factory() as db:
        e = db.get(Employee, client.emp_id); e.position, e.position_en, e.position_zh = "Old", "Old", "旧职位"; db.commit()
    assert _post(client, position="Chef", position_en="Chef", position_zh="旧职位").status_code == 303
    assert _stored(client)[3:] == ("Chef", "Chef", None)


def test_an_unchanged_position_keeps_the_chinese_title(client):
    with client.factory() as db:
        e = db.get(Employee, client.emp_id); e.position, e.position_en, e.position_zh = "Old", "Old", "旧职位"; db.commit()
    assert _post(client, position="Old", position_en="Old", position_zh="旧职位").status_code == 303
    assert _stored(client)[3:] == ("Old", "Old", "旧职位")
