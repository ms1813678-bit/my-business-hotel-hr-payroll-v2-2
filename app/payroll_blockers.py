"""Refusals a payroll page must show with their own reason code and their own parameters.

A bare ValueError reaches the route, matches none of the generic patterns, and the page then tells HR the wrong
thing: a mid-month daily-hours change was reported as "attendance not approved or the month already exists", and an
absence figure the month cannot hold was reported the same way (reviewer3 findings PAYROLL-2 and PAYROLL-4, 7 Dec
2026). Each refusal here carries a code and the facts the sentence needs, and the route forwards them untouched.
"""
from __future__ import annotations

from urllib.parse import urlencode


class PayrollBlocked(ValueError):
    """A refusal with its own reason code and the parameters its sentence prints."""

    code = "blocked"

    def __init__(self, message: str = "", **params: object) -> None:
        self.params = {key: value for key, value in params.items() if value is not None}
        super().__init__(message or self.code)

    def query(self) -> str:
        """The redirect query: the reason code plus the facts the page prints."""
        return urlencode({"error": self.code, **{key: str(value) for key, value in self.params.items()}})


class MidMonthHoursChange(PayrollBlocked):
    """Daily hours changed inside the month, which no recorded HR policy covers."""

    code = "midmonth_hours"


class AbsenceDaysOverLimit(PayrollBlocked):
    """Absence days larger than the month has days, which the recompute would refuse later and less clearly."""

    code = "absence_over_limit"
