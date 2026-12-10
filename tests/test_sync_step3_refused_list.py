"""Step 3: the refused-push list (mockup 2). Main device only, system admin only, names only."""
import re
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.main import app, templates
from app.models import AdminAccount, AuditLog, Employee, SyncRefusedPush, SyncRefusedPushRow
from app.security import hash_password
from app.sync_refused_routes import register_sync_refused_routes
from tests.test_sync_refused_push_record import SECRET, _fire
from tests.test_sync_stage4_push import env  # noqa: F401

PW = "Sync-Step3-Admin-Pass-123!"


@pytest.fixture()
def lst(env, monkeypatch):  # noqa: F811
    tag = env.tag
    with env.factory() as db:
        for name, role in (("r-admin-" + tag, "system_admin"), ("r-asst-" + tag, "assistant_manager"), ("r-fin-" + tag, "finance")):
            db.add(AdminAccount(username=name, password_hash=hash_password(PW), role=role, active=True))
        db.commit()
    env.admin, env.asst_user, env.fin_user = "r-admin-" + tag, "r-asst-" + tag, "r-fin-" + tag
    from fastapi import HTTPException, Request
    from app.dependencies import get_current_admin

    def who(request: Request):
        # The restore gate on the shared test connection makes a real login unusable here; identity is a header, roles are the real ones.
        name = request.headers.get("x-test-user")
        with env.factory() as db:
            admin = db.scalar(select(AdminAccount).where(AdminAccount.username == name)) if name else None
        if admin is None:
            raise HTTPException(status_code=401)
        return admin

    app.dependency_overrides[get_current_admin] = who
    before = len(app.router.routes)
    assert register_sync_refused_routes(app, templates, SimpleNamespace(sync_enabled=True, sync_device_role="main"))
    try:
        yield env
    finally:
        app.dependency_overrides.pop(get_current_admin, None)
        del app.router.routes[before:]


def _login(c, username):
    c.headers["x-test-user"] = username


def _csrf(c, push_id=None):
    """The token of the review form of one record (not the logout form in the base layout)."""
    text = c.get("/sync/refused").text
    if push_id is None:
        push_id = int(re.search(r'action="/sync/refused/(\d+)/reviewed"', text).group(1))
    form = re.search(r'<form[^>]*action="/sync/refused/%d/reviewed"[^>]*>(.*?)</form>' % push_id, text, re.S).group(1)
    return re.search(r'name="csrf_token" value="([^"]+)"', form).group(1)


def _refuse(env):
    _fire(env, "epoch_mismatch", dict(device_epoch="1764331200-ffffff"), True)


def _paths(a):
    found = set()
    for route in a.router.routes:
        inner = getattr(route, "original_router", None)
        found |= {getattr(r, "path", None) for r in (inner.routes if inner is not None else [route])}
    return found


def test_the_screen_exists_on_an_enabled_main_device_only():
    for kw, expected in ((dict(sync_enabled=True, sync_device_role="main"), True), (dict(sync_enabled=True, sync_device_role="secondary"), False),
                         (dict(sync_enabled=False, sync_device_role="main"), False)):
        probe = FastAPI()
        assert register_sync_refused_routes(probe, templates, SimpleNamespace(**kw)) is expected
        assert ("/sync/refused" in _paths(probe)) is expected


def test_hr_and_finance_open_and_review_the_assistant_stays_out(lst):
    """decision 25 (Mo, 3 Dec 2026 12:59 "1"): finance writes like HR, so the refused list is open to finance too; the assistant is still refused."""
    _refuse(lst)
    with TestClient(app) as anon:
        assert anon.get("/sync/refused", follow_redirects=False).status_code in (303, 401, 403)
    with TestClient(app) as c:
        _login(c, lst.asst_user)
        assert c.get("/sync/refused").status_code == 403
        assert c.post("/sync/refused/1/reviewed", data={"csrf_token": "x"}).status_code == 403
    with TestClient(app) as c:
        _login(c, lst.fin_user)
        assert c.get("/sync/refused").status_code == 200
        assert c.post("/sync/refused/1/reviewed", data={"csrf_token": "x"}).status_code == 403  # CSRF still required
    with TestClient(app) as c:
        _login(c, lst.admin)
        page = c.get("/sync/refused")
        assert page.status_code == 200 and page.headers["cache-control"] == "no-store"


def test_the_list_shows_device_kind_current_name_and_field_but_never_a_pushed_value(lst):
    _refuse(lst)
    with lst.factory() as db:
        current = db.scalar(select(Employee.full_name).where(Employee.sync_uid == lst.emp_uid))
    with TestClient(app) as c:
        _login(c, lst.admin)
        text = c.get("/sync/refused").text
    assert lst.fin in text and "موظف" in text and current in text and "الاسم" in text and "الجنسية" in text
    assert text.count("لم يُدخل") == 2 and "تم إدخالها يدويا" in text
    for forbidden in (SECRET, "martian-Q7", "egyptian"):
        assert forbidden not in text
    assert "ربط جديد" in text   # the note
    assert 'href="/sync/devices/replace/%s"' % lst.fin in text and "ربط جهاز جديد مكانه" in text   # Q6.1 option 2: the pair button
    assert "/sync/pairing" not in text


def test_an_unknown_record_shows_only_its_kind_and_a_new_one_says_so(lst):
    _refuse(lst)
    with lst.factory() as db:
        head = db.scalars(select(SyncRefusedPush).where(SyncRefusedPush.device_id == lst.fin)).one()
        db.add(SyncRefusedPushRow(push_id=head.id, origin_counter=9, entity="leave_records",
                                  uid="00000000-0000-4000-8000-000000000001", field="start_date", op="create"))
        db.add(SyncRefusedPushRow(push_id=head.id, origin_counter=10, entity="employees",
                                  uid="00000000-0000-4000-8000-000000000002", field="mystery_field", op="set"))
        db.add(SyncRefusedPushRow(push_id=head.id, origin_counter=11, entity="employees", uid=lst.emp_uid, field="*", op="create"))
        db.commit()
    with TestClient(app) as c:
        _login(c, lst.admin)
        text = c.get("/sync/refused").text
    assert text.count("(<span>جديد</span>)") == 1     # a create of a record main already knows by name is not called new
    assert "طلب إجازة" in text and "(<span>جديد</span>)" in text and "تاريخ البداية" in text and "mystery_field" in text


def test_reviewing_needs_csrf_marks_one_record_audits_and_removes_it_from_the_list(lst):
    _refuse(lst)
    with lst.factory() as db:
        head = db.scalars(select(SyncRefusedPush).where(SyncRefusedPush.device_id == lst.fin)).one()
        hid, rows_before = head.id, db.scalar(select(func.count()).select_from(SyncRefusedPushRow))
    with TestClient(app) as c:
        _login(c, lst.admin)
        token = _csrf(c)
        assert c.post("/sync/refused/%d/reviewed" % hid, data={}, follow_redirects=False).status_code == 403
        assert c.post("/sync/refused/%d/reviewed" % hid, data={"csrf_token": "bad"}, follow_redirects=False).status_code == 403
        with lst.factory() as db:
            assert db.get(SyncRefusedPush, hid).status == "open"
        r = c.post("/sync/refused/%d/reviewed" % hid, data={"csrf_token": token}, follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"] == "/sync/refused"
        assert lst.fin not in c.get("/sync/refused").text
        assert c.post("/sync/refused/%d/reviewed" % hid, data={"csrf_token": token}, follow_redirects=False).status_code == 404
        assert c.post("/sync/refused/999999999/reviewed", data={"csrf_token": token}, follow_redirects=False).status_code == 404
    with lst.factory() as db:
        head = db.get(SyncRefusedPush, hid)
        assert (head.status, head.reviewed_by) == ("reviewed", lst.admin) and head.reviewed_at is not None
        assert db.scalar(select(func.count()).select_from(SyncRefusedPushRow)) == rows_before   # lines kept
        audit = db.scalars(select(AuditLog).where(AuditLog.action == "sync_refused_push_reviewed")).all()
        assert [(a.actor, a.entity_id) for a in audit] == [(lst.admin, lst.fin)]


def test_a_long_list_is_cut_and_the_rest_is_counted(lst, monkeypatch):
    _refuse(lst)
    monkeypatch.setattr("app.sync_refused_routes.SHOW_ROWS", 1)
    with TestClient(app) as c:
        _login(c, lst.admin)
        text = c.get("/sync/refused").text
    assert text.count("لم يُدخل") == 1 and "تعديلات أخرى غير معروضة" in text


def test_an_empty_list_says_so(lst):
    with TestClient(app) as c:
        _login(c, lst.admin)
        assert "لا توجد تعديلات مرفوضة" in c.get("/sync/refused").text


def test_english_and_chinese_pages_have_no_arabic_left_and_every_string_has_an_entry(lst):
    from pathlib import Path
    from app.i18n import EN, ZH
    from app.sync_refused_routes import FIELD_LABELS, KIND_LABELS
    _refuse(lst)
    with TestClient(app) as c:
        _login(c, lst.admin)
        c.cookies.set("my_hr_language", "en")
        en = c.get("/sync/refused").text
        c.cookies.set("my_hr_language", "zh")
        zh = c.get("/sync/refused").text
    for lang, text in (("en", en), ("zh", zh)):
        body = re.sub(r"<[^>]+>", " ", text.split("<main", 1)[-1].split("</main>", 1)[0])
        assert not re.search(r"[\u0600-\u06FF]", body), lang
    assert "Device edits refused" in en and "Entered by hand" in en and "Employee" in en and "Nationality" in en
    assert "手动录入" in zh and "员工" in zh and "国籍" in zh
    source = Path("app/templates/sync_refused.html").read_text(encoding="utf-8")
    texts = {t.strip() for t in re.findall(r"[^<>{}%]*[\u0600-\u06FF][^<>{}%]*", source) if t.strip() not in ("(", ")")}
    from app.sync_refused_routes import GENERIC_TEXT, REASON_TEXT
    # The next-step sentences are built in Python, so the template sweep above never sees them: a Chinese entry that was
    # still Arabic passed this test until the list below was added (10 Dec 2026).
    texts |= set(KIND_LABELS.values()) | set(FIELD_LABELS.values()) | set(REASON_TEXT.values()) | {GENERIC_TEXT}
    for ar in texts:
        assert EN.get(ar) and ZH.get(ar), ar
        assert not re.search(r"[\u0600-\u06FF]", EN[ar] + ZH[ar]), ar


def test_a_review_id_the_database_cannot_hold_is_404_not_500(lst):
    _refuse(lst)
    with TestClient(app) as c:
        _login(c, lst.admin)
        token = _csrf(c)
        for bad in ("0", "-1", str(2 ** 62 + 1), str(10 ** 30)):
            r = c.post("/sync/refused/%s/reviewed" % bad, data={"csrf_token": token}, follow_redirects=False)
            assert r.status_code == 404, bad


def test_the_refusal_audit_actions_have_labels_in_three_languages():
    from app.audit_display import ACTION_LABELS
    from app.i18n import EN, ZH
    for code in ("sync_push_refused_after_restore", "sync_refused_push_reviewed"):
        ar = ACTION_LABELS[code]
        assert EN.get(ar) and ZH.get(ar) and not re.search(r"[\u0600-\u06FF]", EN[ar] + ZH[ar]), code


def test_the_cap_is_200_lines_per_refusal_and_the_rest_is_counted(lst):
    from tests.test_sync_stage4_push import Dev, push
    _set = __import__("tests.test_sync_refused_push_record", fromlist=["_set_epoch"])._set_epoch
    _set(lst)
    d = Dev(lst.fin)
    rows = [d.row("set", "employees", lst.emp_uid, "full_name", "x", "n%d" % i) for i in range(262)]
    assert push(lst, lst.fin, rows, device_epoch="1764331200-ffffff").status_code == 409
    with TestClient(app) as c:
        _login(c, lst.admin)
        text = c.get("/sync/refused").text
    assert text.count("لم يُدخل") == 200 and re.search(r'تعديلات أخرى غير معروضة</span>: <strong dir="ltr">62<', text)
    assert 'dir="ltr">200</td>' in text and 'dir="ltr">201</td>' not in text


def _record_refusal(env, reason):
    from app.sync_refused_pushes import record_refused_push
    from tests.test_sync_stage4_push import Dev
    d = Dev(env.fin)
    rows = [d.row("set", "employees", env.emp_uid, "full_name", "Ann", SECRET)]
    with env.factory() as db:
        return record_refused_push(db, device_id=env.fin, role="finance", reason=reason,
                                   device_epoch="", main_epoch="", rows=rows)


def test_a_refusal_for_another_reason_says_what_to_do_next(lst):
    """Main, 10 Dec 2026: the screen used to call every refusal a restore refusal and give the restore advice. A push
    refused for another reason now names its own step, in the page's own language."""
    from app.sync_refused_routes import REASON_TEXT
    assert _record_refusal(lst, "incomplete_record") is not None
    with TestClient(app) as c:
        _login(c, lst.admin)
        ar = c.get("/sync/refused").text
        assert REASON_TEXT["incomplete_record"] in ar
        assert "incomplete_record" in ar                       # the code, for support
        assert "الجهاز نفسه لا يعمل بعد الآن بهذا الرقم" not in ar   # the restore advice does not apply
        c.cookies.set("my_hr_language", "en")
        en = c.get("/sync/refused").text
    from app.i18n import EN
    assert EN[REASON_TEXT["incomplete_record"]] in en
    assert REASON_TEXT["incomplete_record"] not in en


def test_a_restore_refusal_keeps_its_own_sentence(lst):
    _refuse(lst)
    with TestClient(app) as c:
        _login(c, lst.admin)
        text = c.get("/sync/refused").text
    assert "رُفض بعد استرجاع نسخة احتياطية" in text
    assert "الجهاز نفسه لا يعمل بعد الآن بهذا الرقم" in text
