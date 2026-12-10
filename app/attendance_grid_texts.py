"""Arabic, English and Chinese wording for the monthly attendance grid reader.

The reader holds two kinds of text the owner can see: the reason a day is missing evidence, and the reason a
whole file was refused. Both live here in three languages, because the owner's rule is that every page reads
in one language with nothing left in Arabic on the English or Chinese screen.

`catalogs()` returns the English and Chinese tables keyed by the Arabic sentence, the shape `app.i18n`
merges from `print_texts`, `help_texts` and `ai_labels`.
"""

TRIPLES = (
    # Why one day is missing evidence rather than a working day.
    ('الصف واقف قبل آخر عمود يوم، فالباقي مش دليل إنه فاضي',
     'The row stops before the last day column, so the rest is not evidence of a blank.',
     '该行在最后一个日期列之前结束，因此其余部分不能证明为空白。'),
    ('الموظف مش معروف في القاعدة',
     'The employee is not known in the register.',
     '该员工不在名册中。'),
    ('فيه أكتر من موظف بنفس الكود أو الاسم',
     'More than one employee carries this code or name.',
     '多名员工使用相同的编号或姓名。'),
    ('الصف مفيهوش كود موظف',
     'The row carries no employee code.',
     '该行没有员工编号。'),
    ('اليوم بره فترة خدمة الموظف',
     'The day falls outside the employee service period.',
     '该日期不在员工的服务期内。'),
    ('تاريخ تعيين الموظف مش موجود، فمينفعش نحدد أي يوم شغل',
     'The employee has no hire date, so no day of the month can be settled as work.',
     '该员工没有入职日期，因此本月的任何日期都无法确定为工作日。'),
    ('اليوم بره فترة خدمة الموظف وعليه حرف، فمحتاج مراجعة',
     'The day is outside the employee service period and carries a letter, so it needs review.',
     '该日期不在员工的服务期内且带有字母标记，需要复核。'),
    ('الموظف مكرر في الشيت أكتر من مرة',
     'The employee appears more than once in the sheet.',
     '该员工在表中出现多次。'),
    ('الخانة فيها حاجة مش حرف من W/A/S/U/H',
     'The cell holds something other than a W, A, S, U or H letter.',
     '单元格内容不是 W、A、S、U 或 H 字母。'),
    ('الخانة معادلة، والقارئ مش بينفّذ معادلات',
     'The cell is a formula, and the reader does not evaluate formulas.',
     '该单元格是公式，读取程序不执行公式。'),
    # One reason for the whole sheet, when its rows do not reach the last day column.
    (('الشيت مش واصل لآخر عمود يوم: الصفوف مش ممتدة أو مش محدّدة لآخر عمود، أو أعمدة '
      'العدّ في آخر الشيت فاضية. مدّد الصفوف لآخر عمود يوم أو املأ أعمدة العدّ، وبعدها '
      'استورد الملف تاني.'),
     ('The sheet does not reach the last day column: the rows are not extended or filled '
      'through the last day, or the count columns at the end of the sheet are empty. Extend '
      'the rows to the last day column or fill the count columns, then import the file again.'),
     ('表格没有延伸到最后一个日期列：各行未延伸到最后一个日期，或表格末尾的统计列为空。'
      '请将各行延伸到最后一个日期列或填写统计列，然后重新导入该文件。')),
    # The one-line summary of a month that only partly covers some employees.
    ('موظفون برّه فترة الخدمة جزء من الشهر',
     'employees are outside their service period for part of the month',
     '名员工在本月部分时间内处于服务期之外'),
    # Why the whole file was refused.
    ('الشيت أكبر من الحد المسموح للصفوف أو الأعمدة',
     'The sheet is larger than the allowed number of rows or columns.',
     '表格超出允许的行数或列数。'),
    ('الشيت أكبر من الحد المسموح لعدد الخانات',
     'The sheet is larger than the allowed number of cells.',
     '表格超出允许的单元格数量。'),
    ('ملف فيه وحدات ماكرو أو أجزاء مكررة مرفوض',
     'A file with macros or repeated parts is refused.',
     '含宏或重复部件的文件不予接受。'),
    ('الملف مش ملف إكسل صالح',
     'The file is not a readable Excel workbook.',
     '该文件不是可读取的 Excel 工作簿。'),
    ('مفيش صف رأس فيه أرقام الأيام بالترتيب',
     'No header row carries the day numbers in order.',
     '没有按顺序排列日期数字的表头行。'),
    ('عدد أعمدة الأيام في الشيت مش مطابق لعدد أيام الشهر',
     'The number of day columns does not match the number of days in the month.',
     '表中的日期列数与当月天数不一致。'),
    ('أكتر من شيت فيه نفس أعمدة الأيام',
     'More than one sheet carries the same day columns.',
     '多个工作表含有相同的日期列。'),
    ('مفيش عمود كود ولا عمود اسم قبل أعمدة الأيام',
     'There is no code column and no name column before the day columns.',
     '日期列之前没有编号列，也没有姓名列。'),
    ('فيه عمود زيادة بيدّعي إنه يوم بعد آخر يوم في الشهر',
     'A column past the last day of the month claims to be another day.',
     '月末最后一天之后仍有列声称是另一天。'),
    ('مفيش صفوف موظفين تحت صف الأيام',
     'There are no employee rows under the day header.',
     '日期表头之下没有员工行。'),
)


def catalogs() -> tuple[dict[str, str], dict[str, str]]:
    return {arabic: english for arabic, english, _ in TRIPLES}, \
           {arabic: chinese for arabic, _, chinese in TRIPLES}
