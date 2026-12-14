"""Variant A: a register column that is zero for every employee stays off the page, and the employee cell is two paragraphs.

The owner picked variant A (Mo, 7 Dec 2026). Nothing pinned the two parts of it that HR sees: the five
register tests checked page size, figures, formulas and the logo, so the deduction total, the carried-out column and
the old single-paragraph employee cell could all come back and CI would stay green. Synthetic data only.
"""
from datetime import date, datetime
from decimal import Decimal
from io import BytesIO
import os
import re
import shutil
import subprocess
import tempfile
import unicodedata

import pytest
from openpyxl import load_workbook
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import Base
from app.models import Department, Employee, PayrollItem, PayrollRun
from app.payroll_workflow import recompute_payroll_item

# The register's own labels, per language: the employee header, the deduction total, the carried-out column, the net
# and one earnings column that stays on the page in both cases.
LABELS = {
    "ar": ("الموظف", "إجمالي الخصومات", "مرحَّل إلى الشهر التالي", "صافي المستحق", "الأساسي بعد التناسب"),
    "en": ("Employee", "Total Deductions", "Carried to next month", "Net Due", "Basic after proration"),
    "zh": ("员工", "扣款总额", "结转至下月", "应付净额", "按比例折算后基本工资"),
}
EMPLOYEE_NAME = "سارة يوسف محمود"
EMPLOYEE_NAME_LATIN = "Sara Youssef Mahmoud"
EMPLOYEE_CODE = "MY-PIN-0001"
DEPARTMENT_LATIN = "Maintenance"


def _register(deduction=None, carry=None):
    """A run with one employee. deduction/carry set that employee's absence deduction and carried-out amount."""
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(bind=engine)
    db = sessionmaker(bind=engine, autoflush=False, autocommit=False)()
    department = Department(name="الصيانة", name_en=DEPARTMENT_LATIN, active=True)
    db.add(department)
    db.flush()
    run = PayrollRun(period_start=date(2026, 11, 1), period_end=date(2026, 11, 30), pay_date=date(2026, 12, 1),
                     status="approved", created_by="test")
    db.add(run)
    db.flush()
    employee = Employee(code=EMPLOYEE_CODE, full_name=EMPLOYEE_NAME, full_name_latin=EMPLOYEE_NAME_LATIN,
                        department_id=department.id, position="فني صيانة", position_en="Maintenance Technician",
                        hire_date=date(2025, 1, 1), status="active", basic_salary=Decimal("7000"),
                        daily_hours=Decimal("8"))
    db.add(employee)
    db.flush()
    item = PayrollItem(payroll_run_id=run.id, employee_id=employee.id, employee_name_snapshot=employee.full_name,
                       employee_name_latin_snapshot=employee.full_name_latin, employee_code_snapshot=employee.code,
                       department_name_snapshot=department.name, department_name_en_snapshot=department.name_en,
                       position_snapshot=employee.position, position_en_snapshot=employee.position_en,
                       salary_basis=Decimal("7000"), base_salary=Decimal("7000"), daily_hours=Decimal("8"))
    db.add(item)
    db.flush()
    recompute_payroll_item(item, run)
    if deduction is not None:
        item.absence_deduction = Decimal(deduction)
    if carry is not None:
        item.carried_out_amount = Decimal(carry)
    if deduction is not None or carry is not None:
        # The row must read across: the carried amount is a deduction deferred to next month, so it stays in the net.
        # A stored net that ignores a recorded deduction is an unexplained difference, and the register refuses to
        # print it as rounding.
        item.net_pay = (Decimal("7000") - Decimal(deduction or "0") + Decimal(carry or "0")).quantize(Decimal("1"))
    db.commit()
    return db, run, item


def _bare(text: str) -> str:
    """Text with the Arabic presentation forms and the bidi marks folded away, so a printed label can be compared.

    pdftotext hands back the glyphs reportlab drew (U+FE70..) plus isolate marks, and the shadda of «مرحَّل» does not
    survive the text layer, so both sides are compared without combining marks.
    """
    text = unicodedata.normalize("NFKC", text)
    return "".join(ch for ch in text if unicodedata.category(ch) not in {"Mn", "Cf"})


def _printed(pdf: bytes, *, layout: bool = False) -> str:
    """The register's text layer, read with pdftotext (the tool the other print tests use).

    `layout=True` keeps the page's columns in place. The plain reading follows the order the PDF happens to draw in,
    which changed when the program started bundling its own Arabic font (14 Dec 2026), so a check that reads a row
    cell by cell asks for the laid-out text instead of depending on that order.
    """
    if not shutil.which("pdftotext"):
        pytest.skip("pdftotext is not available here")
    with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as handle:
        handle.write(pdf)
        path = handle.name
    try:
        command = ["pdftotext", "-layout", path, "-"] if layout else ["pdftotext", path, "-"]
        return _bare(subprocess.run(command, capture_output=True, text=True, encoding="utf-8").stdout)
    finally:
        os.unlink(path)


def _sheet(db, run, language):
    from app.payroll_register import build_payroll_register_xlsx
    payload = build_payroll_register_xlsx(db, run, datetime(2026, 12, 7, 12, 0), language=language)
    return load_workbook(BytesIO(payload)).active


def _rows_with_header(sheet, employee_label):
    rows = [["" if value is None else str(value) for value in row] for row in sheet.iter_rows(values_only=True)]
    for index, row in enumerate(rows):
        if employee_label in row:
            return rows, index
    raise AssertionError(f"no header row carrying {employee_label!r}: {rows[:6]}")


@pytest.mark.parametrize("language", ["ar", "en", "zh"])
def test_a_register_with_no_deduction_anywhere_leaves_both_columns_off(language):
    db, run, _item = _register()
    employee_label, ded_label, carry_label, net_label, base_label = LABELS[language]

    rows, header_index = _rows_with_header(_sheet(db, run, language), employee_label)
    headers = rows[header_index]
    assert ded_label not in headers, f"the {language} sheet still carries the deduction total: {headers}"
    assert carry_label not in headers, f"the {language} sheet still carries the carried-out column: {headers}"
    # The rest of the table is untouched: dropping the two columns must not drop the page's own columns.
    assert base_label in headers and net_label in headers, headers

    from app.payroll_register import build_payroll_register_pdf
    printed = _printed(build_payroll_register_pdf(db, run, datetime(2026, 12, 7, 12, 0), language=language))
    assert _bare(ded_label) not in printed, f"the {language} page still prints the deduction total"
    assert _bare(carry_label) not in printed, f"the {language} page still prints the carried-out column"
    assert _bare(net_label) in printed and _bare(base_label) in printed


@pytest.mark.parametrize("language", ["ar", "en", "zh"])
def test_one_employee_with_a_deduction_and_a_carry_brings_both_columns_back(language):
    db, run, _item = _register(deduction="250", carry="120")
    employee_label, ded_label, carry_label, net_label, _base_label = LABELS[language]

    rows, header_index = _rows_with_header(_sheet(db, run, language), employee_label)
    headers = rows[header_index]
    assert ded_label in headers, f"the {language} sheet lost the deduction total: {headers}"
    assert carry_label in headers, f"the {language} sheet lost the carried-out column: {headers}"
    assert headers.index(ded_label) < headers.index(carry_label) < headers.index(net_label), headers

    row = rows[header_index + 1]
    assert float(row[headers.index(ded_label)]) == 250.0, row
    assert float(row[headers.index(carry_label)]) == 120.0, row
    # The net column prints the stored net_pay, not the net before the carry.
    assert float(row[headers.index(net_label)]) == 6870.0, row

    from app.payroll_register import build_payroll_register_pdf
    printed = _printed(build_payroll_register_pdf(db, run, datetime(2026, 12, 7, 12, 0), language=language))
    assert _bare(ded_label) in printed, f"the {language} page lost the deduction total"
    assert _bare(carry_label) in printed, f"the {language} page lost the carried-out column"
    # The page prints the same figures the sheet carries.
    for figure in ("250", "120", "6,870"):
        assert figure in printed, (language, figure)


def test_the_employee_cell_prints_the_name_above_the_code_and_department():
    """Two paragraphs, not one with a line break: a single Arabic paragraph is re-ordered as a whole and prints its
    second line first, which is how the code and department ended up above the name in the mockup."""
    from app.payroll_register import build_payroll_register_pdf
    db, run, _item = _register()
    lines = [line.strip() for line in
             _printed(build_payroll_register_pdf(db, run, datetime(2026, 12, 7, 12, 0), language="ar")).splitlines()
             if line.strip()]
    name_index = next(index for index, line in enumerate(lines) if EMPLOYEE_NAME in line)
    code_index = next(index for index, line in enumerate(lines) if EMPLOYEE_CODE in line)
    assert name_index < code_index, lines[max(0, min(name_index, code_index) - 2):max(name_index, code_index) + 3]
    assert lines[name_index] == EMPLOYEE_NAME, lines[name_index]
    assert lines[code_index] == f"{EMPLOYEE_CODE} · {DEPARTMENT_LATIN}", lines[code_index]


def test_the_register_footer_names_the_document_in_the_pages_own_language():
    """reviewer3, 8 Dec 2026: the footer called a label with no English or Chinese entry, so the English and Chinese
    registers printed «كشف الرواتب» in Arabic at the foot of every page."""
    import re

    from app.payroll_register import build_payroll_register_pdf
    db, run, _item = _register()
    expected = {"ar": "كشف الرواتب", "en": "Payroll Register", "zh": "工资总表"}
    for language, title in expected.items():
        printed = _printed(build_payroll_register_pdf(db, run, datetime(2026, 12, 7, 12, 0), language=language))
        footers = [line for line in printed.splitlines() if "M.Y. Business Hotel" in line and "07/12/2026" in line]
        assert footers, f"no footer line on the {language} register"
        footer = footers[-1]
        assert title in footer, (language, footer)
        if language != "ar":
            assert not re.search(r"[\u0600-\u06FF]", footer), (language, footer)


def _whole(value) -> Decimal:
    """A sheet cell as whole pounds, whatever float openpyxl hands back."""
    return Decimal(str(int(round(float(value)))))


def test_register_prints_the_rounding_gap_as_a_line_inside_the_earnings():
    """reviewer3's case: 6,000.40 + 100.30 prints 6,000 and 100, so the row needs a rounding line.

    The printed earnings come to 6,100 while the stored net the row must show is 6,101, so the pound prints as its own
    line inside the earnings group, the way the payslip prints it (review of 8 Dec 2026, item 8): the printed lines sum
    to the printed total and the net does not move. The line prints only when a row needs it.
    """
    db, run, item = _register()
    item.base_salary = Decimal("6000.40")
    item.salary_basis = Decimal("6000.40")
    item.attendance_bonus = Decimal("100.30")
    recompute_payroll_item(item, run)
    db.commit()
    assert item.net_pay == Decimal("6101")

    sheet = _sheet(db, run, "ar")
    rows = [["" if value is None else str(value) for value in row] for row in sheet.iter_rows(values_only=True)]
    header = next(row for row in rows if "صافي المستحق" in row)
    at = {name: header.index(name) for name in ("الأساسي بعد التناسب", "مكافأة حضور", "تقريب مستحق", "إجمالي المستحقات", "صافي المستحق")}
    # The gap line sits inside the earnings group, before its total (review of 8 Dec 2026, item 8).
    assert at["تقريب مستحق"] < at["إجمالي المستحقات"]
    body = rows[rows.index(header) + 1]
    assert _whole(body[at["الأساسي بعد التناسب"]]) == 6000
    assert _whole(body[at["مكافأة حضور"]]) == 100
    gap = _whole(body[at["تقريب مستحق"]])
    earn = _whole(body[at["إجمالي المستحقات"]])
    net = _whole(body[at["صافي المستحق"]])
    assert gap == 1 and earn == 6101 and net == 6101
    # the printed lines add up to the printed total, and the net does not move
    assert 6000 + 100 + gap == earn
    assert earn == net
    total = rows[rows.index(header) + 2]
    assert _whole(total[at["تقريب مستحق"]]) == gap
    assert _whole(total[at["إجمالي المستحقات"]]) == earn
    assert _whole(total[at["صافي المستحق"]]) == net

    english = _sheet(db, run, "en")
    english_rows = [["" if value is None else str(value) for value in row] for row in english.iter_rows(values_only=True)]
    assert any("Earnings rounding" in row for row in english_rows)

    from app.payroll_register import build_payroll_register_pdf
    printed = _printed(build_payroll_register_pdf(db, run, datetime(2026, 12, 7, 12, 0), language="ar"))
    # The earnings gap carries its own title now, so a page holding both gaps names the group each belongs to.
    assert "تقريب مستحق" in printed


def test_the_register_and_the_payslip_print_the_same_deductions_total():
    """Review of 8 Dec 2026, item 8: the same month printed 1,985 of deductions on the register and 1,986 on the payslip.

    The gap line now sits inside the deductions on both documents with the same sign, so both print the same total and
    the same net. Basic 6,000.80 prints 6,001, the 1,000.40 deduction prints 1,000 and the stored net 5,000.40 prints
    5,000: the pound the row is short prints as a deduction line on both papers.
    """
    from app.payroll_register import build_payroll_register_pdf
    from app.payslip import build_payslip_pdf
    db, run, item = _register(deduction="1000.40")
    # recompute_payroll_item re-derives the deduction from attendance, so the row is set after it, as the other
    # register tests do: 6,000.80 earned, 1,000.40 deducted, 5,000.40 stored as the net.
    item.base_salary = Decimal("6000.80")
    item.salary_basis = Decimal("6000.80")
    item.net_pay = Decimal("5000.40")
    db.commit()
    register = _printed(build_payroll_register_pdf(db, run, datetime(2026, 12, 7, 12, 0), language="ar"))
    payslip = _printed(build_payslip_pdf(run, item, (Decimal("0"), item.net_pay, "unpaid"),
                                         datetime(2026, 12, 7, 12, 0), language="ar"))
    # Both papers carry the gap as its own line and print the same deduction total: 1,000 + 1.
    assert _bare("تقريب خصم") in register and _bare("فرق التقريب") in payslip
    for printed in (register, payslip):
        assert "1,001" in printed, printed
    # and neither moves the net: 6,001 - 1,001 = 5,000 on both.
    assert "5,000" in register and "5,000" in payslip


def test_register_leaves_the_gap_column_out_when_nothing_needs_it():
    """A register with no rounding gap keeps the column off the page, the same rule the cash column follows."""
    db, run, _item = _register()
    sheet = _sheet(db, run, "ar")
    rows = [["" if value is None else str(value) for value in row] for row in sheet.iter_rows(values_only=True)]
    assert not any(any(name in row for name in ("تقريب مستحق", "تقريب خصم")) for row in rows)


def test_the_three_signature_labels_each_print_in_their_own_block():
    """A merged block keeps only its top-left value, so the labels belong in columns 1, 4 and 7.

    Written at 1, 3 and 5 the second and third fell inside blocks that start before them and were dropped by the merge:
    the printed file carried «إعداد الموارد البشرية» alone (reviewer 3, 8 Dec 2026; measured on the built
    workbook before the fix, A12 had the label and D12 and G12 were empty).
    """
    from app.payroll_register import build_payroll_register_xlsx

    db, run, _item = _register()
    data = build_payroll_register_xlsx(db, run, datetime(2026, 12, 8, 11, 0), "ar")
    sheet = load_workbook(BytesIO(data)).active
    row = next(c.row for c in sheet["A"] if isinstance(c.value, str) and c.value.startswith("إعداد"))
    assert [sheet.cell(row=row, column=column).value for column in (1, 4, 7)] == [
        "إعداد الموارد البشرية", "مراجعة الحسابات", "اعتماد المدير العام"]
    assert sorted((m.min_col, m.max_col) for m in sheet.merged_cells.ranges if m.min_row == row) == [(1, 3), (4, 6), (7, 9)]


def test_a_shortfall_row_prints_its_carry_once_and_no_rounding_gap():
    """The carried amount is part of the row's own arithmetic, so the gap column must not print it a second time.

    Basic 3,000 with a 3,606.78 deduction holds the net at zero and carries 606.78. The old gap formula read the whole
    carry as a rounding difference: 607 printed in «فرق التقريب» beside the same 607 in «مرحَّل إلى الشهر التالي», and
    the column total summed the carries (reviewer 3, 8 Dec 2026). The row must read across as
    earnings - deductions + carried = net.
    """
    from app.payroll_register import build_payroll_register_xlsx

    db, run, item = _register()
    item.salary_basis = Decimal("3000")
    item.base_salary = Decimal("3000")
    item.absence_deduction = Decimal("3606.78")
    item.net_pay = Decimal("0.00")
    item.carried_out_amount = Decimal("606.78")
    db.commit()
    data = build_payroll_register_xlsx(db, run, datetime(2026, 12, 8, 11, 30), "ar")
    rows = [list(row) for row in load_workbook(BytesIO(data)).active.iter_rows(values_only=True)]
    header = next(row for row in rows if "الموظف" in row)
    assert not any(name in header for name in ("تقريب مستحق", "تقريب خصم"))
    wanted = ("إجمالي المستحقات", "إجمالي الخصومات", "مرحَّل إلى الشهر التالي", "صافي المستحق")
    at = {label: header.index(label) for label in wanted}
    body = next(row for row in rows if isinstance(row[0], str) and row[0].startswith(EMPLOYEE_NAME))
    assert [body[at[label]] for label in wanted] == [3000, 3607, 607, 0]
    total = next(row for row in rows if row[0] == "الإجمالي")
    assert [total[at[label]] for label in wanted] == [3000, 3607, 607, 0]
    # and the row reads across: earnings - deductions + carried = net
    assert (body[at[wanted[0]]] - body[at[wanted[1]]] + body[at[wanted[2]]]) == body[at[wanted[3]]]


def test_a_stored_net_that_ignores_a_recorded_deduction_is_refused_not_printed_as_rounding():
    """the rounding column may only hold whole-pound rounding, less than half the row's lines.

    The refused row printed 7,000 earnings, a 250 absence deduction, 120 carried and a 130 "rounding" gap, so a
    deduction of 250 never reached the net and the sheet still read as if it added up. A gap larger than half the
    number of printed money lines is a disagreement between the stored net and the row's own lines, and the register
    refuses to print it (the payslip already refuses it, app/payslip.py).
    """
    import pytest
    from app.payroll_register import PayrollRegisterNotReadable, build_payroll_register_pdf, build_payroll_register_xlsx

    db, run, item = _register(deduction="250", carry="120")
    item.net_pay = Decimal("7000")  # the deduction was recorded after the net was stored and never reached it
    db.commit()

    with pytest.raises(PayrollRegisterNotReadable, match="غير مطابق للأرقام"):
        build_payroll_register_xlsx(db, run, datetime(2026, 12, 7, 12, 0), language="ar")
    with pytest.raises(PayrollRegisterNotReadable, match="غير مطابق للأرقام"):
        build_payroll_register_pdf(db, run, datetime(2026, 12, 7, 12, 0), language="ar")


def _row_cells(printed: str, name: str, labels: list[str]) -> dict[str, str]:
    """Read one employee's printed row cell by cell, matching each value to the column header above it.

    The page is read with its layout kept, so each cell sits under its own header. Matching by position rather than by
    the order the text layer happens to extract in keeps these checks about the printed figure itself.
    """
    lines = printed.splitlines()
    header = next(line for line in lines if all(label in line for label in labels))
    # A column title holds single spaces and columns are separated by runs of them, so this reads every title whole.
    columns = [((match.start() + match.end()) / 2, match.group()) for match in re.finditer(r"\S+(?: \S+)*", header)]
    start = next(index for index, line in enumerate(lines) if name in line)
    row = next(line for line in lines[start + 1:] if line.strip())
    cells: dict[str, str] = {}
    for match in re.finditer(r"\S+", row):
        centre = (match.start() + match.end()) / 2
        title = min(columns, key=lambda column: abs(column[0] - centre))[1]
        cells.setdefault(title, match.group())
    return cells


def test_a_zero_net_prints_a_figure_while_a_zero_gap_keeps_its_dash():
    """A zero net means the employee has nothing due: the sheet prints 0. The rounding gap stays a dash."""
    from app.models import Employee, PayrollItem
    from app.payroll_register import build_payroll_register_pdf
    from app.payroll_workflow import recompute_payroll_item
    db, run, item = _register(deduction="7000")          # net 0, gap 0
    assert Decimal(item.net_pay) == 0
    other = Employee(code="MY-PIN-0002", full_name="موظف ثانٍ", full_name_latin="Second Employee",
                     department_id=1, position="فني صيانة", position_en="Maintenance Technician",
                     hire_date=date(2025, 1, 1), status="active", basic_salary=Decimal("7000"), daily_hours=Decimal("8"))
    db.add(other)
    db.flush()
    second = PayrollItem(payroll_run_id=run.id, employee_id=other.id, employee_name_snapshot=other.full_name,
                         employee_name_latin_snapshot=other.full_name_latin, employee_code_snapshot=other.code,
                         department_name_snapshot="الصيانة", department_name_en_snapshot=DEPARTMENT_LATIN,
                         position_snapshot=other.position, position_en_snapshot=other.position_en,
                         salary_basis=Decimal("7000"), base_salary=Decimal("7000.50"),
                         attendance_bonus=Decimal("0.50"), daily_hours=Decimal("8"))
    db.add(second)
    db.flush()
    recompute_payroll_item(second, run)
    db.commit()
    printed = _printed(build_payroll_register_pdf(db, run, datetime(2026, 12, 7, 12, 0), language="ar"), layout=True)
    # The gap line is present because the second employee needs it, and in this month it sits under the deductions:
    # the printed lines came out a pound above the stored net, so the gap takes the deduction side's title.
    assert _bare("تقريب خصم") in printed
    cells = _row_cells(printed, "سارة", ["صافي المستحق", "تقريب خصم", "خصم الغياب"])
    assert cells["صافي المستحق"] == "0", f"the zero net did not print a figure: {printed!r}"
    assert cells["تقريب خصم"] == "–", f"the zero gap lost its dash: {printed!r}"

def test_a_cell_under_half_a_pound_prints_a_dash():
    """Review of 8 Dec 2026, REG-7: a deduction of 0.40 printed "0" where a zero cell prints a dash.

    The dash belongs to a cell that prints nothing, so the test is on the printed figure: 0.40 prints as zero pounds.
    """
    from app.payroll_register import build_payroll_register_pdf
    db, run, _item = _register(deduction="0.40")
    printed = _printed(build_payroll_register_pdf(db, run, datetime(2026, 12, 7, 12, 0), language="ar"), layout=True)
    cells = _row_cells(printed, "سارة", ["خصم الغياب", "إجمالي الخصومات"])
    assert cells["خصم الغياب"] == "–", f"a deduction under half a pound printed a figure: {printed!r}"
    assert cells["إجمالي الخصومات"] == "–", f"the deduction total did not follow its cell: {printed!r}"


def test_only_the_payment_that_stands_prints_its_date():
    """Review of 8 Dec 2026, REG-6: a corrected payment dated in another month printed two pay dates.

    A superseded row is replaced by the payment that stands, so the sheet prints one date.
    """
    from app.models import PayrollPayment
    from app.payroll_register import build_payroll_register_xlsx
    db, run, item = _register()
    first = PayrollPayment(payroll_item_id=item.id, amount=Decimal("1000"), paid_at=datetime(2026, 12, 5, 9, 0),
                           method="cash", created_by="test")
    db.add(first)
    db.flush()
    second = PayrollPayment(payroll_item_id=item.id, amount=Decimal("1000"), paid_at=datetime(2027, 1, 7, 9, 0),
                            method="cash", created_by="test", superseded_by_payment_id=None)
    db.add(second)
    db.flush()
    first.superseded_by_payment_id = second.id
    db.commit()
    sheet = load_workbook(BytesIO(build_payroll_register_xlsx(db, run, datetime(2026, 12, 8, 11, 0), "ar"))).active
    rows = [list(row) for row in sheet.iter_rows(values_only=True)]
    header = next(row for row in rows if "تاريخ الصرف الفعلي" in row)
    column = header.index("تاريخ الصرف الفعلي")
    body = next(row for row in rows if isinstance(row[0], str) and row[0].startswith(EMPLOYEE_NAME))
    assert body[column] == "07/01/2027", body[column]


@pytest.mark.parametrize("language", ["ar", "en", "zh"])
def test_the_printed_register_carries_the_workbook_notes(language):
    """REG-B (review of 9 Dec 2026): the printed register says it carries the workbook's columns and figures but
    carried neither of its two notes."""
    from app.payroll_register import TEXT, build_payroll_register_pdf
    db, run, _item = _register()
    idx = {"ar": 0, "en": 1, "zh": 2}[language]
    printed = " ".join(_bare(_printed(build_payroll_register_pdf(db, run, datetime(2026, 12, 7, 12, 0),
                                                                 language=language))).split())
    # The Arabic sentence comes back re-ordered by the right-to-left text layer, with punctuation as its own token,
    # so every word is checked bare of punctuation rather than the whole sentence as one string.
    def missing_words(text):
        words = (word.strip("،.:؛") for word in _bare(text).split())
        return [word for word in words if word and word not in printed]

    assert not missing_words(TEXT["note"][idx]), (language, missing_words(TEXT["note"][idx]))
    cells = [str(c.value) for row in _sheet(db, run, language).iter_rows() for c in row if c.value]
    if TEXT["allowance_gap"][idx] in cells:
        assert not missing_words(TEXT["allowance_gap"][idx]), (language, missing_words(TEXT["allowance_gap"][idx]))


@pytest.mark.parametrize("language", ["ar", "en", "zh"])
def test_the_printed_register_carries_the_pay_date_column(language):
    """REG-B: the printed sheet must not drop a column the workbook carries.

    The header is the short approved label, allowed to break over two lines; an unpaid row prints a dash rather than
    the run's planned pay date.
    """
    from app.payroll_register import TEXT, build_payroll_register_pdf
    db, run, _item = _register()
    printed = _printed(build_payroll_register_pdf(db, run, datetime(2026, 12, 7, 12, 0), language=language))
    words = [word.strip("،.:؛") for word in _bare(printed).split()]
    for word in _bare(TEXT["pay_date"][{"ar": 0, "en": 1, "zh": 2}[language]]).split():
        assert word.strip("،.:؛") in words, (language, word)
    assert "—" in words, language


def test_english_and_chinese_read_left_to_right_and_arabic_stays_right_to_left():
    """The column list is written for Arabic and reversed for drawing; en/zh used to draw it reversed too, so an
    English register put the employee on the far right and the net on the far left ."""
    from app.payroll_register import build_payroll_register_pdf
    orders = {
        "en": ("Employee", "Basic after proration", "Total earnings", "Net Due", "Payment"),
        # «支付日期» has to come back as one word: measured in the Arabic face it was narrower than it printed and
        # broke inside its own column.
        "zh": ("员工", "按比例折算后基本工资", "应发总额", "应付净额", "支付日期"),
    }
    for language, order in orders.items():
        db, run, _item = _register()
        text = _printed(build_payroll_register_pdf(db, run, datetime(2026, 12, 7, 12, 0), language=language))
        positions = [text.index(label) for label in order]
        assert positions == sorted(positions), (language, positions)
    # The Arabic sheet is untouched by this: rtl is false only for en and zh, and the plain text layer does not carry
    # reliable visual order for right-to-left text, so its layout stays covered by the tests that read the labels.
