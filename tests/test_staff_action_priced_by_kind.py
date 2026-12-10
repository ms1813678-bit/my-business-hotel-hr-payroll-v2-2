"""A financial entry is priced on its own kind, never as a sanction by default.

Main, 10 Dec 2026, Muse defect 2 on `payroll_workflow.py:981`: `kind == "reward"` chose the reward line and every other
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
