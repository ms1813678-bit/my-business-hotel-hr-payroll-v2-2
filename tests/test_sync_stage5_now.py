"""Step 2: sync-now button and the 30-minute automatic sync (08:00 to 18:00 Cairo), secondary device only."""
import asyncio
import json
import re
import threading
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from app import sync_auto
from app.db import Base, get_db
from app.main import app, templates
from app.models import AdminAccount, AuditLog
from app.security import hash_password
from app.sync_auto import CAIRO, SyncRunner, auto_loop, is_slot, next_slot, serves_auto_sync
from app.sync_change_log import record_change
from app.sync_now_routes import register_sync_now_routes
from tests.test_sync_device_cli import Spy, settings, write_state
from tests.test_sync_stage4_push import env  # noqa: F401
from tests.shared_test_db import file_backed_engine

PW = "Sync-Stage5-Admin-Pass-123!"


def _paths(a):
    found = set()
    for route in a.router.routes:
        inner = getattr(route, "original_router", None)
        found |= {getattr(r, "path", None) for r in (inner.routes if inner is not None else [route])}
    return found - {"/openapi.json", "/docs", "/docs/oauth2-redirect", "/redoc"} if a is not app else found


def cairo(h, m=0, s=0, day=3):
    return datetime(2026, 12, day, h, m, s, tzinfo=CAIRO)


@pytest.mark.parametrize("now,expected", [
    (cairo(7, 59), cairo(8, 0)), (cairo(8, 0), cairo(8, 30)), (cairo(8, 29, 59), cairo(8, 30)),
    (cairo(12, 31), cairo(13, 0)), (cairo(17, 30), cairo(18, 0)), (cairo(17, 59), cairo(18, 0)),
    (cairo(18, 0), cairo(8, 0, day=4)), (cairo(18, 1), cairo(8, 0, day=4)), (cairo(23, 0), cairo(8, 0, day=4)),
    (cairo(0, 0), cairo(8, 0)), (cairo(3, 17), cairo(8, 0)),
])
def test_next_slot_is_the_next_half_hour_mark_inside_the_window(now, expected):
    assert next_slot(now) == expected


def test_next_slot_reads_the_cairo_clock_from_any_timezone():
    assert next_slot(datetime(2026, 12, 3, 5, 59, tzinfo=timezone.utc)) == cairo(8, 0)   # 07:59 Cairo in winter
    assert next_slot(datetime(2026, 12, 3, 15, 40, tzinfo=timezone.utc)) == cairo(18, 0)    # 17:40 Cairo
    assert next_slot(datetime(2026, 12, 3, 16, 0, tzinfo=timezone.utc)) == cairo(8, 0, day=4)  # 18:00 Cairo, last slot done


@pytest.mark.parametrize("h,m,ok", [(7, 30, False), (8, 0, True), (8, 15, False), (8, 30, True), (18, 0, True), (18, 30, False),
                                    (23, 0, False), (12, 0, True)])
def test_slots_are_every_30_minutes_from_08_00_to_18_00_inclusive(h, m, ok):
    assert is_slot(cairo(h, m)) is ok
    assert is_slot(cairo(h, m, 1)) is False


def test_latest_slot_and_due_slot_walk():
    from app.sync_auto import due_slot, latest_slot
    assert latest_slot(cairo(10, 12)) == cairo(10, 0) and latest_slot(cairo(10, 30)) == cairo(10, 30)
    assert latest_slot(cairo(7, 0)) == cairo(18, 0, day=2) and latest_slot(cairo(20, 0)) == cairo(18, 0)
    assert due_slot(cairo(10, 0), cairo(9, 30)) == cairo(10, 0)
    assert due_slot(cairo(10, 0, 40), cairo(10, 0)) is None                  # already run
    assert due_slot(cairo(10, 12), cairo(10, 0)) is None                     # between slots
    assert due_slot(cairo(10, 47), cairo(10, 0)) == cairo(10, 30)            # missed while asleep, 17 minutes old: runs once
    assert due_slot(cairo(11, 0), cairo(10, 0)) == cairo(11, 0)              # only the latest, never a burst of old ones
    assert due_slot(cairo(18, 20), cairo(17, 30)) == cairo(18, 0)
    assert due_slot(cairo(18, 29), cairo(17, 30)) == cairo(18, 0) and due_slot(cairo(18, 30), cairo(17, 30)) is None   # 30 minutes old: too late
    assert due_slot(cairo(20, 0), cairo(17, 30)) is None                     # resume after hours: nothing
    assert due_slot(cairo(8, 25), cairo(18, 0, day=2)) == cairo(8, 0)        # next morning, a few minutes late
    assert due_slot(cairo(9, 0), None) == cairo(9, 0)


def _drive(times, start_marker=None):
    """Run auto_loop over a list of Cairo clock readings, one per tick. Returns (runs, threads, marker)."""
    clock = iter(times)
    runs, threads = [], []
    loop_thread = []

    class R:
        last_slot = start_marker
        current = None

        def clock(self):
            self.current = next(clock)
            return self.current

        def run_once(self):
            runs.append(self.current)
            threads.append(threading.get_ident())

    r = R()

    async def go():
        loop_thread.append(threading.get_ident())
        calls = []

        async def fake_sleep(sec):
            calls.append(sec)
            if len(calls) == len(times):
                raise asyncio.CancelledError
        try:
            await auto_loop(r, sleep=fake_sleep)
        except asyncio.CancelledError:
            pass
        return calls

    slept = asyncio.run(go())
    return runs, threads, loop_thread[0], r.last_slot, slept


def test_the_loop_looks_at_the_clock_every_minute_and_runs_each_slot_once():
    times = [cairo(9, 58), cairo(9, 59), cairo(10, 0), cairo(10, 0, 30), cairo(10, 1), cairo(10, 29), cairo(10, 30), cairo(10, 31)]
    runs, _threads, _main, marker, slept = _drive(times, start_marker=cairo(9, 30))
    assert runs == [cairo(10, 0), cairo(10, 30)] and marker == cairo(10, 30)
    assert slept == [60] * len(times)


def test_a_simulated_suspend_runs_the_missed_slot_once_and_never_doubles():
    times = [cairo(10, 1), cairo(10, 47), cairo(10, 48), cairo(11, 0), cairo(11, 1)]    # asleep from 10:01 to 10:47
    runs, _t, _m, _marker, _s = _drive(times, start_marker=cairo(10, 0))
    assert runs == [cairo(10, 47), cairo(11, 0)]
    runs, _t, _m, _marker, _s = _drive([cairo(17, 31), cairo(20, 0), cairo(20, 1), cairo(8, 0, day=4)], start_marker=cairo(17, 30))
    assert runs == [cairo(8, 0, day=4)]                          # resumed after hours: no run until the next window


def test_a_run_never_blocks_the_event_loop_it_runs_in_another_thread():
    runs, threads, main_thread, _marker, _s = _drive([cairo(10, 0)], start_marker=cairo(9, 30))
    assert len(runs) == 1 and threads[0] != main_thread


def test_a_new_runner_does_not_run_the_slot_it_started_inside():
    runner = SyncRunner(settings("d"), {}, None, Spy(), clock=lambda: cairo(10, 12))
    assert runner.last_slot == cairo(10, 0)


def test_only_an_enabled_secondary_device_runs_the_timer_and_has_the_page():
    assert serves_auto_sync(settings("d")) is True
    assert serves_auto_sync(settings("d", role="main")) is False
    assert serves_auto_sync(settings("d", enabled=False)) is False
    on, off = FastAPI(), FastAPI()
    runner = SimpleNamespace()
    assert register_sync_now_routes(on, templates, settings("d"), runner) is True
    assert register_sync_now_routes(off, templates, settings("d", role="main"), runner) is False
    assert _paths(off) == set()
    # It used to pin the page alone. The refresh button behind the permission-definition banner is a second route on
    # the same page now (9 Dec 2026), so the set names both.
    assert _paths(on) == {"/sync/now", "/sync/now/refresh"}
    assert "/sync/now" not in _paths(app)   # the real app is main/off here


def _runner(env, tmp_path, spy, device=None, **kw):
    return SyncRunner(settings(device or env.adm), {"SYNC_DEVICE_STATE": str(tmp_path / "state.json")}, env.factory, spy, **kw)


def test_no_state_file_means_setup_and_nothing_is_called(env, tmp_path):
    spy = Spy()
    runner = _runner(env, tmp_path, spy)
    assert runner.run_once() == "setup" and spy.calls == [] and runner.last_ok is None
    assert runner.unsent() is None


def test_an_unreachable_main_changes_nothing_and_waits(env, tmp_path):
    with env.factory() as db:
        record_change(db, device_id=env.adm, entity="employees", uid=env.emp_uid, field="full_name", old="Ann", new="n")
        db.commit()
    write_state(tmp_path, env.adm, last_main_seq=3)
    before = (tmp_path / "state.json").read_text()
    runner = _runner(env, tmp_path, Spy(boom=ConnectionError("down")))
    assert runner.run_once() == "network"
    assert json.loads((tmp_path / "state.json").read_text()) == json.loads(before)
    assert runner.last_ok is None and runner.last_kind == "network" and runner.unsent() == 1


def test_a_good_run_pushes_pulls_records_the_time_and_empties_the_unsent_count(env, tmp_path):
    with env.factory() as db:
        record_change(db, device_id=env.adm, entity="employees", uid=env.emp_uid, field="full_name", old="Ann", new="n")
        db.commit()
    write_state(tmp_path, env.adm)
    fixed = datetime(2026, 12, 3, 10, 0, tzinfo=CAIRO)
    spy = Spy(canned=lambda m, p: (200, {"outcome": "applied", "last_counter": 1, "conflicts": []}) if m == "POST" else
              (200, {"protocol_version": 1, "main_epoch": None, "rows": [], "last_main_seq": 0, "has_more": False}))
    runner = _runner(env, tmp_path, spy, clock=lambda: fixed)
    assert runner.unsent() == 1
    assert runner.run_once() == "applied"
    assert [c[1] for c in spy.calls][:2] == ["/sync/push", "/sync/pull"]
    assert runner.last_ok == fixed and runner.unsent() == 0
    snap = runner.snapshot()
    assert snap["next_run"] == cairo(10, 30) and snap["last_kind"] == "applied"


def test_a_refused_push_is_its_own_answer_with_its_reason_and_does_not_pull(env, tmp_path):
    write_state(tmp_path, env.adm)
    spy = Spy(canned=lambda m, p: (403, {}) if p == "/sync/push" else None)
    with env.factory() as db:
        record_change(db, device_id=env.adm, entity="employees", uid=env.emp_uid, field="full_name", old="Ann", new="n")
        db.commit()
    runner = _runner(env, tmp_path, spy)
    assert runner.run_once() == "refused" and runner.last_ok is None
    assert runner.last_reason == "not_acceptable"       # the code main gave, kept for the page to name
    assert runner.snapshot()["last_reason"] == "not_acceptable"
    assert all(c[1] != "/sync/pull" for c in spy.calls)


def test_a_state_file_of_another_device_is_setup(env, tmp_path):
    write_state(tmp_path, env.fin)
    spy = Spy()
    assert _runner(env, tmp_path, spy).run_once() == "setup" and spy.calls == []


def test_runs_never_overlap(env, tmp_path):
    write_state(tmp_path, env.adm)
    gate, inside, seen = threading.Event(), threading.Event(), []

    def slow(url):
        def call(method, path, json_body=None, params=None, headers=None):
            seen.append(path)
            inside.set()
            gate.wait(5)
            raise ConnectionError("x")
        return call

    runner = _runner(env, tmp_path, slow)
    with env.factory() as db:
        record_change(db, device_id=env.adm, entity="employees", uid=env.emp_uid, field="full_name", old="Ann", new="n")
        db.commit()
    first = []
    t = threading.Thread(target=lambda: first.append(runner.run_once()))
    t.start()
    assert inside.wait(5)
    assert runner.run_once() == "busy"
    gate.set()
    t.join(5)
    assert first == ["network"] and len(seen) == 1
    assert runner.run_once() in ("network", "applied")   # the lock is free again


def test_a_local_error_is_one_fixed_word_and_never_raises(env, tmp_path):
    write_state(tmp_path, env.adm)
    def broken():
        raise RuntimeError("secret detail")
    runner = SyncRunner(settings(env.adm), {"SYNC_DEVICE_STATE": str(tmp_path / "state.json")}, broken, Spy())
    assert runner.run_once() == "attention" and runner.unsent() is None


# ---- the page --------------------------------------------------------------------------------------------------------

class StubRunner:
    def __init__(self, kind="applied", reason=None):
        self.kind, self.pressed = kind, 0
        self.last_kind, self.last_reason = None, reason
        self.last_detail, self.last_record = None, None

    def run_once(self):
        self.pressed += 1
        self.last_kind = self.kind
        return self.kind

    def snapshot(self):
        return dict(last_ok=datetime(2026, 12, 3, 9, 30, tzinfo=CAIRO) if self.pressed else None, last_kind=self.last_kind,
                    last_reason=self.last_reason, last_detail=self.last_detail, last_record=self.last_record,
                    last_at=None, unsent=4, next_run=cairo(10, 0))


@pytest.fixture()
def page(monkeypatch, tmp_path):
    # A file per test, not one shared in-memory connection: the application's own threads share this
    # factory and their rollback used to wipe the rows a fixture was still writing (tests/shared_test_db.py).
    engine = file_backed_engine(tmp_path, "test_sync_stage5_now.db")
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    Base.metadata.create_all(bind=engine)
    with factory() as db:
        for name, role in (("n-admin", "system_admin"), ("n-asst", "assistant_manager"), ("n-fin", "finance")):
            db.add(AdminAccount(username=name, password_hash=hash_password(PW), role=role, active=True))
        db.commit()

    def override_get_db():
        with factory() as db:
            yield db

    app.dependency_overrides[get_db] = override_get_db
    monkeypatch.setattr("app.main.SessionLocal", factory)
    stub = StubRunner()
    before = len(app.router.routes)
    assert register_sync_now_routes(app, templates, settings("d"), stub)
    try:
        yield SimpleNamespace(factory=factory, stub=stub)
    finally:
        del app.router.routes[before:]
        app.dependency_overrides.clear()
        Base.metadata.drop_all(bind=engine)
        engine.dispose()


def _login(c, username):
    token = re.search(r'name="csrf_token" value="([^"]+)"', c.get("/login").text).group(1)
    assert c.post("/login", data={"username": username, "password": PW, "csrf_token": token},
                  follow_redirects=False).status_code == 303


def _token(c):
    """The token as the browser would send it: from the hidden input inside the sync-now form itself."""
    form = re.search(r'<form[^>]*action="/sync/now"[^>]*>(.*?)</form>', c.get("/sync/now").text, re.S).group(1)
    return re.search(r'<input type="hidden" name="csrf_token" value="([^"]+)"', form).group(1)


def test_all_three_roles_see_the_page_and_anonymous_does_not(page):
    """decision 25 (Mo, 3 Dec 2026 12:59 "1"): finance writes like HR, so finance presses sync-now too; anonymous stays out."""
    with TestClient(app) as anon:
        assert anon.get("/sync/now", follow_redirects=False).status_code in (303, 401, 403)
        assert anon.post("/sync/now", follow_redirects=False).status_code in (303, 401, 403)
    with TestClient(app) as fin:
        _login(fin, "n-fin")
        fin_page = fin.get("/sync/now")
        assert fin_page.status_code == 200 and "زامن الآن" in fin_page.text
        assert fin.post("/sync/now", data={"csrf_token": "x"}).status_code == 403  # CSRF still required
    for who in ("n-admin", "n-asst"):
        with TestClient(app) as c:
            _login(c, who)
            r = c.get("/sync/now")
            assert r.status_code == 200 and "زامن الآن" in r.text and r.headers["cache-control"] == "no-store"
            assert "08:00" in r.text and "18:00" in r.text and 'action="/sync/now"' in r.text
    assert page.stub.pressed == 0


def test_the_token_scraped_from_the_form_posts_back_with_303(page):
    with TestClient(app) as c:
        _login(c, "n-admin")
        token = _token(c)
        r = c.post("/sync/now", data={"csrf_token": token}, follow_redirects=False)
    assert r.status_code == 303 and page.stub.pressed == 1


def test_the_unsent_count_is_shown_on_the_page(page):
    with TestClient(app) as c:
        _login(c, "n-admin")
        text = c.get("/sync/now").text
    assert "تغييرات لم تُرسل" in text and '<strong dir="ltr">4</strong>' in text


def test_the_button_needs_csrf_runs_one_sync_audits_and_shows_the_result(page):
    with TestClient(app) as c:
        _login(c, "n-asst")
        token = _token(c)
        assert c.post("/sync/now", data={}, follow_redirects=False).status_code == 403
        assert c.post("/sync/now", data={"csrf_token": "wrong"}, follow_redirects=False).status_code == 403
        assert page.stub.pressed == 0
        r = c.post("/sync/now", data={"csrf_token": token}, follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"] == "/sync/now" and page.stub.pressed == 1
        shown = c.get("/sync/now")
        assert "تمت المزامنة." in shown.text and "2026-12-03 09:30" in shown.text and "10:00" in shown.text
        assert "تمت المزامنة." not in c.get("/sync/now").text      # the answer shows once
    with page.factory() as db:
        rows = db.query(AuditLog).filter(AuditLog.action == "sync_now_pressed").all()
    assert [(x.actor, x.entity_type) for x in rows] == [("n-asst", "sync_device")]


@pytest.mark.parametrize("kind,word", [("network", "غير متاح الآن"), ("busy", "قيد التنفيذ"), ("attention", "أبلغ مدير الموارد البشرية"),
                                       ("setup", "أبلغ مدير الموارد البشرية"),
                                       ("partial", "تمت المزامنة جزئيًا: أُرسلت البيانات لكن تعذّر استلام التحديثات.")])
def test_each_answer_has_its_own_message_and_the_unreachable_one_is_red(page, kind, word):
    page.stub.kind = kind
    with TestClient(app) as c:
        _login(c, "n-admin")
        text = c.post("/sync/now", data={"csrf_token": _token(c)}).text    # follows the redirect: the answer shows once
    assert word in text
    assert ("#b91c1c" in text) == (kind in ("network", "attention", "setup"))


def test_english_and_chinese_pages_have_no_arabic_left(page):
    page.stub.kind, page.stub.last_reason = "refused", "national_id_not_valid"
    page.stub.last_record = ("employees", "national_id")     # the record label is printed too, not only the sentence
    with TestClient(app) as c:
        _login(c, "n-admin")
        c.post("/sync/now", data={"csrf_token": _token(c)})
        c.cookies.set("my_hr_language", "en")
        en = c.get("/sync/now").text
        c.cookies.set("my_hr_language", "zh")
        zh = c.get("/sync/now").text
        for lang, text in (("en", en), ("zh", zh)):
            body = text.split("<main", 1)[-1].split("</main>", 1)[0]
            assert not re.search(r"[\u0600-\u06FF]", re.sub(r"<[^>]+>", " ", body)), lang
    assert "Sync now" in en and "Last successful sync" in en and "Changes not sent yet" in en
    assert "Employee - National ID" in en and "员工 - 国民身份证号" in zh      # the label, in the page's language
    assert "立即同步" in zh and "上次成功同步" in zh and "尚未发送的更改" in zh


def test_the_sync_only_listener_does_not_let_these_routes_through():
    from tests.test_sync_tls_transport import ALLOWED
    assert not {m for m in ALLOWED if m[1].startswith("/sync/now")}


def test_every_arabic_string_of_the_template_has_a_pure_english_and_chinese_entry():
    from pathlib import Path
    from app.i18n import EN, ZH
    source = Path("app/templates/sync_now.html").read_text(encoding="utf-8")
    texts = {t.strip() for t in re.findall(r"[^<>{}%]*[\u0600-\u06FF][^<>{}%]*", source) if t.strip() not in ("(", ")")}
    assert len(texts) == 17
    for ar in texts:
        assert EN.get(ar) and ZH.get(ar), ar
        assert not re.search(r"[\u0600-\u06FF]", EN[ar] + ZH[ar]), ar
        assert re.search(r"[A-Za-z]", EN[ar]) and re.search(r"[\u4e00-\u9fff]", ZH[ar]), ar


def test_a_main_device_runner_refuses_before_any_call(env, tmp_path):
    write_state(tmp_path, env.adm)
    spy = Spy()
    runner = SyncRunner(settings(env.adm, role="main"), {"SYNC_DEVICE_STATE": str(tmp_path / "state.json")}, env.factory, spy)
    assert runner.run_once() == "setup" and spy.calls == []


def test_the_lifespan_starts_the_timer_on_a_secondary_device_only(monkeypatch):
    import contextlib
    import app.main as main_mod
    started = []

    async def fake_loop(runner):
        started.append(runner)
        await asyncio.sleep(3600)

    async def idle_async():
        return None

    def idle_sync():
        return None

    # app.main._app_lifespan is an async generator, and FastAPI wraps it with asynccontextmanager
    # (app/main.py, lifespan=_app_lifespan). Drive it through the same wrapper so this test exercises
    # the real startup body instead of raising on the wrapper type before a single line of it runs.
    lifespan = contextlib.asynccontextmanager(main_mod._app_lifespan)

    async def enter():
        async with lifespan(app):
            await asyncio.sleep(0)

    # Startup also posts expiries, checks the stale-backup notice, sweeps the roster and installs the
    # journal hook. None of that is what this test is about, and none of it may need a database here.
    monkeypatch.setattr(main_mod, "read_restore_marker", lambda: None)
    monkeypatch.setattr(main_mod, "_startup_expiry_posting", idle_sync)
    monkeypatch.setattr(main_mod, "_startup_backup_alert", idle_sync)
    monkeypatch.setattr(main_mod, "_security_roster_cleanup_loop", idle_async)
    monkeypatch.setattr("app.sync_journal_hook.install_if_enabled", lambda s: None)
    monkeypatch.setattr(sync_auto, "auto_loop", fake_loop)
    monkeypatch.setattr(main_mod, "settings", settings("d", role="main"))
    asyncio.run(enter())
    assert started == []
    monkeypatch.setattr(main_mod, "settings", settings("d"))
    asyncio.run(enter())
    assert started == [main_mod.SYNC_RUNNER]


def test_the_real_app_registers_the_page_only_for_an_enabled_secondary_device():
    import os
    import subprocess
    import sys
    code = ("from app.main import app\nfound=set()\nfor r in app.router.routes:\n inner=getattr(r,'original_router',None)\n"
            " found |= {getattr(x,'path',None) for x in (inner.routes if inner is not None else [r])}\nprint('/sync/now' in found)")
    def probe(**extra):
        env = dict(os.environ, **extra)
        return subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, timeout=60).stdout.strip()
    assert probe(SYNC_ENABLED="true", SYNC_DEVICE_ROLE="secondary", SYNC_DEVICE_ID="dev-1") == "True"
    assert probe(SYNC_ENABLED="true", SYNC_DEVICE_ROLE="main", SYNC_DEVICE_ID="main") == "False"
    assert probe(SYNC_ENABLED="false", SYNC_DEVICE_ROLE="secondary", SYNC_DEVICE_ID="dev-1") == "False"


def test_the_audit_screen_has_a_label_in_three_languages_for_the_button():
    from app.audit_display import ACTION_LABELS
    from app.i18n import EN, ZH
    ar = ACTION_LABELS["sync_now_pressed"]
    assert EN.get(ar) and ZH.get(ar) and not re.search(r"[\u0600-\u06FF]", EN[ar] + ZH[ar])


def test_decision_16_a_sent_push_with_a_failed_pull_is_partial_and_not_a_success(env, tmp_path):
    with env.factory() as db:
        record_change(db, device_id=env.adm, entity="employees", uid=env.emp_uid, field="full_name", old="Ann", new="n")
        db.commit()
    write_state(tmp_path, env.adm)
    spy = Spy(canned=lambda m, p: (200, {"outcome": "applied", "last_counter": 1, "conflicts": []}) if p == "/sync/push"
              else (500, {}))
    runner = _runner(env, tmp_path, spy)
    assert runner.run_once() == "partial"
    assert [c[1] for c in spy.calls][:2] == ["/sync/push", "/sync/pull"]
    assert runner.last_kind == "partial" and runner.last_ok is None   # not counted as a successful sync


def test_the_page_names_the_rule_that_refused_the_push(page):
    """A refused push used to read as one generic sentence: the person at the device could not tell what was wrong."""
    page.stub.kind, page.stub.last_reason = "refused", "employee_edit_not_allowed"
    with TestClient(app) as c:
        _login(c, "n-admin")
        text = c.post("/sync/now", data={"csrf_token": _token(c)}).text
    assert "يُعدَّل من الجهاز الرئيسي فقط" in text
    assert "لم تكتمل المزامنة. أبلغ مدير الموارد البشرية." not in text


def test_a_refusal_reason_with_no_sentence_falls_back_without_printing_the_code(page):
    """The page speaks one language: a stored code is not a sentence, and printing it broke the page-purity rule."""
    page.stub.kind, page.stub.last_reason = "refused", "something_new_from_main"
    with TestClient(app) as c:
        _login(c, "n-admin")
        text = c.post("/sync/now", data={"csrf_token": _token(c)}).text
    assert "رُفض آخر إرسال ولم تُطبَّق التعديلات" in text
    assert "something_new_from_main" not in text


def test_the_page_shows_a_refusal_on_a_plain_visit_without_pressing(page):
    """The automatic sync runs by itself; the person opens the page and must see the refusal without pressing anything."""
    page.stub.last_kind, page.stub.last_reason = "refused", "epoch_mismatch"
    with TestClient(app) as c:
        _login(c, "n-admin")
        text = c.get("/sync/now").text
    assert "استرجاع نسخة احتياطية" in text
    assert "لم تكتمل المزامنة. أبلغ مدير الموارد البشرية." not in text


def test_a_stopped_session_409_reaches_the_page_with_its_reason(page):
    """A 409 (restore guard, repair in progress, a value the database rejected) used to read as the generic sentence."""
    page.stub.last_kind, page.stub.last_reason = "refused", "repair_required"
    with TestClient(app) as c:
        _login(c, "n-admin")
        text = c.get("/sync/now").text
    assert "وضع إصلاح" in text and "لم تكتمل المزامنة" not in text


def test_mains_own_sentence_wins_and_the_row_it_named_is_shown(page):
    page.stub.last_kind, page.stub.last_reason = "refused", "national_id_not_valid"
    page.stub.last_detail = "الرقم القومي غير صحيح: راجع تاريخ الميلاد."
    page.stub.last_record = ("employees", "national_id")
    with TestClient(app) as c:
        _login(c, "n-admin")
        text = c.get("/sync/now").text
    assert "راجع تاريخ الميلاد" in text                 # main's own sentence, not one written here
    assert "موظف - الرقم القومي" in text                 # and the row it named, in words


def test_a_successful_sync_shows_no_refusal(page):
    page.stub.kind, page.stub.last_reason = "applied", None
    with TestClient(app) as c:
        _login(c, "n-admin")
        text = c.post("/sync/now", data={"csrf_token": _token(c)}).text
    assert "تمت المزامنة." in text and "رُفض" not in text


def test_a_409_stop_carries_its_reason_like_a_422_refusal(env, tmp_path):
    """main answers a stopped session with 409 (restore guard, repair in progress). That is a refusal the person has to
    see, not a generic "attention"."""
    write_state(tmp_path, env.adm)
    spy = Spy(canned=lambda m, p: (409, {"outcome": "refused", "reason": "repair_required"}) if p == "/sync/push" else None)
    with env.factory() as db:
        record_change(db, device_id=env.adm, entity="employees", uid=env.emp_uid, field="full_name", old="Ann", new="n")
        db.commit()
    runner = _runner(env, tmp_path, spy)
    assert runner.run_once() == "refused" and runner.last_ok is None
    assert runner.last_reason == "repair_required"
    assert all(c[1] != "/sync/pull" for c in spy.calls)


def test_a_refusal_carries_the_row_main_named(env, tmp_path):
    """The 422 names the row it refused; the device has that row in the session it sent, so the page can name the record."""
    write_state(tmp_path, env.adm)
    answer = (422, {"outcome": "refused", "reason": "national_id_not_valid", "origin_counter": 1,
                    "detail": "الرقم القومي غير صحيح."})
    spy = Spy(canned=lambda m, p: answer if p == "/sync/push" else None)
    with env.factory() as db:
        record_change(db, device_id=env.adm, entity="employees", uid=env.emp_uid, field="national_id", old=None, new="123")
        db.commit()
    runner = _runner(env, tmp_path, spy)
    assert runner.run_once() == "refused"
    assert runner.last_reason == "national_id_not_valid"
    assert runner.last_detail == "الرقم القومي غير صحيح."
    assert runner.last_record == ("employees", "national_id")


def test_a_401_reaches_the_page_as_a_device_that_needs_pairing(page):
    """main refuses the device itself (401). That is the one case where the person must be told to pair it again."""
    page.stub.last_kind, page.stub.last_reason = "refused", "unauthorized"
    with TestClient(app) as c:
        _login(c, "n-admin")
        text = c.get("/sync/now").text
    assert "ليعير" not in text and "ليعيد ربطه" in text
    assert "لم تكتمل المزامنة" not in text


def test_a_401_is_a_refusal_with_its_reason_not_a_plain_attention(env, tmp_path):
    write_state(tmp_path, env.adm)
    spy = Spy(canned=lambda m, p: (401, {"detail": "unauthorized"}) if p == "/sync/push" else None)
    with env.factory() as db:
        record_change(db, device_id=env.adm, entity="employees", uid=env.emp_uid, field="full_name", old="Ann", new="n")
        db.commit()
    runner = _runner(env, tmp_path, spy)
    assert runner.run_once() == "refused" and runner.last_ok is None
    assert runner.last_reason == "unauthorized"


def test_the_step_is_offered_only_for_a_refusal_the_device_can_clear(page):
    """Telling the employee to correct a field on the device contradicts the sentence it follows when the field is
    edited on the main device only: the same page said both things (16 Dec 2026)."""
    from app.sync_now_routes import refusal_sentence

    insurance = "سنوات التأمينات وتاريخ الإدخال تُدخل من الجهاز الرئيسي فقط."
    for language in ("ar", "en", "zh"):
        said = refusal_sentence("insurance_fields_main_only", language, detail=insurance)
        assert "صحّح القيمة من الجهاز" not in said, said
        assert "correct the value on the device" not in said.lower(), said
        fixable = refusal_sentence("national_id_not_valid", language, detail=insurance)
        assert said != fixable, language
    assert "صحّح القيمة من الجهاز وأعد الإرسال." in refusal_sentence("national_id_not_valid", "ar", detail=insurance)
    assert "correct it on the device and send again" in refusal_sentence("national_id_not_valid", "en").lower()


def test_every_label_has_a_translation_so_no_arabic_sits_in_an_english_sentence():
    """A field label with no catalog entry prints Arabic inside an English page; the record the refusal names is shown
    on that page, so every label it can print must translate (16 Dec 2026)."""
    from app.i18n import translate_text
    from app.sync_labels import FIELD_LABELS, KIND_LABELS

    untranslated = [(language, name) for name, text in list(KIND_LABELS.items()) + list(FIELD_LABELS.items())
                    for language in ("en", "zh") if translate_text(text, language) == text]
    assert untranslated == []
