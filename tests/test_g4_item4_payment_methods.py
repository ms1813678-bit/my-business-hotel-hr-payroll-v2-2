"""Item 4: four payment and receipt methods for the whole system (cash, bank transfer, wallet, WeChat). See app/payment_methods.py for Mo's
words (2:07:22 AM "كدا اربع طرق", 5:25:31 AM "1" on the approved mockup). Synthetic data."""
import re
from datetime import date, datetime, timedelta
from decimal import Decimal as D

import pytest
from sqlalchemy import select

import app.payroll_workflow as pw
from app.models import CAIRO_TZ, PayrollItem, PayrollPayment, PayrollRun
from app.payment_methods import METHOD_CHECK_SQL, METHOD_LABELS_AR, PAYMENT_METHODS, method_label
from tests.test_payroll_routes import create_test_payroll_run, csrf, login, payroll_client  # noqa: F401

pytestmark = pytest.mark.usefixtures("after_month_end")
ARABIC = re.compile(r"[\u0600-\u06FF]")


def test_the_four_methods_and_their_labels():
    assert PAYMENT_METHODS == ("cash", "bank_transfer", "wallet", "wechat")
    assert METHOD_LABELS_AR == {"cash": "نقدي", "bank_transfer": "تحويل بنكي", "wallet": "محفظة", "wechat": "WeChat"}
    assert method_label("unknown") == "unknown"
    assert all(f"'{m}'" in METHOD_CHECK_SQL for m in PAYMENT_METHODS)


def _closed_item(c):
    with c.test_session_factory() as db:
        run = pw.create_payroll_run(db, year=2026, month=10, actor="t")
        pw.approve_payroll_run(db, run, "hr")
        pw.close_payroll_run(db, run, "fin")
        db.commit()
        return run.id, db.scalar(select(PayrollItem.id).where(PayrollItem.payroll_run_id == run.id))


@pytest.mark.parametrize("lang, labels", [
    ("ar", ["نقدي", "تحويل بنكي", "محفظة", "WeChat"]),
    ("en", ["Cash", "Bank Transfer", "Mobile Wallet", "WeChat"]),
    ("zh", ["现金", "银行转账", "手机钱包", "微信"]),
])
def test_payout_form_lists_the_four_methods_in_each_language(payroll_client, lang, labels):
    c = payroll_client; login(c)
    run_id, item_id = _closed_item(c)
    c.cookies.set("my_hr_language", lang)
    html = c.get(f"/payroll/runs/{run_id}").text
    select = re.search(r'<select name="method">(.*?)</select>', html, re.S).group(1)
    assert re.findall(r'value="([a-z_]+)"', select) == list(PAYMENT_METHODS)
    assert [t.strip() for t in re.findall(r">([^<]+)</option>", select)] == labels
    if lang != "ar":
        assert not ARABIC.search(select)


def test_every_method_is_accepted_shown_in_history_and_copied_by_a_correction(payroll_client):
    c = payroll_client; login(c)
    run_id, item_id = _closed_item(c)
    token = csrf(c.get(f"/payroll/runs/{run_id}"))
    for m in PAYMENT_METHODS:
        r = c.post(f"/payroll/items/{item_id}/payments", data={"csrf_token": token, "amount": "10", "paid_date": "2026-11-05",
                   "method": m, "reference": f"ref-{m}"}, follow_redirects=False)
        assert r.status_code == 303 and "error" not in r.headers["location"], m
    bad = c.post(f"/payroll/items/{item_id}/payments", data={"csrf_token": token, "amount": "10", "paid_date": "2026-11-05",
                 "method": "card", "reference": "x"}, follow_redirects=False)
    assert "error=payment" in bad.headers["location"]
    with c.test_session_factory() as db:
        assert [p.method for p in db.scalars(select(PayrollPayment).order_by(PayrollPayment.id))] == list(PAYMENT_METHODS)
    for lang, wallet in (("ar", "محفظة"), ("en", "Mobile Wallet"), ("zh", "手机钱包")):
        c.cookies.set("my_hr_language", lang)
        assert wallet in c.get(f"/payroll/runs/{run_id}").text


def test_correction_keeps_wallet_and_wechat(payroll_client):
    c = payroll_client; login(c)
    run_id, item_id = _closed_item(c)
    with c.test_session_factory() as db:
        item = db.get(PayrollItem, item_id)
        for m in ("wallet", "wechat"):
            p = pw.add_payroll_payment(db, item, amount=D("10"), paid_date=date(2026, 11, 5), method=m, reference=None, actor="t")
            fixed = pw.correct_payroll_payment(db, p, corrected_amount=D("5"), reason="typo", actor="t")
            assert fixed.method == m


def test_manual_payment_refuses_a_future_paid_date(payroll_client):
    """Decision 9: a payment cannot be dated after today in Cairo."""
    c = payroll_client; login(c)
    run_id, item_id = _closed_item(c)
    future = (datetime.now(CAIRO_TZ).date() + timedelta(days=1)).isoformat()
    token = csrf(c.get(f"/payroll/runs/{run_id}"))
    r = c.post(f"/payroll/items/{item_id}/payments",
               data={"csrf_token": token, "amount": "10", "paid_date": future, "method": "cash", "reference": "x"},
               follow_redirects=False)
    assert "error=payment" in r.headers["location"]
    with c.test_session_factory() as db:
        assert db.scalar(select(PayrollPayment)) is None
        item = db.get(PayrollItem, item_id)
        with pytest.raises(ValueError, match="future"):
            pw.add_payroll_payment(db, item, amount=D("10"), paid_date=datetime.now(CAIRO_TZ).date() + timedelta(days=1),
                                   method="cash", reference=None, actor="t")
        pw.add_payroll_payment(db, item, amount=D("10"), paid_date=datetime.now(CAIRO_TZ).date(),
                               method="cash", reference=None, actor="t")
