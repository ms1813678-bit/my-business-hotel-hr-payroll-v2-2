from datetime import date
from decimal import Decimal

import pytest

from app.lateness_rules import EARLY, LATE, P15, P120, LatenessEvent as E, evaluate_month

B, H = Decimal("6000"), Decimal("8")


def ev(*items):
    return [E(date(2026, 11, d), k, m, p) for d, k, m, *rest in items for p in [rest[0] if rest else None]]


def run(*items):
    return evaluate_month(ev(*items), B, H)


def test_ignored_and_tolerated_are_free():
    r = run((1, LATE, 2), (2, LATE, 5), (3, EARLY, 3))
    assert r.deducted_minutes == 0 and r.deduction == Decimal("0.00")
    assert r.counted_events == 0 and r.warning_events == 0


def test_six_plus_late_deducted_at_once_full_minutes():
    r = run((1, LATE, 8))
    assert r.deducted_minutes == 8 and r.counted_events == 1


def test_early_leave_above_3_deducted_not_counted():
    r = run((1, EARLY, 4))
    assert r.deducted_minutes == 4 and r.counted_events == 0 and r.warning_events == 1


def test_seventh_tolerated_size_late_is_deducted_and_not_counted():
    r = run(*[(d, LATE, 4) for d in range(1, 8)])
    assert r.deducted_minutes == 4 and r.counted_events == 0 and r.warning_events == 1


def test_many_tolerated_size_lates_never_cancel_the_exceptions():
    r = run(*[(d, LATE, 4) for d in range(1, 20)], (20, LATE, 10, P15))
    assert r.counted_events == 1 and not r.cancelled
    assert r.deducted_minutes == 13 * 4          # lates 7 to 19 deducted at once, nothing else


def test_covered_tolerated_size_late_still_counts_toward_the_nine():
    r = run((1, LATE, 4, P15))
    assert r.deducted_minutes == 0 and r.counted_events == 1


def test_seventh_tolerated_late_with_covered_ones_in_the_mix():
    # six free, then a covered 3-5 min late (counts), then the next uncovered one is deducted and not counted
    r = run(*[(d, LATE, 4) for d in range(1, 7)], (7, LATE, 4, P15), (8, LATE, 5))
    assert r.counted_events == 1 and r.deducted_minutes == 5


def test_p15_covers_one_late_and_counts():
    r = run((1, LATE, 12, P15))
    assert r.deducted_minutes == 0 and r.counted_events == 1 and r.warning_events == 1


def test_p15_covers_an_early_leave_up_to_15_and_the_excess_is_deducted():
    assert run((1, EARLY, 12, P15)).deducted_minutes == 0
    r = run((1, EARLY, 20, P15))
    assert r.deducted_minutes == 5 and r.counted_events == 0 and r.warning_events == 1


def test_p120_covers_departure_and_does_not_count():
    r = run((1, EARLY, 90, P120))
    assert r.deducted_minutes == 0 and r.counted_events == 0 and r.warning_events == 1


def test_permission_covers_up_to_its_limit_and_excess_is_deducted():
    r = run((1, LATE, 20, P15))
    assert r.deducted_minutes == 5 and r.counted_events == 1
    assert run((1, EARLY, 130, P120)).deducted_minutes == 10


def test_covered_early_leave_over_nine_is_fully_deducted():
    items = [(d, LATE, 7) for d in range(10, 19)] + [(2, EARLY, 60, P120)]
    r = run(*items)
    assert r.cancelled and r.deducted_minutes == 9 * 7 + 60


def test_ninth_event_cancels_all_exceptions():
    items = [(d, LATE, 4) for d in range(1, 7)]  # 6 tolerated, not counted
    items += [(d, LATE, 7) for d in range(10, 17)]  # 7 counted, deducted at once
    items += [(7, LATE, 10, P15), (17, LATE, 12, P120), (8, EARLY, 60), (9, LATE, 2)]
    r = run(*items)
    assert r.counted_events == 9 and r.cancelled
    assert r.deducted_minutes == 6 * 4 + 7 * 7 + 10 + 12 + 60  # the 2 min late stays ignored


def test_eight_events_no_cancel():
    items = [(d, LATE, 4) for d in range(1, 7)] + [(d, LATE, 7) for d in range(10, 16)]
    items += [(7, LATE, 10, P15), (17, LATE, 12, P120)]
    r = run(*items)
    assert r.counted_events == 8 and not r.cancelled and r.deducted_minutes == 6 * 7


def test_tolerated_lates_never_reach_the_nine():
    r = run(*[(d, LATE, 4) for d in range(1, 7)], (7, LATE, 10, P15), (8, EARLY, 60, P120))
    assert r.counted_events == 1 and not r.cancelled and r.deducted_minutes == 0


def test_warning_at_five_excludes_tolerated():
    items = [(d, LATE, 4) for d in range(1, 6)] + [(6, LATE, 7), (7, EARLY, 5), (8, LATE, 9), (9, EARLY, 6)]
    r = run(*items)
    assert r.warning_events == 4 and not r.warning
    assert run(*items, (10, LATE, 6)).warning


def test_round_once_on_month_total():
    # 1 min of pay = 6000/240/60 = 0.41666...; 7 separate 7-minute lates
    r = run(*[(d, LATE, 7) for d in range(1, 4)])
    per_day = sum(evaluate_month(ev((d, LATE, 7)), B, H).deduction for d in range(1, 4))
    assert r.deduction == Decimal("8.75")
    assert per_day == Decimal("8.76")  # per-day rounding differs; month total wins


def test_permission_rules():
    with pytest.raises(ValueError):
        run((1, LATE, 10, P15), (2, LATE, 10, P15))
    with pytest.raises(ValueError):
        run((1, LATE, 10, P15), (1, EARLY, 30, P120))
    run((1, EARLY, 10, P15))      # P15 may cover an early leave (Mo 17:36)
