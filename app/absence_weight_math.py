"""A weight-2 absence day counts as 2 unpaid days in leave accrual (Mo, 2 Dec 2026, 10:17 relay).

The register stays one U per day. The extra day is added only to the unpaid count that feeds accrual; coverage checks
(present + coded days = employed days) keep using the register codes. No weight rows means no change anywhere.
"""


def extra_unpaid(heavy_dates, unpaid_dates) -> int:
    """Extra unpaid days: weighted dates that are also recorded unpaid (U) days inside the counted dates."""
    return len(set(heavy_dates) & set(unpaid_dates))
