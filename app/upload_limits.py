"""A byte limit as a page states it, read from the constant the code compares with, never typed by hand.

A number written into a sentence goes stale the day the limit changes, and a wrong number in a refusal is worse than no
number at all (Main, 11 Dec 2026). Every screen that accepts an upload prints its own limit, from its own constant.

The line is three parts, not one string: the label and the unit are fixed Arabic the translation layer knows, and the
number is interpolated. A single assembled sentence would reach an English page as Arabic, because the page is
translated after it is rendered (found by tests/test_attendance_punch_review_routes.py, 11 Dec 2026).
"""
from __future__ import annotations

from decimal import Decimal

LIMIT_LABEL = "الحد الأقصى لحجم الملف:"
LIMIT_UNIT = "ميجابايت."


def megabytes_text(size_bytes: int) -> str:
    """A byte limit as whole megabytes when it is whole (5, not 5.0), else one decimal."""
    megabytes = Decimal(size_bytes) / Decimal(1024 * 1024)
    return str(int(megabytes)) if megabytes == megabytes.to_integral_value() else f"{megabytes:.1f}"


def upload_limit_parts(size_bytes: int) -> dict[str, str]:
    """The three parts a template prints next to its upload button: a known label, the number, a known unit."""
    return {"label": LIMIT_LABEL, "megabytes": megabytes_text(size_bytes), "unit": LIMIT_UNIT}
