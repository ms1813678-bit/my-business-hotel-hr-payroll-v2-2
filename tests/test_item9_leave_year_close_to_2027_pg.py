# ruff: noqa: F811
"""Item 9 (a): the 2026 year close (annual cash-out, zero decision, carry), the year-transition checkpoint and the first 2027
month, on real PostgreSQL, with hand-computed oracles. It drives the existing end-to-end scenario of
test_l8_transition_2026_real.py (same fixtures, same unpatched transition admission) and records what each stage returned,
so the numbers are asserted here and nothing is copied. Employee: hired 2025-01-01 (a full 2025 at tier 15, tier 21 from
its first anniversary 2026-01-01), 6 annual days used in 2025. Two variants: no earlier weekly-rest attribution, and a
9/7 earlier attribution.
Hand oracles
- Jan 2027 is a whole month at tier 21 (anniversary long past): annual earned 21/12 = 7/4. Weekly rest: 31 days / 7 = 31/7.
  Holiday: 0 (no holiday rows in the synthetic register).
- The 2026 annual closing is a cash-out of the whole 2026 amount: a single allocation of -21/2 (the stored year amount).
- The weekly-rest 2026 balance is closed by a zero decision; its allocation is the negative of the balance it zeroes:
  -190/7 with no earlier attribution and -199/7 with the 9/7 attribution (difference 9/7 = the attribution).
- The checkpoint adds no opening credit and no ledger movement (0/1).
Characterization of the source; no policy claim."""
from fractions import Fraction as F

import pytest

import tests.test_l8_transition_2026_real as scenario
from tests.test_department_workbook_store import context  # noqa: F401
from tests.test_l8_year2_net_source import FULL
from tests.test_leave_completed_year_source import prior_year  # noqa: F401
from tests.test_leave_historical_evidence import history_context  # noqa: F401


@pytest.mark.parametrize('attributed,w_zero', [(False, F(-190, 7)), (True, F(-199, 7))])
@pytest.mark.parametrize('prior_year', [{'hire_date': FULL, 'used_annual': 6}], indirect=True)
def test_2026_close_checkpoint_and_first_2027_month_oracles(prior_year, monkeypatch, attributed, w_zero):
    seen = {}
    real_stage = scenario.stage

    def recording(name, fn):
        seen[name] = real_stage(name, fn)
        return seen[name]
    monkeypatch.setattr(scenario, 'stage', recording)
    scenario.test_2026_closing_to_transition_to_jan_2027.__wrapped__(prior_year, monkeypatch, attributed) \
        if hasattr(scenario.test_2026_closing_to_transition_to_jan_2027, '__wrapped__') \
        else scenario.test_2026_closing_to_transition_to_jan_2027(prior_year, monkeypatch, attributed)

    plan = seen['jan2027_earning_review']['plan']
    assert plan['tier'] == 21
    assert {k: F(v) for k, v in plan['earned'].items()} == {'A': F(21, 12), 'W': F(31, 7), 'H': F(0)}
    assert plan['used'] == {'A': 0, 'W': 0, 'H': 0}

    record = seen['transition_record']
    assert (record['new_opening_credit'], record['ledger_delta']) == ('0/1', '0/1')
    a, w, h = (record['balances'][c] for c in 'AWH')
    assert [(i['kind'], F(i['amount'])) for i in a['source']['allocations']] == [('cash', F(-21, 2))]
    assert F(a['year_amount']) == F(21, 2)
    assert [(i['kind'], F(i['amount'])) for i in w['source']['allocations']] == [('zero', w_zero)]
    assert (F(h['year_amount']), h['source']['allocations']) == (F(0), [])
