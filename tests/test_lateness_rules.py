"""The monthly lateness ladder Mo confirmed on 4 Dec 2026 01:00, and the counters that hang off it.

Bands: late 1-3 min ignored; late 4-8 min counted with six allowed per month; late 9+ deducted at once and
counted, with or without a permission on the day (Main, 10 Dec 2026 - it supersedes the 10 Dec line that
counted only a permission-covered 9+ late); early
departure 1-6 min ignored; early departure over 6 min deducted at once and never counted; the counter
above 8 cancels every exception except the 1-3 minute lates; the warning is its own counter and never
moves money.
"""
from datetime import date
from decimal import Decimal

import pytest

from app.lateness_rules import EARLY, LATE, P15, P120, LatenessEvent as E, evaluate_month

B, H = Decimal("6000"), Decimal("8")


def ev(*items):
    return [E(date(2026, 11, d), k, m, p) for d, k, m, *rest in items for p in [rest[0] if rest else None]]


def run(*items):
    return evaluate_month(ev(*items), B, H)


# ---- the bands ------------------------------------------------------------------------------------------

def test_the_deduction_multiplies_before_rounding_and_keeps_the_half_piastre():
    """ORDER-1: 3068 basic over 8 daily hours for 18 deducted minutes is exactly 3.835. The rounded hourly rate cut
    the quotient to 3.8349999 and printed 3.83; it pins 3.84 now."""
    r = evaluate_month([E(date(2026, 11, 2), EARLY, 18)], Decimal("3068"), H)
    assert r.deducted_minutes == 18 and r.deduction == Decimal("3.84")


@pytest.mark.parametrize("minutes", [1, 2, 3])
def test_late_one_to_three_minutes_is_never_counted_or_deducted(minutes):
    r = run((1, LATE, minutes))
    assert r.deducted_minutes == 0 and r.counted_events == 0 and r.warning_events == 0


@pytest.mark.parametrize("minutes", [1, 2, 3, 4, 5, 6])
def test_early_departure_up_to_six_minutes_is_never_counted_or_deducted(minutes):
    r = run((1, EARLY, minutes))
    assert r.deducted_minutes == 0 and r.counted_events == 0 and r.warning_events == 0


@pytest.mark.parametrize("minutes", [4, 5, 6, 7, 8])
def test_late_four_to_eight_minutes_counts_and_is_tolerated_six_times(minutes):
    r = run((1, LATE, minutes))
    assert r.deducted_minutes == 0 and r.counted_events == 1 and not r.cancelled


def test_late_nine_minutes_and_over_is_deducted_at_once_and_counted():
    """Main, 10 Dec 2026: the minutes are charged and the counter moves. The counter does not look at the permission."""
    for minutes in (9, 10, 45):
        r = run((1, LATE, minutes))
        assert r.deducted_minutes == minutes and r.counted_events == 1


def test_a_nine_minute_late_moves_the_counter_the_same_with_and_without_a_permission():
    """The counter is independent of the permission: the same employee-month, the same 9 minutes, once with a P15 on
    the day and once without. The counter reads the same; only the money differs (Main, 10 Dec 2026)."""
    plain = run(*[(d, LATE, 5) for d in range(1, 7)], (7, LATE, 9))
    covered = run(*[(d, LATE, 5) for d in range(1, 7)], (7, LATE, 9, P15))
    assert plain.counted_events == covered.counted_events == 7
    assert plain.cancelled is False and covered.cancelled is False
    # the permission pays the 9 minutes, the counter still counted the event
    assert plain.deducted_minutes == 9
    assert covered.deducted_minutes == 0


def test_the_approved_example_eight_counted_events_are_allowed_and_a_ninth_cancels():
    """The recorded example: six 4-8 minute lates plus P15 plus P120 is a counter of 8, and 8 is allowed. A 9-minute
    late on top of it moves the counter to 9 and cancels the month (Main, 10 Dec 2026)."""
    six = [(d, LATE, 5) for d in range(1, 7)]             # six tolerated lates
    covered = [(7, LATE, 10, P15), (8, LATE, 10, P120)]   # two permission-covered lates: counter 8
    r = run(*six, *covered)
    assert r.counted_events == 8 and not r.cancelled and r.deducted_minutes == 0
    r = run(*six, *covered, (9, LATE, 9))
    assert r.counted_events == 9 and r.cancelled
    # the cancel charges the six tolerated lates (6 x 5) and the two covered 10-minute lates (10 + 10);
    # the 9-minute late was already charged at once and is not charged twice
    assert r.deducted_minutes == 6 * 5 + 10 + 10 + 9


def test_early_departure_over_six_minutes_is_deducted_and_never_counted():
    r = run((1, EARLY, 7), (2, EARLY, 90))
    assert r.deducted_minutes == 97 and r.counted_events == 0 and not r.cancelled


def test_the_seventh_tolerated_late_is_deducted_at_once_and_still_counts():
    """Mo, 4 Dec 2026: every late of 4 minutes or more counts, the 7th-and-later ones included."""
    r = run(*[(d, LATE, 4) for d in range(1, 8)])
    assert r.deducted_minutes == 4 and r.counted_events == 7 and not r.cancelled


def test_six_tolerated_lates_alone_never_cancel():
    r = run(*[(d, LATE, 8) for d in range(1, 7)])
    assert r.deducted_minutes == 0 and r.counted_events == 6 and not r.cancelled


# ---- the counter and the cancel -------------------------------------------------------------------------

def test_eight_counted_events_do_not_cancel_and_the_ninth_does():
    """The counter is fed by every late of 4 minutes or more: the tolerated band, the 7th-and-later lates and the
    9+ minute lates. This month is built from 4-minute lates alone to pin the ninth event on its own."""
    eight = [(d, LATE, 4) for d in range(1, 9)]     # six tolerated + two past the allowance = 8 counted
    r = run(*eight)
    assert r.counted_events == 8 and not r.cancelled and r.deducted_minutes == 2 * 4
    r = run(*eight, (9, LATE, 4))
    assert r.counted_events == 9 and r.cancelled
    assert r.deducted_minutes == 6 * 4 + 3 * 4      # the six tolerated are charged by the cancel, the rest already were


def test_a_nine_minute_late_feeds_the_counter_and_takes_a_month_of_eight_to_the_cancel():
    """Main, 10 Dec 2026: the 9+ minute late counts, so it is the ninth event and the month cancels."""
    eight = [(d, LATE, 4) for d in range(1, 9)]
    without = run(*eight)
    assert without.counted_events == 8 and without.cancelled is False and without.deducted_minutes == 2 * 4
    with_nine = run(*eight, (9, LATE, 9))
    assert with_nine.counted_events == 9 and with_nine.cancelled
    assert with_nine.deducted_minutes == 6 * 4 + 2 * 4 + 9


def test_a_cancelled_month_still_ignores_one_to_three_minute_lates():
    items = [(d, LATE, 4) for d in range(1, 10)]          # nine counted lates: the month cancels
    r = run(*items, (10, LATE, 3), (11, LATE, 2), (12, LATE, 1))
    assert r.cancelled and r.deducted_minutes == 9 * 4    # the 1-3 minute lates stay ignored even now


def test_early_departures_never_count_toward_the_counter():
    r = run(*[(d, EARLY, 60) for d in range(1, 12)], (20, EARLY, 90, P120))
    assert r.counted_events == 0 and not r.cancelled
    assert r.deducted_minutes == 11 * 60


# ---- permissions ----------------------------------------------------------------------------------------

def test_p15_covers_a_late_and_counts_toward_the_counter():
    r = run((1, LATE, 12, P15))
    assert r.deducted_minutes == 0 and r.counted_events == 1


def test_permission_covers_up_to_its_limit_and_the_excess_is_deducted():
    assert run((1, LATE, 20, P15)).deducted_minutes == 5
    assert run((1, EARLY, 130, P120)).deducted_minutes == 10


def test_p120_covers_an_early_departure_and_does_not_count():
    r = run((1, EARLY, 90, P120))
    assert r.deducted_minutes == 0 and r.counted_events == 0


def test_the_six_tolerated_lates_and_the_two_permissions_stack():
    """Mo 15:48:33, answer 2."""
    items = [(d, LATE, 4) for d in range(1, 7)] + [(7, LATE, 10, P15), (8, EARLY, 60, P120)]
    r = run(*items)
    assert r.counted_events == 7 and not r.cancelled and r.deducted_minutes == 0


# ---- the warning counter --------------------------------------------------------------------------------

def test_the_warning_needs_five_events_after_the_tolerance():
    four = [(1, LATE, 9), (2, LATE, 9), (3, EARLY, 10), (4, EARLY, 10)]
    assert run(*four).warning_events == 4 and not run(*four).warning
    five = four + [(5, LATE, 12, P15)]
    assert run(*five).warning_events == 5 and run(*five).warning


def test_the_warning_excludes_ignored_and_tolerated_events():
    items = [(1, LATE, 3), (2, EARLY, 6)] + [(d, LATE, 5) for d in range(3, 9)]
    r = run(*items)
    assert r.warning_events == 0 and not r.warning


def test_the_warning_never_moves_money():
    items = [(d, LATE, 9) for d in range(1, 6)]
    r = run(*items)
    assert r.warning and r.deducted_minutes == 45 and not r.cancelled


# ---- money ----------------------------------------------------------------------------------------------

def test_a_waived_event_costs_nothing_and_counts_toward_nothing():
    """Mo, 4 Dec 2026: a waived day is forgiven completely, superseding his earlier money-only answer."""
    r = evaluate_month([E(date(2026, 11, 1), LATE, 9, waived=True)], B, H)
    assert r.deducted_minutes == 0 and r.counted_events == 0 and r.warning_events == 0


def test_forgiving_fifteen_of_twenty_lates_leaves_the_five_he_kept():
    items = [E(date(2026, 11, day), LATE, 4, waived=day <= 15) for day in range(1, 21)]
    r = evaluate_month(items, B, H)
    assert r.counted_events == 5 and r.cancelled is False
    # five kept lates, all inside the tolerated band: the warning counts the charged events only, so it stays 0
    assert r.deducted_minutes == 0 and r.warning_events == 0


def test_a_month_of_only_waived_events_reads_zero_on_both_counters():
    items = [E(date(2026, 11, day), LATE, 12, waived=True) for day in range(1, 15)]
    items += [E(date(2026, 11, day), EARLY, 40, waived=True) for day in range(15, 20)]
    r = evaluate_month(items, B, H)
    assert (r.counted_events, r.warning_events, r.deducted_minutes, r.cancelled) == (0, 0, 0, False)


def test_waived_events_do_not_consume_the_six_tolerated_slots():
    waived = [E(date(2026, 11, day), LATE, 5, waived=True) for day in range(1, 7)]
    kept = [E(date(2026, 11, day), LATE, 5) for day in range(7, 13)]
    r = evaluate_month(waived + kept, B, H)
    assert r.counted_events == 6 and r.deducted_minutes == 0 and r.cancelled is False


def test_money_is_rounded_once_on_the_month_total():
    r = run(*[(d, LATE, 10) for d in range(1, 4)])
    per_day = sum(evaluate_month(ev((d, LATE, 10)), B, H).deduction for d in range(1, 4))
    assert r.deducted_minutes == 30
    assert r.deduction == Decimal("12.50")      # 30 minutes at 0.41666..., rounded once
    assert per_day == Decimal("12.51")          # the same minutes rounded three times: not what we do


def test_invalid_events_are_refused():
    with pytest.raises(ValueError):
        evaluate_month([E(date(2026, 11, 1), "other", 5)], B, H)
    with pytest.raises(ValueError):
        evaluate_month([E(date(2026, 11, 1), EARLY, 30, P15)], B, H)
    with pytest.raises(ValueError):
        evaluate_month([E(date(2026, 11, 1), LATE, 30, P15), E(date(2026, 11, 2), LATE, 30, P15)], B, H)


def test_the_cancel_never_reaches_early_departures():
    """Mo, 4 Dec 2026: lateness and early departure are two separate rule sets."""
    items = [(d, LATE, 4) for d in range(1, 10)]                 # nine counting lates: the month cancels
    r = run(*items)
    assert r.cancelled and r.deducted_minutes == 9 * 4           # lateness only
    covered_early = run(*items, (10, EARLY, 60, P120))
    assert covered_early.cancelled and covered_early.deducted_minutes == 9 * 4
    plain_early = run(*items, (10, EARLY, 30))
    assert plain_early.deducted_minutes == 9 * 4 + 30             # an uncovered one is deducted on its own rule


# ---- the cancel threshold for a month worked only partly (Mo, 4 Dec 2026) -------------------------------

def test_the_cancel_threshold_scales_with_the_days_worked():
    from app.lateness_rules import proportional_cancel_threshold as threshold
    assert threshold(31, 31) == 9          # a full month keeps 9
    assert threshold(30, 30) == 9
    assert threshold(16, 31) == 4          # floor(9 x 16 / 31) = floor(4.65)
    assert threshold(15, 31) == 4          # floor(4.35)
    assert threshold(15, 30) == 4          # floor(4.5)
    assert threshold(1, 31) == 1           # one day employed can never cancel on zero events
    assert threshold(0, 31) == 1           # no employed day at all takes the floor, not a full month's 9
    with pytest.raises(ValueError):
        threshold(-1, 31)
    with pytest.raises(ValueError):
        threshold(5, 0)


def test_the_tolerated_allowance_scales_with_the_days_worked():
    """Mo, 4 Dec 2026: the six tolerated lates scale with the threshold, by the same ceil rule."""
    from app.lateness_rules import month_lateness_limits
    assert month_lateness_limits(31, 31) == (9, 6)     # a full month keeps 9 and 6
    assert month_lateness_limits(30, 30) == (9, 6)
    assert month_lateness_limits(15, 31) == (4, 2)     # floor(4.35) and floor(2.90)
    assert month_lateness_limits(16, 31) == (4, 3)     # floor(4.65) and floor(3.10)
    assert month_lateness_limits(1, 31) == (1, 1)      # the floor of 1 on both
    assert month_lateness_limits(0, 31) == (1, 1)      # a month with no employed day cannot carry an event
    with pytest.raises(ValueError):
        month_lateness_limits(5, 0)
    with pytest.raises(ValueError):
        month_lateness_limits(-1, 31)


def test_a_tolerated_allowance_below_one_is_refused():
    with pytest.raises(ValueError):
        evaluate_month(ev((1, LATE, 5)), B, H, tolerated_limit=0)


def test_the_scaled_allowance_is_what_a_partial_month_uses():
    """Fifteen of 31 days: allowance 2 and threshold 4, so the month is judged on the same rate per day."""
    five = [(d, LATE, 5) for d in range(1, 6)]
    three = five[:3]
    # Three lates: two inside the allowance, the third deducted at once, and the counter stays under 4.
    r3 = evaluate_month(ev(*three), B, H, cancel_at=4, tolerated_limit=2)
    assert r3.cancelled is False and r3.deducted_minutes == 5 and r3.counted_events == 3
    # Four lates: two tolerated plus two past the allowance all count, which reaches the threshold of 4.
    r4 = evaluate_month(ev(*five[:4]), B, H, cancel_at=4, tolerated_limit=2)
    assert r4.cancelled is True and r4.deducted_minutes == 20
    # A full month at a lower rate per day (8 lates in 31 days is 0.258, the half month's 4 is 0.267) does
    # not cancel, which is the whole point of rounding both figures down.
    r8 = evaluate_month(ev(*[(d, LATE, 5) for d in range(1, 9)]), B, H, cancel_at=9, tolerated_limit=6)
    assert r8.cancelled is False and r8.deducted_minutes == 10


def test_the_floor_rule_never_exceeds_the_full_month_rate_above_the_rounding_floor():
    """Proves the rounding-down rule is never harsher per worked day, except where the floor of 1 takes over.

    Above the floor both figures sit at or below the full month's events per worked day (9/31 and 6/31), which
    is what the scaling is for. Below it - 1 to 3 employed days for the cancel and 1 to 5 for the allowance -
    floor(...) is 0 and the minimum of 1 sits above the strict proportion (0.87 for 3 days in a 31-day month),
    so those very short months are deliberately a little harsher. That is accepted and pinned here, not hidden.
    """
    from fractions import Fraction
    from app.lateness_rules import month_lateness_limits
    full_cancel, full_tolerated = month_lateness_limits(31, 31)
    for days in range(1, 32):
        cancel_at, tolerated = month_lateness_limits(days, 31)
        if 9 * days // 31 >= 1:
            assert Fraction(cancel_at, days) <= Fraction(full_cancel, 31)
        else:
            assert cancel_at == 1
        if 6 * days // 31 >= 1:
            assert Fraction(tolerated, days) <= Fraction(full_tolerated, 31)
        else:
            assert tolerated == 1
    assert month_lateness_limits(31, 31) == (9, 6)
    assert month_lateness_limits(15, 31) == (4, 2)
    assert month_lateness_limits(1, 31) == (1, 1)

def test_a_partial_month_cancels_at_the_scaled_threshold_not_at_nine():
    items = [(d, LATE, 5) for d in range(1, 6)]      # five counted 5-minute lates
    assert evaluate_month(ev(*items), B, H, cancel_at=5).cancelled
    assert evaluate_month(ev(*items[:4]), B, H, cancel_at=5).cancelled is False


def test_the_scaled_cancel_deducts_every_lateness_exception_like_a_full_month():
    items = [(d, LATE, 5) for d in range(1, 6)]
    r = evaluate_month(ev(*items), B, H, cancel_at=5)
    assert r.counted_events == 5 and r.deducted_minutes == 25


def test_a_zero_or_negative_threshold_is_refused():
    with pytest.raises(ValueError):
        evaluate_month(ev((1, LATE, 5)), B, H, cancel_at=0)
