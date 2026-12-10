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


def test_a_payment_must_be_whole_pounds(payroll_client):
    """Every payroll figure prints whole pounds, so a payment with piastres is refused instead of rounded
    (Main, 8 Dec 2026). The guard is in the domain function, so every caller is covered."""
    c = payroll_client; login(c)
    run_id, item_id = _closed_item(c)
    token = csrf(c.get(f"/payroll/runs/{run_id}"))
    r = c.post(f"/payroll/items/{item_id}/payments",
               data={"csrf_token": token, "amount": "3000.50", "paid_date": "2026-11-05", "method": "cash",
                     "reference": "x"}, follow_redirects=False)
    assert "error=payment_not_whole" in r.headers["location"]
    with c.test_session_factory() as db:
        assert db.scalar(select(PayrollPayment)) is None
        item = db.get(PayrollItem, item_id)
        with pytest.raises(pw.PayrollPaymentNotWholePoundsError) as raised:
            pw.add_payroll_payment(db, item, amount=D("3000.50"), paid_date=date(2026, 11, 5), method="cash",
                                   reference=None, actor="t")
    assert "جنيه صحيح" in str(raised.value)          # a sentence someone can read, not a traceback
    # The screen shows the sentence in the page's language, not an error page.
    assert "الدفعة لازم تكون جنيه صحيح" in c.get(f"/payroll/runs/{run_id}?error=payment_not_whole").text
    c.cookies.set("my_hr_language", "en")
    assert "The payment must be a whole number of pounds." in c.get(
        f"/payroll/runs/{run_id}?error=payment_not_whole").text
    c.cookies.set("my_hr_language", "zh")
    assert "付款金额必须是整数埃及镑" in c.get(f"/payroll/runs/{run_id}?error=payment_not_whole").text


@pytest.mark.parametrize("amount,status,expected,message", [
    ("NaN", 422, None, "outside the allowed range"),
    ("Infinity", 422, None, "outside the allowed range"),
    ("0.004", 303, "payment_not_whole", "\u062c\u0646\u064a\u0647 \u0635\u062d\u064a\u062d"),
])
def test_an_amount_that_cannot_be_a_payment_is_refused_not_crashed(payroll_client, amount, status, expected, message):
    """NaN raised InvalidOperation on the first comparison, infinity raised inside money(), and 0.004 stored 0.00 and
    broke the column's amount > 0 check as an IntegrityError (Main, 10 Dec 2026, 03:41).

    Through the form, NaN and infinity never reach the domain: the form layer refuses the string (422). The guard in
    add_payroll_payment is what protects a caller that builds the Decimal itself, so both halves are checked here.
    """
    c = payroll_client; login(c)
    run_id, item_id = _closed_item(c)
    token = csrf(c.get(f"/payroll/runs/{run_id}"))
    r = c.post(f"/payroll/items/{item_id}/payments",
               data={"csrf_token": token, "amount": amount, "paid_date": "2026-11-05", "method": "cash",
                     "reference": "x"}, follow_redirects=False)
    assert r.status_code == status, r.status_code         # never a 500
    if expected:
        assert f"error={expected}" in r.headers["location"]
    with c.test_session_factory() as db:
        assert db.scalar(select(PayrollPayment)) is None
        item = db.get(PayrollItem, item_id)
        with pytest.raises(ValueError) as raised:
            pw.add_payroll_payment(db, item, amount=D(amount), paid_date=date(2026, 11, 5), method="cash",
                                   reference=None, actor="t")
    assert message in str(raised.value)


def test_a_correction_must_be_whole_pounds(payroll_client):
    """A correction replaces a recorded payment, so it obeys the same whole-pound rule as the payment: a
    fractional correction put the item back above its recomputed net and the printed payslip disagreed with what
    was paid (reviewer 3 through Main, 8 Dec 2026)."""
    c = payroll_client; login(c)
    run_id, item_id = _closed_item(c)
    token = csrf(c.get(f"/payroll/runs/{run_id}"))
    paid = c.post(f"/payroll/items/{item_id}/payments",
                  data={"csrf_token": token, "amount": "1000", "paid_date": "2026-11-05", "method": "cash",
                        "reference": "voucher"}, follow_redirects=False)
    assert paid.status_code == 303 and "error=" not in paid.headers["location"]
    with c.test_session_factory() as db:
        payment_id = db.scalar(select(PayrollPayment.id))
    corrected = c.post(f"/payroll/payments/{payment_id}/correct",
                       data={"csrf_token": token, "corrected_amount": "1000.50", "reason": "typo"},
                       follow_redirects=False)
    assert "error=payment_not_whole" in corrected.headers["location"]
    with c.test_session_factory() as db:
        rows = db.scalars(select(PayrollPayment)).all()
        assert [D(r.amount) for r in rows] == [D("1000.00")]      # nothing new stored, nothing superseded
        assert rows[0].superseded_by_payment_id is None
        item = db.get(PayrollItem, item_id)
        with pytest.raises(pw.PayrollPaymentNotWholePoundsError) as raised:
            pw.correct_payroll_payment(db, rows[0], corrected_amount=D("1000.50"), reason="typo", actor="t")
    assert "جنيه صحيح" in str(raised.value)
    # The screen shows the sentence in the page's language, not an error page.
    assert "الدفعة لازم تكون جنيه صحيح" in c.get(f"/payroll/runs/{run_id}?error=payment_not_whole").text
    c.cookies.set("my_hr_language", "en")
    assert "The payment must be a whole number of pounds." in c.get(
        f"/payroll/runs/{run_id}?error=payment_not_whole").text
    c.cookies.set("my_hr_language", "zh")
    assert "付款金额必须是整数埃及镑" in c.get(f"/payroll/runs/{run_id}?error=payment_not_whole").text


def test_a_legacy_fractional_net_shows_a_readable_receipt_error(payroll_client):
    """A payroll row stored before the whole-pound rule can still carry piastres in net_pay. Recording its receipt
    must show the same readable sentence instead of an error page, and must record no payment (Main, 8 Dec 2026)."""
    from app.models import utcnow
    c = payroll_client; login(c)
    run_id, item_id = _closed_item(c)
    with c.test_session_factory.begin() as db:
        run = db.get(PayrollRun, run_id)
        run.finance_ready_at = utcnow(); run.register_approved_at = utcnow()
        db.get(PayrollItem, item_id).net_pay = D("3000.50")      # the shape a row written before the rule has
    token = csrf(c.get(f"/payroll/runs/{run_id}"))
    r = c.post(f"/payroll/runs/{run_id}/items/{item_id}/payslip/record",
               data={"csrf_token": token, "method": "cash"}, follow_redirects=False)
    assert r.status_code == 303
    assert "error=payment_not_whole" in r.headers["location"]
    with c.test_session_factory() as db:
        assert db.scalar(select(PayrollPayment)) is None
    assert "الدفعة لازم تكون جنيه صحيح" in c.get(r.headers["location"]).text
    c.cookies.set("my_hr_language", "en")
    assert "The payment must be a whole number of pounds." in c.get(r.headers["location"]).text
    c.cookies.set("my_hr_language", "zh")
    assert "付款金额必须是整数埃及镑" in c.get(r.headers["location"]).text


def test_a_refused_receipt_names_the_reason_not_one_word(payroll_client):
    from app.models import utcnow
    from app.models import PayrollPayment
    c = payroll_client; login(c)
    run_id, item_id = _closed_item(c)
    with c.test_session_factory.begin() as db:
        run = db.get(PayrollRun, run_id)
        run.finance_ready_at = utcnow(); run.register_approved_at = utcnow()
    token = csrf(c.get(f"/payroll/runs/{run_id}"))
    r = c.post(f"/payroll/runs/{run_id}/items/{item_id}/payslip/record",
               data={"csrf_token": token, "method": "bitcoin"}, follow_redirects=False)
    # used to be ?error=1 for every refusal, so an unknown method and a paid item looked the same to the owner
    assert r.status_code == 303
    assert r.headers["location"].endswith("?error=method"), r.headers["location"]
    assert "طريقة الدفع اللي مختارة مش معروفة" in c.get(r.headers["location"]).text
    with c.test_session_factory() as db:
        assert db.scalar(select(PayrollPayment)) is None


@pytest.mark.parametrize("scenario", ["full", "partial", "deduction", "carry", "correction"])
def test_net_and_carry_stay_whole_pounds_after_close(payroll_client, scenario):
    """Whatever happens on the money path, a closed item keeps whole-pound money: the stored net is what the payslip
    and the register print, and every payment recorded against it is a whole number of pounds. The carried amount is
    whole where a payment left no room for a later deduction; the excess carried out of a month is the exact excess
    and is deliberately not rounded (Mo, 8 Dec 2026, through Main)."""
    from app.models import StaffAction
    from app.print_amounts import printed_pounds
    c = payroll_client
    with c.test_session_factory() as db:
        run = pw.create_payroll_run(db, year=2026, month=10, actor="t")
        pw.capture_reviewed_figures(db, run, "t")
        pw.approve_payroll_run(db, run, "hr")
        pw.close_payroll_run(db, run, "fin")
        item = db.scalar(select(PayrollItem).where(PayrollItem.payroll_run_id == run.id))
        net = D(item.net_pay)
        if scenario == "full":
            pw.add_payroll_payment(db, item, amount=net, paid_date=date(2026, 11, 2), method="cash",
                                   reference=None, actor="t")
        elif scenario == "partial":
            pw.add_payroll_payment(db, item, amount=D(int(net) // 2), paid_date=date(2026, 11, 2), method="cash",
                                   reference=None, actor="t")
        else:
            if scenario == "carry":
                # Paid in full, then a sanction arrives: the part the payment left no room for is carried.
                pw.add_payroll_payment(db, item, amount=net, paid_date=date(2026, 11, 2), method="cash",
                                       reference=None, actor="t")
            if scenario == "correction":
                # Paid in full, then the voucher is corrected down by one pound, then the sanction arrives.
                pw.add_payroll_payment(db, item, amount=net, paid_date=date(2026, 11, 2), method="cash",
                                       reference=None, actor="t")
                payment = db.scalar(select(PayrollPayment).where(PayrollPayment.payroll_item_id == item.id))
                pw.correct_payroll_payment(db, payment, corrected_amount=net - D("1"), reason="synthetic",
                                           actor="t")
            pw.reopen_payroll_run(db, run, "hr", "synthetic")
            db.add(StaffAction(employee_id=item.employee_id, kind="sanction", category="salary_deduction",
                               title="Synthetic", is_financial=True,
                               amount=D("250"),
                               payroll_month=date(2026, 10, 1), reason="synthetic", status="approved", created_by="t"))
            db.flush()
            pw.refresh_draft_for_month(db, date(2026, 10, 1), "t")
            pw.capture_reviewed_figures(db, run, "t")
            pw.approve_payroll_run(db, run, "hr")
            pw.close_payroll_run(db, run, "fin")
        db.commit()
        item = db.get(PayrollItem, item.id)
        assert D(item.net_pay) == printed_pounds(D(item.net_pay)), (scenario, item.net_pay)
        for payment in db.scalars(select(PayrollPayment).where(PayrollPayment.payroll_item_id == item.id)):
            assert D(payment.amount) == printed_pounds(D(payment.amount)), (scenario, payment.amount)
        if scenario != "carry":
            # The part a payment left no room for is whole; the excess of a month that could not deduct is exact.
            assert D(item.carried_out_amount) == printed_pounds(D(item.carried_out_amount)), (
                scenario, item.carried_out_amount)
