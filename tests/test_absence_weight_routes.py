"""HTTP guards of the absence weight screen: roles and CSRF."""
from datetime import date

from sqlalchemy import select

from app.models import AbsenceDayWeight, Employee, LeaveRegisterEntry
from tests.test_advance_routes import advance_client, csrf  # noqa: F401
from tests.test_lateness_permission_routes import add_account, login_as

WEIGHT = {"work_date": "2026-11-04", "weight": "2"}


def seed_u(client):
    with client.test_session_factory() as db:
        emp = db.scalar(select(Employee))
        db.add(LeaveRegisterEntry(employee_id=emp.id, work_date=date(2026, 11, 4), code="U", source="t", recorded_by="t"))
        db.commit()
        return emp.id


def test_finance_can_set_weights(advance_client):
    """Item 25: finance writes attendance like HR, so absence weights are open to finance."""
    client = advance_client
    eid = seed_u(client)
    add_account(client, "fin", "finance")
    login_as(client, "fin")
    page = client.get("/attendance/absence-weights")
    assert page.status_code == 200
    r = client.post("/attendance/absence-weights", data={**WEIGHT, "employee_id": eid, "csrf_token": csrf(page)})
    assert r.status_code in (200, 303), r.status_code
    with client.test_session_factory() as db:
        assert db.scalars(select(AbsenceDayWeight)).all() != []


def test_assistant_needs_csrf_and_can_set_weight(advance_client):
    client = advance_client
    eid = seed_u(client)
    add_account(client, "asst", "assistant_manager")
    login_as(client, "asst")
    page = client.get("/attendance/absence-weights?month=2026-11")
    assert page.status_code == 200
    token = csrf(page)
    assert client.post("/attendance/absence-weights", data={**WEIGHT, "employee_id": eid},
                       follow_redirects=False).status_code == 403
    ok = client.post("/attendance/absence-weights", data={**WEIGHT, "employee_id": eid, "csrf_token": token},
                     follow_redirects=False)
    assert ok.status_code == 303
    with client.test_session_factory() as db:
        assert len(db.scalars(select(AbsenceDayWeight)).all()) == 1


NOTICE_AR = "بعد تسجيل الإذن أعد حساب مسير الراتب المسودة"


def test_both_screens_show_the_recalculate_notice_in_every_language(advance_client):
    from app.i18n import translate_html
    client = advance_client
    seed_u(client)
    add_account(client, "asst", "assistant_manager")
    login_as(client, "asst")
    for url in ("/attendance/absence-weights?month=2026-11", "/attendance/lateness-permissions?month=2026-11"):
        page = client.get(url)
        assert page.status_code == 200
        assert NOTICE_AR in page.text or "recalculate the draft payroll" in page.text
    for name in ("absence_weights.html", "lateness_permissions.html"):
        source = open(f"app/templates/{name}", encoding="utf-8").read()
        assert NOTICE_AR in source
        assert "recalculate the draft payroll" in translate_html(f'<html lang="ar" dir="rtl"><body>{NOTICE_AR}</body></html>', "en")
        assert "重新计算草稿工资单" in translate_html(f'<html lang="ar" dir="rtl"><body>{NOTICE_AR}</body></html>', "zh")
