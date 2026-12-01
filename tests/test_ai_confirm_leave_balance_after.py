"""The assistant's confirm_leave preview shows the same balance-after line and negative warning as the /leave draft row
(wording approved for group A patch 1; pure per language)."""
from datetime import date
from decimal import Decimal
import re

import pytest

from app import ai_gateway
from app.models import LeaveBalanceTransaction, LeaveRecord, LeaveType
from tests.test_ai_error_http_pg import pg_http, login  # noqa: F401

LABEL = {"ar": "الرصيد بعد التأكيد", "en": "Balance after confirming", "zh": "确认后的余额"}
WARN = {"ar": "سيصبح الرصيد سالبًا", "en": "the balance will become negative", "zh": "余额将变为负数"}
PHRASE = {"ar": "اعتمد مسودة الإجازة رقم 1", "en": "Approve the draft leave record 1", "zh": "请批准休假草稿1"}


def _preview(pg_http, monkeypatch, lang, opening, days):
    from tests.test_routes_security import csrf_from
    client, factory, ids = pg_http
    login(client); client.cookies.set("my_hr_language", lang)
    with factory.begin() as db:
        db.get(LeaveType, ids[1]).tracks_balance = True
        if opening:
            db.add(LeaveBalanceTransaction(employee_id=ids[0], leave_type_id=ids[1], transaction_type="opening",
                                           days_delta=Decimal(opening), reason="Synthetic", created_by="t"))
        row = LeaveRecord(employee_id=ids[0], leave_type_id=ids[1], start_date=date(2027, 1, 1),
                          end_date=date(2027, 1, days), calendar_days=days, charged_days=Decimal(days),
                          reason="Synthetic", status="draft", created_by="synthetic")
        db.add(row); db.flush(); rid = row.id
    monkeypatch.setattr(ai_gateway, "build_plan", lambda *a, **k: dict(action="confirm_leave", record_id=rid, reason="Synthetic"))
    page = client.get("/ai")
    return client.post("/ai", data={"question": PHRASE[lang], "csrf_token": csrf_from(page)}).text


@pytest.mark.parametrize("lang", ["ar", "en", "zh"])
def test_positive_result_shows_balance_after_and_no_warning(pg_http, monkeypatch, lang):
    text = _preview(pg_http, monkeypatch, lang, opening=5, days=2)
    assert LABEL[lang] in text and "3.00" in text and WARN[lang] not in text
    for other in set(LABEL) - {lang}:
        assert LABEL[other] not in text


@pytest.mark.parametrize("lang", ["ar", "en", "zh"])
def test_negative_result_shows_the_warning_in_one_language_only(pg_http, monkeypatch, lang):
    text = _preview(pg_http, monkeypatch, lang, opening=0, days=1)
    assert LABEL[lang] in text and "-1.00" in text and WARN[lang] in text
    for other in set(LABEL) - {lang}:
        assert LABEL[other] not in text and WARN[other] not in text


def test_preview_data_carries_the_exact_balance_after_and_confirm_stays_allowed(pg_http, monkeypatch):
    client, factory, ids = pg_http
    _preview(pg_http, monkeypatch, "en", opening=0, days=1)
    with factory() as db:
        rid = db.query(LeaveRecord.id).scalar()
        preview = ai_gateway.build_confirmation_preview(dict(action="confirm_leave", record_id=rid, reason="Synthetic"))
    assert preview["new_values"]["balance_after"] == "-1.00" and preview["risks"]

