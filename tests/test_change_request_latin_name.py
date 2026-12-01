"""Approved corrections: a curated Latin name is never wiped; the English title goes to position and its mirror."""
import re

from app.models import Employee, EmployeeDataChangeRequest
from tests.test_salary_change_closed_month import client  # noqa: F401


def _apply(client, field, value):
    with client.factory() as db:
        row = EmployeeDataChangeRequest(employee_id=client.emp_id, field_name=field,
            requested_value=value, request_reason="synthetic")
        db.add(row); db.commit()
        request_id = row.id
    page = client.get("/employees")
    token = re.search(r'name="csrf_token" value="([^"]+)"', page.text).group(1)
    return client.post(f"/employee-data-change-requests/{request_id}/review", follow_redirects=False,
        data={"csrf_token": token, "decision": "apply", "decision_reason": "synthetic", "effective_date": "2020-01-01"})


def test_name_correction_without_suggestion_keeps_curated_latin_name(client, monkeypatch):
    import app.main as main
    with client.factory() as db:
        db.get(Employee, client.emp_id).full_name_latin = "Curated Name"; db.commit()
    monkeypatch.setattr(main, "fill_latin", lambda ar, latin, ask=None: ("", False))
    assert _apply(client, "full_name", "اسم جديد").status_code == 303
    with client.factory() as db:
        e = db.get(Employee, client.emp_id)
        assert e.full_name == "اسم جديد" and e.full_name_latin == "Curated Name"


def test_name_correction_with_suggestion_replaces_latin_name(client, monkeypatch):
    import app.main as main
    monkeypatch.setattr(main, "fill_latin", lambda ar, latin, ask=None: ("Suggested Name", True))
    assert _apply(client, "full_name", "اسم جديد").status_code == 303
    with client.factory() as db:
        assert db.get(Employee, client.emp_id).full_name_latin == "Suggested Name"


def test_position_correction_writes_english_title_to_both_columns(client):
    assert _apply(client, "position", "Chef").status_code == 303
    with client.factory() as db:
        e = db.get(Employee, client.emp_id)
        assert (e.position, e.position_en) == ("Chef", "Chef")


def test_position_correction_clears_the_chinese_title_like_the_create_form(client):
    with client.factory() as db:
        db.get(Employee, client.emp_id).position_zh = "旧职位"; db.commit()
    assert _apply(client, "position", "Chef").status_code == 303
    with client.factory() as db:
        e = db.get(Employee, client.emp_id)
        assert (e.position, e.position_en, e.position_zh) == ("Chef", "Chef", None)


def test_other_corrections_keep_the_chinese_title(client):
    with client.factory() as db:
        db.get(Employee, client.emp_id).position_zh = "旧职位"; db.commit()
    assert _apply(client, "full_name", "اسم جديد").status_code == 303
    with client.factory() as db:
        assert db.get(Employee, client.emp_id).position_zh == "旧职位"
