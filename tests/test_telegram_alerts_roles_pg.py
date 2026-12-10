"""Login alerts per role and per account. Synthetic accounts only.

Sources:
- Mo, voice note Thu 26 Nov 2026 19:12 EET: the lock is per employee, and it is now 3 wrong tries lock for
  1 hour (replacing 2 tries / 2 hours).
- Mo, message Sun 22 Nov 2026 02:26 EET: every login to the system sends him an alert at once, and a lockout
  sends one too.
- WRITER DEFAULTS, not Mo's words: alert only for names that match a real account; an inactive account
  still counts as real (Instinct confirmed keep, 29 Nov 2026 00:58 EET).
"""
import pytest
from fastapi.testclient import TestClient

from app import main
from app.login_security import FAILED_ATTEMPTS_LIMIT
from app.models import AdminAccount
from app.security import hash_password
from tests.test_telegram_login_alerts_pg import PASSWORD, WRONG, _login, pg_alerts  # noqa: F401


def _add(factory, username, role, active=True):
    with factory.begin() as db:
        db.add(AdminAccount(username=username, password_hash=hash_password(PASSWORD), active=active, role=role))


@pytest.mark.parametrize("role", ["system_admin", "finance", "assistant_manager"])
def test_every_role_login_and_lockout_alerts_once_with_its_own_name(pg_alerts, role):  # noqa: F811
    factory, sent = pg_alerts
    name = "syn-" + role.replace("_", "-")
    _add(factory, name, role)
    with TestClient(main.app) as client:
        assert _login(client, name, PASSWORD).status_code in (302, 303)
    assert len(sent) == 1 and f'"{name}"' in sent[0][1]["text"] and "successful sign-in" in sent[0][1]["text"]
    sent.clear()
    with TestClient(main.app) as client:
        codes = [_login(client, name, WRONG).status_code for _ in range(FAILED_ATTEMPTS_LIMIT)]
    assert codes == [401, 401, 429]
    assert len(sent) == 1 and f'"{name}"' in sent[0][1]["text"] and "locked for 60 minutes" in sent[0][1]["text"]


def test_lock_is_per_account_other_account_still_signs_in_and_alerts(pg_alerts):  # noqa: F811
    factory, sent = pg_alerts
    _add(factory, "syn-finance-2", "finance")
    with TestClient(main.app) as client:
        for _ in range(FAILED_ATTEMPTS_LIMIT):
            _login(client, "tg-admin", WRONG)
        assert len(sent) == 1
        assert _login(client, "tg-admin", PASSWORD).status_code == 429
        assert _login(client, "syn-finance-2", PASSWORD).status_code in (302, 303)
    assert len(sent) == 2 and '"syn-finance-2"' in sent[1][1]["text"]
    assert all(m[1]["chat_id"] == "424242" for m in sent)


def test_inactive_account_never_signs_in_and_never_alerts(pg_alerts):  # noqa: F811
    factory, sent = pg_alerts
    _add(factory, "syn-off", "finance", active=False)
    with TestClient(main.app) as client:
        assert _login(client, "syn-off", PASSWORD).status_code == 401
    assert sent == []


@pytest.mark.parametrize("name", ["ghost-user", "tg-admin-x", "tg_admin", "tg-admin1", "   ", "x" * 150])
def test_lockout_of_an_unknown_username_sends_no_alert(pg_alerts, name):  # noqa: F811
    _, sent = pg_alerts
    with TestClient(main.app) as client:
        codes = [_login(client, name, WRONG).status_code for _ in range(FAILED_ATTEMPTS_LIMIT + 1)]
    assert codes[-1] == 429 or name.strip() == "", codes  # the guesser still sees the normal lockout answer
    assert sent == []


def test_unknown_and_real_lockout_look_the_same_to_the_guesser(pg_alerts):  # noqa: F811
    _, sent = pg_alerts
    with TestClient(main.app) as client:
        real = [_login(client, "tg-admin", WRONG) for _ in range(FAILED_ATTEMPTS_LIMIT)]
        ghost = [_login(client, "ghost-user", WRONG) for _ in range(FAILED_ATTEMPTS_LIMIT)]
    assert [r.status_code for r in real] == [r.status_code for r in ghost] == [401, 401, 429]
    assert len(sent) == 1 and '"tg-admin"' in sent[0][1]["text"]


def test_name_match_for_a_real_account_ignores_case_and_outer_spaces(pg_alerts):  # noqa: F811
    _, sent = pg_alerts
    with TestClient(main.app) as client:
        for _ in range(FAILED_ATTEMPTS_LIMIT):
            _login(client, "  TG-Admin ", WRONG)
    assert len(sent) == 1


def test_inactive_account_lockout_current_behaviour(pg_alerts):  # noqa: F811
    """An inactive account still EXISTS, so is_real_account is True and its lockout alerts once.
    Pinned as the current behaviour; whether it should alert is an owner/Instinct decision."""
    factory, sent = pg_alerts
    _add(factory, "syn-off2", "finance", active=False)
    with TestClient(main.app) as client:
        codes = [_login(client, "syn-off2", PASSWORD).status_code for _ in range(FAILED_ATTEMPTS_LIMIT)]
    assert codes == [401, 401, 429]
    assert len(sent) == 1 and '"syn-off2"' in sent[0][1]["text"]
