"""The outstanding-balance label uses the same word for advance (预支) as the form title."""
from pathlib import Path


def test_balance_label_uses_the_advance_word_of_the_title():
    source = Path("app/forms_advance.py").read_text(encoding="utf-8")
    assert "预支工资申请表" in source and "未还预支余额" in source and "未还借款" not in source
