"""Read-time 'matches department file' marks for the HR daily review (item 3أ, option 2).

Mo decided on 2026-11-28 (WhatsApp reply "2" at 20:43:53, relayed by Main):
a day matched between the department Excel and the fingerprint file gets a
"matches department file" mark with the comparison reference on the HR daily
review screen. No hours are registered, payroll is untouched, and HR still
approves each day itself. Option 3 (prepared registration) stays deferred.

The mark is derived at read time from stored department/fingerprint comparison
preparations. Nothing is written to any attendance table. A day counts as
matched under the same rule the approved comparison-screen label uses
(department code P with at least one readable calendar-date punch and no
unreadable-evidence override, state 'presence_needs_shift_direction_review').
The newest stored comparison that covers a day decides whether it is marked.
"""

import json
from datetime import date, datetime, time, timedelta, timezone

from sqlalchemy import select

from app.models import DepartmentFingerprintPreparation

MATCHED_STATE = 'presence_needs_shift_direction_review'


def matched_day_marks(db, keys, *, since=None):
    """Return {(employee_id, work_date): mark} for the requested days.

    Every stored comparison that can cover a requested day is considered, however
    old: the lookup is bounded by the requested days themselves, not by a fixed
    number of newest comparisons. A comparison of a day is always written on or
    after that day (in Cairo time), so the day before `since` (the earliest requested
    work_date by default), at 00:00 UTC, is a sound lower bound on created_at: a
    comparison saved 00:00-03:00 Cairo is still the previous day in UTC. Older days
    keep their marks.

    mark carries comparison_id, reference (first 12 hex of the comparison's
    review_sha256) and compared_at. A day is resolved by the newest stored
    comparison that covers it: when that comparison does not show the day as
    matched, the day gets no mark, even if an older comparison matched it.
    Malformed rows are skipped so the HR review page never breaks on them.
    """
    requested = {(int(employee_id), work_date) for employee_id, work_date in keys}
    marks = {}
    if not requested:
        return marks
    if since is None:
        since = min(work_date for _, work_date in requested)
    # A comparison of a day can be saved just after Cairo midnight, which is still the previous day in UTC, so the
    # lower bound is the start of the day before: a same-day comparison saved 00:00-03:00 Cairo must not be excluded.
    cutoff = datetime.combine(since - timedelta(days=1), time.min, tzinfo=timezone.utc)
    resolved = set()
    rows = db.execute(
        select(DepartmentFingerprintPreparation.id,
               DepartmentFingerprintPreparation.review_json,
               DepartmentFingerprintPreparation.review_sha256,
               DepartmentFingerprintPreparation.created_at)
        .where(DepartmentFingerprintPreparation.created_at >= cutoff)
        .order_by(DepartmentFingerprintPreparation.created_at.desc(),
                  DepartmentFingerprintPreparation.id.desc())
    ).all()
    for preparation_id, review_json, review_sha256, created_at in rows:
        if created_at is not None and created_at < cutoff:
            continue  # cannot cover a requested day; a row this workflow did not write
        try:
            evidence = json.loads(review_json)
        except ValueError:
            continue  # a row this workflow did not write; never break HR review
        days = evidence.get('days') if isinstance(evidence, dict) else None
        if not isinstance(days, list):
            continue
        for entry in days:
            if not isinstance(entry, dict):
                continue
            employee_id = entry.get('employee_id')
            raw_date = entry.get('date')
            if type(employee_id) is not int or type(raw_date) is not str:
                continue
            try:
                work_date = date.fromisoformat(raw_date)
            except ValueError:
                continue
            key = (employee_id, work_date)
            if key not in requested or key in resolved:
                continue
            resolved.add(key)
            if entry.get('state') == MATCHED_STATE:
                marks[key] = {'comparison_id': preparation_id,
                              'reference': review_sha256[:12],
                              'compared_at': created_at}
        if len(resolved) == len(requested):
            break
    return marks
