"""The policy a preview uses for one leave year: the owner baseline until a scheduled tier version exists.

Years before 2026 never read the schedule (2026 may be scheduled since Mo's 30 Nov 12:08:51 AM answer). Read-only; writes nothing."""
from dataclasses import asdict, replace
from hashlib import sha256

from app.leave_policy_effective import EARLIEST_EFFECTIVE_YEAR, policy_for_year
from app.leave_policy_store import OWNER_DEFAULT_POLICY, canonical_policy, load_policy_schedule


class YearPolicies:
    def __init__(self, db, request, admin):
        self._db = db
        self._identity = dict(actor_id=admin.id, session_id=request.session.get('admin_session_id'),
            session_version=request.session.get('admin_session_version'), expected_epoch=request.state.restore_epoch)
        self._schedule = None

    def for_year(self, leave_year):
        if leave_year < EARLIEST_EFFECTIVE_YEAR:
            return OWNER_DEFAULT_POLICY
        if self._schedule is None:
            self._schedule = load_policy_schedule(self._db, **self._identity)
        return policy_for_year(leave_year, self._schedule, OWNER_DEFAULT_POLICY)


def earning_tier_policy(db, *, leave_year, opening_policy, **identity):
    """Real earning: only the two tier switches may come from the schedule; every other flag stays the confirmed opening's.

    Returns (policy used for tiers, overlay or None). Before 2026, or with no scheduled version for the year, this returns the
    opening's own policy object and None, so tiers, binding and digest are exactly what they were before scheduling existed."""
    if leave_year < EARLIEST_EFFECTIVE_YEAR:
        return opening_policy, None
    schedule = load_policy_schedule(db, **identity)
    eligible = [item for item in schedule if item.effective_from_year <= leave_year]
    if not eligible:
        return opening_policy, None
    chosen = max(eligible, key=lambda item: item.effective_from_year)
    used = replace(opening_policy, tier30_by_insurance_years=chosen.policy.tier30_by_insurance_years,
        tier30_by_age_50=chosen.policy.tier30_by_age_50)
    ignored = sorted(k for k, v in asdict(chosen.policy).items()
        if k not in ('tier30_by_insurance_years', 'tier30_by_age_50') and v != asdict(opening_policy)[k])
    return used, {'effective_from_year': chosen.effective_from_year,
        'policy_sha256': sha256(canonical_policy(chosen.policy).encode()).hexdigest(), 'ignored_non_tier_fields': ignored}
