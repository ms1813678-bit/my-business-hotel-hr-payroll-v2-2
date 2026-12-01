"""Label shown under a field that was pre-filled by the automatic translation.
Each text is an (ar, en, zh) triple; the Arabic text is the i18n key, merged at the bottom of app/i18n.py."""
from __future__ import annotations

TRIPLES = (
    ("ترجمة تلقائية", "Automatic translation", "自动翻译"),
    ("اسم الموظف بالعربية فقط: حروف عربية ومسافات.", "The employee name must be in Arabic letters only.", "员工姓名只能使用阿拉伯字母。"),
    ("اسم القسم والمسمى الوظيفي بالإنجليزية فقط: حروف لاتينية وأرقام.", "Department and job title names must be in English only (Latin letters and digits).", "部门和职位名称只能使用英文（拉丁字母和数字）。"),
    ("يحتاج ترجمة", "Needs translation", "需要翻译"),
    ("اكتب بالعربية فقط. الإنجليزية والصينية تُملأ تلقائيًا عند الحفظ.", "Type in Arabic only. English and Chinese are filled automatically when you save.", "只需输入阿拉伯语。英语和中文在保存时自动填写。"),
    ("اسم البنك بالصينية (اختياري)", "Bank name in Chinese (optional)", "银行中文名称（可选）"),
    ("اكتب اسم البنك بالعربية فقط. الاسم اللاتيني يُملأ تلقائيًا، والاسم الصيني اختياري.", "Type the bank name in Arabic only. The Latin name is filled automatically; the Chinese name is optional.", "只需用阿拉伯语输入银行名称。拉丁名称自动填写，中文名称为可选项。"),
    ("تعذّر كتابة الاسم اللاتيني تلقائيًا. اكتبه بنفسك بحروف إنجليزية.", "The English spelling could not be made automatically. Type it yourself in English letters.", "无法自动生成英文拼写，请自行用英文字母填写。"),
    ("لغة التقرير", "Report language", "报告语言"),
    ("لغة الواجهة فقط", "Interface language only", "仅界面语言"),
    ("عربي + 中文", "Arabic + Chinese", "阿拉伯语 + 中文"),
    ("عربي + English", "Arabic + English", "阿拉伯语 + 英语"),
    ("English + 中文", "English + Chinese", "英语 + 中文"),
    ("التقرير ثنائي اللغة يعرض اللغتين في الصفحة نفسها، في العناوين وعناوين الأعمدة. تقارير الرواتب غير متاحة بهذا الخيار.", "A bilingual report shows both languages on the same page, in the titles and column headers. Payroll reports are not available with this option.", "双语报告在同一页上以两种语言显示标题和列标题。工资报告不适用此选项。"),
    ("تنبيه: شهر نهاية الخدمة موجود في مسير رواتب معتمد أو مغلق، فراتب هذا الشهر مسوّى هناك. تأكد من عدم احتسابه مرتين. هذا تنبيه فقط ولم يتغير أي رقم.",
     "Notice: the end-of-service month is already in an approved or closed payroll run, so the salary for that month is settled there. Check that it is not counted twice. This is a notice only; no number changed.",
     "提示：服务结束当月已在已批准或已关闭的工资单中，该月工资已在其中结算。请确认没有重复计算。此为提示，数字未作任何更改。"),
    ("يوجد إيصال صرف نقدي للإجازة لم يتم التحقق منه ولم يُحتسب في الخصم. راجعه قبل اتخاذ القرار.",
     "A leave cash-out receipt could not be verified and was not counted in the deduction. Review it before deciding.",
     "有一张假期折现收据未通过核验，未计入扣减。请在决定前先核查。"),
    ("أيام سبق صرفها نقدا (تُخصم تلقائيا من الحد)", "Days already cashed out (deducted automatically from the maximum)", "已折现支付的天数（自动从上限中扣除）"),
    ('يعتمد الزر كل السجلات «الجاهزة للاعتماد» ذات الأوقات المكتملة في الشهر المحدد فقط — وليس المعروضة في هذه الصفحة فقط — بالأوقات المقترحة المذكورة في القائمة التالية، ولا يغيّر السجلات التي تحتاج مراجعة. إن تغيّر أي سجل قبل الضغط يُرفض الاعتماد كاملًا وتُطلب مراجعة جديدة. كل يوم يُسجَّل في سجل المراجعة باسمك وبالسبب نفسه.',
     "The button approves ALL ready-for-review records with complete times in the selected month only, not only the ones shown on this page, using the suggested times listed below, and does not change records that need review. If any record changes before you press it, the approval is refused entirely and a fresh review is required. Each day is recorded in the audit log under your name with the same reason.",
     "该按钮仅批准所选月份中所有时间完整的“待批准”记录，不仅仅是本页显示的记录，使用下列提议时间，不会更改需要审核的记录。如果在您点击之前任何记录发生变化，整个批准将被拒绝，需要重新审核。每一天都会以您的姓名和相同原因记录在审计日志中。"),
    ("اختر الشهر قبل الاعتماد الجماعي: يوجد أكثر من شهر قيد المراجعة، والاعتماد الجماعي يخص شهرًا واحدًا.",
     "Choose the month before the bulk approval: more than one month is under review, and a bulk approval covers one month only.",
     "批量批准前请先选择月份：有多个月份正在审核，批量批准只针对一个月份。"),
    ("القيمة المدخلة أطول من الحد المسموح.", "The value entered is longer than allowed.", "所填内容超出允许长度。"),
)


def catalogs() -> tuple[dict[str, str], dict[str, str]]:
    return {a: e for a, e, _ in TRIPLES}, {a: z for a, _, z in TRIPLES}
