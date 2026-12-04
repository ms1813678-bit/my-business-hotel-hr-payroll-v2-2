"""Question router for the local assistant (Item 8, understanding phase 1).

What it does: when the existing keyword check does not recognise a question, this module guesses which
READY report the user means (employee count, attendance, leave balance, advances, sanctions, payroll,
pre-payroll review, weekly summary, employee details) by comparing the question's letter pieces
(character 2-5 grams, after Arabic spelling clean-up) with a short list of example sentences per report.
It is plain Python: no model, no network, no extra package, no database, nothing stored or logged.

What it does NOT do:
- It never writes anything and never decides authorization. Write commands are detected earlier by
  ``ai_agent.is_command_request`` and never reach this module; every report it can pick is read-only.
- It never computes a number or a sentence about the data. The app's own report code does that.
- It never guesses silently when unsure: below the thresholds it either offers the closest reports as
  buttons ("suggest") or returns "none" so the question goes to the existing path (the local model).

Decision kinds: ``run`` (confident: run that report and say which one), ``suggest`` (show 2-3 buttons),
``none`` (not a report question, or a how-to the guide/model handles).
"""
from __future__ import annotations

import functools
import math
import re
from collections import Counter
from dataclasses import dataclass

# Reports the router may pick. All are read-only (see ai_hr_queries.answer_for_intent).
READ_INTENTS = ("count", "employee", "attendance", "leave", "advance", "sanction", "payroll", "prepay", "weekly")
# Classes the router must recognise but that never run a report here.
PASS_THROUGH_INTENTS = ("howto", "none")

# Thresholds chosen on the DEV phrase set (tests/ai_router_phrases.py), not on TEST.
RUN_MIN_SCORE = 0.30        # top report must be at least this similar to its examples
RUN_MIN_MARGIN = 0.06       # and this far ahead of the second report
SUGGEST_MIN_SCORE = 0.16    # below this the question is not a report question
# Payroll vs sanctions share words ("خصم"), so that pair needs a wider margin before running.
PAIR_MARGIN = {frozenset(("payroll", "sanction")): 0.12, frozenset(("payroll", "prepay")): 0.10}
MAX_SUGGESTIONS = 3

LABELS = {
    "count": ("عدد الموظفين", "Employee count", "员工人数"),
    "employee": ("بيانات موظف", "Employee details", "员工资料"),
    "attendance": ("تحليل الحضور", "Attendance analysis", "考勤分析"),
    "leave": ("رصيد الإجازات", "Leave balance", "假期余额"),
    "advance": ("السلف والأقساط", "Advances and installments", "预支与分期"),
    "sanction": ("الجزاءات والمكافآت", "Sanctions and rewards", "奖惩"),
    "payroll": ("تقرير الرواتب", "Payroll report", "工资报表"),
    "prepay": ("مراجعة ما قبل اعتماد الرواتب", "Pre-payroll review", "发薪前检查"),
    "weekly": ("ملخص الأسبوع", "Weekly summary", "每周汇总"),
}
_LANG_INDEX = {"ar": 0, "en": 1, "zh": 2}

# Arabic written in Latin letters (Franco-Arabic): whole-word replacements, applied after lower-casing.
FRANCO = {
    "kam": "كام", "kaam": "كام", "mowazaf": "موظف", "mowazef": "موظف", "muwazzaf": "موظف",
    "mowazafeen": "موظفين", "mwazafeen": "موظفين", "3andna": "عندنا", "3ndna": "عندنا", "3and": "عند",
    "meen": "مين", "ghayeb": "غايب", "gayeb": "غايب", "ghaybeen": "غايبين",
    "elnaharda": "النهارده", "elnahrda": "النهارده", "naharda": "النهارده", "embare7": "امبارح",
    "embarh": "امبارح", "bokra": "بكره", "bokrah": "بكره", "etakhar": "اتأخر", "etakhr": "اتأخر",
    "agaza": "اجازه", "egaza": "اجازه", "agazat": "اجازات", "egazat": "اجازات", "ressed": "رصيد",
    "raseed": "رصيد", "rased": "رصيد", "salfa": "سلفه", "selfa": "سلفه", "solfa": "سلفه", "salaf": "سلف",
    "aqsat": "اقساط", "a2sat": "اقساط", "mortab": "مرتب", "marteb": "مرتب", "mortabat": "مرتبات",
    "morattab": "مرتب", "7odor": "حضور", "hodor": "حضور", "7odour": "حضور", "gazaa": "جزاء",
    "mokafa": "مكافأه", "mokaf2a": "مكافأه", "ezay": "ازاي", "ezzay": "ازاي", "azay": "ازاي",
    "adaf": "اضيف", "asagel": "اسجل", "molakhas": "ملخص", "osboo3": "اسبوع", "esboo3": "اسبوع",
    "a3mel": "اعمل", "a3mal": "اعمل", "a3ml": "اعمل", "ams7": "امسح", "emsa7": "امسح", "ahzef": "احذف",
    "ehzef": "احذف", "3adel": "عدل", "3ayez": "عايز", "3awez": "عاوز", "momken": "ممكن", "edaf": "اضيف", "edafa": "اضافه", "3adil": "عدل", "dif": "ضيف",
    "bta3et": "بتاعة", "bta3": "بتاع", "bta3a": "بتاعة",
}

# Example sentences per report (AR first; a few EN / ZH / Franco). Written by hand. None of the
# phrases in tests/ai_router_phrases.py TEST is copied here.
EXAMPLES: dict[str, tuple[str, ...]] = {
    "count": (
        "كام موظف شغال عندنا", "عدد الموظفين النشطين", "كم موظف في الفندق", "فيه كام موظف في قسم الاستقبال",
        "قولي عدد العاملين دلوقتي", "اجمالي عدد الموظفين", "عدد الموظفين اللي سابوا الشغل", "كام واحد شغال معانا",
        "عدد الموظفين في كل قسم", "كام موظف بياناته ناقصة", "كم عدد الموظفين المنتهية خدمتهم", "عدد الناس الشغالين",
        "how many employees are active", "number of staff", "有多少在职员工", "员工总数是多少", "kam mowazaf shaghal",
    ),
    "employee": (
        "اعرض بيانات الموظف", "بيانات موظف اسمه احمد", "تفاصيل الموظف MY-0001", "رقم موبايل الموظف",
        "عنوان الموظف", "الرقم القومي للموظف", "مين هو الموظف MY-0010", "ملف الموظف الشخصي",
        "قسم الموظف ووظيفته", "تاريخ تعيين الموظف", "راتب الموظف الاساسي", "show employee details",
        "employee profile", "员工信息", "查看员工资料",
    ),
    "attendance": (
        "مين غايب النهارده", "تحليل الحضور والانصراف", "مين اتأخر امبارح", "ملخص حضور الشهر",
        "فيه مشاكل في الحضور", "الغياب النهارده", "مين ما بصمش", "حضور وانصراف النهارده",
        "الموظفين المتأخرين", "عدد ايام الغياب", "مين انصرف بدري امبارح", "سجلات الحضور اللي محتاجة مراجعة",
        "تقرير الحضور اليومي", "مين مجاش الشغل", "who is absent today", "late arrivals yesterday",
        "attendance review", "今天谁没来", "考勤异常", "meen ghayeb el yom",
    ),
    "leave": (
        "رصيد اجازات الموظف", "فاضل كام يوم اجازة", "كام يوم اجازة باقي", "رصيد الاجازة الاعتيادية",
        "الاجازات المتبقية للموظف", "ارصدة الاجازات", "رصيد الاجازه العارضه", "استهلك كام يوم من اجازته",
        "باقي من اجازاته كام يوم", "كام يوم اخد اجازة السنة دي", "ايام الاجازة المستحقة", "leave balance",
        "remaining leave days", "how many leave days left", "剩余年假", "假期余额", "ressed agaza",
    ),
    "advance": (
        "السلف المفتوحة", "الموظف عليه سلفة كام", "اقساط السلف المتبقية", "كشف السلف",
        "مين واخد سلفة", "المتبقي من السلفة", "سلف الشهر ده", "السلف اللي مستنية موافقة",
        "قيمة القسط الشهري للسلفة", "سلفة الموظف وحالتها", "هل السلفة اتسددت", "اجمالي السلف الحالية",
        "open advances", "advance installments remaining", "预支记录", "未还预支", "salfa el mowazaf",
    ),
    "sanction": (
        "جزاءات الموظف", "الجزاءات اللي اتسجلت", "مين اتعاقب", "المكافآت الشهر ده", "عقوبات الشهر",
        "هل عليه جزاء", "خصم تأديبي على الموظف", "جزاءات ومكافآت الفندق", "مين اتكافأ", "سجل الجزاءات",
        "اتوقع عليه جزاء قبل كده", "المخالفات والعقوبات", "sanctions this month", "employee rewards and penalties",
        "奖惩记录", "处罚记录",
    ),
    "payroll": (
        "كشف المرتبات", "مرتب الموظف الشهر ده", "صافي المرتب", "اجمالي الرواتب",
        "تفاصيل الراتب والخصومات", "مرتبات الشهر اللي فات", "كام هنصرف مرتبات", "الراتب الصافي بعد الاستقطاع",
        "مسير الرواتب للشهر", "بند الرواتب الشهري", "payroll report", "net salary of the employee",
        "工资报表", "本月工资", "mortab el mowazaf",
    ),
    "prepay": (
        "مراجعة قبل اعتماد الرواتب", "راجع الرواتب قبل الصرف", "فحص المرتبات قبل الاعتماد", "هل المرتبات جاهزة للاعتماد",
        "اي مشاكل قبل اعتماد الرواتب", "مراجعة ما قبل المرتبات", "اتأكد من المرتبات قبل ما اعتمدها",
        "pre-payroll review", "check payroll before approval", "发薪前检查", "工资审批前检查",
    ),
    "weekly": (
        "ملخص الاسبوع", "تقرير الاسبوع اللي فات", "اهم احداث الاسبوع", "ملخص اسبوعي للفندق",
        "ايه حصل الاسبوع الماضي", "الاسبوع ده فيه ايه", "weekly summary", "what happened this week",
        "本周汇总", "每周总结",
    ),
    "howto": (
        "ازاي اضيف موظف جديد", "طريقة تسجيل اجازة", "فين اعمل نسخه احتياطيه", "كيف اطبع كشف المرتبات",
        "ازاي اغير الرقم السري", "فين اجد زر الحضور", "الخطوات لاستيراد الحضور", "ازاي استخدم النظام",
        "ازاي اسجل سلفه", "اشرحلي طريقة الاستخدام", "how do I add an employee", "where is the backup button",
        "怎么添加员工", "如何备份", "ezay asagel", "ezay adaf",
    ),
    "none": (
        "احكيلي قصة", "ايه رايك في الاكل", "اكتبلي رسالة", "ترجم الجمله دي", "مين رئيس فرنسا",
        "ايه اخبار الدنيا", "اهلا وسهلا", "شكرا ليك", "اقترح عليا فكره", "ايه معنى الكلمه دي",
        "كام الساعه دلوقتي", "الجو عامل ازاي", "انت بتعمل ايه", "اكتبلي اعلان", "نتيجة الماتش",
        "tell me a story", "what is the weather", "hello how are you", "写一首诗", "你好", "ya3ny eh", "yalla bina",
        "اعمللي خطة رحلة", "مين احسن لاعب", "صباح النور", "ايه الفرق بين الشاي والقهوة",
    ),
}

_DIACRITICS = re.compile("[\u064B-\u065F\u0670\u0640]")
_PUNCT = re.compile(r"[\s\.,;:!?\u061F\u060C\u061B\"'()\[\]{}<>/\\|_*~`^%$#@+=&-]+")
_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")
_LETTERS = str.maketrans({"إ": "ا", "أ": "ا", "آ": "ا", "ٱ": "ا", "ى": "ي", "ة": "ه", "ؤ": "و", "ئ": "ي"})
_LATIN_WORD = re.compile(r"^[a-z0-9]+$")


def normalize(text: str) -> str:
    """Arabic spelling clean-up (hamza forms, ة/ه, ى/ي, diacritics, Arabic-Indic digits), lower-case,
    punctuation to spaces, and Franco-Arabic words mapped to Arabic. Pure; never raises on odd input."""
    t = _DIACRITICS.sub("", str(text or "")).translate(_DIGITS).translate(_LETTERS).casefold()
    out = []
    for w in (w for w in _PUNCT.split(t) if w):
        if _LATIN_WORD.match(w) and w in FRANCO:
            w = FRANCO[w].translate(_LETTERS)
        out.append(w)
    return " ".join(out)


# Mo approved الراتب as the interface word, and the assistant's phrase lists still
# carry the المرتب forms people have been typing. Mapping the salary spellings onto
# those forms inside normalize() means both spellings score byte-identically, so no
# threshold, margin or near-tie moves (Main, 4 Dec 2026). One place to grow later.
_SALARY_SYNONYMS = (
    ("الرواتب", "المرتبات"),
    ("رواتب", "مرتبات"),
    ("الراتب", "المرتب"),
    ("راتب", "مرتب"),
)


def _map_salary_spellings(text: str) -> str:
    for source, target in _SALARY_SYNONYMS:
        text = text.replace(source, target)
    return text


# Write-like and how-to phrasings. The write gate (ai_agent.is_command_request) runs BEFORE this module and is
# the only thing that prepares a change; the guard below only stops the router from answering a request to DO
# something (or a "how do I / where is" question) with a read report. Such a question returns "none" (the
# existing path). Rules, all on the normalized words:
#  - Leading polite/want words are skipped ("ممكن", "لو سمحت", "عايز", "please", "can you"...). The first
#    word after them must be an action verb. After a WANT opener ("عايز", "محتاج", "i want") the verb may be
#    anywhere in the first 5 words. So "مين الغى اجازته", "who added..." and "salary change history" stay reads.
#  - Bare "سجل"/"وسجل" is a write only when the next word is not definite ("سجل سلفه" vs "سجل الجزاءات").
#  - "اعمل/make/create" + a report noun is a read ("اعمل تقرير الحضور"). "register of ...", "update log" are reads.
#  - "اعتمد/اعتماد" is a write only as the lead command ("قبل ما اعتمد الرواتب شوف..." stays a read).
_WRITE_VERBS_AR = frozenset("""اعمل اعمللي اعملي اضيف اضف اضيفوا تضيف تضيفوا تسجل تحذف تعدل تمسح اضافه ضيف ضيفلي احذف احذفلي امسح امسحلي الغي الغيلي
    عدل عدللي اسجل اسجللي سجللي سجلي انشئ انشي ارفض اقفل اخصم اخصملي اصرف اصرفلي""".split())
_LEAD_ONLY_AR = frozenset("اعتمد اعتماد اعتمدلي".split())
_WRITE_VERBS_EN = frozenset("add create delete remove edit update register approve reject cancel change make enter".split())
_MAKE_VERBS = frozenset("اعمل اعمللي اعملي make create".split())
_REPORT_NOUNS = frozenset("تقرير تقارير ملخص كشف report reports summary".split())
_EN_NOUN_FOLLOW = frozenset("of history log list records record date".split())
_OPENERS = frozenset("""ممكن لو سمحت هل يا ريت من فضلك ارجو برجاء تقدر ينفع انا
    عايز عاوز عايزه عاوزه محتاج محتاجه نفسي اريد
    please pls can could would you i want need to like kindly let lets me wanna""".split())
_WANT_OPENERS = frozenset("عايز عاوز عايزه عاوزه محتاج محتاجه نفسي اريد want need wanna".split())
_WRITE_ZH_PREFIX = ("添加", "新增", "删除", "修改", "创建", "登记", "批准", "取消", "更改", "录入")
_ZH_LEAD = ("请", "帮我", "帮忙", "我要", "我想", "我想要", "麻烦")
_ZH_REPORT = ("报告", "汇总")
_HOWTO_LEADS = frozenset("ازاي كيف فين طريقه خطوات الخطوات اشرح اشرحلي فسر فسرلي وضح وضحلي explain".split())


def _is_write_verb(words: list[str], j: int, lead: bool) -> bool:
    w = words[j]
    nxt = words[j + 1: j + 3]
    base = w[1:] if w.startswith("و") and len(w) > 2 else w
    if base in ("سجل",):
        return bool(nxt) and not nxt[0].startswith("ال")
    if base in _WRITE_VERBS_AR or w in _WRITE_VERBS_AR:
        hit = base if base in _WRITE_VERBS_AR else w
        return not (hit in _MAKE_VERBS and any(n in _REPORT_NOUNS for n in nxt))
    if w in _WRITE_VERBS_EN:
        if words[j + 1: j + 2] and words[j + 1] in _EN_NOUN_FOLLOW:
            return False
        return not (w in _MAKE_VERBS and any(n in _REPORT_NOUNS for n in nxt))
    return lead and (w in _LEAD_ONLY_AR)


def is_write_like(question: str) -> bool:
    words = normalize(question).split()
    i, wide = 0, False
    while i < len(words) and i < 5 and words[i] in _OPENERS:
        wide = wide or words[i] in _WANT_OPENERS
        i += 1
    for j in range(i, min(len(words), 5 if wide else i + 1)):
        if _is_write_verb(words, j, lead=(j == i)):
            return True
    for w in words[:2]:
        t = w
        stripped = True
        while stripped:
            stripped = False
            for lead in _ZH_LEAD:
                if t.startswith(lead):
                    t, stripped = t[len(lead):], True
        if t.startswith(_WRITE_ZH_PREFIX) and not (t[:2] in ("创建", "新增") and t[2:].startswith(_ZH_REPORT)):
            return True
    return False


def is_howto_like(question: str) -> bool:
    """"How do I ...", "where is the button ..." and "explain ..." questions go to the guide/model, never a report."""
    words = normalize(question).split()
    if any(w in _HOWTO_LEADS for w in words[:2]):
        return True
    if words[:1] in (["how"], ["where"]) and words[1:2] and words[1] not in ("many", "much", "long", "old"):
        return True
    return bool(words) and words[0].startswith(("怎么", "如何", "在哪", "解释", "请解释"))


def _grams(text: str) -> Counter:
    grams: Counter = Counter()
    for word in normalize(text).split():
        padded = f" {word} "
        for n in (2, 3, 4, 5):
            for i in range(len(padded) - n + 1):
                grams[padded[i:i + n]] += 1
    return grams


@functools.lru_cache(maxsize=1)
def _model():
    docs = [(_grams(s), k) for k, v in EXAMPLES.items() for s in v]
    df: Counter = Counter()
    for g, _ in docs:
        df.update(g.keys())
    n = len(docs)
    idf = {t: math.log((1 + n) / (1 + d)) + 1 for t, d in df.items()}

    def vec(g: Counter) -> dict[str, float]:
        v = {t: (1 + math.log(c)) * idf[t] for t, c in g.items() if t in idf}
        norm = math.sqrt(sum(x * x for x in v.values())) or 1.0
        return {t: x / norm for t, x in v.items()}

    sums: dict[str, Counter] = {}
    for g, k in docs:
        bucket = sums.setdefault(k, Counter())
        for t, x in vec(g).items():
            bucket[t] += x
    centroids = {}
    for k, c in sums.items():
        norm = math.sqrt(sum(x * x for x in c.values())) or 1.0
        centroids[k] = {t: x / norm for t, x in c.items()}
    return vec, centroids


def scores(question: str) -> list[tuple[str, float]]:
    """Cosine similarity of the question to every class, best first."""
    question = _map_salary_spellings(str(question or ""))
    vec, centroids = _model()
    v = vec(_grams(question))
    out = [(k, sum(x * c.get(t, 0.0) for t, x in v.items())) for k, c in centroids.items()]
    out.sort(key=lambda item: -item[1])
    return out


@dataclass(frozen=True)
class Decision:
    kind: str                                        # "run" | "suggest" | "none"
    intent: str = ""                                 # the report for "run"
    candidates: tuple[tuple[str, float], ...] = ()   # reports offered for "suggest", best first


def decide(question: str) -> Decision:
    question = _map_salary_spellings(str(question or ""))
    if is_write_like(question) or is_howto_like(question):
        return Decision("none")
    ranked = scores(question)
    (top, s1), (second, s2) = ranked[0], ranked[1]
    if top in PASS_THROUGH_INTENTS or s1 < SUGGEST_MIN_SCORE:
        return Decision("none")
    margin_needed = max(RUN_MIN_MARGIN, PAIR_MARGIN.get(frozenset((top, second)), 0.0))
    if s1 >= RUN_MIN_SCORE and (s1 - s2) >= margin_needed:
        return Decision("run", top)
    near = tuple((k, s) for k, s in ranked if k in READ_INTENTS and s >= SUGGEST_MIN_SCORE)[:MAX_SUGGESTIONS]
    return Decision("suggest", candidates=near) if near else Decision("none")


def label(intent: str, language: str = "ar") -> str:
    return LABELS[intent][_LANG_INDEX.get(language, 0)]


def _t(language: str, ar: str, en: str, zh: str) -> str:
    return {"en": en, "zh": zh}.get(language, ar)


def understood_as(intent: str, language: str = "ar") -> str:
    return _t(language, "فهمت سؤالك كـ «{}»:", "I understood your question as \"{}\":",
              "我把您的问题理解为“{}”：").format(label(intent, language))


def suggest_title(language: str = "ar") -> str:
    return _t(language, "لم أتأكد من قصدك. اختر الأقرب:", "I am not sure what you mean. Pick the closest:",
              "我不确定您的意思，请选择最接近的：")
