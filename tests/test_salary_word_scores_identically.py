"""The salary word Mo approved (الراتب) scores exactly like the المرتب forms the
phrase lists carry: same intent, same score, no threshold moved. Synthetic, no DB, no model."""
import pytest

from app.ai_intent_router import _map_salary_spellings, decide, normalize, scores

PAIRS = [
    ("صافي الراتب", "صافي المرتب"),
    ("كشف الرواتب", "كشف المرتبات"),
    ("راتبه كام", "مرتبه كام"),
    ("راتب الموظف الشهر ده", "مرتب الموظف الشهر ده"),
    ("هل الرواتب جاهزة للاعتماد", "هل المرتبات جاهزة للاعتماد"),
    ("كم راتب الموظف", "كم مرتب الموظف"),
    ("تقرير الرواتب", "تقرير المرتبات"),
]


@pytest.mark.parametrize("approved,legacy", PAIRS)
def test_approved_salary_word_scores_like_the_legacy_form(approved, legacy):
    # The query is mapped onto the phrase lists' own spelling before anything is scored,
    # so the two phrasings reach the same intent and the same score.
    assert normalize(_map_salary_spellings(approved)) == normalize(legacy)
    assert decide(approved) == decide(legacy)
    assert scores(approved) == scores(legacy)


def test_the_map_does_not_touch_the_linked_word():
    # المرتبط (linked) is a different word and must survive the mapping.
    assert "المرتبط" in _map_salary_spellings("السجل المرتبط")
