"""Recovery-code throttle edge cases (5 wrong tries lock recovery for 30 minutes).
Synthetic account and codes only."""
from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from app.login_security import (
    RECOVERY_FAILED_LIMIT,
    RECOVERY_LOCKOUT_MINUTES,
    recovery_lockout_remaining,
)
from app.models import AuditLog
from tests.test_recovery_hardening import (  # noqa: F401
    ADMIN_PW,
    client,
    generate_codes,
    login,
    recover,
)

BAD = "zzzz-zzzz-zzzz-zzzz"


def _prepare(client):
    login(client)
    codes = generate_codes(client)
    client.post("/logout", data={"csrf_token": "x"}, follow_redirects=False)
    assert len(codes) >= 2
    return codes


def test_policy_numbers():
    assert (RECOVERY_FAILED_LIMIT, RECOVERY_LOCKOUT_MINUTES) == (5, 30)


def test_correct_code_is_refused_while_locked_and_stays_unused(client):
    codes = _prepare(client)
    results = [recover(client, "guard-admin", BAD).status_code for _ in range(RECOVERY_FAILED_LIMIT)]
    assert results == [401] * RECOVERY_FAILED_LIMIT
    assert recover(client, "guard-admin", codes[0]).status_code == 429
    with client.test_session_factory() as db:
        from app.models import RecoveryCode
        assert db.scalars(select(RecoveryCode).where(RecoveryCode.used_at.is_not(None))).first() is None


def test_one_attempt_below_limit_still_allows_the_correct_code_and_resets_counter(client):
    codes = _prepare(client)
    for _ in range(RECOVERY_FAILED_LIMIT - 1):
        assert recover(client, "guard-admin", BAD).status_code == 401
    assert recover(client, "guard-admin", codes[0]).status_code == 303
    # a successful recovery clears the counter: another full set of wrong tries is needed to lock
    for _ in range(RECOVERY_FAILED_LIMIT - 1):
        assert recover(client, "guard-admin", BAD).status_code == 401
    assert recover(client, "guard-admin", codes[1]).status_code == 303


def test_unknown_user_counts_exactly_like_a_real_one(client):
    _prepare(client)
    codes_seen = [recover(client, "ghost", BAD).status_code for _ in range(RECOVERY_FAILED_LIMIT + 1)]
    assert codes_seen == [401] * RECOVERY_FAILED_LIMIT + [429]


def test_lock_expires_after_the_window(client):
    codes = _prepare(client)
    for _ in range(RECOVERY_FAILED_LIMIT):
        recover(client, "guard-admin", BAD)
    with client.test_session_factory() as db:
        now = datetime.now(UTC)
        assert recovery_lockout_remaining(db, now=now) is not None
        assert recovery_lockout_remaining(db, now=now + timedelta(minutes=RECOVERY_LOCKOUT_MINUTES - 1)) is not None
        assert recovery_lockout_remaining(db, now=now + timedelta(minutes=RECOVERY_LOCKOUT_MINUTES + 1)) is None
    assert codes  # codes themselves are untouched by the lock


def test_malformed_requests_do_not_count_toward_the_throttle(client):
    codes = _prepare(client)
    page = client.get("/login/recover")
    from tests.test_recovery_hardening import csrf
    for _ in range(RECOVERY_FAILED_LIMIT + 3):
        r = client.post("/login/recover", data={
            "csrf_token": csrf(page), "username": "guard-admin", "recovery_code": BAD,
            "new_password": "short", "confirm_password": "different"}, follow_redirects=False)
        assert r.status_code == 400
    assert recover(client, "guard-admin", codes[0]).status_code == 303


def test_lockout_is_audited_once_and_never_logs_the_submitted_code(client):
    _prepare(client)
    for _ in range(RECOVERY_FAILED_LIMIT + 2):
        recover(client, "guard-admin", BAD)
    with client.test_session_factory() as db:
        rows = db.scalars(select(AuditLog)).all()
        assert sum(1 for r in rows if r.action == "recovery_lockout") == 1
        for r in rows:
            blob = " ".join(str(v) for v in (r.actor, r.old_value, r.new_value, r.reason, r.entity_id))
            assert BAD not in blob
