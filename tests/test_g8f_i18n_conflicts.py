"""Patch F: meaning-conflict i18n keys - unify or split per usage site.

Guard: no Arabic key may ever again hold two different non-casing values
inside EN or ZH (casing-only variants are tolerated per the F ruling).
"""
import ast
import pathlib

import app.i18n as i18n
from app.i18n import translate_html
from app.report_builder import _employee_count_label, _signature_label

I18N_PATH = pathlib.Path(i18n.__file__)


def _collected_values(dict_name):
    """Replay the literal dict + every .update({...}) for EN/ZH in file order."""
    tree = ast.parse(I18N_PATH.read_text(encoding="utf-8"))
    values = {}
    for node in tree.body:
        targets = []
        if isinstance(node, ast.Assign) and any(
            isinstance(t, ast.Name) and t.id == dict_name for t in node.targets
        ):
            targets.append(node.value)
        elif (
            isinstance(node, ast.Expr)
            and isinstance(node.value, ast.Call)
            and isinstance(node.value.func, ast.Attribute)
            and node.value.func.attr == "update"
            and isinstance(node.value.func.value, ast.Name)
            and node.value.func.value.id == dict_name
        ):
            targets.extend(node.value.args)
        for d in targets:
            if not isinstance(d, ast.Dict):
                continue
            for k, v in zip(d.keys, d.values):
                if isinstance(k, ast.Constant) and isinstance(v, ast.Constant):
                    values.setdefault(k.value, []).append(v.value)
    return values


# Keys F resolved must stay conflict-free; the held (Mo wording) and
# out-of-scope wording variants are allowlisted so the guard still fails on
# any NEW conflict or on a silent re-split of a resolved key.
_RESOLVED = {
    "دخول", "الأيام", "مسير رواتب", "الإدارة", "إعداد", "مراجعة", "موظف",
    "عدد الإجازات", "نشط", "تفاصيل الرواتب", "أيام الحضور", "حالة المسير",
    "غير متاح", "وقت الاستخراج:", "مصروفة", "البصمة:",
}
_KNOWN_REMAINING = {
    "عرض",  # held for Mo's Arabic wording ruling
    "إدارة الإجازات والأرصدة", "إلى تاريخ", "اكتب أمرًا أو سؤالًا من 1 إلى 2000 حرف.",
    "الاتصال بالنموذج مسموح فقط على الجهاز المحلي.", "البدلات والحوافز",
    "الخصم من الرصيد", "الخصومات والجزاءات",
    "المساعد المحلي غير متاح حاليًا. النظام الأساسي يعمل بشكل طبيعي.",
    "المشكلة رقم", "تحتاج مراجعة أو استكمال:", "راجع قبل التسجيل",
    "رقم الدفعة:", "سبب التعديل", "سجلات الأيام:", "سنوات التأمين الحالية",
    "عدد أحداث الدخول/الخروج المستخرجة:", "عدد الأيام",
    "عدد الملاحظات التي تحتاج مراجعة:", "من تاريخ", "موعد الصرف المخطط:",
    "إجازة رسمية", "الرقم القومي", "بداية الفترة", "تفاصيل الرواتب",
    "جاهزة لمراجعة الموارد البشرية:", "خادم الذكاء المحلي يعمل، لكن النموذج المطلوب غير مثبت.",
    "صفحة", "كل الأقسام", "كل الموظفين", "مساعد الذكاء الاصطناعي المحلي",
    "مساعد الذكاء الاصطناعي للموارد البشرية", "مكافأة مالية",
    "ملاحظات الاستيراد في الملفين:", "نهاية الفترة", "نوع الإجازة",
}


def test_no_meaning_conflict_keys_in_en_or_zh():
    seen = set()
    for name in ("EN", "ZH"):
        conflicts = {
            k: vs
            for k, vs in _collected_values(name).items()
            if len({v.lower() for v in vs}) > 1
        }
        seen |= set(conflicts)
        resolved_clash = set(conflicts) & _RESOLVED
        assert not resolved_clash, f"{name} resolved keys re-split: {resolved_clash}"
        new_conflicts = set(conflicts) - _RESOLVED - _KNOWN_REMAINING
        assert not new_conflicts, f"{name} NEW conflicting keys: {new_conflicts}"


def _tr(text, lang):
    return translate_html(f"<p>{text}</p>", lang)


def test_clock_in_unified():
    assert ">In<" in _tr("دخول", "en")
    assert "Sign In" not in _tr("دخول", "en")
    assert "上班" in _tr("دخول", "zh")


def test_zh_unified_keys():
    assert "天" in _tr("الأيام", "zh") and "日期" not in _tr("الأيام", "zh")
    assert "工资批次" in _tr("مسير رواتب", "zh")
    assert "管理" in _tr("الإدارة", "zh") and "管理层" not in _tr("الإدارة", "zh")
    assert "在职" in _tr("نشط", "zh")


def test_en_unified_keys():
    assert ">Paid<" in _tr("مصروفة", "en")
    assert "Not available" in _tr("غير متاح", "en")
    assert "Generated at:" in _tr("وقت الاستخراج:", "en")
    assert "Payroll detail" in _tr("تفاصيل الرواتب", "en")
    assert "Present Days" in _tr("أيام الحضور", "en")
    assert "Run status" in _tr("حالة المسير", "en")
    assert "工资批次状态" in _tr("حالة المسير", "zh")


def test_ui_senses_keep_the_dict():
    assert "Set up" in _tr("إعداد", "en")
    assert "Review" in _tr("مراجعة", "en")
    assert "Employee" in _tr("موظف", "en")
    assert "员工" in _tr("موظف", "zh")
    assert "Leave requests" in _tr("عدد الإجازات", "en")


def test_signature_labels_split():
    L_en = lambda s: i18n.EN.get(s, s)
    L_zh = lambda s: i18n.ZH.get(s, s)
    L_ar = lambda s: s
    assert _signature_label("إعداد", L_en, "en") == "Prepared by"
    assert _signature_label("مراجعة", L_en, "en") == "Reviewed by"
    assert _signature_label("إعداد", L_zh, "zh") == "编制"
    assert _signature_label("مراجعة", L_zh, "zh") == "审核"
    assert _signature_label("إعداد", L_ar, "ar") == "إعداد"
    assert _signature_label("مراجعة", L_ar, "ar") == "مراجعة"


def test_employee_count_label_languages():
    assert _employee_count_label(1, lambda s: s, "en") == "1 Employee"
    assert _employee_count_label(3, lambda s: s, "en") == "3 Employees"
    assert _employee_count_label(3, lambda s: s, "zh") == "3 名员工"
    assert _employee_count_label(1, lambda s: s, "ar") == "1 موظف"


def test_accounts_badge_ar_bytes_unchanged():
    src = pathlib.Path("app/templates/accounts.html").read_text(encoding="utf-8")
    assert '<span class="badge badge-success">نشط</span>' in src  # AR branch identical
    assert "data-no-translate>活跃</span>" in src  # ZH override is account-sense


def test_report_view_meta_count_line():
    src = pathlib.Path("app/templates/report_view.html").read_text(encoding="utf-8")
    assert "result.employee_count == 1" in src
    assert "<span>موظف</span>" in src  # AR branch preserved
    assert "名员工" in src
