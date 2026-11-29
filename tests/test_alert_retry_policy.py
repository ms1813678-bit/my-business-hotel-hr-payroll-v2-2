"""The shipped retry schedule matches Mo's answer, with the numbers written down.

Mo, Sun 29 Nov 2026 01:56:28 EET, WhatsApp reply (wamid.HBgMMjAxNTAwMDY5Mzc1FQIAEhggQTUyQUZGMTY2RjM1NkNBMjA1RDNBNzM1NERDMzhEQjEA)
to the 01:27:30 question about failed alerts: "5 خلال خمس دقائق" (5 within five minutes).
Reading used (implementer's, to be confirmed): 5 tries in total, the first included, all inside 300 seconds.
"""
from app import alert_delivery, login_security, telegram_alerts


def test_default_schedule_is_five_tries_inside_five_minutes():
    delays = alert_delivery.RETRY_DELAYS
    tries = 1 + len(delays)
    assert tries == 5
    assert all(d > 0 for d in delays)
    last_try_starts_at = sum(delays)
    slowest_try = max(telegram_alerts._TIMEOUT_SECONDS, login_security._WEBHOOK_TIMEOUT_SECONDS)
    assert last_try_starts_at + slowest_try <= 300  # the last try also ends inside the five minutes
    # the worst case with every earlier try running to its full timeout is still inside five minutes
    assert last_try_starts_at + (tries - 1) * slowest_try + slowest_try <= 300


def test_tries_are_spread_not_bunched():
    delays = alert_delivery.RETRY_DELAYS
    assert list(delays) == sorted(delays)  # waits grow, so a short outage is covered early and a long one late
    assert delays[0] >= 5 and delays[-1] <= 150
