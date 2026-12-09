"""Mo decided (23:28, option 1): each draft shows its balance after confirming; a negative result shows a warning
that never blocks the confirmation."""
from datetime import date, timedelta
import re
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.models import LeaveBalanceTransaction, LeaveRecord
from tests.test_leave_routes import leave_client, login, csrf  # noqa: F401

LABEL = {"ar": "الرصيد بعد التأكيد", "en": "Balance after confirming", "zh": "确认后的余额"}
WARN = {"ar": "سيصبح الرصيد سالبًا", "en": "the balance will become negative", "zh": "余额将变为负数"}


def _draft(client, type_id, days):
    # A draft may only start in the current leave year (Mo, 5 Dec 2026: current year only), so the synthetic
    # start stays inside it instead of falling into January when the test runs in December.
    today = date.today()
    start = today + timedelta(days=10)
    last = date(today.year, 12, 31)
    if start + timedelta(days=int(days) - 1) > last:
        start = last - timedelta(days=int(days) - 1)
    token = csrf(client.get("/leave"))
    assert client.post("/leave/records", data={"csrf_token": token, "employee_id": client.test_employee_id,
        "leave_type_id": type_id, "start_date": start.isoformat(), "end_date": (start + timedelta(days=int(days) - 1)).isoformat(),
        "charged_days": days, "reason": "Synthetic"}, follow_redirects=False).headers["location"] == "/leave"


def _opening(client, days):
    with client.test_session_factory() as db:
        db.add(LeaveBalanceTransaction(employee_id=client.test_employee_id, leave_type_id=client.test_annual_id,
            transaction_type="opening", days_delta=Decimal(days), reason="Synthetic", created_by="t")); db.commit()


def _page(client, lang):
    client.cookies.set("my_hr_language", lang)
    return client.get("/leave").text


@pytest.mark.parametrize("lang", ["ar", "en", "zh"])
def test_positive_result_shows_balance_after_and_no_warning(leave_client, lang):
    login(leave_client); _opening(leave_client, 5); _draft(leave_client, leave_client.test_annual_id, "2")
    text = _page(leave_client, lang)
    assert LABEL[lang] in text and "3.00" in text and WARN[lang] not in text


@pytest.mark.parametrize("lang", ["ar", "en", "zh"])
def test_negative_result_shows_the_warning_in_one_language_only(leave_client, lang):
    login(leave_client); _draft(leave_client, leave_client.test_annual_id, "1")
    text = _page(leave_client, lang)
    assert LABEL[lang] in text and "-1.00" in text and WARN[lang] in text
    for other in set(LABEL) - {lang}:
        assert LABEL[other] not in text and WARN[other] not in text


def test_a_negative_result_confirms_only_with_hr_approval_and_a_written_reason(leave_client):
    """Main, 9 Dec 2026: a new deduction above the available days is HR's explicit decision, never a silent negative.

    The screen asks first; the service refuses until the reason arrives, and the approval stays visible on the record.
    """
    login(leave_client); _draft(leave_client, leave_client.test_annual_id, "1")
    with leave_client.test_session_factory() as db:
        rid = db.scalar(select(LeaveRecord.id))
    refused = leave_client.post(f"/leave/records/{rid}/confirm", data={"csrf_token": csrf(leave_client.get("/leave"))},
                                follow_redirects=False)
    assert refused.status_code == 303 and refused.headers["location"] == f"/leave?overdraft={rid}"
    with leave_client.test_session_factory() as db:
        assert db.get(LeaveRecord, rid).status == "draft"       # nothing was committed
    done = leave_client.post(f"/leave/records/{rid}/confirm",
                             data={"csrf_token": csrf(leave_client.get("/leave")),
                                   "overdraft_reason": "HR approved one day against nothing"},
                             follow_redirects=False)
    assert done.status_code == 303 and "error=" not in done.headers["location"]
    with leave_client.test_session_factory() as db:
        assert db.get(LeaveRecord, rid).status == "confirmed"
    page = leave_client.get("/leave").text
    assert LABEL["ar"] not in page                                    # a confirmed record shows no "after" line
    assert "مخصوم بموافقة HR — HR approved one day against nothing" in page
