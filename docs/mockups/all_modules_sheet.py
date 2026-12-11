"""Mockups for the all-modules sheet, for a decision only - not product code.

Mo's complaint is that the sheet prints at about 31%: every module on one page, nothing readable. This
builds
three workbooks with synthetic data (no hotel data, no database) and converts them, so the choice is made
from pictures:

    python docs/mockups/all_modules_sheet.py     # writes current.xlsx, variant-a.xlsx, variant-b.xlsx here
    for f in current variant-a variant-b; do soffice --headless --convert-to pdf "$f.xlsx"; done
    pdftoppm -r 90 -png -f 1 -l 2 variant-b.pdf b-page   # the same for the other two

  current    one sheet, fitToWidth=1: the 31% page as it is today.
  variant A  three sheets, one page each, readable scale.
  variant B  one sheet, fitToWidth=0 across several pages, the name columns repeated.

Nothing here is imported by the app and nothing here changes a report. The product change waits for
the choice.
"""

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

HOTEL = "M.Y. Business Hotel"
MONTH = "ديسمبر 2026"
MODULES = [
    ("الحضور", ["أيام العمل", "أيام الغياب", "ساعات إضافية", "تأخير (دقيقة)", "بصمات ناقصة"]),
    ("الإجازات", ["رصيد افتتاحي", "مستحق", "مستخدم", "مرحّل", "الرصيد المتبقي"]),
    ("الرواتب", ["الأساسي", "البدلات", "الحوافز", "بدل الإجازات", "الإجمالي"]),
    ("الخصومات", ["غياب", "تأخير", "جزاءات", "سلف", "إجمالي الخصم"]),
    ("السلف", ["إجمالي السلف", "المسدد", "المتبقي", "عدد الأقساط", "قسط الشهر"]),
    ("التصفية", ["مستحقات نهاية الخدمة", "بدل إجازة", "خصم إجازة", "الصافي", "الحالة"]),
]
NAMES = ["أحمد مصطفى", "منى عبد الله", "كريم فؤاد", "سارة حسن", "محمود علي", "هدى سمير",
         "يوسف نبيل", "ريم خالد", "طارق زكي", "نورهان عماد", "شادي رامي", "لمياء فتحي"]

THIN = Side(style="thin", color="AAB4BE")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)
HEAD = PatternFill("solid", fgColor="24415E")
BAND = PatternFill("solid", fgColor="EEF2F6")


def title_rows(sheet, span):
    sheet["A1"] = HOTEL
    sheet["A1"].font = Font(bold=True, size=14)
    sheet["A2"] = f"كشف كل الموديولات — {MONTH}"
    sheet["A2"].font = Font(bold=True, size=11)
    sheet.merge_cells(start_row=1, start_column=1, end_row=1, end_column=span)
    sheet.merge_cells(start_row=2, start_column=1, end_row=2, end_column=span)


def module_header(sheet, row, modules, first_col):
    """Two header rows: module name across its columns, then the column names."""
    col = first_col
    for name, columns in modules:
        sheet.cell(row=row, column=col, value=name)
        sheet.cell(row=row, column=col).font = Font(bold=True, color="FFFFFF")
        sheet.cell(row=row, column=col).fill = HEAD
        sheet.cell(row=row, column=col).alignment = Alignment(horizontal="center")
        if len(columns) > 1:
            sheet.merge_cells(start_row=row, start_column=col, end_row=row, end_column=col + len(columns) - 1)
        for offset, column in enumerate(columns):
            cell = sheet.cell(row=row + 1, column=col + offset, value=column)
            cell.font = Font(bold=True, size=9)
            cell.fill = PatternFill("solid", fgColor="DCE6F0")
            cell.alignment = Alignment(horizontal="center", wrap_text=True)
            cell.border = BORDER
        col += len(columns)


def rows(sheet, start_row, modules, first_col):
    row = start_row
    for index, name in enumerate(NAMES):
        sheet.cell(row=row, column=1, value=index + 1)
        sheet.cell(row=row, column=2, value=name)
        col = first_col
        for _module, columns in modules:
            for step in range(len(columns)):
                value = 0 if step == 0 and index % 4 == 0 else (index + 1) * (step + 3)
                cell = sheet.cell(row=row, column=col, value=value)
                cell.alignment = Alignment(horizontal="center")
                cell.border = BORDER
                if index % 2:
                    cell.fill = BAND
                col += 1
        row += 1


def setup(sheet, last_col, fit_width, repeat_cols=None):
    sheet.sheet_view.rightToLeft = True
    sheet.sheet_properties.pageSetUpPr.fitToPage = True
    sheet.page_setup.paperSize = sheet.PAPERSIZE_A4
    sheet.page_setup.orientation = "landscape"
    sheet.page_setup.fitToWidth = fit_width
    sheet.page_setup.fitToHeight = 0
    sheet.print_area = f"A1:{get_column_letter(last_col)}{sheet.max_row}"
    if repeat_cols:
        sheet.print_title_cols = repeat_cols
    sheet.print_title_rows = "1:5"
    sheet.column_dimensions["A"].width = 5
    sheet.column_dimensions["B"].width = 18


def current(path):
    book = Workbook()
    sheet = book.active
    sheet.title = "كل الموديولات"
    title_rows(sheet, 2 + sum(len(c) for _n, c in MODULES))
    module_header(sheet, 4, MODULES, 3)
    rows(sheet, 6, MODULES, 3)
    setup(sheet, 2 + sum(len(c) for _n, c in MODULES), fit_width=1)
    book.save(path)


def variant_a(path):
    book = Workbook()
    book.remove(book.active)
    groups = [[MODULES[0], MODULES[1]], [MODULES[2], MODULES[3]], [MODULES[4], MODULES[5]]]
    for number, group in enumerate(groups, start=1):
        sheet = book.create_sheet(f"{number}-{group[0][0]} و{group[1][0]}")
        span = 2 + sum(len(c) for _n, c in group)
        title_rows(sheet, span)
        module_header(sheet, 4, group, 3)
        rows(sheet, 6, group, 3)
        setup(sheet, span, fit_width=1)
    book.save(path)


def variant_b(path):
    book = Workbook()
    sheet = book.active
    sheet.title = "كل الموديولات"
    title_rows(sheet, 2 + sum(len(c) for _n, c in MODULES))
    module_header(sheet, 4, MODULES, 3)
    rows(sheet, 6, MODULES, 3)
    # No shrinking: the sheet flows across as many pages as it needs, with the name columns on each.
    setup(sheet, 2 + sum(len(c) for _n, c in MODULES), fit_width=0, repeat_cols="A:B")
    book.save(path)


current("current.xlsx")
variant_a("variant-a.xlsx")
variant_b("variant-b.xlsx")
print("built")
