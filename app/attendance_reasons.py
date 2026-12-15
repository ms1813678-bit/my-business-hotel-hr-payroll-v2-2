"""Readable reasons for the machine codes the attendance, fingerprint and security roster screens can show.

Each code is (Arabic, English, Chinese). The Arabic is the primary text. A code with no entry here is a gap:
tests/test_attendance_reasons.py scans the raise sites and fails when a new code is added without one.
Wording proposed by Instinct on 4 Dec 2026 and sent to Mo for approval; Mo can change any sentence with one word.
"""
from __future__ import annotations

import logging
import re

logger = logging.getLogger(__name__)

_LANGS = {"ar": 0, "en": 1, "zh": 2}

# A sentence carries its values as named fields and is filled from the code's own values. When the values did not
# arrive, the owner must not be shown the template: `{date}` and `{employee}` were drawn as they are on the approval
# screen of a security day (16 Dec 2026), which tells the HR user nothing and looks like a broken page.
_PLACEHOLDER = re.compile(r"\{[a-z_][a-z0-9_]*\}")
UNFILLED_REASON_TEXT = {
    "ar": "ملاحظة في هذا السطر تحتاج مراجعة قبل اعتماد اليوم.",
    "en": "A note on this row needs review before the day is approved.",
    "zh": "此行有一条备注，需在批准该日之前复核。",
}

def _file_limits_reason() -> tuple[str, str, str]:
    """The upload-cap sentence, with the four limits read from the constants the parser compares against.

    A limit typed into the sentence goes stale the day the constant changes, and a wrong number in a refusal is worse
    than no number (11 Dec 2026). Same rule as the screens' upload line: the number comes from the constant.
    """
    from app.attendance_import import ATTENDANCE_CSV_MAX_BYTES, RAW_MAX_CELLS, RAW_MAX_COLUMNS, RAW_MAX_ROWS
    from app.upload_limits import megabytes_text

    values = {"rows": RAW_MAX_ROWS, "columns": RAW_MAX_COLUMNS, "cells": RAW_MAX_CELLS,
              "megabytes": megabytes_text(ATTENDANCE_CSV_MAX_BYTES)}
    return tuple(text.format(**values) for text in _FILE_LIMIT_TEXTS)


_FILE_LIMIT_TEXTS = (
    "الملف أكبر من الحد المسموح ({rows} صف أو {columns} عمودًا أو {cells} خلية، أو {megabytes} ميجابايت لملف CSV). "
    "قسّم الملف إلى ملفات أصغر.",
    "The file is larger than allowed ({rows} rows, {columns} columns or {cells} cells, or {megabytes} MB for a CSV "
    "file). Split it into smaller files.",
    "文件超出允许大小（{rows} 行、{columns} 列或 {cells} 个单元格，CSV 文件为 {megabytes} MB）。请拆分成较小的文件。",
)


def format_reason(code, language, **params):
    """The sentence for a code, with its values passed in as values.

    Assembling a sentence by splitting a string cut a guard's name in half the moment the header carried a colon: the
    name is a value, never a field of a joined string (16 Dec 2026).
    """
    entry = REASONS.get(code)
    if entry is None:
        return code
    index = _LANGS.get(language, 0)
    try:
        text = entry[index].format(**params)
    except (KeyError, IndexError):
        return _unfilled_reason(code, language)
    return _no_template(text, code, language)


def _unfilled_reason(code, language: str) -> str:
    """A sentence whose values could not be filled is replaced by one the owner can act on, and the code goes to the log."""
    logger.warning("reason %s was drawn without its values; showing the general sentence", code)
    return UNFILLED_REASON_TEXT[language if language in UNFILLED_REASON_TEXT else "ar"]


def _no_template(text, code, language: str) -> str:
    """Never hand a `{field}` template to a page: either it was filled, or the general sentence replaces it."""
    return _unfilled_reason(code, language) if _PLACEHOLDER.search(text or "") else text


REASONS: dict[str, tuple[str, str, str]] = {
    # ---- backup run messages stored as English text ----
    "No external backup drive has been configured.": (
        "لم يُحدد قرص نسخ احتياطي خارجي. حدد القرص من إعدادات النسخ الاحتياطي ثم أعد المحاولة.",
        "No external backup drive has been set. Choose the drive in the backup settings and try again.",
        "尚未设置外部备份磁盘。请在备份设置中选择磁盘后重试。"),
    "A backup restore is in progress; this backup was skipped.": (
        "استعادة نسخة احتياطية جارية الآن، فتم تخطي هذه النسخة.",
        "A backup restore is in progress, so this backup was skipped.",
        "正在恢复备份，因此跳过了本次备份。"),
    "Backup encryption is not set up; set the backup passphrase first.": (
        "تشفير النسخ الاحتياطي غير مفعّل. حدد عبارة مرور النسخ الاحتياطي أولًا.",
        "Backup encryption is not set up. Set the backup passphrase first.",
        "尚未设置备份加密。请先设置备份口令。"),
    # ---- figures entered by hand ----
    # A screen that answers «مشكلة في هذا السطر» for a mistyped amount, or an English sentence on an Arabic page,
    # tells the owner nothing about what to correct (16 Dec 2026).
    "money_value_is_not_a_number": (
        "المبلغ المدخل ليس رقمًا. اكتب المبلغ بالأرقام، مثل 1200.00، ثم أعد المحاولة.",
        "The amount entered is not a number. Write the amount in digits, such as 1200.00, and try again.",
        "输入的金额不是数字。请用数字填写金额（例如 1200.00），然后重试。"),
    "The number of days must be a number.": (
        "عدد الأيام يجب أن يكون رقمًا. اكتب عدد الأيام بالأرقام، مثل 1 أو 0.5، ثم أعد المحاولة.",
        "The number of days must be a number. Write the days in digits, such as 1 or 0.5, and try again.",
        "天数必须是数字。请用数字填写天数（例如 1 或 0.5），然后重试。"),
    # ---- identities ----
    "ambiguous_employees": (
        "رقم البصمة أو الكود مسجّل لأكثر من موظف. صحّح بيانات أحدهما ثم ارفع الملف من جديد.",
        "The same fingerprint number or code is saved for more than one employee. Correct one of them, then upload the file again.",
        "同一个指纹号或编号登记在多位员工名下。请更正其中一位的资料，然后重新上传文件。"),
    "ambiguous_security_employee_identity": (
        "اسم أو كود أو رقم بصمة أحد موظفي الأمن يطابق موظفًا آخر. صحّح بيانات الموظفين ثم أعد المحاولة.",
        "A security employee's name, code or fingerprint number matches another employee. Fix the employee records and try again.",
        "某位安保员工的姓名、编号或指纹号与其他员工相同。请先修正员工资料，然后重试。"),
    "employee_alias_collision": (
        "كود أو رقم بصمة لأكثر من موظف. صحّح بيانات الموظفين ثم أعد المحاولة.",
        "A code or fingerprint number belongs to more than one employee. Fix the employee records and try again.",
        "同一个编号或指纹号属于多位员工。请先修正员工资料，然后重试。"),
    "employee_aliases_contain_normalization_collisions": (
        "كود أو رقم بصمة لأكثر من موظف بعد توحيد الأرقام والحروف. صحّح بيانات الموظفين ثم أعد المحاولة.",
        "A code or fingerprint number belongs to more than one employee once digits and letters are normalised. Fix the employee records and try again.",
        "统一数字和字母写法后，同一个编号或指纹号属于多位员工。请先修正员工资料，然后重试。"),
    "employee_aliases_required": (
        "لا توجد أكواد أو أرقام بصمة للموظفين لمطابقة الملف.",
        "There are no employee codes or fingerprint numbers to match the file against.",
        "没有可用于匹配文件的员工编号或指纹号。"),
    "no_employee_identifiers_configured": (
        "لا توجد أكواد أو أرقام بصمة للموظفين لمطابقة الملف.",
        "There are no employee codes or fingerprint numbers to match the file against.",
        "没有可用于匹配文件的员工编号或指纹号。"),
    "no_employees": (
        "لا يوجد موظف مسجّل بكود أو رقم بصمة لمطابقة الملف. سجّل الكود أو رقم البصمة في بيانات الموظفين ثم ارفع الملف من جديد.",
        "No employee is registered with a code or fingerprint number to match the file. Save the code or fingerprint number in the employee records, then upload the file again.",
        "没有登记编号或指纹号的员工可用于匹配文件。请在员工资料中登记编号或指纹号，然后重新上传文件。"),
    "no_employees_in_attendance_service_period": (
        "لا يوجد موظفون على رأس العمل في فترة الحضور هذه.",
        "No employees were in service during this attendance period.",
        "本考勤期间没有在职员工。"),
    "attendance_employee_not_found": (
        "الموظف المختار غير موجود في سجل الموظفين. أعد تحميل الصفحة واختر موظفًا من القائمة.",
        "The chosen employee is not in the employee register. Reload the page and choose an employee from the list.",
        "所选员工不在员工名册中。请刷新页面，然后从列表中选择一位员工。"),
    # ---- file and format ----
    "attendance_file_limits": _file_limits_reason(),
    "attendance_workbook_archive_limit": (
        "الملف أكبر من الحد المسموح أو مضغوط بشكل غير معتاد. قسّم الملف إلى ملفات أصغر.",
        "The file is larger than allowed or unusually compressed. Split it into smaller files.",
        "文件超出允许大小或压缩异常。请拆分成较小的文件。"),
    "fingerprint_evidence_scan_limit": (
        "الملف أكبر من الحد المسموح للمراجعة. قسّم الملف إلى ملفات أصغر.",
        "The file is larger than the review limit. Split it into smaller files.",
        "文件超出审核上限。请拆分成较小的文件。"),
    "attendance_headers_not_found": (
        "لم يُقرأ من الملف أي صف حضور: إما أن صف العناوين غير مفهوم (التاريخ والكود أو الاسم وأوقات الدخول والخروج)، أو لا توجد صفوف بيانات بعده. صحّح الملف أو نزّله من الجهاز من جديد.",
        "No attendance row could be read from the file: either the heading row is not understood (date, code or name, and clock-in and clock-out times), or there are no data rows after it. Correct the file, or export it from the device again.",
        "文件中没有读到任何考勤行：要么表头行无法识别（日期、编号或姓名以及上下班时间），要么表头之后没有数据行。请修正文件，或从设备重新导出。"),
    "attendance_import_has_no_valid_dated_events": (
        "لم يُقرأ من الملف أي حدث حضور بتاريخ صالح. تأكد إن عمود التاريخ موجود وتواريخه صحيحة، ثم نزّل الملف من الجهاز من جديد.",
        "No attendance event with a valid date could be read from the file. Check that the date column exists and its dates are valid, then export the file from the device again.",
        "文件中没有读到任何带有效日期的考勤记录。请确认日期列存在且日期正确，然后从设备重新导出文件。"),
    "attendance_date_month_first": (
        "يوجد تاريخ مكتوب بصيغة شهر/يوم (مثل 04/13/2026). التواريخ في الملف يجب أن تكون يوم/شهر/سنة. صحّح الملف وارفعه من جديد.",
        "A date is written month/day (for example 04/13/2026). Dates in the file must be day/month/year. Correct the file and upload it again.",
        "文件中有按月/日写的日期（例如 04/13/2026）。文件中的日期必须是 日/月/年。请更正文件后重新上传。"),
    "date_without_year": (
        "يوجد تاريخ بدون سنة في الملف. اكتب السنة في كل تاريخ وارفع الملف من جديد.",
        "A date in the file has no year. Write the year in every date and upload the file again.",
        "文件中有日期缺少年份。请在每个日期中写明年份，然后重新上传。"),
    "empty_attendance_file": ("الملف فارغ.", "The file is empty.", "文件为空。"),
    "empty_excel_file": ("الملف فارغ.", "The file is empty.", "文件为空。"),
    "empty_file": ("الملف فارغ.", "The file is empty.", "文件为空。"),
    "file_too_large": (
        "حجم الملف أكبر من الحد المسموح. قسّم الملف إلى ملفات أصغر ثم ارفعه من جديد.",
        "The file is larger than the allowed limit. Split it into smaller files, then upload it again.",
        "文件超过允许的大小上限。请拆分成较小的文件，然后重新上传。"),
    "unsupported_attendance_file_extension": (
        "صيغة الملف غير مدعومة. استخدم CSV أو XLS أو XLSX.",
        "This file type is not supported. Use CSV, XLS or XLSX.",
        "不支持该文件格式。请使用 CSV、XLS 或 XLSX。"),
    "unsupported_extension": (
        "صيغة الملف غير مدعومة. استخدم XLS أو XLSX.",
        "This file type is not supported. Use XLS or XLSX.",
        "不支持该文件格式。请使用 XLS 或 XLSX。"),
    "csv_encoding_not_supported": (
        "تعذر قراءة ترميز ملف CSV. احفظه بترميز UTF-8 أو UTF-8 مع BOM أو Windows-1256.",
        "The CSV file encoding could not be read. Save it as UTF-8, UTF-8 with BOM or Windows-1256.",
        "无法读取 CSV 文件的编码。请另存为 UTF-8、带 BOM 的 UTF-8 或 Windows-1256。"),
    "csv_delimiter_not_detected": (
        "تعذر تحديد الفاصل بين أعمدة CSV. احفظ الملف كـCSV مفصول بفاصلة أو فاصلة منقوطة، ثم ارفعه من جديد.",
        "The separator between the CSV columns could not be detected. Save the file as CSV separated by a comma or a semicolon, then upload it again.",
        "无法识别CSV各列之间的分隔符。请将文件保存为以逗号或分号分隔的CSV，然后重新上传。"),
    "invalid_csv_file": (
        "ملف CSV غير سليم: فيه علامات اقتباس غير مكتملة أو صفوف غير متسقة. صحّحه في Excel أو نزّله من النظام من جديد.",
        "The CSV file is malformed: it has unclosed quotation marks or inconsistent rows. Fix it in Excel, or export it from the system again.",
        "CSV文件格式不正确：存在未闭合的引号或不一致的行。请在Excel中修正，或从系统重新导出。"),
    "invalid_or_unsupported_excel_workbook": (
        "الملف تالف أو ليس ملف Excel حقيقيًا. افتحه في Excel، احفظه من جديد بصيغة XLSX، ثم ارفعه.",
        "The file is damaged or is not a real Excel file. Open it in Excel, save it again as XLSX, then upload it.",
        "文件已损坏或不是真正的 Excel 文件。请用 Excel 打开，另存为 XLSX 后再上传。"),
    "invalid_fingerprint_workbook_decode": (
        "الملف تالف أو ليس ملف Excel حقيقيًا. افتحه في Excel، احفظه من جديد بصيغة XLSX، ثم ارفعه.",
        "The file is damaged or is not a real Excel file. Open it in Excel, save it again as XLSX, then upload it.",
        "文件已损坏或不是真正的 Excel 文件。请用 Excel 打开，另存为 XLSX 后再上传。"),
    "invalid_fingerprint_cell_coordinate": (
        "تعذر قراءة خلية في ملف البصمة. راجع الملف الأصلي.",
        "A cell in the fingerprint file could not be read. Check the original file.",
        "无法读取指纹文件中的某个单元格。请检查原始文件。"),
    "unreadable_file": (
        "تعذر قراءة الملف كتقرير بصمات. راجع الملف الأصلي.",
        "The file could not be read as a fingerprint report. Check the original file.",
        "无法将该文件读取为指纹报告。请检查原始文件。"),
    "legacy_xls_support_not_installed": (
        "قراءة ملفات XLS القديمة غير متاحة على هذا الجهاز. احفظ الملف بصيغة XLSX ثم ارفعه.",
        "Old XLS files cannot be read on this computer. Save the file as XLSX and upload it.",
        "此电脑无法读取旧版 XLS 文件。请另存为 XLSX 后再上传。"),
    "unsupported_attendance_source_type": (
        "نوع الملف غير معروف. اختر تقرير البرنامج أو ملف البصمة.",
        "The file type is not known. Choose the program report or the fingerprint file.",
        "文件类型未知。请选择程序报告或指纹文件。"),
    "invalid_report_export": (
        "تعذر تجهيز الملف المطلوب.", "The requested file could not be prepared.", "无法生成所需文件。"),
    # ---- import batches and months ----
    "attendance_source_file_already_imported": (
        "هذا الملف مستورد من قبل.", "This file was already imported.", "该文件已导入过。"),
    "attendance_month_source_already_imported": (
        "تم استيراد ملف من هذا النوع لهذا الشهر بالفعل. لا يمكن استبداله بعد أن اكتملت مراجعته.",
        "A file of this type was already imported for this month. It cannot be replaced once its review is complete.",
        "本月已导入过该类型的文件。审核完成后无法替换。"),
    "attendance_month_already_under_review": (
        "شهر الحضور قيد المراجعة بالفعل ولا يقبل ملفات جديدة.",
        "The attendance month is already under review and does not accept new files.",
        "该考勤月份已在审核中，不再接受新文件。"),
    "attendance_month_not_in_imported_state": (
        "شهر الحضور ليس في مرحلة الاستيراد.", "The attendance month is not at the import stage.",
        "该考勤月份不在导入阶段。"),
    "attendance_import_period_mismatch": (
        "فترة الملفين لا تطابق الشهر المختار. ملف البصمة قد يمتد ليوم واحد بعد نهاية الشهر لوردية ليلية، وغير ذلك يجب أن يغطي أيام الشهر نفسه.",
        "The period of the two files does not match the chosen month. The fingerprint file may run one day past the month end for a night shift, otherwise it must cover the same days as the month.",
        "两个文件的期间与所选月份不一致。指纹文件可因夜班延长至月末后一天，其余情况必须与该月日期一致。"),
    "attendance_import_period_is_invalid": (
        "فترة الملف غير صالحة.", "The period of the file is not valid.", "文件的期间无效。"),
    "attendance_period_is_invalid": (
        "فترة الحضور غير صالحة.", "The attendance period is not valid.", "考勤期间无效。"),
    "attendance_period_already_has_reconciliation_records": (
        "توجد سجلات حضور لهذه الفترة بالفعل.", "Attendance records already exist for this period.",
        "该期间已存在考勤记录。"),
    "attendance_import_batch_has_unresolved_issues": (
        "ملف الاستيراد فيه مشكلات لم تُحل بعد. احلّها أولًا.",
        "The imported file still has unresolved issues. Resolve them first.",
        "导入的文件仍有未解决的问题。请先处理。"),
    "attendance_import_batch_not_open_for_issue_resolution": (
        "لا يمكن حل مشكلات هذا الاستيراد الآن.", "The issues of this import cannot be resolved now.",
        "现在无法处理该次导入的问题。"),
    "attendance_import_issue_already_resolved": (
        "هذه المشكلة محلولة بالفعل.", "This issue is already resolved.", "该问题已处理。"),
    "attendance_import_issue_not_found": (
        "المشكلة غير موجودة.", "The issue was not found.", "未找到该问题。"),
    "attendance_import_issue_not_identity_resolvable": (
        "هذه المشكلة ليست مشكلة هوية موظف، فلا تُحل باختيار موظف.",
        "This issue is not an employee identity problem, so choosing an employee does not resolve it.",
        "该问题不是员工身份问题，选择员工无法解决。"),
    "attendance_import_persistence_conflict": (
        "تعذر حفظ الاستيراد لأن بياناته تتعارض مع بيانات محفوظة. أعد المحاولة، وإن تكرر راجع الملف.",
        "The import could not be saved because its data conflicts with saved data. Try again, and if it repeats check the file.",
        "无法保存导入，因为其数据与已保存的数据冲突。请重试，若再次出现请检查文件。"),
    "attendance_issue_resolving_admin_required": (
        "يلزم مسؤول معتمد لحل المشكلة.", "An authorised admin is required to resolve the issue.",
        "解决该问题需要有权限的管理员。"),
    "attendance_unknown_employee_source_punches_not_found": (
        "لم توجد بصمات لهذا الاسم أو الكود في الملف.",
        "No punches were found for this name or code in the file.",
        "文件中未找到该姓名或编号的打卡记录。"),
    "fingerprint_import_period_matches_multiple_program_months": (
        "فترة ملف البصمة تقع في أكثر من شهر مستورد. ارفع ملف بصمة لشهر واحد.",
        "The fingerprint file period falls in more than one imported month. Upload a fingerprint file for one month.",
        "指纹文件的期间跨越多个已导入的月份。请上传单个月份的指纹文件。"),
    "program_report_batch_not_found": (
        "ملف تقرير البرنامج غير موجود.", "The program report file was not found.", "未找到程序报告文件。"),
    "fingerprint_batch_not_found": (
        "ملف البصمة غير موجود.", "The fingerprint file was not found.", "未找到指纹文件。"),
    "no_attendance_proposals_generated": (
        "لم يُنشأ أي سجل مقترح من هذين الملفين.", "No suggested records were created from these two files.",
        "这两个文件未生成任何建议记录。"),
    "invalid_attendance_proposal_status": (
        "حالة السجل المقترح غير صالحة.", "The status of the suggested record is not valid.", "建议记录的状态无效。"),
    "attendance_proposal_work_date_required": (
        "تاريخ العمل مطلوب للسجل المقترح.", "A work date is required for the suggested record.",
        "建议记录需要工作日期。"),
    "attendance_bulk_month_required": (
        "اختر شهر الحضور أولًا.", "Choose the attendance month first.", "请先选择考勤月份。"),
    "attendance_bulk_month_not_under_review": (
        "شهر الحضور ليس قيد المراجعة.", "The attendance month is not under review.", "该考勤月份不在审核中。"),
    "authenticated_active_admin_required": (
        "سجّل الدخول بحساب مسؤول نشط.", "Sign in with an active admin account.", "请使用有效的管理员账号登录。"),
    "shift_pattern_requires_start_and_end_times": (
        "نمط الوردية يحتاج وقت بداية ووقت نهاية.", "A shift pattern needs a start time and an end time.",
        "班次模板需要开始时间和结束时间。"),
    # ---- security roster ----
    "security_department_not_configured": (
        'مفيش قسم نشط اسمه قسم الأمن، فمش ممكن نحدد موظفي الأمن. من شاشة الموظفين ← الأقسام، أنشئ قسمًا اسمه Security أو Security Dept أو الأمن، أو غيّر اسم قسم الأمن إلى أحد الأسماء دي، وتأكد إنه نشط، وبعدين أعد المحاولة.', 'No active department is the security department, so the security staff cannot be identified. On the employees screen under Departments, create a department named Security, Security Dept or Security Department, or rename the security department to one of those names, make sure it is active, then try again.', '没有在职的安保部门，因此无法确定安保员工。请在员工页面的「部门」中新建名为 Security、Security Dept 或 Security Department 的部门，或将安保部门改为上述名称并设为启用，然后重试。'),
    "security_department_must_have_at_least_two_active_employees": (
        "قسم الأمن يحتاج موظفين اثنين نشطين على الأقل.", "The security department needs at least two active employees.",
        "安保部门至少需要两名在职员工。"),
    "security_employee_identifiers_are_ambiguous_for_excel_mapping": (
        "اسم أو كود أو رقم بصمة أحد موظفي الأمن يطابق موظفًا آخر في الجدول. صحّح بيانات الموظفين ثم أعد المحاولة.",
        "A security employee's name, code or fingerprint number matches another employee in the roster. Fix the employee records and try again.",
        "某位安保员工的姓名、编号或指纹号与排班表中的其他员工相同。请先修正员工资料，然后重试。"),
    "security_employee_identifiers_must_resolve_to_at_least_two_employees": (
        "أسماء أو أكواد موظفي الأمن لا تطابق موظفين اثنين على الأقل.",
        "The security employee names or codes do not match at least two employees.",
        "安保员工的姓名或编号未能匹配至少两名员工。"),
    "aliases_must_resolve_to_at_least_two_unique_security_employees": (
        "أسماء أو أكواد موظفي الأمن لا تطابق موظفين اثنين على الأقل.",
        "The security employee names or codes do not match at least two employees.",
        "安保员工的姓名或编号未能匹配至少两名员工。"),
    "security_roster_requires_at_least_two_guards": (
        "جدول الأمن يحتاج حارسين يعملان على الأقل في كل يوم.",
        "The security roster needs at least two guards working every day.",
        "安保排班表每天至少需要两名保安上班。"),
    "security_roster_month_mismatch": (
        "الملف لشهر {month} وفيه صف بتاريخ {date} خارجه. ارفع ملف الشهر الصحيح.",
        "The file is for {month} but has a row dated {date} outside it. Upload the file for the right month.",
        "该文件属于 {month}，但其中有一行日期 {date} 不在该月内。请上传正确月份的文件。"),
    "supplied_schedule_windows_overlap": (
        "نوافذ الإعداد المختارة متداخلة فعلاً: نافذة تبدأ قبل أن تنتهي الأخرى. راجع أوقات الشيفتات أو ادمجهما.",
        "The selected schedule windows genuinely overlap: one starts before the other ends. Check the shift times or merge them.",
        "所选排班时间窗确实重叠：一个在另一个结束前开始。请核对班次时间或将其合并。"),
    "occurrence_shared_between_windows": (
        "بصمة واقعة على اللحظة التي تلتقي فيها نافذتان بالضبط. تُحتسب مرة واحدة ولا تُنسب إلى واحدة منهما، ولا تمنع اعتماد اليوم؛ لو كان اتجاه البصمة مهمًا افحصها يدويًا أو افصل بين النافذتين بدقيقة.",
        "A punch falls exactly on the instant where two windows meet. It is counted once, assigned to neither window, and does not block approving the day; if its direction matters, review it by hand or separate the two windows by a minute.",
        "有一条打卡正好落在两个时间窗相接的那一刻。它只计一次，不归入任何一个时间窗，也不妨碍批准该日；如方向重要，请人工复核或将两个时间窗错开一分钟。"),
    "missing_date_for_guard": (
        "تاريخ ناقص عند حارس: {date} مش موجود في ورقة {employee}. راجع الورقة واعتمد اليوم بعد المراجعة.",
        "A date is missing for one guard: {date} is not in {employee}'s sheet. Check that sheet and approve the day after review.",
        "某位保安缺少日期：{date} 不在 {employee} 的工作表中。请核对该工作表并在复核后批准该日。"),
    "missing_date_in_the_month": (
        "يوم كامل ناقص من الملف: {date} مش موجود في أي صف. راجع الملف قبل الاعتماد.",
        "A whole day is missing from the file: {date} has no row. Check the file before approving.",
        "文件中缺少一整天：{date} 没有任何行。请在批准前核对文件。"),
    "security_roster_no_export_reference": (
        "تنبيه: الملف ليس مُصدَّراً من النظام (لا يوجد مرجع تصدير)، فلم يُتحقق من الشهر.",
        "Note: this file was not exported from the system (no export reference), so its month was not checked.",
        "提示：该文件不是从系统导出的（没有导出编号），因此未核对月份。"),
    "security_roster_header_not_found": (
        "لم يتم العثور على عناوين جدول الأمن (التاريخ وأسماء الموظفين).",
        "The security roster headings (date and employee names) were not found.",
        "未找到安保排班表的标题（日期和员工姓名）。"),
    "excel_columns_must_match_all_active_security_employees": (
        "أعمدة الملف يجب أن تطابق كل موظفي الأمن النشطين.",
        "The file columns must match every active security employee.",
        "文件的列必须与所有在职安保员工一一对应。"),
    "excel_employee_id_not_in_active_security_team": (
        "يوجد في الملف موظف ليس ضمن فريق الأمن النشط.",
        "The file has an employee who is not in the active security team.",
        "文件中有员工不在当前在职的安保团队中。"),
    "duplicate_security_employee_columns": (
        "يوجد موظف أمن مكرر في أعمدة الملف.", "A security employee appears twice in the file columns.",
        "文件的列中有安保员工重复出现。"),
    "daily_roster_employee_mapping_is_incomplete": (
        "لم تُطابق كل أعمدة الجدول بموظفي الأمن.",
        "Not every roster column was matched to a security employee.",
        "排班表的列未能全部匹配到安保员工。"),
    "roster_employee_set_changed_since_preview": (
        "تغيّر موظفو الأمن بعد المعاينة. ارفع الملف وعاينه من جديد.",
        "The security employees changed after the preview. Upload and preview the file again.",
        "预览之后安保员工发生了变化。请重新上传并预览文件。"),
    "unknown_or_mismatched_security_employee_column": (
        "يوجد عمود في الملف لا يطابق أي موظف أمن نشط.",
        "A column in the file does not match any active security employee.",
        "文件中有一列未匹配任何在职安保员工。"),
    "security_roster_date_already_has_assignments_review_before_replacing": (
        "هذا اليوم له جدول أمن محفوظ بالفعل. راجعه قبل استبداله.",
        "This day already has a saved security roster. Review it before replacing it.",
        "该日期已有保存的安保排班。替换前请先查看。"),
    "security_roster_day_not_ready_for_approval": (
        "يوم جدول الأمن غير جاهز للاعتماد.", "This security roster day is not ready for approval.",
        "该安保排班日尚不能批准。"),
    "security_roster_day_requires_manual_correction": (
        "يوم جدول الأمن يحتاج تصحيحًا يدويًا قبل الاعتماد.",
        "This security roster day needs a manual correction before approval.",
        "该安保排班日批准前需要手动更正。"),
    "security_roster_import_issues_block_day_approval": (
        "في ملف جدول الأمن مشكلات تمنع اعتماد هذا اليوم.",
        "The security roster file has issues that block approving this day.",
        "安保排班文件中有问题，无法批准该日。"),
    "security_roster_approval_conflict_or_persistence_failure": (
        "تعذر حفظ اعتماد جدول الأمن لأنه يتعارض مع بيانات محفوظة. أعد المعاينة وحاول مرة أخرى.",
        "The security roster approval could not be saved because it conflicts with saved data. Preview again and retry.",
        "无法保存安保排班的批准，因为它与已保存的数据冲突。请重新预览后重试。"),
    "security_roster_coverage_gap_or_overlap": (
        "ورديات الأمن لا تغطي 24 ساعة دون فجوات أو تداخل.",
        "The security shifts do not cover 24 hours without gaps or overlaps.",
        "安保班次未能无缺口、无重叠地覆盖 24 小时。"),
    "security_roster_invalid_interval": (
        "فترة وردية أمن غير صالحة.", "A security shift interval is not valid.", "安保班次的时间段无效。"),
    "security_roster_shift_count_invalid": (
        "عدد ورديات الأمن غير صالح لعدد الحراس.", "The number of security shifts is not valid for the number of guards.",
        "安保班次数量与保安人数不符。"),
    "security_roster_shift_duration_invalid": (
        "مدة وردية الأمن غير صالحة.", "A security shift length is not valid.", "安保班次的时长无效。"),
    "security_roster_shift_pattern_missing": (
        "لا يوجد نمط وردية مطابق في جدول الأمن.", "No matching shift pattern exists for the security roster.",
        "安保排班表中没有匹配的班次模板。"),
    "security_roster_shift_pattern_wrong_department": (
        "نمط الوردية ليس من قسم الأمن.", "The shift pattern does not belong to the security department.",
        "该班次模板不属于安保部门。"),
    "security_roster_duplicate_employee": (
        "موظف أمن مكرر في اليوم نفسه.", "A security employee appears twice on the same day.",
        "同一天有安保员工重复出现。"),
    "security_roster_employee_not_active": (
        "موظف الأمن غير نشط.", "The security employee is not active.", "该安保员工未在职。"),
    # ---- issue lines shown beside a row or a day (existing approved Arabic labels where one exists) ----
    "unknown_employee": ("رقم أو اسم الموظف غير معروف", "Employee number or name not recognised", "员工编号或姓名未知"),
    "invalid_or_missing_date": ("تاريخ مفقود أو غير صالح", "Date missing or invalid", "日期缺失或无效"),
    "invalid_time_value": ("وقت بصمة غير صالح", "Invalid punch time", "打卡时间无效"),
    "duplicate_punch": ("بصمة مكررة تم استبعادها", "Duplicate punch excluded", "重复打卡已排除"),
    "invalid_row_column_count": (
        "عدد أعمدة أحد الصفوف لا يطابق عدد أعمدة العناوين. صحّح الصف أو نزّل الملف من النظام من جديد.",
        "One row has a different number of columns than the heading row. Correct the row, or export the file from the system again.",
        "有一行的列数与表头行不一致。请修正该行，或从系统重新导出文件。"),
    "duplicate_date": ("تاريخ مكرر", "Duplicate date", "重复日期"),
    "missing_day_columns": (
        "أعمدة الأيام لا تغطي كل أيام الفترة المطلوبة. تأكد إن الملف فيه عمود لكل يوم في الشهر، أو نزّله من الجهاز من جديد.",
        "The day columns do not cover every day of the required period. Check that the file has a column for each day of the month, or export it from the device again.",
        "日期列未覆盖所需期间的每一天。请确认文件中有该月每一天的一列，或从设备重新导出。"),
    "missing_or_invalid_shift_value": (
        "وقت بداية الوردية مفقود أو غير صالح. اكتب وقتًا مثل 08:00 أو OFF.",
        "The shift start time is missing or not valid. Write a time such as 08:00 or OFF.",
        "班次开始时间缺失或无效。请填写如 08:00 的时间，或 OFF。"),
    "unknown_security_employee_header": (
        "عنوان عمود في الملف لا يطابق أي موظف أمن.", "A column heading in the file does not match any security employee.",
        "文件中有列标题未匹配任何安保员工。"),
    "duplicate_employee_header": (
        "اسم موظف مكرر في عناوين الأعمدة.", "An employee name is repeated in the column headings.",
        "列标题中有员工姓名重复。"),
    "no_valid_roster_rows": (
        "لا توجد صفوف صالحة في جدول الأمن.", "The security roster has no valid rows.", "安保排班表中没有有效的行。"),
    "security_shifts_must_cover_24_hours_without_gaps_or_overlaps": (
        "ورديات الأمن لا تغطي 24 ساعة دون فجوات أو تداخل.",
        "The security shifts do not cover 24 hours without gaps or overlaps.",
        "安保班次未能无缺口、无重叠地覆盖 24 小时。"),
    "daily_security_working_count_must_cover_full_day": (
        "عدد حراس الأمن العاملين في هذا اليوم لا يكفي لتغطية اليوم كاملًا.",
        "Not enough security guards are working this day to cover the full day.",
        "当天上班的保安人数不足以覆盖全天。"),
    "invalid_shift_start_for_employee": (
        "وقت بداية الوردية غير صالح لأحد الموظفين.", "The shift start time is not valid for one employee.",
        "某位员工的班次开始时间无效。"),
    "shift_pattern_resolution_missing": (
        "لا يوجد نمط وردية مطابق لهذا الوقت.", "No shift pattern matches this time.", "没有与该时间匹配的班次模板。"),
    "shift_pattern_resolution_ambiguous": (
        "أكثر من نمط وردية يطابق هذا الوقت.", "More than one shift pattern matches this time.",
        "有多个班次模板与该时间匹配。"),
    "security_roster_shift_pattern_missing_or_ambiguous": (
        "نمط الوردية مفقود أو مكرر في جدول الأمن.", "The shift pattern is missing or repeated in the security roster.",
        "安保排班表中的班次模板缺失或重复。"),
    "security_roster_assignment_missing": (
        "لا يوجد تعيين لهذا الموظف في جدول الأمن.", "This employee has no assignment in the security roster.",
        "该员工在安保排班表中没有安排。"),
    "security_roster_assignment_identity_mismatch": (
        "تعيين جدول الأمن لا يطابق الموظف.", "The security roster assignment does not match the employee.",
        "安保排班安排与该员工不符。"),
    "no_active_shift_patterns": (
        "لا توجد أنماط ورديات مفعّلة.", "There are no active shift patterns.", "没有已启用的班次模板。"),
    "matching_margins_not_configured": (
        "هامش مطابقة الوردية غير مُعدّ.", "The shift matching margin is not set up.", "未设置班次匹配的时间余量。"),
    "outside_non_overlapping_matching_window": (
        "وقت البصمة الأولى خارج نافذة أي وردية.", "The first punch is outside every shift window.",
        "第一次打卡不在任何班次的时间窗口内。"),
    "multiple_shifts_within_matching_window": (
        "وقت البصمة الأولى يطابق أكثر من وردية.", "The first punch matches more than one shift.",
        "第一次打卡与多个班次匹配。"),
    "duplicate_or_indistinguishable_shift_start_times": (
        "ورديتان لهما وقت البداية نفسه، فلا يمكن التمييز بينهما.",
        "Two shifts have the same start time, so they cannot be told apart.",
        "有两个班次的开始时间相同，无法区分。"),
    "first_punch_may_belong_to_previous_overnight_shift": (
        "أول بصمة قد تكون انصراف وردية ليلية من اليوم السابق.",
        "The first punch may be the end of the previous day's night shift.",
        "第一次打卡可能是前一天夜班的下班打卡。"),
    # ---- the returned-week screen's refusal codes (SCH-3, 9 Dec 2026) ----
    # Nineteen of these twenty-one codes reached the user as the raw English code in every language, because the catalog
    # carried only empty_file and file_too_large. Each sentence says what the person holding the file should do.
    "foreign_workbook": (
        "الملف ليس ملف أسبوع هذا الجدول. نزّل الأسبوع من الشاشة وابعته من جديد.",
        "This file is not this schedule's own week. Download the week from this screen and send it again.",
        "此文件不是本班表的当周文件。请从本页面下载该周文件后重新上传。"),
    "wrong_department": (
        "الملف يخص قسمًا آخر. تأكد من القسم قبل الرفع.",
        "The file belongs to another department. Check the department before uploading.",
        "此文件属于其他部门。上传前请确认部门。"),
    "wrong_week": (
        "الملف يخص أسبوعًا آخر. تأكد من تاريخ الأسبوع قبل الرفع.",
        "The file belongs to another week. Check the week's date before uploading.",
        "此文件属于其他周。上传前请确认该周日期。"),
    "manifest_missing": (
        "الملف لا يحمل بيانات التصدير. نزّل الأسبوع من الشاشة من جديد.",
        "The file carries no export record. Download the week from this screen again.",
        "文件缺少导出信息。请从本页面重新下载该周。"),
    "manifest_invalid": (
        "بيانات التصدير في الملف غير مقروءة. نزّل الأسبوع من الشاشة من جديد.",
        "The export record in the file cannot be read. Download the week from this screen again.",
        "文件中的导出信息无法读取。请从本页面重新下载该周。"),
    "manifest_layout": (
        "موضع بيانات التصدير في الملف تغيّر. لا تعدّل الملف قبل إعادته.",
        "The export record has moved inside the file. Do not change the file before returning it.",
        "文件中的导出信息位置已变。回传前请勿修改文件。"),
    "manifest_version": (
        "الملف من نسخة أخرى من البرنامج. نزّله من الشاشة الحالية.",
        "The file comes from another version of the program. Download it from the current screen.",
        "此文件来自程序的其他版本。请从当前页面下载。"),
    "manifest_export_id": (
        "رقم التصدير في الملف لا يطابق الملف. نزّله من الشاشة من جديد.",
        "The export number in the file does not match the file. Download it from the screen again.",
        "文件中的导出编号与文件不符。请从页面重新下载。"),
    "manifest_department": (
        "القسم في بيانات التصدير لا يطابق القسم المطلوب. نزّل الأسبوع من الشاشة من جديد.",
        "The department in the export record does not match the one required. Download the week from the screen again.",
        "导出信息中的部门与所需部门不符。请从页面重新下载本周。"),
    "manifest_employees": (
        "قائمة الموظفين في الملف تغيّرت. نزّل الأسبوع من جديد.",
        "The employee list in the file has changed. Download the week again.",
        "文件中的员工名单已变更。请重新下载该周。"),
    "manifest_week_start": (
        "تاريخ بداية الأسبوع في بيانات التصدير لا يطابق الملف. نزّل الأسبوع من الشاشة من جديد.",
        "The week start in the export record does not match the file. Download the week from the screen again.",
        "导出信息中的周起始日期与文件不符。请从页面重新下载本周。"),
    "manifest_sheet_missing": (
        "ورقة بيانات التصدير غير موجودة في الملف. لا تحذف أي ورقة.",
        "The export record sheet is missing from the file. Do not delete any sheet.",
        "文件中缺少导出信息工作表。请勿删除任何工作表。"),
    "manifest_duplicate_key": (
        "بيانات التصدير مكرّرة في الملف. نزّله من الشاشة من جديد.",
        "The export record appears twice in the file. Download it from the screen again.",
        "文件中的导出信息重复。请从页面重新下载。"),
    "week_sheet_missing": (
        "ورقة الأسبوع غير موجودة. لا تحذف أي ورقة قبل إعادة الملف.",
        "The week sheet is missing. Do not delete any sheet before returning the file.",
        "缺少周表。回传文件前请勿删除任何工作表。"),
    "week_grid_missing": (
        "جدول الأيام والموظفين غير مكتمل. لا تحذف صفوفًا أو أعمدة.",
        "The days-and-employees grid is incomplete. Do not delete rows or columns.",
        "日期与员工表格不完整。请勿删除行或列。"),
    "tampered_workbook": (
        "تغيّر جزء من الملف لا يجوز تعديله. نزّل الأسبوع من الشاشة من جديد.",
        "A part of the file that must not change has changed. Download the week from the screen again.",
        "文件中不允许改动的部分已被修改。请从页面重新下载该周。"),
    "unreadable_workbook": (
        "الملف غير مقروء. تأكد أنه ملف Excel سليم ثم أعد الرفع.",
        "The file cannot be read. Make sure it is a valid Excel file and upload it again.",
        "文件无法读取。请确认是有效的 Excel 文件后重新上传。"),
    "unsafe_workbook": (
        "الملف يحتوي على ما لا يُسمح به. أعد تنزيله من الشاشة دون تعديل.",
        "The file contains something that is not allowed. Download it from the screen again without changes.",
        "文件包含不允许的内容。请从页面重新下载，勿作修改。"),
    # The cell-level issues the returned week reports beside a row and a cell.
    "unknown_employee_code": (
        "كود الموظف غير معروف. راجع كود الموظف في الشيت.",
        "The employee code is unknown. Check the employee code in the sheet.",
        "员工编号无法识别。请核对该表格中的员工编号。"),
    "invalid_time": (
        "وقت الوردية غير مقروء. اكتب الوقت مثل 08:00 أو اترك الخلية فارغة.",
        "The shift time cannot be read. Write the time as 08:00 or leave the cell empty.",
        "班次时间无法读取。请按 08:00 格式填写，或留空该单元格。"),
    "unknown_leave": (
        "اسم الإجازة غير معروف. اكتب اسمًا من أنواع الإجازات المسجلة.",
        "The leave name is unknown. Use a leave type that is recorded in the system.",
        "假期名称无法识别。请使用系统中已登记的假期类型。"),
    "invalid_cell_value": (
        "قيمة الخلية غير مقروءة. اكتب وردية أو إجازة أو راحة.",
        "The cell value cannot be read. Write a shift, a leave or a day off.",
        "单元格内容无法读取。请填写班次、假期或休息。"),
    "formula_is_not_day_evidence": (
        "الخلية معادلة وليست يومًا مسجلًا. اكتب اليوم مباشرة.",
        "The cell is a formula, not a recorded day. Write the day directly.",
        "该单元格是公式，不是已登记的日期。请直接填写。"),
    "issues_must_be_cleared": (
        "صحّح الملاحظات الظاهرة ثم ارفع الملف من جديد.",
        "Correct the issues shown, then upload the file again.",
        "请先更正显示的问题，然后重新上传文件。"),
    "excel_import_issues_blocking": (
        "في الملف مشكلات تمنع المتابعة. صحّحها وارفع الملف من جديد.",
        "The file has issues that block going on. Correct them and upload the file again.",
        "文件中有阻碍继续的问题。请更正后重新上传。"),
}

# Codes that carry a suffix (code:detail). Only the code part is read; the detail is never shown.
#
# A hand-kept tuple missed the security codes that carry a date and parameters
# (security_roster_shift_count_invalid:2026-12-01:expected_at_least=2:actual=0), so the raw code reached the owner
# instead of the sentence that already existed in all three languages: the HR user could not create the month at all
# and was told something in a form they could not act on (10 Dec 2026). The tuple is now only the extra names
# whose readable text comes from another map; a suffix is stripped whenever its head is a code this module knows.
_PREFIX_CODES = ("unknown_or_mismatched_security_employee_column", "security_roster_coverage_gap_or_overlap",
                 "security_roster_invalid_interval", "invalid_shift_start_for_employee",
                 "shift_pattern_resolution_missing", "shift_pattern_resolution_ambiguous")

AMBIGUOUS_WITH_NAMES = (
    "رقم البصمة أو الكود نفسه مسجّل لأكثر من موظف: {names}. صحّح بيانات أحدهما ثم أعد رفع الملف.",
    "The same fingerprint number or code is saved for more than one employee: {names}. Correct one of them and upload the file again.",
    "同一个指纹号或编号登记在多位员工名下：{names}。请更正其中一位的资料，然后重新上传文件。",
)


def attendance_reason(exc, language: str) -> str | None:
    """Readable reason for an attendance error, or None when the code has no entry."""
    text = str(exc)
    index = _LANGS.get(language, 0)
    names = getattr(exc, "employees", None)
    if names and text in {"employee_identifiers_are_ambiguous_for_attendance_import", "ambiguous_employees"}:
        shown = "، ".join(f"{name} ({code})" for name, code in names) if language == "ar" else \
            ", ".join(f"{name} ({code})" for name, code in names)
        return AMBIGUOUS_WITH_NAMES[index].format(names=shown)
    if text == "employee_identifiers_are_ambiguous_for_attendance_import":
        return REASONS["ambiguous_employees"][index]
    if text.startswith("security_roster_month_mismatch:"):
        parts = text.split(":")
        return REASONS["security_roster_month_mismatch"][index].format(month=parts[1], date=parts[2])
    if text.startswith("Department files missing for the month: "):
        listed = tuple(n for n in text.split(": ", 1)[1].split(", ") if n)
        return known_reason_for_missing(listed, language)
    head = text.split(":", 1)[0]
    code = head if head in REASONS or head in _PREFIX_CODES else text
    entry = REASONS.get(code)
    if entry is None:
        # The rest-day refusals are raised by the attendance workflow and worded once, in the comparator's table.
        from app.threeway_text import sentence_triplet
        entry = sentence_triplet(code)
    if entry is not None:
        return _no_template(entry[index], code, language)
    from app.ai_error_display import known_reason
    return known_reason(exc, language) if isinstance(exc, BaseException) else None


def known_reason_for_missing(departments, language: str) -> str:
    base = {"ar": "ملفات الأقسام غير مستوردة لهذا الشهر: ", "zh": "本月部门文件尚未导入："}.get(
        language, "Department files not imported for this month: ")
    return base + ", ".join(departments)  # department names stay English in every language


# A stored code that no map knows yet must never reach the owner as itself: the screen shows a
# sentence and the code goes to the log. A sentence with spaces in it is already readable and stays as it is.
UNMAPPED_CODE_TEXT = {
    "ar": "مشكلة في هذا السطر",
    "en": "Problem in this row",
    "zh": "此行有问题",
}
_CODE_LIKE = re.compile(r"^[a-z][a-z0-9_]{2,60}$")


def reason_text(value, language: str) -> str:
    """Readable text for a stored issue code or error string; an unmapped code becomes a sentence, never the code."""
    if not isinstance(value, str):
        return value
    shown = attendance_reason(ValueError(value), language)
    if shown is not None:
        return shown
    if _CODE_LIKE.match(value):
        logger.warning("stored code shown to the owner without a label: %s", value)
        return UNMAPPED_CODE_TEXT[language if language in UNMAPPED_CODE_TEXT else "ar"]
    return value


def issue_reason(issue, language: str) -> str:
    """The sentence for an import issue, written from its code and its own values.

    An issue travels as a code plus the values that belong to it, and every screen that draws one has to fill them.
    Only the preview route did, so the approval route redrew the freshly parsed list untouched and the HR user read
    `{date}` and `{employee}` on the screen that approves a security day (16 Dec 2026).
    """
    if isinstance(issue, dict):
        code = issue.get("code")
        params = issue.get("params") or {}
        fallback = issue.get("reason")
    else:
        code = getattr(issue, "code", None)
        params = getattr(issue, "params", None) or {}
        fallback = getattr(issue, "reason", None)
    if isinstance(code, str) and code and isinstance(params, dict):
        text = format_reason(code, language, **params)
        if text != code:
            return text
    return reason_text(fallback if isinstance(fallback, str) else code, language)


def reason_for(exc, request) -> str:
    """The reason a user reads for an error: a mapped sentence in the request language, else the raw text (never hidden)."""
    language = getattr(getattr(request, "state", None), "language", "ar")
    return attendance_reason(exc, language) or str(exc)


_KNOWN_TEXTS = None


def is_reason_text(value) -> bool:
    """True when value is one of this module's own sentences, in any language (so an English or Chinese page keeps its reason)."""
    global _KNOWN_TEXTS
    if _KNOWN_TEXTS is None:
        _KNOWN_TEXTS = {text for entry in REASONS.values() for text in entry}
    return isinstance(value, str) and value in _KNOWN_TEXTS
