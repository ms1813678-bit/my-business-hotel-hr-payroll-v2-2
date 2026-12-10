"""Bilingual reports: one pass, both languages on the same page (titles, headers and labels as 'first · second').

Data (numbers, codes) stays single; names print in English only. Payroll and salary vocabulary reports are never
bilingual: the routes refuse the option for them, so their single-language output is unchanged (Mo, 1 Dec 13:18)."""
from __future__ import annotations

from io import BytesIO

PAIRS = {"ar_zh": ("ar", "zh"), "ar_en": ("ar", "en"), "en_zh": ("en", "zh")}

# Arabic samples for the live preview next to the language buttons: (ar, en, zh).
PREVIEW = {
    "title": ("تقرير الحضور الشهري", "Monthly Attendance Report", "月度考勤报告"),
    "employee": ("الموظف", "Employee", "员工"),
    "days": ("أيام العمل", "Working days", "工作日"),
    "overtime": ("ساعات الوقت الإضافي", "Overtime hours", "加班"),
    "absence": ("غياب", "Absence", "缺勤"),
}


def pair_from(value: str | None):
    """('ar', 'zh') for 'ar_zh' etc.; None when not requested; ValueError for anything else."""
    value = (value or "").strip()
    if not value:
        return None
    if value not in PAIRS:
        raise ValueError("اختيار لغة التقرير غير صالح.")
    return PAIRS[value]


def _flatten_workbook(data: bytes) -> bytes:
    """Spreadsheet cells carry marked bilingual groups; write each as 'first · second' and keep sheet names within 31 characters."""
    from openpyxl import load_workbook
    from app.reports import bl_resolve
    book = load_workbook(BytesIO(data))
    used: set[str] = set()
    for sheet in book.worksheets:
        for row in sheet.iter_rows():
            for cell in row:
                if isinstance(cell.value, str) and "\ue000" in cell.value:
                    cell.value = bl_resolve(cell.value, " \u00b7 ")
        title = bl_resolve(sheet.title, " \u00b7 ") if "\ue000" in sheet.title else sheet.title
        for bad in "[]:*?/\\":
            title = title.replace(bad, " ")
        # Two long titles cut to 31 characters landed on the same sheet name, and Excel refuses a duplicate (review,
        # 10 Dec 2026). The suffix keeps every sheet distinct inside the 31 characters the format allows.
        cut = title[:31]
        n = 2
        while cut in used:
            suffix = f" ({n})"
            cut = title[:31 - len(suffix)] + suffix
            n += 1
        used.add(cut)
        sheet.title = cut
    out = BytesIO()
    book.save(out)
    return out.getvalue()


def build_bilingual(pair, builder, *, pdf: bool):
    """Run a report builder once with both languages joined on the same page (titles and column headers 'ar · zh').

    The builder is called with one render language: Chinese when the pair has it (its font also draws Arabic and Latin),
    otherwise Arabic. Spreadsheets render in Arabic when the pair has it so the sheet stays right-to-left."""
    from app.report_builder import _BL, _BL_PDF
    if pdf:
        render = "zh" if "zh" in pair else "ar"
    else:
        render = "ar" if "ar" in pair else "zh"
    token, token2 = _BL.set(tuple(pair)), _BL_PDF.set(pdf)
    try:
        data = builder(render)
        return data if pdf else _flatten_workbook(data)
    finally:
        _BL.reset(token)
        _BL_PDF.reset(token2)
