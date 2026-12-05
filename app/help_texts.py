"""In-app help texts (item 8ث). Content only: no layout and no route.

Each text is a triple (ar, en, zh). The Arabic text is the i18n dictionary key, so the
EN and ZH catalogs are filled from the same triples (merged at the bottom of app/i18n.py).
Page keys are template names. Field keys are the form field names in that template.
A layout (hint under the field, i button, side panel, steps box) reads this registry later;
the texts do not depend on the layout. Rules quoted here come from USER_GUIDE.md.
"""
from __future__ import annotations

PAGE_HELP: dict[str, dict] = {
    "login": {
        "intro": (
            "أدخل اسم المستخدم وكلمة المرور ثم اضغط دخول. بعد ثلاث محاولات فاشلة متتالية لنفس اسم المستخدم يُقفل الدخول لهذا الاسم ساعة واحدة.",
            "Enter your username and password, then press Sign in. After three consecutive failed attempts for the same username, sign-in is locked for that username for one hour.",
            "输入用户名和密码，然后点击登录。同一用户名连续输错三次后，该用户名将被锁定一小时。",
        ),
        "fields": {
            "username": (
                "اسم المستخدم كما أنشأه مدير الموارد البشرية.",
                "The username created by the HR manager.",
                "人力资源经理创建的用户名。",
            ),
            "password": (
                "كلمة المرور الخاصة بحسابك. لا تشاركها مع أحد.",
                "The password for your account. Do not share it with anyone.",
                "您账户的密码。请勿与任何人分享。",
            ),
        },
    },
    "advances": {
        "intro": (
            "تُقبل طلبات السلف من يوم 15 إلى يوم 22 من الشهر. السلفة العادية لا تزيد عن 25% من الراتب الأساسي، والسلفة المقسطة لها جدول أقساط مستقل.",
            "Advance requests are accepted from day 15 to day 22 of the month. A regular advance may not exceed 25% of basic salary; an installment advance has its own installment schedule.",
            "预支申请受理时间为每月15日至22日。普通预支不得超过基本工资的25%，分期预支有独立的分期计划。",
        ),
        "fields": {
            "employee_id": (
                "اختر الموظف صاحب الطلب.",
                "Choose the employee who requested the advance.",
                "选择提出预支申请的员工。",
            ),
            "request_date": (
                "تاريخ تقديم الطلب. يجب أن يكون في الشهر الحالي ومن يوم 15 إلى يوم 22، ولا يكون في المستقبل.",
                "The date the request was made. It must be in the current month, from day 15 to day 22, and cannot be in the future.",
                "申请提交日期。必须在当月15日至22日之间，不能晚于今天。",
            ),
            "advance_type": (
                "عادية: حد 25% من الراتب الأساسي. مقسطة: من 1 إلى 36 شهرا بجدول أقساط مستقل.",
                "Regular: limit of 25% of basic salary. Installment: 1 to 36 months with its own schedule.",
                "普通：不超过基本工资的25%。分期：1至36个月，有独立的分期计划。",
            ),
            "amount": (
                "المبلغ بالجنيه. يُحسب الحد على الراتب الأساسي فقط، دون أي مكافأة.",
                "The amount in pounds. The limit is calculated on basic salary only, without any reward.",
                "金额（埃及镑）。上限仅按基本工资计算，不含任何奖金。",
            ),
            "reason": (
                "اكتب سبب الطلب باختصار.",
                "Write the reason for the request briefly.",
                "请简要填写申请原因。",
            ),
            "cap_exception": (
                "لمدير الموارد البشرية ومدير المالية فقط وللسلفة العادية فقط. أقصى حد مع الاستثناء 100% من الراتب الأساسي.",
                "For the HR manager and the finance manager only, and for a regular advance only. The maximum with the exception is 100% of basic salary.",
                "仅限人力资源经理和财务经理，且仅适用于普通预支。使用例外后的最高限额为基本工资的100%。",
            ),
            "cap_exception_reason": (
                "إجباري عند الاستثناء. يُسجَّل في سجل المراجعة.",
                "Required when the exception is used. It is recorded in the audit log.",
                "使用例外时必填，将记入审计日志。",
            ),
            "paid_date": (
                "تاريخ الصرف الفعلي. شهر هذا التاريخ هو الذي يحدد شهر أول قسط. لا يكون في المستقبل ولا قبل تاريخ الطلب.",
                "The actual payment date. Its month sets the month of the first installment. It cannot be in the future or before the request date.",
                "实际发放日期。该日期所在月份决定第一期扣款月份，不能晚于今天，也不能早于申请日期。",
            ),
            "start_delay": (
                "للسلفة المقسطة فقط: بدء الخصم في شهر الصرف أو بعده بشهر أو شهرين. لا يجوز قبله.",
                "Installment advances only: deduction starts in the payment month or one or two months later. It cannot start earlier.",
                "仅限分期预支：从发放当月开始扣款，或推迟一个月或两个月，不得提前。",
            ),
        },
        "disabled": {
            "submit": (
                "زر التسجيل لا يعمل حتى تختار الموظف وتدخل المبلغ والسبب.",
                "The submit button stays off until you choose the employee and enter the amount and reason.",
                "选择员工并填写金额和原因后，提交按钮才可使用。",
            ),
        },
    },
    "attendance_import": {
        "intro": (
            "ارفع تقرير برنامج الحضور أولا باعتباره المصدر الأساسي، ثم تقرير جهاز البصمة لاستكمال النواقص. الملفات المدعومة CSV وXLS وXLSX بحد أقصى 5 ميجابايت.",
            "Upload the attendance program report first as the main source, then the fingerprint device report to fill the gaps. Supported files are CSV, XLS and XLSX, up to 5 MB each.",
            "请先上传考勤程序报告作为主要来源，再上传指纹设备报告补充缺失记录。支持 CSV、XLS 和 XLSX 文件，每个文件最大 5 MB。",
        ),
        "fields": {
            "source_type": (
                "اختر نوع الملف: تقرير برنامج الحضور أو تقرير جهاز البصمة.",
                "Choose the file type: attendance program report or fingerprint device report.",
                "选择文件类型：考勤程序报告或指纹设备报告。",
            ),
            "file": (
                "اختر ملف التقرير من جهازك. الملف أكبر من 5 ميجابايت يُرفض.",
                "Choose the report file from your computer. A file larger than 5 MB is rejected.",
                "从您的电脑选择报告文件。超过5 MB的文件将被拒绝。",
            ),
        },
    },
    "payroll": {
        "intro": (
            "حدد السنة والشهر ثم أنشئ المسير بعد اعتماد الحضور والانصراف للشهر نفسه. لا يمكن اعتماد مسير شهر قبل أن ينتهي الشهر.",
            "Choose the year and month, then create the run after attendance for the same month is approved. A month's run cannot be approved before the month ends.",
            "选择年份和月份，在同月考勤审批后创建工资单。当月结束前不能审批该月的工资单。",
        ),
        "fields": {
            "year": (
                "السنة المطلوبة.",
                "The required year.",
                "所需年份。",
            ),
            "month": (
                "الشهر المطلوب. يمكن إنشاء المسودة ومراجعتها قبل نهاية الشهر.",
                "The required month. A draft can be created and reviewed before the month ends.",
                "所需月份。可在月底前创建并审核草稿。",
            ),
        },
    },
    "reports": {
        "intro": (
            "اختر نوع التقرير والفترة والنطاق والحقول ثم اضغط عرض التقرير. إنشاء التقرير لا يغيّر بيانات النظام.",
            "Choose the report type, period, scope and fields, then press View report. Creating a report does not change any data in the system.",
            "选择报表类型、期间、范围和字段，然后点击查看报表。生成报表不会更改系统中的任何数据。",
        ),
        "fields": {
            "report_type": (
                "رواتب، حضور، سلف وخصومات، إجازات، إجراءات الموظفين، أو تقرير شامل.",
                "Payroll, attendance, advances and deductions, leave, staff actions, or a full report.",
                "工资、考勤、预支与扣款、休假、员工操作，或综合报表。",
            ),
            "period": (
                "شهر حالي أو سابق أو ربع سنة أو سنة أو فترة مخصصة.",
                "Current month, previous month, quarter, year, or a custom period.",
                "本月、上月、季度、年度或自定义期间。",
            ),
            "start_date": (
                "بداية الفترة المخصصة.",
                "Start of the custom period.",
                "自定义期间的开始日期。",
            ),
            "end_date": (
                "نهاية الفترة المخصصة.",
                "End of the custom period.",
                "自定义期间的结束日期。",
            ),
            "department_id": (
                "اترك الخانة على كل الأقسام أو اختر قسما محددا.",
                "Leave on all departments or choose one department.",
                "保持为全部部门，或选择一个部门。",
            ),
            "employee_id": (
                "اختر موظفا بعينه، أو اتركها لكل الموظفين.",
                "Choose one employee, or leave it for all employees.",
                "选择某位员工，或留空表示全部员工。",
            ),
            "fields": (
                "كل حقل تعلّمه يظهر في المعاينة والتصدير.",
                "Each field you tick appears in the preview and the export.",
                "勾选的每个字段都会显示在预览和导出文件中。",
            ),
            "preset_name": (
                "اكتب اسما لحفظ هذه الإعدادات كقالب جاهز.",
                "Type a name to save these settings as a ready template.",
                "输入名称，将这些设置保存为现成模板。",
            ),
        },
    },
    "backup": {
        "intro": (
            "حدد مجلد النسخ على قرص خارجي منفصل، وعيّن كلمة سر التشفير، ثم أنشئ نسخة يدوية وتأكد من نجاحها. الاستعادة تستبدل البيانات الحالية.",
            "Set the backup folder on a separate external disk, set the encryption passphrase, then create a manual backup and make sure it succeeded. A restore replaces the current data.",
            "将备份文件夹设置在独立的外置硬盘上，设置加密口令，然后手动创建备份并确认成功。恢复会替换当前数据。",
        ),
        "fields": {
            "backup_root": (
                "مجلد على قرص خارجي منفصل عن قرص تشغيل النظام.",
                "A folder on an external disk separate from the system disk.",
                "位于与系统盘分开的外置硬盘上的文件夹。",
            ),
            "new_passphrase": (
                "12 حرفا على الأقل. احفظها في مكان آمن: نسيانها يعني أن النسخ المشفّرة لن تُفتح نهائيا.",
                "At least 12 characters. Keep it somewhere safe: if it is forgotten, encrypted backups can never be opened.",
                "至少12个字符。请妥善保管：一旦忘记，加密备份将永远无法打开。",
            ),
        },
        "disabled": {
            "restore": (
                "زر الاستعادة يعمل بعد اختيار نسخة ناجحة تم التحقق منها، وتأكيد أنك فهمت ما سيضيع، وكتابة السبب.",
                "The restore button works after you choose a verified successful backup, confirm that you understand what will be lost, and write the reason.",
                "选择已验证成功的备份、确认你已了解将丢失的内容并填写原因后，恢复按钮才可使用。",
            ),
        },
    },
    "restore_preview": {
        "intro": (
            "راجع ما سيضيع قبل الاستعادة، ثم أكّد أنك فهمت واكتب السبب.",
            "Review what will be lost before restoring, then confirm that you understand and write the reason.",
            "恢复前请查看将丢失的内容，然后确认你已了解并填写原因。",
        ),
        "fields": {
            "reason": (
                "اكتب سبب الاستعادة.",
                "Write the reason for the restore.",
                "请填写恢复原因。",
            ),
        },
    },
    "sync_now": {
        "intro": (
            "تعرض هذه الصفحة آخر مزامنة ناجحة وعدد التغييرات التي لم تُرسل بعد وحالة الاتصال بالجهاز الرئيسي. تجري المزامنة تلقائيا كل 30 دقيقة من 08:00 إلى 18:00 بتوقيت القاهرة حين يكون الجهاز الرئيسي متاحا. اضغط «زامن الآن» لتنفيذها فورا. إذا كان الجهاز الرئيسي غير متاح فلا يتغير شيء وتعاد المحاولة في الموعد التالي.",
            "This page shows the last successful sync, the number of changes not yet sent, and the connection to the main device. Sync runs automatically every 30 minutes from 08:00 to 18:00 Cairo time when the main device is available. Press \"Sync now\" to run it immediately. If the main device is unavailable, nothing changes and the next attempt is made at the next scheduled time.",
            "此页面显示上次成功同步的时间、尚未发送的更改数量以及与主设备的连接状态。主设备可用时，每天开罗时间08:00至18:00每30分钟自动同步一次。点击“立即同步”可马上执行。主设备不可用时不会有任何更改，并在下一个计划时间重试。",
        ),
    },
    "sync_refused": {
        "intro": (
            "تعرض هذه الصفحة تعديلات جهاز ثانوي أُهملت ولم تُطبَّق لأن نسخة احتياطية استُرجعت بعد إجرائها. القائمة تعرض اسم السجل والحقل فقط ولا تعرض القيم. أدخل التعديلات يدويا إن أردت، ثم اضغط «تم إدخالها يدويا». لا يعمل هذا الجهاز بنفس رقمه بعد الآن، ويلزم رقم جهاز جديد ورمز ربط جديد.",
            "This page lists changes from a secondary device that were discarded and not applied because a backup was restored after they were made. The list shows only the record name and the field, not the values. Enter the changes manually if you want them, then press \"Entered manually\". This device no longer works under the same number; it needs a new device number and a new pairing code.",
            "此页面列出辅助设备上被丢弃、未应用的更改，原因是这些更改之后恢复了备份。列表只显示记录名称和字段，不显示数值。如需保留请手动录入，然后点击“已手动录入”。该设备不能再使用原编号，需要新的设备编号和新的绑定码。",
        ),
    },
    "sync_repair_pending": {
        "intro": (
            "تعرض هذه الصفحة طلبات ربط جهاز جديد بانتظار موافقتك. يظهر هنا رمز تأكيد من 8 أرقام (بصمة) على الشكل XXXX XXXX. قارنه بالأرقام الظاهرة على شاشة الجهاز الجديد. إذا تطابقت فاضغط «موافقة»، وإذا اختلفت ولو رقما واحدا فاضغط «رفض». لا يعمل الجهاز الجديد قبل الموافقة، وينتهي الطلب في الوقت المعروض.",
            "This page lists requests to pair a new device that are waiting for your approval. It shows an 8-digit confirmation code (fingerprint) in the form XXXX XXXX. Compare it with the numbers on the new device screen. If they match, press \"Approve\"; if they differ, even by one digit, press \"Reject\". The new device does not work until you approve, and the request expires at the time shown.",
            "此页面列出等待您批准的新设备绑定请求。页面显示8位确认码（指纹），格式为 XXXX XXXX。请与新设备屏幕上的数字对比。完全一致则点击“批准”，哪怕只有一位不同也点击“拒绝”。批准之前新设备无法使用，请求在所示时间到期。",
        ),
    },
    "sync_status": {
        "intro": (
            "تعرض هذه الصفحة حالة المزامنة فقط ولا تنقل أي بيانات. مزامنة الأجهزة تجريبية ومغلقة افتراضيا. تبيّن الصفحة دور هذا الجهاز (رئيسي أو ثانوي) ورقم عصر الاستعادة.",
            "This page shows the sync status only and does not transfer any data. Device sync is experimental and off by default. It shows the role of this device (main or secondary) and the restore epoch number.",
            "此页面仅显示同步状态，不传输任何数据。设备同步为实验功能，默认关闭。页面显示本设备的角色（主设备或辅助设备）和恢复纪元编号。",
        ),
    },
}


PAGE_HELP.update({
    "employees": {
        "intro": (
            "أضف الموظف وعدّل بياناته وانقله بين الأقسام من هذه الصفحة. كل تعديل أو نقل يحتاج تاريخ سريان وسببا مكتوبا، ويُسجَّل في سجل المراجعة.",
            "Add employees, edit their details and move them between departments on this page. Every edit or move needs an effective date and a written reason, and is recorded in the audit log.",
            "在此页面添加员工、修改资料并在部门之间调动。每次修改或调动都需要生效日期和书面原因，并会记入审计日志。",
        ),
        "fields": {
            "q": (
                "ابحث بالاسم أو الكود أو الرقم القومي أو الهاتف.",
                "Search by name, code, national ID or phone.",
                "按姓名、编号、身份证号或电话搜索。",
            ),
            "fingerprint_id": (
                "رقم البصمة كما هو مسجل على جهاز البصمة. يستخدمه النظام لمطابقة سجلات الحضور، ولا يتكرر بين موظفين.",
                "The fingerprint number exactly as registered on the fingerprint device. The system uses it to match attendance records, and it cannot repeat between employees.",
                "指纹设备上登记的指纹编号，系统用它来匹配考勤记录，不同员工不能重复。",
            ),
            "hire_date": (
                "تاريخ التعيين. تبدأ منه حسابات الإجازات.",
                "The hire date. Leave calculations start from it.",
                "入职日期。休假计算从该日期起算。",
            ),
            "basic_salary": (
                "الراتب الأساسي بالجنيه. عليه تُحسب الاستحقاقات والاستقطاعات.",
                "Basic salary in pounds. Entitlements and deductions are calculated on it.",
                "基本工资（埃及镑）。各项应得款和扣款均按此计算。",
            ),
            "daily_hours": (
                "ساعات العمل اليومية، من 0.5 إلى 24، بخطوة نصف ساعة.",
                "Daily working hours, from 0.5 to 24, in steps of half an hour.",
                "每日工作小时数，0.5至24，以半小时为单位。",
            ),
            "probation_end_date": (
                "نهاية فترة الاختبار. اتركها فارغة إن لم توجد فترة اختبار.",
                "End of the probation period. Leave it empty if there is no probation.",
                "试用期结束日期。没有试用期则留空。",
            ),
            "photo": (
                "اختياري: صورة JPG أو PNG أو WEBP بحد أقصى 5 ميجابايت.",
                "Optional: a JPG, PNG or WEBP image, up to 5 MB.",
                "可选：JPG、PNG 或 WEBP 图片，最大 5 MB。",
            ),
            "effective_date": (
                "التاريخ الذي يبدأ منه سريان التعديل أو النقل.",
                "The date from which the edit or move takes effect.",
                "修改或调动开始生效的日期。",
            ),
            "reason": (
                "سبب مكتوب مطلوب. يُسجَّل في سجل المراجعة.",
                "A written reason is required. It is recorded in the audit log.",
                "必须填写书面原因，将记入审计日志。",
            ),
            "new_hire_date": (
                "تاريخ التعيين الجديد عند إعادة التوظيف.",
                "The new hire date when the employee is re-hired.",
                "重新聘用时的新入职日期。",
            ),
        },
    },
    "leave": {
        "intro": (
            "سجّل الإجازة كمسودة مع عدد أيام الخصم من الرصيد. سنة الإجازة من 1 يناير إلى 31 ديسمبر. الرصيد الافتتاحي لا يكون سالبا، وإدخاله لمدير الموارد البشرية فقط. أما رصيد الموظف بعد اعتماد إجازة فقد ينزل عن صفر ولا يمنع ذلك الاعتماد؛ العجز يُسجَّل بتسوية سالبة.",
            "Register leave as a draft with the number of days charged to the balance. The leave year runs from 1 January to 31 December. An opening balance cannot be negative, and only the HR manager enters it. An employee's balance after a leave is approved may fall below zero and this does not block the approval; the shortfall is recorded as a negative adjustment.",
            "将休假登记为草稿，并填写从余额中扣减的天数。休假年度为1月1日至12月31日。期初余额不能为负数，且只有人力资源经理可以录入。休假获批后员工余额可以降到零以下，这不会阻止批准；缺口通过负数调整记录。",
        ),
        "fields": {
            "employee_id": (
                "اختر الموظف صاحب الإجازة.",
                "Choose the employee taking the leave.",
                "选择休假的员工。",
            ),
            "leave_type_id": (
                "اختر نوع الإجازة. يحدد النوع هل تُدفع الإجازة وهل تُخصم من رصيد.",
                "Choose the leave type. The type decides whether the leave is paid and whether it is charged to a balance.",
                "选择假期类型。类型决定该假期是否带薪、是否从余额中扣减。",
            ),
            "start_date": (
                "أول يوم في الإجازة.",
                "The first day of the leave.",
                "休假的第一天。",
            ),
            "end_date": (
                "آخر يوم في الإجازة.",
                "The last day of the leave.",
                "休假的最后一天。",
            ),
            "charged_days": (
                "عدد الأيام التي تُخصم من الرصيد. يجوز أن يكون كسرا، ويكون أكبر من صفر ولا يزيد عن عدد أيام الإجازة بالتقويم.",
                "The number of days charged to the balance. It may be a fraction, must be greater than zero and cannot exceed the calendar days of the leave.",
                "从余额中扣减的天数。可以是小数，必须大于零，且不能超过该假期的日历天数。",
            ),
            "transaction_type": (
                "رصيد افتتاحي: أول رصيد للموظف. تسوية: تصحيح قيمة موجودة.",
                "Opening balance: the employee's first balance. Adjustment: a correction of an existing value.",
                "期初余额：员工的第一笔余额。调整：更正已有数值。",
            ),
            "days_delta": (
                "عدد الأيام المضافة أو المخصومة من الرصيد.",
                "The number of days added to or taken from the balance.",
                "增加或扣减余额的天数。",
            ),
            "code": (
                "رمز قصير للنوع الجديد بحروف إنجليزية، مثل study.",
                "A short code for the new type in English letters, such as study.",
                "新类型的简短代码，使用英文字母，例如 study。",
            ),
            "is_paid": (
                "علّم الخانة إذا كانت الإجازة مدفوعة.",
                "Tick the box if the leave is paid.",
                "如果该假期带薪，请勾选。",
            ),
            "tracks_balance": (
                "علّم الخانة إذا كانت الإجازة تُخصم من رصيد.",
                "Tick the box if the leave is charged to a balance.",
                "如果该假期从余额中扣减，请勾选。",
            ),
        },
    },
    "accounts": {
        "intro": (
            "في النظام ثلاثة حسابات فقط: مدير الموارد البشرية ومدير المالية ومساعد المدير. أنشئ الحسابين الآخرين من هنا واحفظ رموز الاستعادة في مكان آمن.",
            "The system has only three accounts: HR manager, finance manager and assistant manager. Create the other two here and keep the recovery codes in a safe place.",
            "系统只有三个账户：人力资源经理、财务经理和助理经理。请在此创建另外两个账户，并将恢复码保存在安全的地方。",
        ),
        "fields": {
            "display_name": (
                "الاسم الذي يظهر في النظام وفي سجل المراجعة.",
                "The name shown in the system and in the audit log.",
                "显示在系统和审计日志中的名称。",
            ),
            "username": (
                "اسم المستخدم الذي يُستخدم للدخول.",
                "The username used to sign in.",
                "用于登录的用户名。",
            ),
            "role": (
                "مساعد المدير: الحضور والإجازات وورديات الأمن دون أي ظهور للرواتب. مدير المالية: نفس صلاحيات مسؤول الموارد البشرية في كل الشاشات، ولا يدير الحسابات.",
                "Assistant manager: attendance, leave and security shifts, with no access to salaries. Finance manager: the same permissions as the HR administrator on every screen; only the system administrator manages accounts.",
                "助理经理：考勤、休假和保安班次，看不到任何工资信息。财务经理：与人力资源管理员相同的全部权限，只有系统管理员管理账户。",
            ),
            "password": (
                "كلمة مرور أولية من 12 حرفا على الأقل.",
                "An initial password of at least 12 characters.",
                "初始密码，至少12个字符。",
            ),
            "confirm_password": (
                "أعد كتابة كلمة المرور نفسها للتأكيد.",
                "Type the same password again to confirm.",
                "再次输入相同的密码以确认。",
            ),
            "current_password": (
                "كلمة مرورك أنت، لإثبات هويتك قبل أي تغيير.",
                "Your own password, to prove who you are before any change.",
                "您自己的密码，用于在任何更改前验证身份。",
            ),
            "reason": (
                "سبب الإجراء مطلوب. يُسجَّل في سجل المراجعة.",
                "A reason for the action is required. It is recorded in the audit log.",
                "必须填写操作原因，将记入审计日志。",
            ),
        },
    },
    "password": {
        "intro": (
            "أدخل كلمة المرور الحالية ثم الجديدة مرتين. اختر كلمة مرور قوية لا تُستخدم في مكان آخر ولا تشاركها مع أحد.",
            "Enter the current password, then the new one twice. Choose a strong password that you do not use anywhere else, and do not share it with anyone.",
            "输入当前密码，再输入两次新密码。请选择未在其他地方使用的强密码，并且不要与任何人分享。",
        ),
        "fields": {
            "current_password": (
                "كلمة المرور التي تستخدمها الآن.",
                "The password you use now.",
                "您当前使用的密码。",
            ),
            "new_password": (
                "12 حرفا على الأقل.",
                "At least 12 characters.",
                "至少12个字符。",
            ),
            "confirm_password": (
                "أعد كتابة كلمة المرور الجديدة نفسها.",
                "Type the same new password again.",
                "再次输入相同的新密码。",
            ),
            "bot_token": (
                "رمز بوت تيليجرام. اتركه فارغا للإبقاء على الرمز المحفوظ الحالي.",
                "The Telegram bot token. Leave it empty to keep the saved token.",
                "Telegram 机器人令牌。留空则保留已保存的令牌。",
            ),
            "chat_id": (
                "معرّف المحادثة التي تصل إليها التنبيهات.",
                "The ID of the chat that receives the alerts.",
                "接收提醒的聊天编号。",
            ),
            "language": (
                "لغة رسائل التنبيه: العربية أو الإنجليزية أو الصينية.",
                "The language of alert messages: Arabic, English or Chinese.",
                "提醒消息的语言：阿拉伯语、英语或中文。",
            ),
            "enabled": (
                "علّم الخانة لتفعيل تنبيهات الدخول على تيليجرام.",
                "Tick the box to turn on sign-in alerts on Telegram.",
                "勾选以开启 Telegram 登录提醒。",
            ),
        },
    },
})


PAGE_HELP.update({
    "insurance_years": {
        "intro": (
            "أدخل عدد سنوات التأمينات الكاملة وتاريخ الإدخال معا. تسري القيم الجديدة من أول شهر لم يُقفل، والشهور المقفولة تبقى كما هي. الإدخال على الجهاز الرئيسي فقط.",
            "Enter the number of full insurance years and the entry date together. New values apply from the first month not yet closed; closed months stay as they are. Entry is on the main device only.",
            "请同时填写完整的保险年数和录入日期。新数值从第一个未结账的月份起生效，已结账的月份保持不变。只能在主设备上录入。",
        ),
        "fields": {
            "years": (
                "عدد صحيح من 0 إلى 80. يزيد النظام سنة تلقائيا كل سنة مكتملة من تاريخ الإدخال.",
                "A whole number from 0 to 80. The system adds one year automatically each time a full year passes from the entry date.",
                "0至80的整数。从录入日期起每满一年，系统会自动加一年。",
            ),
            "entered_on": (
                "تاريخ إدخال هذا العدد. لا يكون في المستقبل. إضافة تاريخ إدخال لموظف له إيصال إجازات مسجل هذا العام توقف احتسابه اللاحق حتى يُجرى تصحيح، والإيصالات المسجلة تبقى صالحة.",
                "The date this number was entered. It cannot be in the future. Adding an entry date for an employee who has a leave receipt recorded this year stops later calculation for that employee, with the message Prior earned source changed, until a correction is made. Recorded receipts stay valid.",
                "录入该数值的日期，不能晚于今天。为今年已有休假凭证的员工添加录入日期，会使其后续计算中止，直到完成更正；已记录的凭证仍然有效。",
            ),
            "birth_date": (
                "تاريخ ميلاد الموظف. يلزم لحساب الفئة بحسب السن.",
                "The employee's birth date. It is needed to work out the age tier.",
                "员工的出生日期，用于确定年龄档次。",
            ),
            "reason": (
                "سبب التعديل إلزامي. يُسجَّل في سجل المراجعة.",
                "A reason for the edit is required. It is recorded in the audit log.",
                "必须填写修改原因，将记入审计日志。",
            ),
            "human_confirmed": (
                "علّم الخانة لتأكيد أن البيانات المعروضة صحيحة قبل الحفظ.",
                "Tick the box to confirm the data shown is correct before saving.",
                "勾选以确认所示数据无误，然后再保存。",
            ),
        },
    },
    "security_roster": {
        "intro": (
            "جهّز ملف Excel بصيغة xlsx بالتواريخ وأسماء موظفي الأمن، ثم ارفعه للمعاينة. المعاينة وحدها لا تحفظ شيئا، ويُراجع كل يوم ويُعتمد بصورة منفصلة.",
            "Prepare an xlsx Excel file with the dates and the security staff names, then upload it for a preview. The preview alone saves nothing, and each day is reviewed and approved separately.",
            "请准备包含日期和保安员工姓名的 xlsx Excel 文件，然后上传预览。仅预览不会保存任何内容，每一天需分别审核并批准。",
        ),
        "fields": {
            "file": (
                "ملف xlsx فقط، بحد أقصى 5 ميجابايت.",
                "An xlsx file only, up to 5 MB.",
                "仅限 xlsx 文件，最大 5 MB。",
            ),
        },
    },
    "overtime_day_review": {
        "intro": (
            "أدخل يوم الوقت الإضافي وساعاته يدويا، ثم راجع القيم قبل التأكيد. تأكيد اليوم لا يصرف مالا ولا يعتمد المسير ولا يحدّث إجمالي الشهر وحده.",
            "Enter the overtime day and its hours by hand, then check the values before confirming. Confirming a day does not pay money, approve the payroll run or update the month total by itself.",
            "手动输入加班日期和小时数，确认前请先核对数值。确认某一天不会发放款项，不会批准工资单，也不会单独更新当月合计。",
        ),
        "fields": {
            "work_date": (
                "يوم العمل داخل فترة المسير.",
                "The work day, inside the payroll run period.",
                "工资单期间内的工作日。",
            ),
            "manual_hours": (
                "ساعات الوقت الإضافي لهذا اليوم، تُدخل يدويا.",
                "The overtime hours for this day, entered by hand.",
                "该日的加班小时数，需手动输入。",
            ),
            "rate_divisor": (
                "أساس ساعات اليوم لحساب السعر: 8 أو 9 أو 12. سعر الساعة = الراتب الأساسي ÷ (30 × هذا الرقم)، دون أي مكافأة. ليس جدول ورديات.",
                "The day-hours basis for the rate: 8, 9 or 12. Hourly rate = basic salary ÷ (30 × this number), without any reward. It is not a shift schedule.",
                "计算费率的每日小时基数：8、9 或 12。小时费率 = 基本工资 ÷（30 × 该数字），不含任何奖金。它不是班次表。",
            ),
            "reason": (
                "مطلوب عند تجاوز الساعات المطلوبة لزيادة الحضور المعروضة.",
                "Required when the hours go above the attendance excess shown.",
                "当小时数超过所显示的出勤超出部分时必须填写。",
            ),
            "human_confirmed": (
                "علّم الخانة لتأكيد أنك قرأت القيم المعروضة.",
                "Tick the box to confirm you have read the values shown.",
                "勾选以确认您已阅读所示数值。",
            ),
        },
    },
    "attendance_review": {
        "intro": (
            "راجع كل يوم واعتمده بنفسك. تنبيهات اليوم لا تغيّر أي حساب. يمكن إدخال حضور يدوي مع سبب مكتوب.",
            "Review each day and approve it yourself. Day warnings do not change any calculation. A manual attendance entry can be added with a written reason.",
            "请逐日审核并亲自批准。每日提示不会改变任何计算。可以手动录入考勤，但必须填写书面原因。",
        ),
        "fields": {
            "employee_id": (
                "اختر الموظف صاحب الحضور اليدوي.",
                "Choose the employee for the manual attendance entry.",
                "选择需要手动录入考勤的员工。",
            ),
            "work_date": (
                "يوم العمل.",
                "The work day.",
                "工作日。",
            ),
            "clock_in": (
                "تاريخ ووقت الحضور.",
                "Date and time of arrival.",
                "到岗的日期和时间。",
            ),
            "clock_out": (
                "تاريخ ووقت الانصراف.",
                "Date and time of leaving.",
                "离岗的日期和时间。",
            ),
            "reason": (
                "سبب مكتوب من 3 أحرف على الأقل. يُسجَّل في سجل المراجعة.",
                "A written reason of at least 3 characters. It is recorded in the audit log.",
                "至少3个字符的书面原因，将记入审计日志。",
            ),
        },
    },
    "attendance_months": {
        "intro": (
            "راجع الشهر كله قبل اعتماده. اعتماد الحضور هو الخطوة السابقة لإنشاء مسير الرواتب.",
            "Review the whole month before approving it. Approving attendance is the step before creating the payroll run.",
            "批准前请审核整个月份。批准考勤是创建工资单之前的步骤。",
        ),
        "fields": {
            "reason": (
                "سبب مكتوب من 3 أحرف على الأقل. يُسجَّل في سجل المراجعة.",
                "A written reason of at least 3 characters. It is recorded in the audit log.",
                "至少3个字符的书面原因，将记入审计日志。",
            ),
        },
    },
})


PAGE_HELP.update({
    "forms_clearance": {
        "intro": (
            "املأ بيانات الموظف ثم اطبع نموذج إخلاء الطرف. إذا كان على الموظف دين فلا تُطبع الورقة النهائية حتى تحدد طريقة السداد.",
            "Fill in the employee's details, then print the clearance form. If the employee owes a debt, the final sheet is not printed until a repayment method is chosen.",
            "填写员工信息后打印离职清算表。如果员工有欠款，必须先选定还款方式，才能打印最终表格。",
        ),
        "fields": {
            "plan": (
                "اختر طريقة سداد الدين. الحفظ لا يغيّر المبلغ ولا يعني أن الدين سُدّد.",
                "Choose how the debt will be repaid. Saving does not change the amount and does not mean the debt is paid.",
                "选择欠款的还款方式。保存不会改变金额，也不代表欠款已还清。",
            ),
            "note": (
                "اكتب الملاحظة عند اختيار «أخرى» فقط.",
                "Write the note only when you choose Other.",
                "仅在选择“其他”时填写备注。",
            ),
            "date": (
                "تاريخ النموذج.",
                "The date of the form.",
                "表格日期。",
            ),
            "employee_name": (
                "اسم الموظف كما سيظهر في الورقة المطبوعة.",
                "The employee's name as it will appear on the printed sheet.",
                "员工姓名，将按此显示在打印件上。",
            ),
            "job_title": (
                "المسمى الوظيفي للموظف.",
                "The employee's job title.",
                "员工的职位名称。",
            ),
            "national_id": (
                "الرقم القومي للموظف.",
                "The employee's national ID number.",
                "员工的身份证号码。",
            ),
            "reason": (
                "اختر سبب انتهاء الخدمة من القائمة.",
                "Choose the reason the service ended from the list.",
                "从列表中选择服务结束的原因。",
            ),
            "reason_other": (
                "اكتب السبب عند اختيار «أخرى» فقط.",
                "Write the reason only when you choose Other.",
                "仅在选择“其他”时填写原因。",
            ),
            "advance_deduction": (
                "قيمة السلفة المخصومة بالجنيه.",
                "The amount of the advance deducted, in pounds.",
                "已扣除的预支金额（埃及镑）。",
            ),
            "basic_salary": (
                "الراتب الأساسي بالجنيه.",
                "Basic salary in pounds.",
                "基本工资（埃及镑）。",
            ),
            "amount_received": (
                "المبلغ الذي استلمه الموظف بالجنيه.",
                "The amount the employee received, in pounds.",
                "员工实际收到的金额（埃及镑）。",
            ),
        },
    },
    "forms_receipt": {
        "intro": (
            "املأ بيانات الموظف وتاريخ مباشرة العمل ثم اطبع نموذج استلام العمل.",
            "Fill in the employee's details and the work start date, then print the work start receipt.",
            "填写员工信息和开始工作日期，然后打印接手工作确认表。",
        ),
        "fields": {
            "date": (
                "تاريخ النموذج.",
                "The date of the form.",
                "表格日期。",
            ),
            "employee_name": (
                "اسم الموظف كما سيظهر في الورقة المطبوعة.",
                "The employee's name as it will appear on the printed sheet.",
                "员工姓名，将按此显示在打印件上。",
            ),
            "job_title": (
                "المسمى الوظيفي للموظف.",
                "The employee's job title.",
                "员工的职位名称。",
            ),
            "national_id": (
                "الرقم القومي للموظف.",
                "The employee's national ID number.",
                "员工的身份证号码。",
            ),
            "start_date": (
                "تاريخ مباشرة العمل.",
                "The date the employee started work.",
                "员工开始工作的日期。",
            ),
        },
    },
    "employee_debts": {
        "intro": (
            "هذه الصفحة تعرض ما تبقى على الموظف بعد انتهاء الخدمة. لا يوجد إعفاء ولا شطب داخل النظام: المديونية تبقى مفتوحة حتى سداد آخر جنيه.",
            "This page shows what remains owed by an employee after service ended. There is no waiver or write-off in the system: the debt stays open until the last pound is paid.",
            "本页显示员工离职后仍欠的款项。系统内没有豁免或核销：欠款在还清最后一埃及镑之前保持未结。",
        ),
        "fields": {
            "debt_id": (
                "اختر المديونية المفتوحة. يظهر كود الموظف والمتبقي.",
                "Choose the open debt. The employee code and the remaining amount are shown.",
                "选择未结欠款，将显示员工编号和剩余金额。",
            ),
            "amount": (
                "المبلغ المسدد بالجنيه. يجب أن يكون أكبر من صفر.",
                "The amount paid, in pounds. It must be greater than zero.",
                "已还金额（埃及镑），必须大于零。",
            ),
            "method": (
                "نقدا أو تحويل بنكي أو محفظة أو WeChat.",
                "Cash, bank transfer, wallet or WeChat.",
                "现金、银行转账、电子钱包或微信。",
            ),
            "reference": (
                "اختياري: رقم مرجعي للتحويل أو الإيصال.",
                "Optional: a reference number for the transfer or the receipt.",
                "可选：转账或收据的参考编号。",
            ),
        },
    },
})


PAGE_HELP.update({
    "leave_carry_grant": {
        "intro": (
            "منح رصيد مرحَّل من سنة مكتملة: مراجعة ثم تأكيد، ولا يُحفظ شيء قبل التأكيد. انتهاء مدة الإتاحة لا يمسح الرصيد.",
            "Carry a balance forward from a completed year: review, then confirm. Nothing is saved before confirmation. When the availability period ends, the balance is not erased.",
            "从已结束的年度结转余额：先审核再确认，确认之前不会保存任何内容。可用期限结束后，余额不会被清除。",
        ),
        "fields": {
            "leave_type_id": (
                "نوع الرصيد المراد ترحيله.",
                "The type of balance to carry forward.",
                "要结转的余额类型。",
            ),
            "available_from": (
                "أول يوم يمكن فيه استهلاك الرصيد المرحَّل. تُحدد مدة الإتاحة وقت المنح.",
                "The first day the carried balance can be used. The availability period is set at the time of the grant.",
                "结转余额可使用的第一天。可用期限在批准结转时确定。",
            ),
            "available_through": (
                "آخر يوم يمكن فيه استهلاك الرصيد المرحَّل.",
                "The last day the carried balance can be used.",
                "结转余额可使用的最后一天。",
            ),
        },
    },
    "leave_exact_adjustment": {
        "intro": (
            "تعديل رصيد الإجازات يدويا لمدير الموارد البشرية فقط: مراجعة ثم تأكيد، ولا يُحفظ شيء قبل التأكيد.",
            "Manual leave balance adjustment, for the HR manager only: review, then confirm. Nothing is saved before confirmation.",
            "手动调整休假余额，仅限人力资源经理：先审核再确认，确认之前不会保存任何内容。",
        ),
        "fields": {
            "leave_type_id": (
                "نوع الرصيد المراد تعديله.",
                "The type of balance to adjust.",
                "要调整的余额类型。",
            ),
            "days_delta": (
                "عدد الأيام: موجب للإضافة وسالب للخصم.",
                "Number of days: positive to add, negative to deduct.",
                "天数：正数表示增加，负数表示扣减。",
            ),
            "reason": (
                "اكتب سبب تعديل الرصيد. السبب مطلوب.",
                "A reason for the adjustment is required.",
                "必须填写调整原因。",
            ),
        },
    },
    "leave_termination_decision": {
        "intro": (
            "سجّل قرار الموارد البشرية في عدد أيام الإجازة السنوية المتبقية حتى آخر يوم عمل. الحفظ سجل تدقيق فقط: لا يخصم رصيدا ولا يغيّر الرواتب ولا نموذج إخلاء الطرف.",
            "Record the HR decision on how many days of the remaining annual leave count up to the last working day. Saving is an audit record only: it does not deduct a balance and does not change payroll or the clearance form.",
            "记录人力资源对截至最后工作日的剩余年假天数的决定。保存仅作为审计记录：不会扣减余额，也不会改变工资或离职清算表。",
        ),
        "fields": {
            "mode": (
                "لا شيء، أو كل الرصيد المتبقي، أو عدد أيام محدد لا يزيد عن الرصيد.",
                "None, all of the remaining balance, or a set number of days that does not exceed the balance.",
                "无、全部剩余余额，或不超过余额的指定天数。",
            ),
            "days": (
                "عدد الأيام عند اختيار «عدد أيام محدد» فقط.",
                "The number of days, only when you choose a set number of days.",
                "仅在选择“指定天数”时填写天数。",
            ),
            "payroll_item_id": (
                "اختياري: بند الراتب المستخدم كأساس للمبلغ الإعلامي. المبلغ = الأيام × الراتب الأساسي ÷ 30، دون أي مكافأة، وهو للعلم فقط.",
                "Optional: the payroll item used as the basis for the information-only amount. Amount = days × basic salary ÷ 30, without any reward. It is for information only.",
                "可选：作为参考金额依据的工资项目。金额 = 天数 × 基本工资 ÷ 30，不含任何奖金，仅供参考。",
            ),
            "reason": (
                "سبب القرار مطلوب.",
                "A reason for the decision is required.",
                "必须填写决定原因。",
            ),
            "human_confirmed": (
                "علّم الخانة لتأكيد أن هذا قرارك.",
                "Tick the box to confirm this is your decision.",
                "勾选以确认这是您的决定。",
            ),
        },
    },
    "leave_zero_decision": {
        "intro": (
            "اختر النوع والسنة المكتملة وراجع الأيام المعروضة قبل التصفير. التصفير لا يرحّل الأيام.",
            "Choose the type and the completed year and check the days shown before zeroing. Zeroing does not carry the days forward.",
            "选择类型和已结束的年度，并在清零前核对所示天数。清零不会结转这些天数。",
        ),
        "fields": {
            "choice": (
                "النوع والسنة المكتملة المراد تصفير رصيدها.",
                "The type and completed year whose balance is to be zeroed.",
                "要清零余额的类型和已结束年度。",
            ),
            "reviewed_on": (
                "تاريخ المراجعة.",
                "The review date.",
                "审核日期。",
            ),
            "reason": (
                "سبب المراجعة مطلوب.",
                "A reason for the review is required.",
                "必须填写审核原因。",
            ),
        },
    },
    "leave_carry_expiry": {
        "intro": (
            "راجع منحة الترحيل المنتهية قبل استبعاد الأيام غير المستعملة. لا يُحفظ شيء قبل التأكيد.",
            "Review the expired carry grant before excluding the unused days. Nothing is saved before confirmation.",
            "在排除未使用天数之前，请先审核已到期的结转批准。确认之前不会保存任何内容。",
        ),
        "fields": {
            "grant": (
                "اختر منحة الترحيل المراد مراجعتها.",
                "Choose the carry grant to review.",
                "选择要审核的结转批准。",
            ),
            "evaluated_on": (
                "تاريخ المراجعة.",
                "The review date.",
                "审核日期。",
            ),
            "reason": (
                "سبب المراجعة مطلوب.",
                "A reason for the review is required.",
                "必须填写审核原因。",
            ),
        },
    },
    "leave_legacy_import": {
        "intro": (
            "ارفع ملف إكسل قديم للإجازات لمراجعة المطابقة قبل أي استيراد. المراجعة وحدها لا تغيّر الأرصدة.",
            "Upload an old leave Excel file to review the match before any import. The review alone does not change any balance.",
            "上传旧的休假 Excel 文件，在任何导入之前先审核匹配结果。仅审核不会更改任何余额。",
        ),
        "fields": {
            "file": (
                "ملف إكسل بصيغة xlsx. الحد الأقصى 10 ملايين بايت (حوالي 9.5 ميجابايت).",
                "An xlsx Excel file. Maximum 10 million bytes (about 9.5 MB).",
                "xlsx 格式的 Excel 文件，最大 1000 万字节（约 9.5 MB）。",
            ),
            "year": (
                "سنة المصدر: أربعة أرقام، مثل 2026.",
                "The source year: four digits, such as 2026.",
                "来源年份：四位数字，例如 2026。",
            ),
        },
    },
})


PAGE_HELP.update({
    "payroll_run": {
        "intro": (
            "راجع بيانات كل موظف ثم احفظ التعديلات وراجع صافي المستحق. اعتماد المسير وإغلاق الشهر وتسجيل الصرف خطوات منفصلة. بعد الاعتماد يبقى المسير مقفلا ولا يُعاد فتحه.",
            "Check each employee's figures, then save the changes and check the net amount due. Approving the run, closing the month and recording payments are separate steps. After approval the run stays locked and is not reopened.",
            "请核对每位员工的数据，保存修改并检查应付净额。批准工资单、结账和登记付款是相互独立的步骤。批准后工资单保持锁定，不能重新打开。",
        ),
        "fields": {
            "absence_days": (
                "عدد أيام الغياب المعتمدة للشهر. تُسجَّل كعدد للشهر بدون تواريخ.",
                "The number of approved absence days for the month. They are recorded as a month count without dates.",
                "当月已批准的缺勤天数，按当月总数记录，不含具体日期。",
            ),
            "overtime_hours": (
                "ساعات الوقت الإضافي. لا تعتمدها قبل التحقق منها. يمكن مراجعتها يوما بيوم من «مراجعة وتأكيد الأيام».",
                "Overtime hours. Do not approve them before checking. They can be reviewed day by day from Review and confirm days.",
                "加班小时数。核对之前请勿批准。可以通过“审核并确认天数”逐日审核。",
            ),
            "attendance_bonus": (
                "مكافأة الحضور بالجنيه.",
                "The attendance reward in pounds.",
                "出勤奖金（埃及镑）。",
            ),
            "occupancy_bonus": (
                "مكافأة الإشغال بالجنيه.",
                "The occupancy reward in pounds.",
                "入住率奖金（埃及镑）。",
            ),
            "performance_bonus": (
                "مكافأة الأداء بالجنيه. لا تدخل في سعر ساعة الوقت الإضافي.",
                "The performance reward in pounds. It is not part of the overtime hourly rate.",
                "绩效奖金（埃及镑）。不计入加班小时费率。",
            ),
            "other_bonus": (
                "مكافآت أخرى بالجنيه.",
                "Other rewards in pounds.",
                "其他奖金（埃及镑）。",
            ),
            "insurance_share": (
                "حصة التأمين المخصومة بالجنيه.",
                "The insurance share deducted, in pounds.",
                "扣除的保险份额（埃及镑）。",
            ),
            "taxes": (
                "الضرائب المخصومة بالجنيه.",
                "The tax deducted, in pounds.",
                "扣除的税款（埃及镑）。",
            ),
            "lateness_deduction": (
                "خصم التأخير أو الانصراف المبكر بالجنيه.",
                "The deduction for lateness or early leaving, in pounds.",
                "迟到或早退的扣款（埃及镑）。",
            ),
            "other_deductions": (
                "خصومات أخرى بالجنيه.",
                "Other deductions in pounds.",
                "其他扣款（埃及镑）。",
            ),
            "note": (
                "ملاحظات اختيارية على هذا البند.",
                "Optional notes on this item.",
                "对该项目的可选备注。",
            ),
            "amount": (
                "المبلغ المدفوع بالجنيه.",
                "The amount paid, in pounds.",
                "已付金额（埃及镑）。",
            ),
            "paid_date": (
                "تاريخ الصرف الفعلي.",
                "The actual payment date.",
                "实际发放日期。",
            ),
            "method": (
                "نقدا أو تحويل بنكي أو محفظة أو WeChat.",
                "Cash, bank transfer, wallet or WeChat.",
                "现金、银行转账、电子钱包或微信。",
            ),
            "reference": (
                "اختياري: رقم مرجعي أو رقم الإيصال.",
                "Optional: a reference number or the receipt number.",
                "可选：参考编号或收据编号。",
            ),
        },
    },
    "staff_actions": {
        "intro": (
            "سجّل إجراء الموظف مع سبب مكتوب. كل إجراء يُسجَّل في سجل المراجعة.",
            "Record the staff action with a written reason. Every action is recorded in the audit log.",
            "记录员工操作并填写书面原因。每项操作都会记入审计日志。",
        ),
        "fields": {
            "title": (
                "عنوان قصير يصف الإجراء.",
                "A short title that describes the action.",
                "简短描述该操作的标题。",
            ),
            "reason": (
                "السبب مطلوب. اكتب التفاصيل اللازمة لمن يراجع السجل لاحقا.",
                "The reason is required. Write the details a later reviewer of the record will need.",
                "必须填写原因。请写明日后查阅记录者所需的详细信息。",
            ),
            "days": (
                "عدد الأيام. يقبل نصف يوم.",
                "The number of days. Half a day is accepted.",
                "天数，可以填半天。",
            ),
            "amount": (
                "المبلغ بالجنيه.",
                "The amount in pounds.",
                "金额（埃及镑）。",
            ),
            "attendance_month": (
                "شهر الحضور الذي سُجّل فيه الخطأ.",
                "The attendance month in which the mistake was recorded.",
                "记录有误的考勤月份。",
            ),
            "payroll_month": (
                "شهر الرواتب الذي يتأثر بالإجراء.",
                "The payroll month affected by the action.",
                "受该操作影响的工资月份。",
            ),
        },
    },
})


PAGE_HELP.update({
    "audit": {
        "intro": (
            "سجل المراجعة للقراءة فقط: لا يمكن تعديله ولا حذفه. يعرض الإجراءات المهمة من الأحدث إلى الأقدم.",
            "The audit log is read only: it cannot be edited or deleted. It shows important actions from newest to oldest.",
            "审计日志只读，不能修改或删除。它按从新到旧的顺序显示重要操作。",
        ),
        "fields": {
            "q": (
                "ابحث بكلمة أو بكود موظف، مثل: رواتب أو MY-0001.",
                "Search by a word or an employee code, such as payroll or MY-0001.",
                "按关键词或员工编号搜索，例如：工资 或 MY-0001。",
            ),
        },
    },
    "leave_month_review": {
        "intro": (
            "راجع شهر الإجازات قبل اعتماده. اكتب سبب المراجعة وأكّد أنك قرأت القيم المعروضة.",
            "Review the leave month before approving it. Write the reason for the review and confirm you have read the values shown.",
            "批准前请审核休假月份。填写审核原因，并确认您已阅读所示数值。",
        ),
        "fields": {
            "year": (
                "السنة المراد مراجعتها.",
                "The year to review.",
                "要审核的年份。",
            ),
            "month_number": (
                "رقم الشهر المراد مراجعته.",
                "The number of the month to review.",
                "要审核的月份编号。",
            ),
            "reason": (
                "سبب المراجعة مطلوب.",
                "A reason for the review is required.",
                "必须填写审核原因。",
            ),
            "human_confirmed": (
                "علّم الخانة لتأكيد أنك قرأت القيم المعروضة.",
                "Tick the box to confirm you have read the values shown.",
                "勾选以确认您已阅读所示数值。",
            ),
        },
    },
    "leave_month_preview": {
        "intro": (
            "معاينة الأرصدة الشهرية للقراءة فقط. لا تحفظ شيئا ولا تغيّر أي رصيد.",
            "The monthly balance preview is read only. It saves nothing and changes no balance.",
            "月度余额预览只读，不保存任何内容，也不会更改任何余额。",
        ),
        "fields": {
            "month": (
                "الشهر المراد معاينته.",
                "The month to preview.",
                "要预览的月份。",
            ),
        },
    },
    "leave_workbench": {
        "intro": (
            "اختر الموظف والفترة لفتح ملف الإجازات. هذه الصفحة للعرض والتنقل بين الشاشات.",
            "Choose the employee and the period to open the leave file. This page is for viewing and moving between screens.",
            "选择员工和期间以打开休假档案。本页用于查看以及在各屏幕之间跳转。",
        ),
        "fields": {
            "employee_id": (
                "اختر الموظف.",
                "Choose the employee.",
                "选择员工。",
            ),
            "period_start": (
                "بداية الفترة.",
                "The start of the period.",
                "期间开始日期。",
            ),
            "period_end": (
                "نهاية الفترة.",
                "The end of the period.",
                "期间结束日期。",
            ),
        },
    },
    "leave_policies": {
        "intro": (
            "تعديل فئات أيام الإجازة لمدير الموارد البشرية وحده. يسري التغيير من 1 يناير فقط، من عام 2026 فصاعدا، والسنوات السابقة تبقى كما هي.",
            "Changing leave-day tiers is for the HR manager only. A change applies from 1 January only, from 2026 onward, and earlier years stay as they are.",
            "休假天数档次仅人力资源经理可修改。更改只能从1月1日起生效，且从2026年起，之前的年度保持不变。",
        ),
        "fields": {
            "base_id": (
                "اختر نسخة البداية التي تبني عليها التعديل.",
                "Choose the starting version your change is built on.",
                "选择作为修改基础的起始版本。",
            ),
            "effective_from_year": (
                "سنة سريان تغيير فئة 30 يوما: 2026 أو بعدها. تُستعمل عند تغيير فئة 30 يوما فقط. اتركها فارغة لتبدأ من 2026.",
                "The year the 30-day tier change takes effect: 2026 or later. Used only when changing the 30-day tier. Leave it empty to start from 2026.",
                "30天档次更改的生效年份：2026年或之后。仅在更改30天档次时使用。留空则从2026年开始。",
            ),
            "reason": (
                "سبب تعديل الفئات مطلوب.",
                "A reason for changing the tiers is required.",
                "必须填写更改档次的原因。",
            ),
        },
    },
    "ai": {
        "intro": (
            "اكتب سؤالك أو أمرك. على كل إجابة وسم: «محسوبة من النظام» لما تحسبه قاعدة البيانات، و«نص النموذج، غير مؤكد» لما كتبه النموذج المحلي، فراجع المصدر قبل الاعتماد عليه. أوامر التعديل تتحول إلى خطة معروضة عليك، ولا يتم أي تنفيذ قبل موافقتك الصريحة. المعالجة كلها على جهازك دون إنترنت، والنموذج ينام بعد ثلاث دقائق من آخر إجابة فقد يتأخر أول رد قليلًا. إن تعذر النموذج يعمل المساعد بالإجابات المهيكلة من النظام. المساعد لمدير الموارد البشرية وحده.",
            "Write your question or command. Each answer carries a label: 'Calculated by the system' for what the database computes, and 'Model text, unverified' for what the local model wrote, so check the source before relying on it. Modification commands become a plan shown to you, and nothing runs before your explicit approval. All processing is on your device with no internet, and the model sleeps three minutes after the last answer, so the first reply may take a little longer. If the model is unavailable, the assistant uses the structured answers from the system. The assistant is for the HR manager only.",
            "输入您的问题或指令。每条回答都带标签：“由系统计算”表示数据库计算的内容，“模型文字，未经核实”表示本地模型写的内容，请先核对来源再采用。修改类指令会变成展示给您的计划，在您明确批准之前不会执行任何操作。所有处理都在您的设备上进行，无需联网；模型在最后一次回答三分钟后进入休眠，因此第一次回复可能稍慢。如果模型不可用，助手会使用系统的结构化回答。助手仅限人力资源经理使用。",
        ),
        "fields": {
            "question": (
                "حتى 2000 حرف. مثال للتنفيذ: نفذ: اعتمد مسير الرواتب رقم 3.",
                "Up to 2000 characters. Example of a command: run: approve payroll run number 3.",
                "最多2000个字符。执行指令示例：执行：批准编号为3的工资单。",
            ),
        },
    },
})


PAGE_HELP.update({
    "sync_device_pair": {
        "intro": (
            "من هنا تنشئ رمز ربط لجهاز جديد. اختر دور الجهاز واسمه ثم اضغط «إنشاء رمز الربط». يظهر الرمز في الصفحة التالية مرة واحدة فقط. الجهاز الجديد يبدأ من نسخة من الجهاز الرئيسي، ولا يعمل قبل أن توافق على طلب ربطه.",
            "Create a pairing code for a new device here. Choose the device role and name, then press \"Create pairing code\". The code is shown once on the next page. The new device starts from a copy of the main device and does not work until you approve its pairing request.",
            "在此为新设备生成绑定码。选择设备角色和名称，然后点击“生成绑定码”。绑定码只会在下一页显示一次。新设备从主设备的副本开始，在您批准其绑定请求之前无法使用。",
        ),
        "fields": {
            "intended_role": (
                "اختر دور الجهاز الجديد. يحدد الدور البيانات التي يراها الجهاز ويرسلها. عند استبدال جهاز قديم يكون الدور هو دور الجهاز القديم نفسه.",
                "Choose the role of the new device. The role decides which data the device can see and send. When you replace an old device, the role is the same as the old device.",
                "选择新设备的角色。角色决定该设备可以查看和发送哪些数据。替换旧设备时，角色与旧设备相同。",
            ),
            "new_device_id": (
                "اسم الجهاز الجديد: حروف إنجليزية وأرقام ونقطة وشرطة وشرطة سفلية فقط، حتى 64 حرفا. الاسم المقترح جاهز للاستخدام، ولا يمكن استخدام اسم موجود من قبل.",
                "The name of the new device: English letters, digits, dot, dash and underscore only, up to 64 characters. The suggested name is ready to use. A name that already exists cannot be used.",
                "新设备的名称：仅限英文字母、数字、点、短横线和下划线，最多64个字符。系统建议的名称可直接使用。已存在的名称不能重复使用。",
            ),
        },
    },
    "sync_device_code": {
        "intro": (
            "هذا هو رمز ربط الجهاز الجديد. اكتبه على الجهاز الجديد مع اسم الجهاز. الرمز صالح عشر دقائق ويستخدم مرة واحدة، ولن يظهر مرة أخرى بعد إغلاق هذه الصفحة. اكتب كذلك بصمة المفتاح الأمني لهذا الكمبيوتر إن ظهرت. بعد ذلك ينتظر الجهاز موافقتك في صفحة طلبات الربط.",
            "This is the pairing code for the new device. Type it on the new device together with the device name. The code is valid for ten minutes and can be used once; it will not be shown again after you close this page. Also type the security key fingerprint of this computer if it is shown. After that the device waits for your approval on the pairing requests page.",
            "这是新设备的绑定码。请在新设备上连同设备名称一起输入。绑定码有效期为十分钟且只能使用一次，关闭此页面后不会再次显示。如果页面显示了本电脑的安全密钥指纹，也请一并输入。之后新设备将在绑定请求页面等待您的批准。",
        ),
    },
})

# Screens that exist as service code only (no template yet). Same triples, same i18n merge; no template check.
PENDING_SCREEN_HELP: dict[str, dict] = {
    "sync_conflicts": {
        "intro": (
            "تعرض هذه الصفحة تعارضات المزامنة التي تنتظر قرارك. يحدث التعارض حين يغيّر جهازان القيمة نفسها، أو يحذف أحدهما سجلا عدّله الآخر. اختر «اعتماد» لتطبيق تعديل الجهاز على الجهاز الرئيسي، أو «رفض» لإبقاء ما في الجهاز الرئيسي. يُسجَّل كل قرار في سجل المراجعة باسمك دون القيم، ولا يمكن تغييره بعد اتخاذه.",
            "This page lists sync conflicts waiting for your decision. A conflict happens when two devices change the same value, or one deletes a record the other edited. Choose \"Accept\" to apply the device change on the main device, or \"Reject\" to keep what the main device has. Every decision is recorded in the audit log under your name, without the values, and cannot be changed once made.",
            "此页面列出等待您决定的同步冲突。当两台设备修改同一个值，或一台设备删除了另一台设备修改过的记录时，就会产生冲突。点击“接受”将设备上的更改应用到主设备，点击“拒绝”则保留主设备上的内容。每个决定都会以您的名字记入审计日志（不含具体数值），一经作出不能更改。",
        ),
        "fields": {
            "decision": (
                "اعتماد: يطبّق تعديل الجهاز. رفض: يُبقي ما في الجهاز الرئيسي ويهمل تعديل الجهاز. القرار يُطبَّق مرة واحدة فقط، والضغط المتكرر لا يكرره.",
                "Accept: applies the device change. Reject: keeps what the main device has and discards the device change. A decision is applied only once; pressing again does not repeat it.",
                "接受：应用设备上的更改。拒绝：保留主设备上的内容并丢弃设备上的更改。决定只会应用一次，重复点击不会再次执行。",
            ),
        },
        "disabled": {
            "accept": (
                "زر «اعتماد» غير متاح حين يكون السجل قد حُذف في الجهاز الرئيسي، أو حين يتعارض الاسم أو الرقم مع سجل موجود، لأن النظام لا يعيد سجلا محذوفا. الخيار المتاح هنا هو «رفض» فقط.",
                "The \"Accept\" button is not available when the record was deleted on the main device, or when a name or number collides with an existing record, because the system does not bring back a deleted record. Only \"Reject\" is available here.",
                "当记录已在主设备上被删除，或名称、编号与现有记录冲突时，“接受”按钮不可用，因为系统不会恢复已删除的记录。此时只能选择“拒绝”。",
            ),
        },
    },
    "sync_incomplete": {
        "intro": (
            "تنبيه: يوجد موظف أُنشئ على جهاز ثانوي ولم تكتمل بياناته. لا يدخل هذا الموظف الرواتب ولا الحضور قبل أن يكمل مدير الموارد البشرية الوظيفة والراتب الأساسي وساعات العمل اليومية. بعد الإكمال يصبح الموظف نشطا وتبدأ فترة خدمته من تاريخ التعيين.",
            "Alert: an employee was created on a secondary device and the details are not complete. This employee does not enter payroll or attendance until the HR manager completes the position, the basic salary and the daily working hours. After completion the employee becomes active and the service period starts on the hire date.",
            "提醒：有一名员工是在辅助设备上创建的，资料尚未完整。在人力资源经理补全职位、基本工资和每日工作小时数之前，该员工不会进入工资和考勤。补全后员工转为在职，服务期从入职日期开始计算。",
        ),
        "fields": {
            "position": (
                "المسمى الوظيفي للموظف.",
                "The employee's job title.",
                "员工的职位名称。",
            ),
            "basic_salary": (
                "الراتب الأساسي بالجنيه، ويجب أن يكون أكبر من صفر. يُسجَّل هنا كراتب افتتاحي دون تاريخ سريان أو سبب.",
                "The basic salary in pounds; it must be above zero. It is recorded here as the opening salary, without an effective date or a reason.",
                "基本工资（埃及镑），必须大于零。此处记录为起始工资，无需生效日期或原因。",
            ),
            "daily_hours": (
                "ساعات العمل اليومية، أكبر من صفر وحتى 24 ساعة.",
                "Daily working hours, above zero and up to 24 hours.",
                "每日工作小时数，大于零且不超过24小时。",
            ),
        },
    },
    "sync_restore_refused": {
        "intro": (
            "رُفضت المزامنة لأن الجهاز الرئيسي استُرجع من نسخة احتياطية أقدم، فصار هذا الجهاز أحدث من الرئيسي. لم يُرسل ولم يُستقبل أي شيء، ولم يتغير شيء في الجهاز الرئيسي. التعديلات التي لم تصل إلى الرئيسي تعتبر ضائعة وتظهر في صفحة التعديلات المرفوضة بالاسم والحقل فقط. الحل هو ربط الجهاز برقم جديد ورمز ربط جديد، فيبدأ من نسخة من الرئيسي.",
            "Sync was refused because the main device was restored from an older backup, so this device is now ahead of the main device. Nothing was sent or received, and nothing changed on the main device. Changes that did not reach the main device are treated as lost and are listed on the rejected changes page by name and field only. The fix is to pair the device again with a new device number and a new pairing code; it then starts from a copy of the main device.",
            "同步被拒绝，因为主设备是用较旧的备份恢复的，导致本设备比主设备更新。没有发送或接收任何数据，主设备也没有任何变化。尚未到达主设备的更改视为丢失，并仅按名称和字段列在“被拒绝的更改”页面。解决办法是用新的设备编号和新的绑定码重新绑定该设备，它将从主设备的副本重新开始。",
        ),
    },
}


def _page(page: str) -> dict:
    return PAGE_HELP.get(page) or PENDING_SCREEN_HELP.get(page, {})


def _all_pages():
    yield from PAGE_HELP.values()
    yield from PENDING_SCREEN_HELP.values()


def help_for(page: str) -> dict:
    """Arabic help structure for one page (the translator localizes it at render time)."""
    page_help = _page(page)
    out: dict = {}
    if "intro" in page_help:
        out["intro"] = page_help["intro"][0]
    for group in ("fields", "disabled"):
        if group in page_help:
            out[group] = {k: v[0] for k, v in page_help[group].items()}
    return out


def iter_triples():
    for page_help in _all_pages():
        if "intro" in page_help:
            yield page_help["intro"]
        for group in ("fields", "disabled"):
            yield from page_help.get(group, {}).values()


def catalogs() -> tuple[dict[str, str], dict[str, str]]:
    en: dict[str, str] = {}
    zh: dict[str, str] = {}
    for ar, e, z in iter_triples():
        en.setdefault(ar, e)
        zh.setdefault(ar, z)
    return en, zh


def field_hint(page: str, name: str) -> str:
    """Layout 1: the short hint text shown under a field label (always visible). Empty if none.

    The template wraps it in <span class="field-hint">, so the static template audit sees a
    separate node and the runtime translator matches the Arabic text exactly.
    """
    entry = _page(page).get("fields", {}).get(name)
    return entry[0] if entry else ""


def page_intro(page: str):
    """Layout 1: the page help behind the existing info button (details.hint). Empty if none."""
    from markupsafe import Markup, escape
    entry = _page(page).get("intro")
    if not entry:
        return ""
    return (Markup('<details class="hint page-intro"><summary>تعليمات</summary><p class="muted">')
            + escape(entry[0]) + Markup("</p></details>"))
