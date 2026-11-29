"""EN leave-balance answers: "1 day" (also 1.0) but "2 days", "0 days", "1.5 days"; ar/zh unchanged."""
from decimal import Decimal

import pytest

from app.ai_hr_queries import format_leave_balance


def _rep(days):
    return {"employees": [{"code": "MY-0001", "name": "N", "balances": [
        {"leave_type_ar": "سنوية", "leave_type_en": "Annual", "leave_type_zh": "年假", "days": days}]}]}


@pytest.mark.parametrize("days,expect", [(1, "1 day"), ("1.0", "1.0 day"), (Decimal("1.00"), "1.00 day"),
                                         (2, "2 days"), ("0.5", "0.5 days"), ("0", "0 days"), ("1.5", "1.5 days"), ("x", "x days")])
def test_english_singular_only_for_exactly_one(days, expect):
    out = format_leave_balance(_rep(days), "en")
    line = [l for l in out.splitlines() if "Annual" in l][0]
    assert line.endswith(expect), line
    assert "1 days" not in out and "1.0 days" not in out and "1.00 days" not in out


def test_arabic_and_chinese_unchanged():
    assert format_leave_balance(_rep(1), "ar").count("1 يوم") == 1
    assert "1 天" in format_leave_balance(_rep(1), "zh")
