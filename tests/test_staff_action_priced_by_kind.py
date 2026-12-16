"""A financial entry is priced on its own kind, never as a sanction by default.

10 Dec 2026, Muse defect 2 on `payroll_workflow.py:981`: `kind == "reward"` chose the reward line and every other
kind fell to the sanction line, so a row nobody classified would silently take money off a pay. The table allows a
reward and a sanction only; anything else has to stop the month by name.
"""
from types import SimpleNamespace

import pytest

import app.payroll_workflow as pw


def test_a_reward_goes_to_the_reward_line_and_a_sanction_to_the_sanction_line():
    rewards, sanctions = {}, {}
    assert pw._staff_action_target(SimpleNamespace(kind="reward"), rewards, sanctions) is rewards
    assert pw._staff_action_target(SimpleNamespace(kind="sanction"), rewards, sanctions) is sanctions


def test_a_kind_that_is_neither_is_refused_instead_of_priced_as_a_sanction():
    with pytest.raises(ValueError, match="نوع غير معروف"):
        pw._staff_action_target(SimpleNamespace(kind="bonus"), {}, {})


def test_a_non_numeric_day_count_is_a_refusal_not_a_server_error():
    """Decimal(str(days)) raised InvalidOperation on a non-number, and the page answered 500 (16 Dec 2026)."""
    from datetime import date

    import pytest

    from app.staff_actions_workflow import suggested_adjustment_amount

    with pytest.raises(ValueError, match='must be a number'):
        suggested_adjustment_amount(5000, 'two days', date(2026, 12, 1))
    assert suggested_adjustment_amount(5000, '2', date(2026, 12, 1)) > 0


def test_the_suggested_amount_uses_the_same_day_rule_as_the_save():
    """The suggestion was computed from whatever figure the screen sent, so it offered an amount for 1.005 days or for
    1000 days in a 31-day month - an entry that could then never be saved (review, 16 Dec 2026)."""
    from datetime import date
    from decimal import Decimal

    from app.staff_actions_workflow import suggested_adjustment_amount

    for bad in ("1.005", "1000", "0", "-1", "nan", "inf", "abc"):
        with pytest.raises(ValueError):
            suggested_adjustment_amount("6000", bad, date(2026, 12, 1))
    assert suggested_adjustment_amount("6000", "2.5", date(2026, 12, 1)) == Decimal("483.87")
