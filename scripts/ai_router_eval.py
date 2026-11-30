"""Measure the question router on the DEV and TEST phrase sets (no database, no model, no network).

    python -m scripts.ai_router_eval

Pipeline measured = what the app does for a read question: first the existing keyword check
(``ai_hr_queries``), and only if it does not recognise the question, the router (``ai_intent_router``).
Prints per set: how each phrase ended, memory and time. Synthetic phrases written by the developer.
"""
from __future__ import annotations

import sys
import time
from collections import Counter
from pathlib import Path

try:  # POSIX only; Windows has no `resource` module
    import resource
except ImportError:
    resource = None

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tests"))

from ai_router_phrases import DEV, TEST  # noqa: E402

from app import ai_hr_queries as H  # noqa: E402
from app import ai_intent_router as R  # noqa: E402


def keyword_intent(q: str) -> str:
    """Which report the existing keyword dispatch would pick ("" = it does not recognise the question)."""
    if H._is_weekly_summary(q):
        return "weekly"
    if H._usage_guide_topic(q) is not None:
        return "howto"
    for name, fn in (("count", H.is_employee_count_request), ("employee", H.is_employee_query_request),
                     ("prepay", H.is_pre_payroll_review_request), ("payroll", H.is_payroll_query_request),
                     ("attendance", H.is_attendance_analysis_request), ("leave", H.is_leave_balance_request),
                     ("advance", H.is_advance_query_request), ("sanction", H.is_staff_action_query_request)):
        if fn(q):
            return name
    return ""


def classify(q: str, gold: str) -> str:
    k = keyword_intent(q)
    if k:
        return "keyword_right" if k == gold else "keyword_wrong"
    d = R.decide(q)
    if d.kind == "run":
        return "router_run_right" if d.intent == gold else "router_run_WRONG"
    if d.kind == "suggest":
        if gold in ("none", "howto"):
            return "router_suggest_on_non_report"
        return "router_suggest_has_gold" if gold in [c for c, _ in d.candidates] else "router_suggest_misses_gold"
    return "to_model_right" if gold in ("none", "howto") else "to_model_missed_report"


def report(name: str, items) -> Counter:
    c = Counter(classify(q, g) for q, g in items)
    print(f"\n== {name}: {len(items)} phrases ({sum(1 for _, g in items if g not in ('none', 'howto'))} report questions)")
    for k in sorted(c):
        print(f"  {k:32s} {c[k]}")
    return c


def main() -> int:
    t0 = time.perf_counter()
    R.decide("warm up")
    warm = time.perf_counter() - t0
    for name, items in (("DEV (used to pick thresholds)", DEV), ("TEST (never used to tune)", TEST)):
        report(name, items)
    t0 = time.perf_counter()
    for q, _ in TEST * 5:
        R.decide(q)
    per = (time.perf_counter() - t0) / (len(TEST) * 5) * 1000
    rss = (f"{resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024} MB (includes the whole app import)"
           if resource is not None else "unavailable on this platform")
    print(f"\nfirst-call build {warm * 1000:.1f} ms; {per:.3f} ms per question; peak process RSS {rss}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
