"""Repeated failed sign-ins: counted, alerted, and slowed by address - never a lock.

A name lock punished the person whose name was typed: anyone on the network could shut the HR account out with three
requests, and there was no unlock. The count now only decides when the owner is told, and the slowing is per address
(12 Dec 2026)."""
import json
import re
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app.db import Base, get_db
from app.login_security import (
    FAILED_ATTEMPTS_LIMIT,
    IP_DELAY_STEPS,
    IP_MAX_DELAY_SECONDS,
    clear_attempts,
    lockout_remaining,
    login_key,
    record_failed_attempt,
)
from app.main import app
from app.models import AdminAccount, AuditLog, SystemSetting
from app.security import hash_password
from tests.shared_test_db import file_backed_engine

PASSWORD = "Lockout-Test-Password-123!"
WRONG = "Wrong-Lockout-Password-456!"


@pytest.fixture()
def factory(monkeypatch, tmp_path):
    # A file per test, not one shared in-memory connection: the application's own threads share this
    # factory and their rollback used to wipe the rows a fixture was still writing (tests/shared_test_db.py).
    engine = file_backed_engine(tmp_path, "test_login_security.db")
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    Base.metadata.create_all(bind=engine)
    with session_factory() as db:
        db.add(AdminAccount(username="lock-admin", password_hash=hash_password(PASSWORD), active=True))
        db.commit()
    def override_get_db():
        with session_factory() as db:
            yield db

    app.dependency_overrides[get_db] = override_get_db
    monkeypatch.setattr("app.main.SessionLocal", session_factory)
    try:
        yield session_factory
    finally:
        app.dependency_overrides.clear()
        Base.metadata.drop_all(bind=engine)
        engine.dispose()


@pytest.fixture(autouse=True)
def _no_real_delay(monkeypatch):
    """The address delay is real seconds. A test that measures it records the calls; every other test must not wait."""
    monkeypatch.setattr("app.main._wait_out_login_delay", lambda seconds: None)


@pytest.fixture()
def client(factory):
    with TestClient(app) as test_client:
        test_client.test_session_factory = factory
        yield test_client


def csrf(response):
    match = re.search(r'name="csrf_token" value="([^"]+)"', response.text)
    assert match
    return match.group(1)


def post_login(client, password):
    page = client.get("/login")
    return client.post(
        "/login",
        data={"username": "lock-admin", "password": password, "csrf_token": csrf(page)},
        follow_redirects=False,
    )


def test_three_failures_are_counted_and_alert_the_owner_without_locking(factory):
    with factory() as db:
        for _ in range(FAILED_ATTEMPTS_LIMIT - 1):
            assert record_failed_attempt(db, "lock-admin", actor="test") is False
        assert record_failed_attempt(db, "lock-admin", actor="test") is True
        # The count decides when the owner hears about it; it never refuses the next sign-in.
        assert lockout_remaining(db, "lock-admin") is None
        assert FAILED_ATTEMPTS_LIMIT == 3
        lock_event = db.scalar(select(AuditLog).where(AuditLog.action == "login_repeated_failures"))
        assert lock_event is not None
        assert lock_event.reason == "3 failed login attempts"


def test_successful_login_clears_counter(factory):
    with factory() as db:
        record_failed_attempt(db, "lock-admin", actor="test")
        record_failed_attempt(db, "lock-admin", actor="test")
        clear_attempts(db, "lock-admin", actor="test")
        setting = db.get(SystemSetting, login_key("lock-admin"))
        assert setting is not None
        assert "0" in setting.value
        assert lockout_remaining(db, "lock-admin") is None


def test_failures_from_the_past_leave_no_lock_behind(factory):
    with factory() as db:
        past = datetime.now(timezone.utc) - timedelta(hours=3)
        for _ in range(FAILED_ATTEMPTS_LIMIT):
            record_failed_attempt(db, "lock-admin", actor="test", now=past)
        assert lockout_remaining(db, "lock-admin") is None


def test_route_counts_failures_and_the_right_password_still_signs_in(client):
    for attempt in range(FAILED_ATTEMPTS_LIMIT):
        response = post_login(client, WRONG)
        assert response.status_code == 401, f"attempt {attempt + 1} should be 401"
        assert "تم إيقاف الدخول" not in response.text
    signed_in = post_login(client, PASSWORD)
    assert signed_in.status_code == 303


def test_route_success_clears_prior_failures(client):
    for _ in range(FAILED_ATTEMPTS_LIMIT - 1):
        assert post_login(client, WRONG).status_code == 401
    assert post_login(client, PASSWORD).status_code == 303
    assert post_login(client, WRONG).status_code == 401


def test_repeated_failures_and_success_emit_webhook_alerts(client, monkeypatch):
    sent = []

    class FakeResponse:
        status = 200
        def __enter__(self):
            return self
        def __exit__(self, *args):
            return False

    def fake_urlopen(request, timeout):
        import json
        sent.append(json.loads(request.data.decode("utf-8")))
        return FakeResponse()

    monkeypatch.setattr("app.login_security.settings.login_alert_webhook_url", "https://alerts.example.test/hook", raising=False)
    monkeypatch.setattr("app.login_security.urllib.request.urlopen", fake_urlopen)

    for _ in range(FAILED_ATTEMPTS_LIMIT):
        post_login(client, WRONG)
    assert post_login(client, PASSWORD).status_code == 303

    from app.login_security import wait_for_webhook_alerts
    assert wait_for_webhook_alerts(10)  # delivery is in the background
    events = [payload["event"] for payload in sent]
    assert "login_repeated_failures" in events
    assert "login_success" in events
    failure_payload = next(p for p in sent if p["event"] == "login_repeated_failures")
    assert failure_payload["failed_attempts"] == FAILED_ATTEMPTS_LIMIT
    # The alert no longer claims a lock it does not apply.
    assert "locked_minutes" not in failure_payload


def test_alert_failure_does_not_break_login(client, monkeypatch):
    def broken_urlopen(request, timeout):
        raise OSError("network down")

    monkeypatch.setattr("app.login_security.settings.login_alert_webhook_url", "https://alerts.example.test/hook", raising=False)
    monkeypatch.setattr("app.login_security.urllib.request.urlopen", broken_urlopen)
    assert post_login(client, PASSWORD).status_code == 303


def _post_as(client, username, password):
    page = client.get("/login")
    return client.post("/login", data={"username": username, "password": password, "csrf_token": csrf(page)},
                       follow_redirects=False)


def test_failures_on_one_name_never_block_it_or_another(client, factory):
    with factory() as db:
        db.add(AdminAccount(username="other-user", password_hash=hash_password(PASSWORD), active=True))
        db.commit()
    for _ in range(FAILED_ATTEMPTS_LIMIT):
        post_login(client, WRONG)
    assert post_login(client, PASSWORD).status_code == 303          # lock-admin is not locked
    assert _post_as(client, "other-user", PASSWORD).status_code == 303   # and neither is another account


def test_failures_on_two_names_do_not_add_up(client, factory):
    with factory() as db:
        db.add(AdminAccount(username="other-user", password_hash=hash_password(PASSWORD), active=True))
        db.commit()
    for _ in range(FAILED_ATTEMPTS_LIMIT - 1):
        assert post_login(client, WRONG).status_code == 401
        assert _post_as(client, "other-user", WRONG).status_code == 401
    assert post_login(client, PASSWORD).status_code == 303


def test_name_case_and_padding_share_one_counter(factory):
    assert login_key("Lock-Admin ") == login_key("lock-admin")
    with factory() as db:
        record_failed_attempt(db, "LOCK-ADMIN", actor="t")
        record_failed_attempt(db, " lock-admin", actor="t")
        assert record_failed_attempt(db, "Lock-Admin", actor="t") is True
        assert lockout_remaining(db, "lock-admin") is None
        assert json.loads(db.get(SystemSetting, login_key("lock-admin")).value)["failed_attempts"] == 3


def test_known_and_unknown_names_get_identical_responses(client):
    seen = {}
    for name in ("lock-admin", "no-such-user"):
        seen[name] = [(_post_as(client, name, WRONG).status_code) for _ in range(FAILED_ATTEMPTS_LIMIT + 1)]
    assert seen["lock-admin"] == seen["no-such-user"] == [401, 401, 401, 401]
    texts = set()
    for name in ("lock-admin", "no-such-user"):
        texts.add(_post_as(client, name, PASSWORD + "x").text.replace(name, "N"))
    assert len(texts) == 1


def test_counter_table_stays_bounded_after_many_random_names(factory, monkeypatch):
    import app.login_security as ls
    from app.models import SystemSetting
    monkeypatch.setattr(ls, "MAX_COUNTER_ROWS", 50)
    t0 = datetime.now(timezone.utc)
    with factory() as db:
        for n in range(500):
            record_failed_attempt(db, f"guess-{n}", actor="t", now=t0 + timedelta(seconds=n))
        count = db.query(SystemSetting).filter(SystemSetting.key.like("login_security:%")).count()
        assert count <= 50
        # The newest counter is the one the cap keeps; nothing is pinned any more, because nothing locks.
        keys = {r.key for r in db.query(SystemSetting).filter(SystemSetting.key.like("login_security:%"))}
        assert login_key("guess-499") in keys
        assert login_key("guess-0") not in keys
        for n in range(500, 700):
            record_failed_attempt(db, f"guess-{n}", actor="t", now=t0 + timedelta(seconds=700 + n))
        assert db.query(SystemSetting).filter(SystemSetting.key.like("login_security:%")).count() <= 50


def test_idle_rows_are_purged_after_the_lock_window(factory):
    from app.models import SystemSetting
    t0 = datetime.now(timezone.utc)
    with factory() as db:
        record_failed_attempt(db, "old-guess", actor="t", now=t0)
        record_failed_attempt(db, "new-guess", actor="t", now=t0 + timedelta(minutes=61))
        keys = {r.key for r in db.query(SystemSetting).filter(SystemSetting.key.like("login_security:%"))}
        assert keys == {ls_key("new-guess")}


def ls_key(name):
    from app.login_security import login_key
    return login_key(name)


def test_after_the_window_the_count_starts_again(factory):
    with factory() as db:
        t0 = datetime.now(timezone.utc)
        for _ in range(FAILED_ATTEMPTS_LIMIT):
            record_failed_attempt(db, "lock-admin", actor="t", now=t0)
        later = t0 + timedelta(minutes=61)
        assert lockout_remaining(db, "lock-admin", now=later) is None
        assert record_failed_attempt(db, "lock-admin", actor="t", now=later) is False   # 1st fresh failure, not the 4th
        assert record_failed_attempt(db, "lock-admin", actor="t", now=later) is False
        assert record_failed_attempt(db, "lock-admin", actor="t", now=later) is True    # 3rd fresh failure alerts again


def test_no_lock_is_ever_recorded(factory):
    with factory() as db:
        t0 = datetime.now(timezone.utc)
        for _ in range(FAILED_ATTEMPTS_LIMIT):
            record_failed_attempt(db, "lock-admin", actor="t", now=t0)
        assert lockout_remaining(db, "lock-admin", now=t0 + timedelta(minutes=59)) is None
        assert lockout_remaining(db, "lock-admin", now=t0 + timedelta(minutes=61)) is None
        stored = json.loads(db.get(SystemSetting, login_key("lock-admin")).value)
        assert stored.get("locked_until") is None and stored["failed_attempts"] == 3


def test_old_global_counter_row_is_ignored(factory):
    with factory() as db:
        db.add(SystemSetting(key="login_security", value='{"failed_attempts": 9, "locked_until": "2999-01-01T00:00:00+00:00"}',
                             updated_by="old"))
        db.commit()
        assert lockout_remaining(db, "lock-admin") is None


def test_login_page_shows_no_global_lock_banner(client, factory):
    with factory() as db:
        for _ in range(FAILED_ATTEMPTS_LIMIT):
            record_failed_attempt(db, "lock-admin", actor="t")
    assert "تم إيقاف الدخول" not in client.get("/login").text


def test_unknown_name_flood_writes_no_audit_and_sends_no_alerts_but_answers_identically(client, factory, monkeypatch):
    sent = []
    monkeypatch.setattr("app.main.send_login_alert", lambda *a, **k: sent.append(("webhook", a)))
    monkeypatch.setattr("app.main.send_telegram_login_event", lambda *a, **k: sent.append(("telegram", a)))
    unknown = [_post_as(client, "ghost-0", WRONG) for _ in range(FAILED_ATTEMPTS_LIMIT)]
    for n in range(30):
        _post_as(client, f"ghost-flood-{n}", WRONG)
    assert sent == []
    with factory() as db:
        assert db.query(AuditLog).filter(AuditLog.action == "login_repeated_failures").count() == 0
    real = [_post_as(client, "lock-admin", WRONG) for _ in range(FAILED_ATTEMPTS_LIMIT)]
    # same status sequence for a known name as for an unknown name (401 every time, never 429)
    assert [r.status_code for r in real] == [r.status_code for r in unknown] == [401, 401, 401]
    assert real[-1].text.replace("lock-admin", "N") == unknown[-1].text.replace("ghost-2", "N")
    assert {s[0] for s in sent} == {"webhook", "telegram"}
    with factory() as db:
        assert db.query(AuditLog).filter(AuditLog.action == "login_repeated_failures").count() == 1


def test_twelve_wrong_passwords_from_one_address_slow_down(client, monkeypatch):
    """The guard against guessing is the address, and it is measurable: the last attempt does not answer like the first.

    A guesser rotating names met nothing before; the address counter sees it, and the wait grows to the cap."""
    slept = []
    monkeypatch.setattr("app.main._wait_out_login_delay", lambda seconds: slept.append(seconds))
    # Twelve, not fifty: every claim below is about the shape of the wait (free at first, growing, then holding at
    # the cap), and the cap is reached at the seventh failure. Fifty cost fifty password hashes and crossed the 300 s
    # per-test watchdog on the Windows runner with nothing extra proved (15 Dec 2026).
    statuses = [_post_as(client, f"rotating-{n}", WRONG).status_code for n in range(12)]
    assert set(statuses) == {401}                     # slowed, never refused: no 429 for a rotating guesser
    assert slept[0] == 1                              # the first three failures carry no wait, the fourth carries 1s
    assert slept[:3] == [step for step in IP_DELAY_STEPS if step][:3]
    assert slept == sorted(slept)                     # the wait never shrinks while the guessing continues
    assert slept[-1] == IP_MAX_DELAY_SECONDS          # and it holds at the cap
    # The count at which the wait first appears comes from the steps the code uses: the first two failures are free.
    first_wait_at = next(i for i, step in enumerate(IP_DELAY_STEPS) if step)
    assert len(slept) == 12 - (first_wait_at - 1)


def test_no_one_on_the_network_can_lock_an_account_out(client, factory, monkeypatch):
    """An outsider who pounds one name slows that address down and tells the owner; the account still signs in."""
    monkeypatch.setattr("app.main._wait_out_login_delay", lambda seconds: None)
    with factory() as db:
        db.add(AdminAccount(username="hr-manager", password_hash=hash_password(PASSWORD), active=True))
        db.commit()
    for _ in range(12):
        assert _post_as(client, "hr-manager", WRONG).status_code == 401
    assert _post_as(client, "hr-manager", PASSWORD).status_code == 303
    with factory() as db:
        assert lockout_remaining(db, "hr-manager") is None
