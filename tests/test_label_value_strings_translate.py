"""Label + value strings ("الحالة: <value>") render with no Arabic in EN and ZH; the audit script agrees."""
import io
import re
import runpy

import pytest
from contextlib import redirect_stdout
from pathlib import Path

from app.i18n import translate_html

AUDIT = Path(__file__).resolve().parents[1] / "scripts" / "i18n_audit.py"
LABELS = ("الحالة:", "السبب:", "المسؤول:", "الملف:", "رقم الدفعة:", "· إفادة الموظف:", "· سبب الإلغاء:", "اطلع عليه:",
          "إجمالي الإدخالات:", "إجمالي سجلات الأيام:", "اعتمد الشهر بواسطة:", "الدقائق المقترحة:", "القيمة الأصلية:",
          "المراجعة المحفوظة:", "تحتاج مراجعة أو استكمال:", "جاهزة لمراجعة الموارد البشرية:",
          "عدد أحداث الدخول/الخروج المستخرجة:", "عدد الملاحظات التي تحتاج مراجعة:", "مشكلات استيراد البرنامج:",
          "مشكلات استيراد البصمة:", "ملاحظات الاستيراد في الملفين:", "وقت الاستخراج:", "أيام موظفين بلا سجل مطابقة:",
          "اكتمل إنشاء النسخة الاحتياطية والتحقق منها. رقم العملية:", "ساعات الوقت الإضافي من مراجعة الأيام:")


def test_every_label_renders_without_arabic_in_en_and_zh():
    for label in LABELS:
        for lang in ("en", "zh"):
            out = translate_html(f"<p>{label} 123</p>", lang)
            assert "123" in out and not re.search("[\u0600-\u06ff]", out), (label, lang, out)


def test_audit_reports_no_missing_label_value_string():
    buffer = io.StringIO()
    with redirect_stdout(buffer):
        # The audit is also the --check gate, so it ends with SystemExit(0) when nothing is missing. This test used to
        # call it before that exit existed; it now asserts the code as well as the report.
        with pytest.raises(SystemExit) as finished:
            runpy.run_path(str(AUDIT), run_name="__main__")
    assert finished.value.code == 0
    report = buffer.getvalue()
    for title in ("ARABIC SOURCE MISSING EN", "ARABIC SOURCE MISSING ZH"):
        section = report.split(f"===== {title}")[1].split("=====")[0]
        lines = [line for line in section.splitlines() if line.startswith("- ") or line.startswith("... ")]
        assert all("[base.html]" in line for line in lines), lines   # only the footer credit (waiting on Mo) remains
