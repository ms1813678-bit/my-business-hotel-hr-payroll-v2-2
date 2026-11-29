"""Import this fixture into a test module that makes alerts fail on purpose: retries are switched off for
every test in the module and waiting retries are forgotten, so one test never delivers another test's retry."""
import pytest

from app import alert_delivery, login_security, telegram_alerts


@pytest.fixture(autouse=True)
def no_alert_retries(monkeypatch):
    monkeypatch.setattr(alert_delivery, "RETRY_DELAYS", ())
    yield
    telegram_alerts._outbox.reset()
    login_security._webhook_outbox.reset()
