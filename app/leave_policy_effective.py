"""Pure rule for WHEN a leave tier change applies (owner rule, no engine wiring here).

Mo, WhatsApp 28 Nov 2026 18:32:42, answering "how is the past treated when tiers change": "2- تسري من العام 2027
و 2026 كما هي" (it applies from 2027; 2026 stays as it is). His 18:26 question offered "1) the new tier from now on only,
old balances as they are" (the assistant's recommendation) or "2) recompute past months"; he chose 2027 onward and left 2026 alone.

Settled by Mo, WhatsApp 29 Nov 2026 (his own replies to the four tier questions):
* a tier change takes effect on 1 January of its year, never mid-year (1:23:31, "توصيتك" = from 1 January only; the 1:22:48 "توصيتك" answered the advance-cap exception question, not this one);
* only system_admin edits tiers (1:24:47, "مدير النظام") - SUPERSEDED by Mo's parity rule (approved 3 Dec 2026 22:58:13, relayed by Main):
  whoever can open a screen can save on it. The policy editor opens under require_staff_write (system_admin and finance) and
  its save reaches leave_write_guard (app/leave_policy_store.py persist_policy_version), which accepts system_admin and
  finance, so finance saves tier policies exactly like HR. Mo's 29 Nov answer named who edited then; it does not narrow
  the later parity rule;
* when two saved versions name the same effective year, the last saved wins (1:25:36, "اخر واحد");
* the earliest effective year was 2027 (28 Nov 18:32:42, above). SUPERSEDED by Mo, WhatsApp 30 Nov 2026 12:08:51 AM "2026 كمان", his reply to the 12:08:31 question (30-day tier from 2027 only, or on 2026 too): the earliest effective year is now 2026.
  Assumption (writer, not Mo's words): balances are entered retroactively and no closed-history recalculation exists, so nothing past is recomputed; the default year for a switch change is now 2026 (writer default).
Closed months and posted balances are never touched; this module only chooses which policy a given leave year uses.
"""
from dataclasses import dataclass

from app.leave_policy_preview import LeavePolicy

EARLIEST_EFFECTIVE_YEAR = 2026
LATEST_EFFECTIVE_YEAR = 2100


def validate_effective_year(value):
    """None (no effective year) or an int from 2026 to 2100. Booleans, strings and floats are refused."""
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError('Effective year must be a whole year.')
    if value < EARLIEST_EFFECTIVE_YEAR:
        raise ValueError('Tier changes apply from 2026; earlier years stay as they are.')
    if value > LATEST_EFFECTIVE_YEAR:
        raise ValueError('Effective year is out of range.')
    return value


def tier_flags(policy):
    if type(policy) is not LeavePolicy:
        raise TypeError('Explicit complete leave policy required.')
    return (policy.tier30_by_insurance_years, policy.tier30_by_age_50)


def tiers_changed(before, after):
    return tier_flags(before) != tier_flags(after)


def required_effective_year(before, after, requested):
    """A change of the 30-day tier switches needs an effective year (2026 default, WRITER DEFAULT); any other edit must not carry one."""
    if tiers_changed(before, after):
        return validate_effective_year(EARLIEST_EFFECTIVE_YEAR if requested is None else requested)
    if requested is not None:
        raise ValueError('An effective year applies only when the tier switches change.')
    return None


@dataclass(frozen=True)
class ScheduledPolicy:
    effective_from_year: int
    policy: LeavePolicy

    def __post_init__(self):
        validate_effective_year(self.effective_from_year)
        if self.effective_from_year is None or type(self.policy) is not LeavePolicy:
            raise ValueError('Scheduled policy needs a year and a complete policy.')


def policy_for_year(leave_year, schedule, baseline):
    """The policy a leave year uses: the scheduled version with the greatest effective year <= leave_year, else the baseline.

    Years before 2026 always get the baseline, whatever the schedule holds. Duplicate effective years are refused here
    (the loader keeps the latest saved one per year)."""
    if isinstance(leave_year, bool) or not isinstance(leave_year, int) or leave_year < 1900 or leave_year > 3000:
        raise ValueError('Explicit leave year required.')
    if type(baseline) is not LeavePolicy:
        raise TypeError('Explicit baseline policy required.')
    schedule = tuple(schedule)
    years = [item.effective_from_year for item in schedule if type(item) is ScheduledPolicy]
    if len(years) != len(schedule) or len(set(years)) != len(years):
        raise ValueError('Schedule must hold distinct scheduled policies.')
    eligible = [item for item in schedule if item.effective_from_year <= leave_year]
    if not eligible:
        return baseline
    return max(eligible, key=lambda item: item.effective_from_year).policy
