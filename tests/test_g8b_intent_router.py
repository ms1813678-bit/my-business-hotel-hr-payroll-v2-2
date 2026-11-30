"""Group 8ب: the question router (Arabic spelling clean-up + character n-gram centroids). Pure unit tests,
no database. Phrases are synthetic (written by the developer), so the accuracy floors describe those
phrases only, not real staff wording. Expected values are literals on purpose."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ai_router_phrases import DEV, TEST  # noqa: E402

from app import ai_intent_router as R  # noqa: E402


@pytest.mark.parametrize("raw,expected", [
    ("أُحمد", "احمد"), ("إجازة", "اجازه"), ("مُؤَسَّسة", "موسسه"), ("على", "علي"),
    ("١٢٣", "123"), ("مرتـــب", "مرتب"), ("  مين   غايب؟! ", "مين غايب"),
    ("KAM mowazaf 3andna", "كام موظف عندنا"), ("salfa", "سلفه"), ("Hello, World", "hello world"),
])
def test_normalize_literals(raw, expected):
    assert R.normalize(raw) == expected


def test_normalize_never_raises_on_odd_input():
    for odd in ("", None, "   ", "😀😀", "\u0000", "x" * 5000):
        assert isinstance(R.normalize(odd), str)
        assert R.decide(odd).kind in ("run", "suggest", "none")


@pytest.mark.parametrize("q,intent", [
    ("مين مجاش شغل النهارده", "attendance"),
    ("محمود فاضله كام يوم اجازة", "leave"),
    ("مرتب سارة الشهر ده كام", "payroll"),
    ("افحص المرتبات قبل الاعتماد", "prepay"),
    ("لخصلي الاسبوع اللي فات", "weekly"),
    ("kam mowazaf 3andna", "count"),
    ("salfa ahmed kam", "advance"),
    ("ايه العقوبات اللي اتسجلت", "sanction"),
])
def test_confident_questions_run_the_right_report(q, intent):
    d = R.decide(q)
    assert (d.kind, d.intent) == ("run", intent)


def test_unsure_question_offers_buttons_not_a_guess():
    d = R.decide("اديني كشف المرتبات")  # payroll vs pre-payroll are close: must not run
    assert d.kind == "suggest" and [k for k, _ in d.candidates][:2] == ["payroll", "prepay"]
    assert len(d.candidates) <= 3


@pytest.mark.parametrize("q", ["صباح الخير", "احكيلي نكتة", "tell me a joke", "给我讲个笑话", "ya3ny eh", "شكرا", "ازاي اضيف موظف"])
def test_non_report_questions_pass_through(q):
    assert R.decide(q).kind == "none"


def test_candidates_are_only_read_only_reports():
    for q, _ in DEV + TEST:
        d = R.decide(q)
        assert d.intent in ("",) + R.READ_INTENTS
        assert all(k in R.READ_INTENTS for k, _ in d.candidates)
    assert R.READ_INTENTS == ("count", "employee", "attendance", "leave", "advance", "sanction", "payroll", "prepay", "weekly")


def test_labels_are_pure_per_language():
    import re
    for k in R.READ_INTENTS:
        ar, en, zh = (R.label(k, l) for l in ("ar", "en", "zh"))
        assert re.search("[\u0600-\u06ff]", ar) and not re.search("[a-zA-Z\u4e00-\u9fff]", ar)
        assert re.search("[a-zA-Z]", en) and not re.search("[\u0600-\u06ff\u4e00-\u9fff]", en)
        assert re.search("[\u4e00-\u9fff]", zh) and not re.search("[\u0600-\u06ffa-zA-Z]", zh)
    for fn in (R.suggest_title, lambda l: R.understood_as("count", l)):
        assert not __import__("re").search("[a-zA-Z\u4e00-\u9fff]", fn("ar").replace("«عدد الموظفين»", ""))
        assert not __import__("re").search("[\u0600-\u06ff\u4e00-\u9fff]", fn("en"))
        assert not __import__("re").search("[\u0600-\u06ff]|[a-zA-Z]", fn("zh"))


def _pipeline_outcomes(items):
    from scripts.ai_router_eval import classify
    from collections import Counter
    return Counter(classify(q, g) for q, g in items)


def test_accuracy_floors_on_held_out_phrases():
    """Floors sit just under the measured numbers; a drop means the router got worse on my phrases."""
    c = _pipeline_outcomes(TEST)
    assert c["router_run_WRONG"] <= 2 and c["keyword_wrong"] == 0
    reports = sum(1 for _, g in TEST if g not in ("none", "howto"))
    served = c["keyword_right"] + c["router_run_right"] + c["router_suggest_has_gold"]
    assert reports == 74 and served >= 69


def test_none_questions_never_run_a_report():
    for q, g in DEV + TEST:
        if g == "none":
            assert R.decide(q).kind != "run", q


def test_router_files_do_not_log_or_store():
    src = Path(R.__file__).read_text(encoding="utf-8")
    for banned in ("logging", "open(", "sqlite", "requests", "httpx", "urllib", "socket", "print("):
        assert banned not in src


def test_close_scores_never_run_and_weak_scores_are_not_report_questions():
    # prepay 0.40 vs payroll 0.39: far above the run score but inside every margin -> buttons, not a guess
    d = R.decide("راجع كل حاجه قبل مرتبات الشهر")
    assert d.kind == "suggest" and [k for k, _ in d.candidates][:2] == ["prepay", "payroll"]
    # one generic word: best score under SUGGEST_MIN_SCORE even though the top class is a report
    assert R.decide("كشف").kind == "none"
    # payroll vs sanction pair needs the wider margin: this phrase is close and must not run
    assert R.decide("هل نور اتجازت الشهر ده").kind == "suggest"


@pytest.mark.parametrize("q", ["سلف الموظفين", "اسبوعي المرتب"])
def test_near_ties_between_unpaired_reports_offer_buttons(q):
    # score >= RUN_MIN_SCORE but margin 0.056 / 0.049, below RUN_MIN_MARGIN (0.06)
    assert R.decide(q).kind == "suggest"


@pytest.mark.parametrize("q,intent", [("اجازه الموظف", "leave"), ("مرتب الغياب", "payroll")])
def test_margin_just_above_the_floor_still_runs(q, intent):
    # margin 0.066 / 0.083: guards against raising RUN_MIN_MARGIN
    assert R.decide(q) == R.Decision("run", intent)


def test_payroll_vs_sanction_needs_the_wider_pair_margin():
    # payroll 0.34 vs sanction 0.27 (margin ~0.07): enough for a normal pair, not for this pair
    d = R.decide("مرتبات جزاء والخصومات")
    assert d.kind == "suggest" and [k for k, _ in d.candidates][:2] == ["payroll", "sanction"]


def test_weak_but_report_like_word_is_a_suggestion_not_none():
    d = R.decide("غايب")  # score ~0.20: above SUGGEST_MIN_SCORE (0.16), below RUN_MIN_SCORE
    assert d.kind == "suggest" and d.candidates[0][0] == "attendance"


def test_english_word_min_is_not_franco_meen():
    assert R.normalize("5 min") == "5 min"
    assert R.decide("5 min").kind == "none"
    assert R.normalize("meen") == "مين"


def test_write_phrasings_the_command_gate_misses_are_stopped_by_the_router_guard():
    """These are NOT caught by ai_agent.is_command_request (unchanged); the router must not answer them with a report."""
    from app.ai_agent import is_command_request
    for q in ("3ayez a3mel egaza le mahmoud", "عايز اعمل اجازه لمحمود"):
        assert is_command_request(q) is False
        assert R.decide(q) == R.Decision("none")


@pytest.mark.parametrize("q", [
    # Arabic / Franco
    "3ayez a3mel egaza le mahmoud", "عايز اعمل اجازه لمحمود", "اضيف سلفه لاحمد", "احذف الجزاء", "ممكن اسجل سلفه",
    "اسجللي اجازه", "امسحلي الجزاء", "اخصم من مرتب احمد", "اخصملي يوم", "اصرف سلفه لمحمود", "اصرفلي سلفه",
    "اعمل اجازه لمحمود", "ممكن تضيف موظف", "يا ريت تضيفوا موظف", "لو سمحت اضيف موظف", "هل ممكن اسجل اجازه",
    "اضافه موظف جديد", "edaf mowazaf", "وسجل اجازه لمحمود", "واضيف سلفه", "سجل سلفه لاحمد", "الغي اجازه محمود",
    "اعتمد الرواتب", "اعتماد المرتبات", "3ayez ahmed egaza add",
    # English
    "add an advance for Ahmed", "can you create a leave", "please delete employee", "update status", "approve the payroll",
    "i want to cancel the advance", "could you change the salary",
    # Chinese
    "请帮我添加员工", "新增员工", "删除预支", "我想修改工资", "批准工资", "请 删除预支", "麻烦 取消 预支",
])
def test_write_like_requests_never_run_a_read_report(q):
    assert R.is_write_like(q) is True
    assert R.decide(q) == R.Decision("none")


@pytest.mark.parametrize("q", [
    "سجل الجزاءات", "قبل ما اعتمد الرواتب شوف في ايه غلط", "اعرض السلف", "مين اضاف السلفه", "مين الغى اجازته",
    "salary change history", "register of absences", "update log", "who added the advance", "本月新增员工人数",
    "كام سلفه مفتوحه اضيف", "كام سلفه اضيف", "عايز اعرف كام سلفه اتسجلت", "kam mowazaf 3andna",
    "اعمل تقرير الحضور", "اعمل لي ملخص الاسبوع", "اعملي كشف السلف", "make a report of attendance", "create summary", "创建报告", "新增汇总",
])
def test_read_questions_with_nearby_words_are_not_blocked_by_the_write_guard(q):
    assert R.is_write_like(q) is False


def test_report_nouns_exempt_make_but_not_other_verbs_or_other_nouns():
    assert R.decide("اعمل تقرير الحضور").kind != "none"
    assert R.is_write_like("اعمل اجازه لمحمود") is True
    assert R.is_write_like("اضيف تقرير") is True  # exemption is only for make/create verbs
    assert R.is_write_like("حدد تقرير") is False


def test_write_verb_must_lead_unless_a_want_opener_widens_the_window():
    assert R.is_write_like("كام سلفه مفتوحه دلوقتي اضيف") is False   # not led by a verb
    assert R.is_write_like("مين اللي هيعمل اجازه") is False
    assert R.is_write_like("ممكن لو سمحت تضيف موظف") is True         # polite openers are skipped
    assert R.is_write_like("ممكن لو سمحت يا اضيف موظف") is True       # 4 openers skipped
    assert R.is_write_like("ممكن لو سمحت يا ريت من فضلك اضيف موظف") is False  # opener skipping is capped at 5 words
    assert R.is_write_like("عايز ahmed egaza le add") is True        # want opener: verb in first 5 words
    assert R.is_write_like("عايز ahmed egaza le mahmoud add") is False  # 6th word is outside the window
    assert R.is_write_like("ممكن اضيف") is True and R.is_write_like("ممكن ahmed egaza le add") is False  # no want opener


def test_bare_sajjil_depends_on_a_definite_next_word():
    assert R.is_write_like("سجل سلفه لاحمد") is True and R.is_write_like("وسجل سلفه") is True
    assert R.is_write_like("سجل الحضور") is False and R.is_write_like("سجل") is False


def test_approval_words_are_writes_only_as_the_lead_command():
    assert R.is_write_like("اعتمد الرواتب") is True
    assert R.is_write_like("الرواتب اعتمد") is False
    assert R.is_write_like("قبل ما اعتمد الرواتب") is False
    assert R.is_write_like("عايز اعتمد الرواتب") is True       # right after a want opener it is still the lead
    assert R.is_write_like("عايز الرواتب اعتمد") is False      # inside the wide window it is not a lead command


@pytest.mark.parametrize("q", [
    "فين ازرار تسجيل الاجازه", "ازاي اشوف الغياب", "طريقه طباعة المرتبات", "ايه الخطوات عشان استورد الحضور",
    "اشرح ملخص الحضور", "وضحلي رصيد الاجازات", "فسرلي الجزاءات", "explain the attendance summary", "解释考勤汇总", "请解释工资报表",
    "how do I see absences", "where is the backup button", "如何备份", "怎么添加员工", "在哪里看考勤",
])
def test_how_to_questions_never_run_a_report(q):
    assert R.is_howto_like(q) is True
    assert R.decide(q) == R.Decision("none")


@pytest.mark.parametrize("q", ["how many employees do we have", "how much is the payroll", "مين غايب فين", "كام سلفه"])
def test_how_many_and_plain_reads_are_not_howto(q):
    assert R.is_howto_like(q) is False


def test_eval_script_imports_and_runs_without_the_unix_resource_module(monkeypatch, capsys):
    """Windows has no `resource`: importing the eval script must not need it, and it must print a placeholder."""
    import builtins
    import importlib
    import sys
    real_import = builtins.__import__

    def no_resource(name, *a, **k):
        if name == "resource":
            raise ImportError("No module named 'resource'")
        return real_import(name, *a, **k)

    monkeypatch.setattr(builtins, "__import__", no_resource)
    monkeypatch.delitem(sys.modules, "scripts.ai_router_eval", raising=False)
    monkeypatch.delitem(sys.modules, "resource", raising=False)
    mod = importlib.import_module("scripts.ai_router_eval")
    assert mod.resource is None
    assert mod.main() == 0
    assert "peak process RSS unavailable on this platform" in capsys.readouterr().out
