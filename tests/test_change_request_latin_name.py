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


def test_name_correction_with_suggestion_fills_an_empty_latin_name(client, monkeypatch):
    import app.main as main
    with client.factory() as db:
        db.get(Employee, client.emp_id).full_name_latin = None; db.commit()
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


def _rows(client):
    from sqlalchemy import select
    from app.models import AuditLog, EmployeeChange
    with client.factory() as db:
        changes = {c.field_name: (c.old_value, c.new_value, c.reason) for c in db.scalars(
            select(EmployeeChange).where(EmployeeChange.employee_id == client.emp_id).order_by(EmployeeChange.id))}
        audits = [(a.action, a.old_value, a.new_value) for a in db.scalars(
            select(AuditLog).where(AuditLog.entity_type == "employee", AuditLog.entity_id == str(client.emp_id)))]
    return changes, audits


def test_position_correction_records_a_change_row_for_each_derived_field_and_an_audit_row(client):
    with client.factory() as db:
        e = db.get(Employee, client.emp_id)
        e.position, e.position_en, e.position_zh = "قديم", "Old", "旧职位"; db.commit()
    assert _apply(client, "position", "Chef").status_code == 303
    changes, audits = _rows(client)
    assert changes["position"][:2] == ("قديم", "Chef")
    assert changes["position_en"][:2] == ("Old", "Chef")
    assert changes["position_zh"][:2] == ("旧职位", None)
    assert all(row[2].startswith("Approved request #") for row in changes.values())
    assert ("employee_updated", "position_en=Old; position_zh=旧职位", "position_en=Chef; position_zh=None") in audits


def test_name_correction_records_the_latin_name_change_row_and_an_audit_row(client, monkeypatch):
    import app.main as main
    with client.factory() as db:
        e = db.get(Employee, client.emp_id); e.full_name_latin = "  "; old_name = e.full_name; db.commit()
    monkeypatch.setattr(main, "fill_latin", lambda ar, latin, ask=None: ("New Latin", True))
    assert _apply(client, "full_name", "اسم جديد").status_code == 303
    changes, audits = _rows(client)
    assert changes["full_name"][:2] == (old_name, "اسم جديد")
    assert changes["full_name_latin"][:2] == ("  ", "New Latin")
    assert ("employee_updated", "full_name_latin=  ", "full_name_latin=New Latin") in audits


def test_no_derived_row_when_the_derived_field_did_not_change(client, monkeypatch):
    import app.main as main
    with client.factory() as db:
        db.get(Employee, client.emp_id).full_name_latin = "Curated Name"; db.commit()
    monkeypatch.setattr(main, "fill_latin", lambda ar, latin, ask=None: ("", False))
    assert _apply(client, "full_name", "اسم جديد").status_code == 303
    changes, audits = _rows(client)
    assert "full_name_latin" not in changes and audits == []


def test_request_audit_row_still_exists_after_a_correction_with_derived_changes(client):
    from sqlalchemy import select
    from app.models import AuditLog
    with client.factory() as db:
        db.get(Employee, client.emp_id).position_zh = "旧职位"; db.commit()
    assert _apply(client, "position", "Chef").status_code == 303
    with client.factory() as db:
        rows = db.scalars(select(AuditLog).where(AuditLog.action == "employee_data_change_applied",
                                                 AuditLog.entity_type == "employee_data_change_request")).all()
        # The audit row names the field: `position=Chef`, so a reader can tell which field changed (12 Dec 2026).
        assert len(rows) == 1 and rows[0].new_value == "position=Chef"


def test_an_identifier_is_recorded_as_changed_and_never_by_value():
    """The audit log is readable by finance, so the three identifiers are stored as the word, not the number."""
    from app.audit_values import SENSITIVE_AUDIT_FIELDS, audit_change_text, audit_value
    assert SENSITIVE_AUDIT_FIELDS == ("national_id", "passport_number", "fingerprint_id")
    for field in SENSITIVE_AUDIT_FIELDS:
        assert audit_value(field, "29001011234567") == "changed"
        assert audit_value(field, None) == "—"
    assert audit_change_text([("national_id", "29001011234567", "29001011234568")], "new") == "national_id=changed"
    assert audit_change_text([("national_id", "29001011234567", "29001011234568")], "old") == "national_id=changed"
    # A field that is not one of the three still carries its value, with the field name beside it.
    assert audit_change_text([("position", "Old", "Chef")], "new") == "position=Chef"


def test_position_correction_with_nothing_derived_to_change_writes_no_derived_row_or_audit(client):
    with client.factory() as db:
        e = db.get(Employee, client.emp_id)
        e.position, e.position_en, e.position_zh = "Chef", "Old", None; db.commit()
    assert _apply(client, "position", "Chef2").status_code == 303        # position_zh already empty
    changes, audits = _rows(client)
    assert "position_zh" not in changes and changes["position_en"][:2] == ("Old", "Chef2")
    assert audits == [("employee_updated", "position_en=Old", "position_en=Chef2")]


def test_a_suggestion_never_overwrites_a_hand_entered_latin_name(client, monkeypatch):
    import app.main as main
    with client.factory() as db:
        db.get(Employee, client.emp_id).full_name_latin = "Hand Entered"; db.commit()
    monkeypatch.setattr(main, "fill_latin", lambda ar, latin, ask=None: ("Suggested Name", True))
    assert _apply(client, "full_name", "اسم جديد").status_code == 303
    changes, audits = _rows(client)
    with client.factory() as db:
        assert db.get(Employee, client.emp_id).full_name_latin == "Hand Entered"
    assert "full_name_latin" not in changes and audits == []


def test_position_correction_whose_derived_values_already_match_writes_no_derived_row_or_audit(client):
    # old == new for every derived field (English title already the new title, Chinese title already empty)
    with client.factory() as db:
        e = db.get(Employee, client.emp_id)
        e.position, e.position_en, e.position_zh = "Chef", "Sous Chef", None; db.commit()
    assert _apply(client, "position", "Sous Chef").status_code == 303
    changes, audits = _rows(client)
    assert changes["position"][1] == "Sous Chef"
    assert "position_en" not in changes and "position_zh" not in changes
    assert audits == []
    with client.factory() as db:
        e = db.get(Employee, client.emp_id)
        assert (e.position, e.position_en, e.position_zh) == ("Sous Chef", "Sous Chef", None)
