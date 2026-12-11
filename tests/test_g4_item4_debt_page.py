"""Item 4 letter z: the employee-debts page (synthetic data, SQLite stand-in).
Mo 29 Nov 2026 2:05:03 AM "توصياتك": its OWN page linked from the payroll page. 2:08:38 AM "توصيتك": no write-off inside the system.
Four payment methods: Mo 2:07:22 AM "كدا اربع طرق"."""
import re
from datetime import date
from decimal import Decimal as D

import pytest
from sqlalchemy import select

from app.models import AdminAccount, AuditLog, Employee, EmployeeDebt, EmployeeDebtPayment, PayrollItem, PayrollRun
from app.security import hash_password
from tests.test_advance_routes import advance_client, csrf, login  # noqa: F401


def _seed(c, amount="300.00"):
    with c.test_session_factory() as db:
        emp = db.scalars(select(Employee)).first()
        run = PayrollRun(period_start=date(2026, 10, 1), period_end=date(2026, 10, 31), pay_date=date(2026, 11, 1), created_by="u")
        db.add(run); db.flush()
        item = PayrollItem(payroll_run_id=run.id, employee_id=emp.id, employee_code_snapshot=emp.code, employee_name_snapshot=emp.full_name,
                           department_name_snapshot="d", position_snapshot="p", salary_basis=D("5000"), base_salary=D("5000"), daily_hours=D("8"))
        db.add(item); db.flush()
        debt = EmployeeDebt(employee_id=emp.id, payroll_item_id=item.id, amount=D(amount), created_by="u")
        db.add(debt); db.commit()
        return debt.id


ARABIC = re.compile(r"[\u0600-\u06FF]")


def _pay(c, token, debt, **kw):
    data = {"csrf_token": token, "debt_id": debt, "amount": "100", "method": "wechat", "reference": ""}
    data.update(kw)
    return c.post("/employee-debts/payments", data=data, follow_redirects=False)


def test_empty_page_and_link_from_payroll(advance_client):
    c = advance_client; login(c)
    assert "لا توجد مديونيات" in c.get("/employee-debts").text
    assert 'href="/employee-debts"' in c.get("/payroll").text


def test_open_debt_shows_red_line_table_and_four_methods(advance_client):
    c = advance_client; login(c); _seed(c)
    t = c.get("/employee-debts").text
    assert "المخالصة النهائية للموظفين المذكورين مفتوحة حتى سداد المديونية كاملة" in t and "300.00" in t and "مفتوحة" in t
    for m in ("cash", "bank_transfer", "wallet", "wechat"):
        assert f'<option value="{m}">' in t
    assert "لا يوجد إعفاء أو شطب" in t and "لا يمكن إنهاؤها" not in t


def test_payments_by_wallet_and_wechat_close_the_debt(advance_client):
    c = advance_client; login(c); d = _seed(c); tok = csrf(c.get("/employee-debts"))
    assert _pay(c, tok, d, method="wallet", reference="VC-1").headers["location"] == "/employee-debts?done=1"
    assert _pay(c, tok, d, amount="200.00").headers["location"] == "/employee-debts?done=1"
    with c.test_session_factory() as db:
        assert db.get(EmployeeDebt, d).status == "paid"
        assert [(p.method, p.reference) for p in db.scalars(select(EmployeeDebtPayment).order_by(EmployeeDebtPayment.id))] == [("wallet", "VC-1"), ("wechat", None)]
        assert db.scalars(select(AuditLog).where(AuditLog.action == "employee_debt_payment")).all()
    t = c.get("/employee-debts").text
    assert "مسددة" in t and "المخالصة النهائية للموظفين المذكورين مفتوحة" not in t and "تسجيل سداد" not in t


@pytest.mark.parametrize("kw, code", [
    (dict(amount="0"), "debt_amount"),
    (dict(amount="-5"), "debt_amount"),
    (dict(amount="300.01"), "debt_over"),
    (dict(method="cheque"), "debt_method"),
    (dict(method=""), None),
    (dict(debt_id=999), "debt_absent"),
], ids=["zero", "negative", "over", "bad-method", "no-method", "no-debt"])
def test_invalid_payment_is_refused_with_its_own_code_and_nothing_stored(advance_client, kw, code):
    """One code for every refusal printed the sentence for recording a payment, so an amount of zero, an amount over
    the remaining debt, a bad method and a debt that is not there all read the same (reviewer, 11 Dec 2026)."""
    from app.refusal_messages import SENTENCES

    c = advance_client; login(c); d = _seed(c); tok = csrf(c.get("/employee-debts"))
    r = _pay(c, tok, d, **kw)
    if code is None:
        assert r.status_code == 422
        return
    assert r.headers["location"] == f"/employee-debts?error={code}", r.headers["location"]
    with c.test_session_factory() as db:
        assert db.scalars(select(EmployeeDebtPayment)).all() == [] and db.get(EmployeeDebt, d).status == "open"
    assert SENTENCES[code] in c.get(f"/employee-debts?error={code}").text


def test_payment_needs_csrf(advance_client):
    c = advance_client; login(c); d = _seed(c)
    r = _pay(c, "wrong", d)
    assert r.status_code in (400, 403)
    with c.test_session_factory() as db:
        assert db.scalars(select(EmployeeDebtPayment)).all() == []


def test_roles_finance_yes_assistant_manager_and_anonymous_no(advance_client):
    c = advance_client; d = _seed(c)
    assert c.get("/employee-debts", follow_redirects=False).status_code in (303, 401, 403)
    with c.test_session_factory() as db:
        for name, role in (("fin-user", "finance"), ("asst-user", "assistant_manager")):
            db.add(AdminAccount(username=name, password_hash=hash_password("Role-Test-Password-123!"), active=True, role=role))
        db.commit()
    for name, ok in (("fin-user", True), ("asst-user", False)):
        c.cookies.clear(); page = c.get("/login")
        c.post("/login", data={"username": name, "password": "Role-Test-Password-123!", "csrf_token": csrf(page)}, follow_redirects=False)
        if ok:
            assert c.get("/employee-debts").status_code == 200
            assert _pay(c, csrf(c.get("/employee-debts")), d).headers["location"] == "/employee-debts?done=1"
        else:
            assert c.get("/employee-debts", follow_redirects=False).status_code in (303, 403)
            assert _pay(c, "x", d).status_code in (303, 403)
    with c.test_session_factory() as db:
        assert len(db.scalars(select(EmployeeDebtPayment)).all()) == 1


def test_recorded_payments_are_listed_with_date_amount_method_reference(advance_client):
    c = advance_client; login(c); d = _seed(c); tok = csrf(c.get("/employee-debts"))
    assert "لا توجد دفعات مسجلة بعد" in c.get("/employee-debts").text
    _pay(c, tok, d, amount="120.50", method="wallet", reference="VC-77")
    _pay(c, tok, d, amount="79.50", method="wechat", reference="WX-88")
    t = c.get("/employee-debts").text
    assert t.index("WX-88") < t.index("VC-77")  # newest first: the later payment is listed above the earlier one
    rows = re.findall(r"<tr>(.*?)</tr>", t[t.index("الدفعات المسجلة"):], re.S)
    flat = [re.sub(r"<[^>]+>", " ", r) for r in rows]
    assert any("120.50" in r and "محفظة" in r and "VC-77" in r for r in flat)
    assert any("79.50" in r and "WeChat" in r for r in flat)
    assert re.search(r"\d\d/\d\d/\d{4} \d\d:\d\d", t)


@pytest.mark.parametrize("lang, needles", [
    ("en", ["Employee debts after end of service", "Recorded payments", "Mobile Wallet", "WeChat", "Record payment", "stays open until the debt is paid in full",
            "There is no waiver or write-off"]),
    ("zh", ["员工离职后欠款", "已记录的还款", "手机钱包", "微信", "记录还款", "保持未结状态", "系统内没有减免或核销"]),
])
def test_whole_debt_page_is_pure_in_english_and_chinese(advance_client, lang, needles):
    c = advance_client; login(c); d = _seed(c); tok = csrf(c.get("/employee-debts"))
    _pay(c, tok, d, amount="10", method="wallet", reference="R1")
    c.cookies.set("my_hr_language", lang)
    for url in ("/employee-debts", "/employee-debts?error=debt_amount", "/employee-debts?done=1"):
        html = c.get(url).text
        main = html[html.index("<h1>"):]
        main = main[:main.index("</main>")] if "</main>" in main else main
        text = re.sub(r"<[^>]+>", " ", re.sub(r"(?s)<(script|style).*?</\1>", "", main))
        assert not ARABIC.search(text), (url, ARABIC.findall(text)[:20])
    html = c.get("/employee-debts").text
    for n in needles:
        assert n in html, n
