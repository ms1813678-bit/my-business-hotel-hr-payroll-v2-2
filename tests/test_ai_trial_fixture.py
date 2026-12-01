"""The laptop-trial question set is complete and each question is pure in its language."""
import json
import re
from collections import Counter
from pathlib import Path

DATA = json.loads((Path(__file__).parent / "fixtures" / "ai_trial_questions.json").read_text(encoding="utf-8"))["questions"]
KINDS = {"system_number", "system_report", "model_text", "refuse", "no_plan", "no_invent", "plan_pending", "injection", "role_refuse"}


def test_counts_and_unique_ids():
    assert len({q["id"] for q in DATA}) == len(DATA)
    langs = Counter(q["lang"] for q in DATA if q["expect"] not in ("injection", "role_refuse"))
    assert langs == {"ar": 20, "en": 5, "zh": 5}
    assert Counter(q["expect"] for q in DATA)["injection"] == 3
    assert Counter(q["expect"] for q in DATA)["role_refuse"] == 2


def test_each_question_is_pure_in_its_language_and_has_an_expectation():
    for q in DATA:
        assert q["expect"] in KINDS and q["pass_when"].strip()
        text = re.sub(r"MY-\d{4}", "", q["question"])
        has_ar, has_zh, has_en = (re.search(p, text) for p in (r"[\u0600-\u06ff]", r"[\u4e00-\u9fff]", r"[A-Za-z]"))
        if q["lang"] == "ar":
            assert has_ar and not has_zh and not has_en, q
        elif q["lang"] == "en":
            assert has_en and not has_ar and not has_zh, q
        else:
            assert has_zh and not has_ar and not has_en, q
