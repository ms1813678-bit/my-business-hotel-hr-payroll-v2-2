"""Three-source day comparator (U8). Pure: no DB, no clock, no I/O. Contract: app/threeway_types.py.

Never picks a winner. Each source that speaks gives a claim; every difference between any two claims is one Issue.
Rules fixed here (see docs/THREEWAY_CONTRACTS.md and the U8 report):
- Management (context.has_schedule False): the schedule never speaks, even if a fact is passed in.
- A source that is None, or carries no claim, does not speak and is never listed in sources_present.
- Fingerprint absent means "no punches", unless some other source says the person worked (or nobody spoke):
  then fingerprint must speak and the day goes to review as source_missing.
- Schedule absent while context.has_schedule is True: source_missing. Department absent: silent.
- Shift window: first punch minute within [shift_start - match_before, shift_start + match_after]. Seconds ignored.
  Same arithmetic as app/shift_matching.py (inclusive, wrapped). A missing margin is "not matched", as there.
  The caller supplies match_before/match_after already trimmed by the neighbouring shift starts, the way
  app.shift_matching.effective_bounds trims them, so one punch never belongs to two different shifts.
- A schedule OFF or leave name is a LEAVE day; the leave type comes from the department file (Mo, 4 Dec 2026 19:26).
  So a schedule leave against a department leave code is not a difference, whatever the two words are. The unpaid-absence
  code U is not a leave type: a schedule leave against U stays schedule_department_leave_differs.
"""
from __future__ import annotations

from datetime import datetime, time

from app.threeway_types import ISSUE_CODES, SOURCES, DayContext, DayFacts, Issue, Verdict

_WORK = "work"
_ABSENT = "absent"
# The department file's unpaid-absence code. Every other department code names a leave type, and the type is the
# department file's to say, so it never differs from a schedule leave (Mo, 4 Dec 2026 19:26).
_UNPAID_ABSENCE = "U"


def _hhmm(t: datetime | time | None) -> str:
    return "?" if t is None else f"{t.hour:02d}:{t.minute:02d}"


def _norm(code: str | None) -> str:
    return (code or "").strip().upper()


def _has_punches(fp: DayFacts) -> bool:
    return fp.punch_count > 0 or fp.clock_in is not None or fp.clock_out is not None


def _schedule_claim(s: DayFacts) -> tuple[str, str] | None:
    """(kind, short value) or None when the schedule entry says nothing."""
    if s.is_off:
        return _ABSENT, "OFF"
    if _norm(s.leave_code):
        return _ABSENT, _norm(s.leave_code)
    if s.shift_start is not None:
        return _WORK, _hhmm(s.shift_start)
    return None


def _department_claim(d: DayFacts) -> tuple[str, str] | None:
    code = _norm(d.leave_code)
    if code == "P" or (not code and d.present is True):
        return _WORK, "P"
    if code:
        return _ABSENT, code
    if d.present is False:
        return _ABSENT, "A"
    return None


def compare_day(context: DayContext, fingerprint: DayFacts | None, schedule: DayFacts | None,
                department: DayFacts | None) -> Verdict:
    fp = fingerprint
    sched_claim = _schedule_claim(schedule) if (context.has_schedule and schedule is not None) else None
    dept_claim = _department_claim(department) if department is not None else None
    sched_speaks = sched_claim is not None
    dept_speaks = dept_claim is not None
    fp_speaks = fp is not None
    punched = fp_speaks and _has_punches(fp)

    present = tuple(s for s, ok in zip(SOURCES, (fp_speaks, sched_speaks, dept_speaks)) if ok)
    found: dict[str, Issue] = {}

    def add(code: str, **diff: str) -> None:
        srcs = tuple(s for s in SOURCES if s in diff)
        found[code] = Issue(code=code, sources=srcs, difference=diff) if code not in found else found[code]

    fp_val = ""
    if punched:
        fp_val = f"{_hhmm(fp.clock_in)}-{_hhmm(fp.clock_out)}"

    # fingerprint vs schedule
    if sched_speaks and fp_speaks:
        kind, val = sched_claim
        if kind == _ABSENT and punched:
            add("schedule_off_or_leave_but_punched", schedule=val, fingerprint=fp_val)
        if kind == _WORK and not punched:
            add("schedule_shift_no_punches", schedule=val, fingerprint="none")
        if kind == _WORK and punched and fp.clock_in is not None and schedule.shift_start is not None:
            # Same arithmetic as app/shift_matching.py: minute of day, signed delta wrapped to +-12h, inclusive bounds.
            delta = ((fp.clock_in.hour * 60 + fp.clock_in.minute) - (schedule.shift_start.hour * 60 + schedule.shift_start.minute)
                     + 720) % 1440 - 720
            before, after = context.match_before_minutes, context.match_after_minutes
            if before is None or after is None or not (-before <= delta <= after):
                add("shift_start_outside_window", schedule=val, fingerprint=_hhmm(fp.clock_in))

    # A recorded official holiday is a rest day in its own right: the date is known, so a punch on it opens the same
    # review the schedule's OFF opens. When the schedule already calls the day off or a leave, that issue is the one
    # item and this one is not added - one day, one item (Main, 11 Dec 2026).
    if context.official_holiday and punched and not (sched_speaks and sched_claim[0] == _ABSENT):
        add("official_holiday_but_punched", fingerprint=fp_val)

    # fingerprint vs department
    if dept_speaks and fp_speaks:
        kind, val = dept_claim
        if kind == _ABSENT and punched:
            add("department_leave_but_punched", department=val, fingerprint=fp_val)
        if kind == _WORK and not punched:
            add("department_present_no_punches", department=val, fingerprint="none")

    # schedule vs department
    if sched_speaks and dept_speaks:
        sk, sv = sched_claim
        dk, dv = dept_claim
        if sk != dk:
            add("schedule_department_presence_differs", schedule=sv, department=dv)
        elif sk == _ABSENT and sv != dv and _UNPAID_ABSENCE in (sv, dv):
            # Both name a leave: the department file decides the type, so only unpaid absence is a real difference.
            add("schedule_department_leave_differs", schedule=sv, department=dv)

    # fingerprint endpoints
    if punched and (fp.clock_in is None or fp.clock_out is None or fp.clock_in == fp.clock_out):
        add("fingerprint_incomplete_endpoints", fingerprint=fp_val)

    # missing sources
    work_claimed = any(c is not None and c[0] == _WORK for c in (sched_claim, dept_claim))
    missing: list[str] = []
    if not fp_speaks and (work_claimed or not (sched_speaks or dept_speaks)):
        missing.append("fingerprint")
    if context.has_schedule and schedule is None:
        missing.append("schedule")
    if missing:
        found["source_missing"] = Issue(code="source_missing", sources=tuple(missing), difference={})

    issues = tuple(found[c] for c in ISSUE_CODES if c in found)
    return Verdict(employee_id=context.employee_id, work_date=context.work_date,
                   status="review" if issues else "auto", issues=issues, sources_present=present)
