"""Offline UI translation and document direction handling.

Only known interface labels and selected presentation attributes are translated. Form values and input data are left untouched; dynamic text is translated only when it exactly matches a catalog entry.
"""
from __future__ import annotations

import re
from html import escape
from html.parser import HTMLParser



class TranslationConflict(ValueError):
    """The same Arabic key was given two different translations."""


class _Catalog(dict):
    """A translation table where every key has exactly one value.
    Repeating the same value is fine; a second, different value raises instead of silently replacing the first.
    setdefault() fills a gap only: a different value for a key that is already set is recorded in
    `shadowed` (tests pin that list) and never applied."""

    def __init__(self, name, data=None):
        super().__init__()
        self.name = name
        self.shadowed = []
        if data:
            self.update(data)

    def __setitem__(self, key, value):
        if key in self and dict.__getitem__(self, key) != value:
            raise TranslationConflict(f"{self.name}[{key!r}] is already {dict.__getitem__(self, key)!r}, refusing {value!r}")
        dict.__setitem__(self, key, value)

    def update(self, data=(), **kwargs):
        for key, value in dict(data, **kwargs).items():
            self[key] = value

    def setdefault(self, key, value=None):
        if key not in self:
            dict.__setitem__(self, key, value)
        elif dict.__getitem__(self, key) != value:
            self.shadowed.append((key, value))
        return dict.__getitem__(self, key)


EN = _Catalog('EN', {
    "بدل يوم راحة": "Compensation for a rest day",
    "راحة بديلة": "Substitute rest",
    "تجاهل": "Ignore",
"العربية": "Arabic",
"English": "English",
"中文": "Chinese",
"ماذا يستطيع المساعد؟": "What can the assistant do?",
"يسأل ويجيب": "Ask and answer",
"أرقام وحالات مباشرة من قاعدة البيانات: الموظفون، الحضور، الإجازات، الرواتب.": "Figures and statuses directly from the database: employees, attendance, leave, payroll.",
"ينفذ بأمان": "Acts safely",
"أوامر التعديل تتحول إلى خطة واضحة معروضة عليك، ولا يتم أي تنفيذ قبل موافقتك الصريحة.": "Modification commands become a clear plan shown to you; nothing executes before your explicit approval.",
"خصوصية كاملة": "Full privacy",
"كل المعالجة تتم على جهازك المحلي، ولا تغادر بيانات الفندق إلى أي خدمة خارجية.": "All processing happens on your local machine; hotel data never leaves to any external service.",
"اضغط على أي مثال لنسخه في مربع السؤال.": "Tap any example to copy it into the question box.",
"ما الذي يحتاج مراجعة في الحضور هذا الشهر؟": "What needs review in attendance this month?",
"نظام الموارد البشرية والرواتب": "HR & Payroll System",
"الرئيسية": "Home",
"العودة للرئيسية": "Back to home",
"الصفحة غير موجودة": "Page not found",
"الرابط غير صحيح أو الصفحة انتقلت. ارجع إلى الرئيسية وأكمل من هناك.": "The link is wrong or the page has moved. Go back home and continue from there.",
"غير مسموح بهذا الإجراء": "Action not allowed",
"ليس لديك صلاحية تنفيذ هذا الإجراء. ارجع للرئيسية.": "You do not have permission to perform this action. Go back home.",
"البيانات غير مكتملة أو غير صحيحة": "Incomplete or invalid data",
"ارجع وجرّب مرة أخرى.": "Go back and try again.",
"رقم الصفحة": "Page number",
"تعذر الاعتماد: يوجد خصم غياب قد يتعارض مع إجازة مدفوعة معتمدة ولم تتم مراجعته بعد. راجع البنود المعلَّمة بالأسفل.": "Approval failed: an absence deduction may conflict with approved paid leave and has not been reviewed. Check the flagged items below.",
"تغيّرت الأرقام منذ المراجعة. لم يتم الاعتماد، وهذه الأرقام المحدَّثة. راجعها ثم اعتمد.": "The figures changed since the review. Approval was not done; these are the refreshed figures. Review them, then approve.",
"تنبيه: تغيّرت بيانات الراتب أو ساعات العمل بعد تجهيز هذا الكشف للموظفين:": "Warning: salary or working hours changed after this run was prepared for:",
"الكشف مبني على اللقطة القديمة. راجع بنودهم قبل الاعتماد.": "The run is built on the old snapshot. Review their items before approval.",
"احتمال تعارض يحتاج مراجعة: لهذا الموظف إجازة مدفوعة معتمدة في نفس الشهر، ومسجل عليه": "Possible conflict needs review: this employee has approved paid leave in the same month, with",
"يوم غياب. أيام الغياب تُسجل كعدد للشهر بدون تواريخ، فقد تتطابق مع أيام الإجازة وقد لا تتطابق. تأكد أن الخصم صحيح ثم أكّد المراجعة.": "absence day(s) recorded. Absence is a month-level count without dates, so it may or may not overlap the leave days. Make sure the deduction is correct, then confirm the review.",
"إجازة من": "Leave from",
"تمت مراجعة التعارض. يمكن اعتماد المسير.": "Conflict reviewed. The run can be approved.",
"تأكيد مراجعة التعارض": "Confirm conflict review",
"لا يوجد تعارض غياب مع إجازة مدفوعة قائم لهذا البند.": "This item has no absence/paid-leave conflict to review.",
"لديك تعديلات غير محفوظة في بند الراتب. تأكيد المراجعة الآن سيتجاهلها ويراجع القيم المحفوظة فقط. احفظ التعديلات أولًا أو أكّد للمتابعة.": "You have unsaved changes in the payroll item. Confirming the review now will ignore them and review the saved values only. Save first, or confirm to continue.",
"تنبيه: موظفون لهم فترة خدمة نشطة في هذا الشهر غير مشمولين في هذا المسير:": "Warning: employees with an active service period this month are not included in this payroll run:",
"راجع إدراجهم قبل الاعتماد حتى لا تفوت مستحقاتهم.": "Review their inclusion before approval so their pay is not missed.",
"إجمالي الصافي": "Total net",
"إجمالي المدفوع": "Total paid",
"إجمالي المتبقي": "Total remaining",
"تعديل": "Edit",
"ابحث بالاسم أو الكود": "Search by name or code",
"الدفعات": "Payments",
"تصحيح تسجيل دفعة": "Correct a payment record",
"نشطة": "Active",
"تم تصحيحها بالقيد رقم": "Corrected by entry no.",
"قيد تصحيح للدفعة رقم": "Correction entry for payment no.",
"المبلغ الصحيح": "Correct amount",
"سبب التصحيح": "Correction reason",
"تأكيد التصحيح": "Confirm correction",
"بعد التصحيح:": "After correction:",
"والمتبقي": "and remaining",
"تعذر تصحيح الدفعة. تحقق من المبلغ والسبب وأن الدفعة لم تُصحح من قبل.": "Could not correct the payment. Check the amount and reason, and that the payment was not already corrected.",
"لوحة التحكم": "Dashboard",
"مساعد الذكاء الاصطناعي": "AI Assistant",
"الموارد البشرية": "Human Resources",
"الموظفون": "Employees",
"الحضور والانصراف": "Attendance",
"الإجازات": "Leave",
"الجزاءات والمكافآت": "Sanctions & Rewards",
"جدول الأمن": "Security Roster",
"الرواتب والمالية": "Payroll & Finance",
"مسيرات الرواتب": "Payroll Runs",
"السلف": "Advances",
"التقارير": "Reports",
"النظام": "System",
"النسخ الاحتياطي": "Backup",
"تسجيل الدخول — نظام الموارد البشرية": "Sign in — HR System",
"تسجيل الدخول": "Sign In",
"شعار الفندق": "Hotel logo",
"اسم المستخدم": "Username",
"أدخل اسم المستخدم": "Enter your username",
"كلمة المرور": "Password",
"أدخل كلمة المرور": "Enter your password",
"تعليمات": "Instructions",
"يعمل محليًا على Windows 10 و 11 — ولا يُعرض على الإنترنت.": "Runs locally on Windows 10 and 11 — not exposed to the internet.",
"اسم المستخدم أو كلمة المرور غير صحيحة.": "The username or password is incorrect.",
"نظرة سريعة على حالة العمل والمهام التي تحتاج قرار مسؤول الموارد البشرية.": "A quick overview of operations and tasks requiring an HR administrator's decision.",
"نظرة سريعة على حالة العمل والمهام التي تحتاج قرار مدير المالية.": "A quick overview of operations and tasks requiring the finance manager's decision.",
"نظرة سريعة على حالة العمل والمهام التي تحتاج قرارك.": "A quick overview of operations and the tasks that need your decision.",
"تسجيل الخروج": "Sign Out",
"الحالة الآن": "Current Status",
"أهلًا بك،": "Welcome,",
"كل الأرقام التالية مأخوذة مباشرة من قاعدة البيانات المحلية.": "All figures below are taken directly from the local database.",
"فتح التقارير": "Open Reports",
"مؤشرات رئيسية": "Key Metrics",
"ملخص النظام": "System Summary",
"الموظفون النشطون": "Active Employees",
"إدارة الموظفين ←": "Manage Employees →",
"الموظفون السابقون": "Former Employees",
"السجل الوظيفي ←": "Employment Records →",
"حضور يحتاج مراجعة": "Attendance Awaiting Review",
"مراجعة الحضور ←": "Review Attendance →",
"إجازات غير مؤكدة": "Unconfirmed Leave Requests",
"فتح الإجازات ←": "Open Leave →",
"سلف قيد الإجراء": "Advances in Progress",
"فتح السلف ←": "Open Advances →",
"جزاءات ومكافآت للمراجعة": "Sanctions & Rewards Awaiting Review",
"فتح الإجراءات ←": "Open Actions →",
"مسيرات رواتب مفتوحة": "Open Payroll Runs",
"فتح الرواتب ←": "Open Payroll →",
"المهام": "Tasks",
"ما يحتاج متابعة": "Items Requiring Follow-up",
"استيراد الحضور والبصمة": "Import Attendance & Fingerprint Data",
"رفع الملفات الأصلية ومراجعة مشاكل الاستيراد.": "Upload source files and review import issues.",
"مطابقة الحضور الشهرية": "Monthly Attendance Reconciliation",
"مراجعة الفجوات والاستثناءات قبل الاعتماد.": "Review gaps and exceptions before approval.",
"مراجعة الرواتب": "Review Payroll",
"معاينة المسير قبل الاعتماد والإغلاق.": "Preview the payroll run before approval and closing.",
"حماية البيانات والتحقق من النسخ.": "Protect data and verify backups.",
"الوحدات": "Modules",
"الوصول السريع": "Quick Access",
"البيانات والهيكل الإداري": "Employee data and organization structure",
"الاستيراد والمراجعة والمطابقة": "Import, review, and reconciliation",
"الأرصدة والطلبات والسجل": "Balances, requests, and history",
"المعاينة والاعتماد والصرف": "Preview, approval, and payment",
"الطلبات والأقساط والخصومات": "Requests, installments, and deductions",
"التسجيل والاعتماد والتاريخ": "Recording, approval, and history",
"Excel وPDF وفترات مخصصة": "Excel, PDF, and custom date ranges",
"الاستيراد والتحقق اليومي": "Import and daily validation",
"ذكاء محلي اختياري": "Optional Local AI",
"تحليل الأسئلة والبيانات بشكل محلي، مع مراجعة المسؤول قبل أي إجراء مؤثر.": "Analyze questions and data locally. Administrator review is required before any consequential action.",
"فتح المساعد": "Open Assistant",
"إدارة الموظفين": "Employee Management",
"عرض بطاقات منظم: بيانات واضحة وإجراءات مرتبة دون جداول طويلة.": "Organized employee cards with clear information and structured actions.",
"تسجيل جديد": "New Record",
"إضافة موظف": "Employee created",
"الاسم بالكامل": "Full Name",
"الرقم القومي": "National ID",
"الجنسية": "Nationality",
"مصري": "Egyptian",
"أجنبي": "Foreign",
"رقم الباسبور (للأجانب)": "Passport Number (foreign)",
"رقم الهاتف": "Phone Number",
"العنوان": "Address",
"القسم": "Department",
"الفرع": "Branch",
"بدون فرع": "No Branch",
"المسمى الوظيفي": "Job Title",
"بداية فترة الاختبار": "Probation Start Date",
"سنوات خدمة سابقة": "Previous service (years)",
"تاريخ الاحتساب": "Counted from",
"ذوو إعاقة (45 يومًا)": "Persons with disabilities (45 days)",
"تحذير المادة 125": "Article 125 warning",
"مستحق غير مصروف": "Unpaid accrued leave",
"سطور مسجلة يدويًا للعلم والقرار. لا تدخل في أي رصيد ولا في أي صرف ولا في أي مخالصة.": "Lines recorded by hand, for information and decision. They do not enter any balance, any payment or any clearance.",
"سجّله": "Recorded by",
"تحذير المادة 125: أيام الإجازة الفعلية أقل من 15 يومًا في السنة.": "Article 125 warning: the actual leave days are fewer than 15 in the year.",
"تحذير المادة 125: مفيش 6 أيام إجازة متصلة في السنة.": "Article 125 warning: there are no 6 consecutive leave days in the year.",
"ده تحذير مش منع: الصرف بيكمل زي ما هو.": "This is a warning, not a block: the payment goes ahead.",
"ده تحذير مش منع: المخالصة بتكمل زي ما هي.": "This is a warning, not a block: the clearance goes ahead.",
"أعمال خطرة أو مناطق نائية (+7 أيام)": "Hazardous work or remote areas (+7 days)",
"نهاية فترة الاختبار": "Probation End Date",
"الراتب الأساسي بالجنيه": "Basic Salary (EGP)",
"ساعات العمل اليومية": "Daily Working Hours",
"رقم البصمة": "Fingerprint ID",
"الصورة الشخصية (اختياري JPG/PNG/WEBP، حد 5MB)": "Profile Photo (optional JPG/PNG/WEBP, max 5 MB)",
"حفظ الموظف": "Save Employee",
"السجل": "Records",
"بطاقات الموظفين": "Employee Cards",
"نشط": "Active",
"الراتب الأساسي": "Basic Salary",
"ج.م": "EGP",
"ساعة": "hours",
"ساعات يومية": "Daily Hours",
"تعديل البيانات": "Edit Details",
"حفظ التعديلات": "Save Changes",
"نقل قسم / فرع": "Transfer Department / Branch",
"القسم الجديد": "New Department",
"الفرع الجديد": "New Branch",
"تاريخ سريان النقل": "Transfer Effective Date",
"سبب النقل": "Transfer Reason",
"تسجيل النقل": "Record Transfer",
"طلب تصحيح بيانات": "Data change request",
"البيان": "Details",
"القيمة المطلوبة": "Requested Value",
"سبب الطلب": "Request Reason",
"تسجيل الطلب": "Submit Request",
"سجل التغييرات": "Change History",
"اسم القسم": "Department Name",
"إضافة قسم": "Department created",
"الأقسام الحالية": "Current Departments",
"إضافة الفرع": "Add Branch",
"الأقسام والفروع": "Departments & Branches",
"اسم الفرع": "Branch Name",
"لا يوجد موظفون حاليون.": "There are no current employees.",
"تسجيل إجازة جديدة": "New Leave Record",
"الموظف": "Employee",
"أيام الخصم من الرصيد": "Days Charged to Balance",
"السبب": "Reason",
"حفظ كمسودة": "Save as Draft",
"تسجيل رصيد افتتاحي أو تسوية": "Opening Balance or Adjustment",
"الأرصدة الافتتاحية تدخل يدويًا حسب رصيد كل موظف. لا ينشئ النظام أي استحقاق تلقائي. التسوية الموجبة تزيد الرصيد والسالبة تخصمه.": "Opening balances are entered manually for each employee. The system creates no automatic accruals. Positive adjustments increase the balance; negative adjustments reduce it.",
"نوع الحركة": "Transaction Type",
"تسجيل الحركة": "Record ledger entry",
"أرصدة الموظفين الحالية": "Current Employee Balances",
"سجل الإجازات": "Leave History",
"النوع": "Type",
"الفترة": "Period",
"أيام تقويمية": "Calendar Days",
"أيام خصم": "Charged Days",
"الحالة": "Status",
"الإجراء": "Action",
"اعتماد وخصم الرصيد": "Approve and Deduct Balance",
"سبب الإلغاء": "Cancellation Reason",
"إلغاء": "Cancel",
"لا توجد إجازات مسجلة بعد.": "No leave records yet.",
"أنواع الإجازات": "Leave Types",
"يمكن إضافة نوع مخصص. تفعيل تتبع الرصيد يعني أن اعتماد الإجازة يخصم الأيام من رصيد الموظف.": "You can add a custom type. Enabling balance tracking means approved leave days are deducted from the employee's balance.",
"الكود": "Code",
"الاسم بالعربية": "Arabic Name",
"الاسم بالإنجليزية": "English Name",
"الاسم بالصينية (اختياري)": "Chinese Name (optional)",
"مدفوعة": "Paid",
"تخصم من رصيد": "Deduct from Balance",
"إضافة نوع": "Add Leave Type",
"آخر حركات الأرصدة": "Recent Balance Transactions",
"التاريخ": "Date",
"الأيام": "Days",
"لا توجد حركات أرصدة بعد.": "No balance transactions yet.",
"مراجعة واعتماد الحضور": "Attendance Review & Approval",
"إضافة حضور يدوي": "Add Manual Attendance",
"هذا الإدخال يسجل كحضور يدوي بواسطة مسؤول HR ولا يغيّر البصمة الأصلية. سيظل اليوم بحاجة إلى المراجعة والاعتماد قبل استخدامه في الرواتب.": "This records manual attendance by the HR administrator without changing the original fingerprint data. The day must still be reviewed and approved before payroll use.",
"اختر الموظف": "Select Employee",
"تاريخ العمل": "Work Date",
"وقت الدخول": "Clock-in Time",
"وقت الخروج": "Clock-out Time",
"سبب الإدخال اليدوي": "Manual Entry Reason",
"إضافة الحضور للمراجعة": "Add Attendance for Review",
"لا توجد سجلات معلقة": "No Pending Records",
"بعد إنشاء مسودة المطابقة ستظهر هنا الأيام التي تحتاج مراجعة الموارد البشرية.": "Days requiring HR review will appear here after a reconciliation draft is created.",
"مطابقة شهر جديد": "Reconcile New Month",
"اعتماد الشهور": "Approve Months",
"السابق": "Previous",
"التالي": "Next",
"الوردية:": "Shift:",
"غير محددة": "Not Specified",
"غير موجود": "Not Available",
"غير موجودة": "Not Available",
"غير مسجل": "Not Recorded",
"غير معروف": "Unknown",
"غير محسوبة": "Not Calculated",
"البصمة:": "Fingerprint:",
"إدخال HR اليدوي:": "Manual HR Entry:",
"الدقائق المقترحة:": "Suggested Minutes:",
"أحد وقتَي الحضور يقع داخل ساعة تغيير التوقيت الصيفي، لذلك لا يمكن تحديد اللحظة الفعلية؛ المدة معروضة بفرق الساعة المحلية الظاهرة وليست الزمن الفعلي المؤكد. راجع الوقتين قبل الاعتماد.": "One attendance time falls inside the daylight-saving change hour, so the actual instant cannot be determined; the duration shown is the local wall-clock difference, not confirmed elapsed time. Review both times before approving.",
"ملاحظات:": "Notes:",
"وقت الدخول المعتمد بعد المراجعة": "Approved Clock-in Time After Review",
"وقت الخروج المعتمد بعد المراجعة": "Approved Clock-out Time After Review",
"سبب المراجعة والاعتماد": "Review and Approval Reason",
"اعتماد هذا اليوم": "Approve This Day",
"مراجعة واعتماد شهور الحضور": "Review & Approve Attendance Months",
"مراجعة الأيام": "Review Days",
"لا توجد شهور مستوردة": "No Imported Months",
"استورد تقرير البرنامج وملف البصمة للفترة نفسها لإنشاء سجل الشهر.": "Import the program report and fingerprint file for the same period to create the monthly record.",
"المعتمد:": "Approved:",
"المعلّق:": "Pending:",
"أيام موظفين بلا سجل مطابقة:": "Employee-Days Without a Reconciliation Record:",
"عرض أمثلة فجوات التغطية (حتى 20)": "Show Coverage Gap Examples (up to 20)",
"الملف غير مكتمل": "File Incomplete",
"سبب إغلاق الشهر": "Month Closing Reason",
"أؤكد أنني راجعت تغطية جميع الموظفين والأيام، وراجعت النواقص بين التقرير والبصمة، ولم أعتبر الخانات الفارغة غيابًا تلقائيًا.": "I confirm that I reviewed coverage for all employees and days, checked gaps between the report and fingerprint file, and did not treat blank cells as automatic absences.",
"اعتماد الشهر نهائيًا": "Approve Month (Final)",
"تم اعتماد الشهر بواسطة:": "Month Approved By:",
"الشهر في انتظار اكتمال الاستيراد وإنشاء المطابقة.": "The month is waiting for import completion and reconciliation.",
"استيراد جدول الأمن": "Import Security Roster",
"رفع ملف Excel": "Upload Excel File",
"ارفع ملف .xlsx يحتوي على التاريخ وأسماء موظفي الأمن الثلاثة. اكتب وقت بداية الوردية أو OFF. المعاينة لا تحفظ أي ورديات.": "Upload an .xlsx file containing dates and security staff names. Enter each shift start time or OFF. Preview does not save any shifts.",
"رفع ومعاينة": "Upload and Preview",
"ملاحظات الاستيراد": "Import Issues",
"كل يوم يُراجع ويُعتمد منفصلًا.": "Each day is reviewed and approved separately.",
"تم اعتماد هذا اليوم بالفعل": "This day has already been approved",
"جاهز للاعتماد بعد المراجعة": "Ready for Approval After Review",
"يحتاج إلى مراجعة وتصحيح": "Requires Review and Correction",
"البداية": "Start",
"النهاية": "End",
"المدة": "Duration",
"راجعت ورديات هذا اليوم": "I have reviewed this day's shifts",
"اعتماد اليوم": "Approve Day",
"لن يتم حفظ تعيينات هذا اليوم.": "Assignments for this day will not be saved.",
"استيراد الحضور والانصراف": "Import Attendance",
"رفع تقرير الحضور أو البصمة": "Upload Attendance or Fingerprint Report",
"نوع الملف": "File Type",
"تقرير برنامج الحضور (المصدر الأساسي)": "Attendance Program Report (Primary Source)",
"تقرير جهاز البصمة (استكمال النواقص)": "Fingerprint Device Report (Fill Missing Data)",
"ملف الحضور": "Attendance File",
"استيراد وحفظ الأدلة للمراجعة": "Import and Save Evidence for Review",
"الحد الأقصى لحجم الملف 5 ميجابايت. لا يتم تخمين هوية موظف غير معروف.": "Maximum file size is 5 MB. Unknown employee identities are never guessed.",
"تعذر الاستيراد:": "Import Failed:",
"تم تسجيل دفعة الاستيراد": "Import Batch Recorded",
"تحميل نسخة الملف الأصلي المحفوظة": "Download Saved Original File",
"تم الاستيراد وتنتظر المطابقة": "Imported — Awaiting Reconciliation",
"مراجعة مشكلات استيراد الحضور": "Review Attendance Import Issues",
"العودة للاستيراد": "Back to Import",
"تعذر تنفيذ الإجراء:": "Action Failed:",
"الملف:": "File:",
"تحميل الملف الأصلي": "Download Original File",
"الورقة:": "Sheet:",
"الصف:": "Row:",
"القيمة الأصلية:": "Original Value:",
"غير محدد": "Not Specified",
"غير متاحة": "Not Available",
"تم الحل:": "Resolved:",
"اختر الموظف الصحيح بعد مراجعة الاسم/الكود الأصلي": "Select the correct employee after checking the original name/code",
"تأكيد ربط البصمات بهذا الموظف وتسجيل المراجعة": "Confirm Fingerprint Link and Record Review",
"هذه المشكلة لا يمكن حلها بتغيير هوية الموظف. راجع المصدر الأصلي وصحح الملف ثم أعد استيراده.": "This issue cannot be resolved by changing employee identity. Check the original source, correct the file, and import it again.",
"لا توجد مشكلات مسجلة في هذه الدفعة.": "No issues are recorded in this batch.",
"إنشاء مسودة مراجعة الشهر": "Create Monthly Review Draft",
"دفعة تقرير البرنامج": "Program Report Batch",
"دفعة جهاز البصمة": "Fingerprint Device Batch",
"اختر ملف البرنامج": "Select Program File",
"اختر ملف البصمة": "Select Fingerprint File",
"إنشاء مسودة المطابقة": "Create Reconciliation Draft",
"تعذر إنشاء المطابقة:": "Reconciliation Failed:",
"تم إنشاء مسودة المراجعة": "Review Draft Created",
"الفترة:": "Period:",
"إجمالي سجلات الأيام:": "Total Daily Records:",
"لم يتم اعتماد أي يوم أو استخدامه في الرواتب.": "No day has been approved or used in payroll.",
"فتح قائمة مراجعة الحضور": "Open Attendance Review",
"تسجيل جزاء أو مكافأة": "Record a Sanction or Reward",
"اختار نوع الإجراء الأول": "Choose the action type first",
"🎖 مكافأة": "🎖 Reward",
"عادي": "Regular",
"أقساط": "Installments",
"تقدير أو مبلغ إضافي للموظف": "Recognition or an extra amount for the employee",
"⚠ جزاء": "⚠ Sanction",
"تنبيه أو خصم على الموظف": "A notice or a deduction for the employee",
"يُضاف المبلغ إلى شهر الرواتب الذي تختاره": "The amount is added to the payroll month you choose",
"تقدير غير مالي للموظف": "A non-financial recognition for the employee",
"جزاء غير مالي على الموظف": "A non-financial sanction for the employee",
"القيم المالية يحددها مسؤول الموارد البشرية يدويًا. لا توجد معادلات تلقائية للمكافآت أو الجزاءات. يجب تحديد شهر الرواتب للإجراء المالي.": "Financial amounts are entered manually by the HR administrator. There are no automatic reward or sanction calculations. A payroll month is required for a financial action.",
"نوع الإجراء": "Action Type",
"جزاء": "Sanction",
"مكافأة": "Reward",
"التصنيف": "Category",
"الجزاءات": "Sanctions",
"تنبيه شفهي": "Verbal Notice",
"إنذار أول": "First Warning",
"إنذار نهائي": "Final Warning",
"خصم من الراتب": "Salary Deduction",
"إيقاف عن العمل": "Suspension",
"المكافآت": "Rewards",
"شهادة تقدير": "Certificate of Appreciation",
"إشادة": "Commendation",
"توصية بالترقية": "Promotion Recommendation",
"نوع مخصص": "Custom",
"عنوان الإجراء": "Action Title",
"شهر الرواتب": "Payroll Month",
"المبلغ بالجنيه": "Amount (EGP)",
"إجراء مالي": "Financial Item",
"السبب والتفاصيل": "Reason and Details",
"سجل الجزاءات والمكافآت": "Sanctions & Rewards History",
"القيمة": "Value",
"شهر الراتب": "Payroll Month",
"إفادة الموظف": "Employee Acknowledgement",
"الإجراءات": "Actions",
"تم إطلاع الموظف": "Employee Informed",
"رفض الاطلاع": "Declined to Acknowledge",
"اعتماد": "Approve",
"سبب رفض الاطلاع": "Reason for Declining Acknowledgement",
"ملاحظة اختيارية": "Optional Note",
"رفض": "Reject",
"مهم:": "Important:",
"لا توجد جزاءات أو مكافآت مسجلة.": "No sanctions or rewards have been recorded.",
"إدارة الرواتب": "Payroll Management",
"إنشاء مسير شهر جديد": "Create a New Monthly Payroll Run",
"لا يمكن إنشاء المسير قبل اعتماد الحضور والانصراف للشهر نفسه بعد مراجعة ملف البرنامج وملف البصمة.": "A payroll run cannot be created until attendance for the same month has been approved after reviewing the program and fingerprint files.",
"السنة": "Year",
"الشهر": "Month",
"إنشاء مسير الرواتب": "Create Payroll Run",
"تاريخ الصرف المخطط": "Planned Pay Date",
"تاريخ الإنشاء": "Created At",
"فتح المسير": "Open Run",
"لا توجد مسيرات رواتب حتى الآن.": "No payroll runs yet.",
"كل المسيرات": "All Payroll Runs",
"مراحل اعتماد المسير": "Payroll Approval Workflow",
"المسودة ← اعتماد الموارد البشرية ← إغلاق الشهر ← تسجيل الصرف (نقدي أو تحويل بنكي أو محفظة أو WeChat). بعد الاعتماد يبقى المسير مقفلًا ولا يُعاد فتحه.": "Draft → HR approval → Close month → Record the payment (cash, bank transfer, mobile wallet or WeChat). After approval the run stays locked and cannot be reopened.",
"اعتماد المسير": "Approve Payroll Run",
"إغلاق الشهر": "Close Month",
"الأساسي": "Basic",
"بعد التناسب": "Prorated Amount",
"إجمالي المستحقات": "Total earnings",
"إجمالي الخصومات": "Total Deductions",
"فرق التقريب": "Rounding difference",
"الصافي": "Net",
"المدفوع": "Paid",
"المتبقي": "Remaining",
"حالة الصرف": "Payment Status",
"غير مدفوع": "Unpaid",
"مدفوع بالكامل": "Fully Paid",
"مكافأة حضور": "Attendance Bonus",
"مكافأة أداء": "Performance Bonus",
"مكافأة إشغال": "Occupancy Bonus",
"ساعات الوقت الإضافي": "Overtime Hours",
"مكافآت أخرى": "Other Bonuses",
"أيام غياب معتمدة": "Approved Absence Days",
"خصم تأخير/انصراف مبكر": "Late/Early Departure Deduction",
"تأخير / انصراف": "Late/Early Departure Deduction",
"حصة التأمين": "Insurance Contribution",
"الضرائب": "Taxes",
"خصومات أخرى": "Other Deductions",
"ملاحظات": "Notes",
"حفظ ومراجعة الصافي": "Save and Review Net Pay",
"اعتماد ساعات الوقت الإضافي": "Approve Overtime Hours",
"المبلغ المدفوع": "Payment Amount",
"تاريخ الصرف": "Payment Date",
"طريقة الصرف": "Payment Method",
"نقدي": "Cash",
"تحويل بنكي": "Bank Transfer",
"مرجع / رقم إيصال": "Reference / Receipt Number",
"تسجيل دفعة": "Record Payment",
"لا توجد بنود رواتب في هذا المسير.": "No payroll items in this run.",
"تصدير تقرير Excel شامل": "Export Full Excel Report",
"اختر الفترة والموظف المطلوب يدويًا. سيحتوي الملف على أوراق منفصلة للموظفين، والحضور، والإجازات، وحركات الأرصدة، والجزاءات والمكافآت، والسلف، والرواتب، ومقارنة الأقسام.": "Select the date range and employee manually. The workbook contains separate sheets for employees, attendance, leave, balance transactions, sanctions and rewards, advances, payroll, and department comparisons.",
"تعذر إنشاء التقرير. راجع التاريخين وحاول مرة أخرى.": "Could not build the report. Check the dates and try again.",
"تنزيل ملف Excel": "Download Excel",
"تنزيل تقرير PDF": "Download PDF",
"تصدير تقرير PDF": "Export PDF Report",
"نسخة للطباعة بنفس الفترة وبنفس بيانات تقرير Excel، مع دعم الخط العربي.": "A print-ready copy with the same date range and data as the Excel report, including Arabic font support.",
"محتويات التقرير": "Report Contents",
"بيانات الموظفين الحالية والمؤرشفة.": "Current and archived employee data.",
"الإجازات وحركات أرصدتها.": "Leave records and balance transactions.",
"الجزاءات والمكافآت والسلف وحالاتها.": "Sanctions, rewards, advances, and their statuses.",
"مسيرات الرواتب وحالة الصرف والمبالغ المدفوعة والمتبقية.": "Payroll runs, payment statuses, and paid and remaining amounts.",
"عدد الموظفين النشطين وإجمالي رواتبهم الأساسية حسب القسم.": "Active employee counts and total basic salaries by department.",
"النسخ الاحتياطي والاستعادة": "Backup & Restore",
"مكان حفظ النسخ": "Backup Storage Location",
"يجب اختيار مجلد على قرص خارجي منفصل عن قرص تشغيل النظام. لا تحفظ النسخ على قرص C: إذا كان النظام مثبتًا عليه.": "Choose a folder on an external drive separate from the system drive. Do not store backups on drive C: if the application is installed there.",
"مسار القرص الخارجي": "External Drive Folder",
"حفظ المسار": "Save Location",
"المسار الحالي:": "Current Path:",
"لم يتم تحديد قرص النسخ الاحتياطي بعد.": "No backup drive has been selected.",
"إنشاء نسخة الآن": "Create Backup Now",
"إنشاء والتحقق": "Create and Verify",
"نوع النسخة": "Backup Type",
"يدوية": "Manual",
"يومية": "Daily",
"أسبوعية": "Weekly",
"ربع سنوية": "Quarterly",
"سجل النسخ": "Backup History",
"الحجم": "Size",
"المسار": "Path",
"التحقق": "Verification",
"سبب الاستعادة": "Restore Reason",
"اكتب RESTORE للتأكيد": "Type RESTORE to Confirm",
"استعادة هذه النسخة": "Restore This Backup",
"لا توجد نسخ احتياطية مسجلة.": "No backups recorded.",
"تنبيه قبل الاستعادة": "Warning Before Restore",
"اكتب أمرًا أو سؤالًا": "Enter a Command or Question",
"الفحص الذكي":"Smart Scan",
"ملخص بداية اليوم — الفحص الذكي":"Start-of-day Brief — Smart Scan",
"فحص لحظي لطوابير العمل من قاعدة البيانات المحلية. «لا شيء معلّق» يعني أن الطابور فارغ الآن فقط، وأي فحص يتعذر إجراؤه يُعرض كغير مؤكد.":"A live scan of the work queues from the local database. 'Nothing pending' only means the queue is empty right now, and any check that cannot run is shown as unverified.",
"بانتظارك":"pending",
"لا شيء معلّق":"Nothing pending",
"غير مؤكد — تعذر الفحص":"Unverified — check unavailable",
"المحادثة":"Conversation",
"أنت":"You",
"المساعد":"Assistant",
"السؤال العادي يُجاب عنه فقط. أي أمر تعديل يُحوَّل أولًا إلى خطة واضحة، ثم تختار أنت الموافقة أو الرفض قبل أي تغيير.": "Questions are answered without changes. A change request is first converted into a clear plan; you choose whether to approve or reject it before any change.",
"الأمر أو السؤال": "Command or Question",
"إرسال": "Send",
"النتيجة": "Result",
"خطة تحتاج موافقتك": "Plan Requires Your Approval",
"هذه الخطة محفوظة ببصمة. صلاحيتها محدودة، ولا يمكن إعادة استخدام الموافقة بعد التنفيذ.": "This plan is stored with a fingerprint and expires. Approval is single-use.",
"موافقة وتنفيذ": "Approve and Execute",
"رفض العملية": "Reject Action",
"سياق المحادثة المحلي": "Local Conversation Context",
"أمثلة": "Examples",
"حدود الأمان": "Safety Boundaries",
"اسأل المساعد": "Ask the Assistant",
"سؤالك": "Your Question",
"تحليل السؤال": "Analyze Question",
"المساعد جاهز": "Assistant Ready",
"المساعد غير متاح": "Assistant Unavailable",
"الإجابة": "Answer",
"العودة للوحة التحكم": "Back to Dashboard",
"لا يتم إرسال البيانات إلى خدمة سحابية.": "Data is not sent to a cloud service.",
"المساعد لا يعتمد الرواتب أو الإجازات ولا يغيّر بيانات الموظفين.": "The assistant does not approve payroll or leave and does not change employee data.",
"أي إجراء مؤثر يحتاج مراجعة وتأكيد المسؤول داخل النظام.": "Any consequential action requires review and confirmation by the administrator in the system.",
"إذا كان النموذج غير متاح، تظل كل وظائف HR والرواتب الأساسية قابلة للاستخدام.": "All core HR and payroll functions remain available if the model is unavailable.",
"لا توجد بيانات": "No data available",
"لا توجد سجلات": "No records",
"الاسم": "Name",
"العدد": "Count",
"الراتب": "Salary",
"الحالة:": "Status:",
"المدة:": "Duration:",
"المسؤول:": "Administrator:",
"صفحة": "Page",
"من": "From",
"تم الحفظ": "Saved",
"فشل": "Failed",
"تعذر تنفيذ العملية.": "The action could not be completed.",
"لا يمكن اعتماد الرواتب قبل انتهاء الشهر. يبدأ الاعتماد من اليوم الأول من الشهر التالي.": "Payroll cannot be approved before the month has ended. Approval opens on the 1st of the next month.",
"تعذر تنفيذ العملية": "The action could not be completed.",
"تم": "Done",
"تأكيد": "Confirm",
"حفظ": "Save",
"إضافة": "Add",
"تحديث": "Update",
"بحث": "Search",
"تحميل": "Download",
"اختر": "Select",
"مطلوب": "Required",
"اختياري": "Optional",
"draft": "Draft",
"approved": "Approved",
"pending": "Pending",
"rejected": "Rejected",
"cancelled": "Cancelled",
"closed": "Closed",
"reopened": "Reopened",
"under_review": "Under Review",
"needs_review": "Needs Review",
"ready_for_review": "Ready for Review",
"success": "Successful",
"failed": "Failed",
"regular": "Regular",
"installment": "Installment",
"sanction": "Sanction",
"reward": "Reward",
"viewed": "Viewed",
"declined": "Declined",
"unpaid": "Unpaid",
"partially_paid": "Partially Paid",
"paid": "Paid",
"إدارة السلف": "Advance Management",
"تسجيل طلب سلفة": "Submit an Advance Request",
"تُقبل الطلبات من يوم 15 إلى يوم 22 من الشهر فقط. السلفة الشهرية العادية فقط تخضع لحد 25% من الراتب الأساسي. السلفة المقسطة مستقلة عن هذا الحد ويمكن أن تتجاوز الراتب الشهري، ويحدد جدولها عدد الأقساط. يبدأ الخصم من راتب الشهر الذي يؤكد فيه المسؤول صرف السلفة، ويُدفع الراتب في اليوم الخامس من الشهر التالي.": "Requests are accepted only from the 15th through the 22nd. Only regular monthly advances are subject to the 25% of basic salary limit. Installment advances are independent of this limit and may exceed monthly salary; the installment schedule determines the number of payments. The deduction starts with the salary of the month in which HR confirms the payment, and payroll is paid on the fifth day of the following month.",
"تاريخ الطلب": "Request Date",
"يجب أن يكون تاريخ طلب السلفة من يوم 15 إلى يوم 22 من الشهر.": "The advance request date must be between day 15 and day 22 of the month.",
"نوع السلفة": "Advance Type",
"سلفة شهرية (تُخصم من راتب الشهر) — حد 25% من الأساسي": "Monthly Advance (deducted from the month's salary) — 25% of Basic Salary Limit",
"سلفة مقسطة — بدون حد 25%": "Installment Advance — No 25% Limit",
"ملخص السلف لكل موظف": "Advance Summary by Employee",
"آخر سلفة": "Most Recent Advance",
"إجمالي السلف التاريخي": "Historical Advance Total",
"المخصوم": "Deducted",
"المتبقي من السلفة الشهرية": "Monthly Advance Balance",
"قائم مقسط": "Outstanding Installment",
"الحد الأقصى 25% من الأساسي": "Max 25% of Basic Salary",
"المتاح للسلفة الشهرية": "Available for Monthly Advance",
"طلبات السلف والسجل": "Advance Requests and Register",
"حد 25%": "25% Limit",
"خصم في راتب": "Payroll Deduction",
"الأقساط": "Installments",
"تأكيد الصرف": "Confirm Payment",
"لا توجد طلبات سلف مسجلة.": "No advance requests recorded.",
"ملاحظة:": "Note:",
"تقارير الموارد البشرية": "Human Resources Reports",
"الحضور وحالات المراجعة كما هي مسجلة؛ لا يتم تحويل السجلات غير المحسومة إلى غياب.": "Attendance and review statuses are shown as recorded; unresolved records are not converted into absences.",
"التقرير قراءة فقط ولا يغيّر أي بيانات داخل النظام. التقرير بصيغة Excel يحتوي جميع الحقول، ونسخة PDF مناسبة للطباعة. التقرير يُنشأ يدويًا حسب الفترة والموظف المحددين ولا يتم تشغيله تلقائيًا.": "Reports are read-only and do not change system data. The Excel report contains all fields, and the PDF version is print-ready. Reports are generated manually for the selected period and employee and are never run automatically.",
"مساعد موارد بشرية للمسؤول فقط، يعمل محليًا. أي عملية تعديل تتطلب موافقتك الصريحة قبل التنفيذ.": "An HR assistant for the administrator only, running locally. Any change requires your explicit approval before execution.",
"كم عدد الموظفين النشطين؟": "How many active employees are there?",
"اعتمد الإجازة رقم 12 — للمعاينة.": "Preview approval of leave request 12.",
"نفذ: اعتمد الإجازة رقم 12.": "Execute: approve leave request 12.",
"نفذ: اعتمد مسير الرواتب رقم 3.": "Execute: approve payroll run 3.",
"مساعد الموارد البشرية المحلي": "Local HR Assistant",
"مساعد تحليلي يعمل محليًا فقط ولا ينفذ أي تعديل تلقائي.": "An analytical assistant that runs locally and never makes automatic changes.",
"مثال: ما عدد الموظفين النشطين؟ ما الذي يحتاج مراجعة في الحضور؟": "Example: How many active employees are there? What attendance items need review?",
"ارفع ملف البرنامج أولًا باعتباره المصدر الأساسي، ثم ارفع ملف البصمة لاستكمال النواقص. يدعم النظام CSV وXLS وXLSX، ويتعامل مع عناوين الأعمدة العربية والإنجليزية، ويقرأ كل أوراق الملف وكل أوقات البصمة الموجودة في الخلية الواحدة.": "Upload the attendance program report first as the primary source, then upload the fingerprint file to fill gaps. CSV, XLS, and XLSX are supported. Arabic and English column headers are recognized, and all workbook sheets and fingerprint times in each cell are read.",
"الاستيراد يحفظ الأدلة الخام وملاحظات المطابقة فقط. لا يعتمد الحضور ولا يرسل بيانات إلى الرواتب.": "Import stores raw evidence and reconciliation notes only. It does not approve attendance or send data to payroll.",
"مراجعة مشكلات هذه الدفعة وحل هوية الموظف المجهول": "Review this batch's issues and resolve unknown employee identities",
"الانتقال إلى مطابقة الشهر": "Go to Monthly Reconciliation",
"ملاحظات الملف": "File Issues",
"هذه فجوات تغطية تحتاج مراجعة التقرير الأساسي وملف البصمة. لا يصنفها النظام غيابًا أو راحة تلقائيًا.": "These coverage gaps require review of the primary report and fingerprint file. The system does not automatically classify them as absence or rest.",
"اختر تقرير البرنامج باعتباره المصدر الأساسي، وملف البصمة لاستكمال النواقص. يمكن متابعة المطابقة حتى مع وجود ملاحظات استيراد؛ لكن وجود أي ملاحظة سيحوّل جميع المقترحات إلى «تحتاج مراجعة» حتى يراجعها مسؤول الموارد البشرية.": "Choose the program report as the primary source and the fingerprint file to fill gaps. Reconciliation can continue even when import issues exist; however, any issue marks all suggestions as requiring review until the HR administrator checks them.",
"يُنشئ النظام سجلات مقترحة لكل موظف وأيام الفترة، ويحدد الورديات الليلية بتاريخ بداية الوردية. أيام الأمن المعتمدة التي يظهر فيها الموظف OFF لا تُسجل كغياب.": "The system creates suggested records for each employee and day in the period, and assigns overnight shifts to the date on which the shift starts. Approved security roster days marked OFF are not recorded as absences.",
"ملاحظات الحساب:": "Calculation Notes:",
"الأساسي الشهري ثابت، وساعات العمل لا تخفضه. سعر الساعة = الأساسي ÷ (ساعات اليوم × 30). خصم الغياب = الأساسي ÷ أيام الشهر الفعلية × أيام الغياب. الوقت الإضافي بنفس سعر الساعة دون مضاعف، ولا يدخل في الصافي إلا بعد اعتماد ساعات الوقت الإضافي من الإدارة. التأمين والضرائب يدويان دون حساب قانوني تلقائي.": "Monthly base salary is fixed and is not reduced by hours worked. Hourly rate = basic salary ÷ (daily hours × 30). Absence deduction = basic salary ÷ actual days in the month × absence days. Overtime uses the same hourly rate without a multiplier and is included in net pay only after management approval. Insurance and taxes are entered manually without automatic legal calculations.",
"خصم السلف والمكافآت والجزاءات المالية يظهر من السجلات المعتمدة للشهر. لا تعتبر السلفة مخصومة إلا بعد إغلاق المسير.": "Advance deductions and financial rewards or sanctions are taken from approved records for the month. An advance is not considered deducted until the payroll run is closed.",
"تحتوي النسخة على قاعدة بيانات PostgreSQL وصور الموظفين وملف تحقق ببصمات SHA-256. يتحقق النظام من سلامة ملف قاعدة البيانات قبل اعتبار النسخة ناجحة.": "The backup contains the PostgreSQL database, employee photos, and a SHA-256 integrity manifest. The system verifies the database file before marking the backup as successful.",
"جدول النسخ": "Backup schedule",
"لا تُحذف أي نسخة تلقائيًا مهما قدُمت. حذف النسخ القديمة يتم يدويًا بمعرفتك من مجلد النسخ.": "No backup is ever deleted automatically, no matter how old. You delete old backups yourself from the backup folder.",
"المواعيد الافتراضية: يوميًا 14:00 (2 ظهرًا)، الأحد 14:30، وأول يوم من كل ربع سنة 15:00. يمكن تعديلها من برنامج جدولة مهام Windows.": "Default schedule: daily at 14:00, Sundays at 14:30, and the first day of each quarter at 15:00. These can be changed in Windows Task Scheduler.",
"بعد تحديد مسار القرص الخارجي، يثبت مسؤول النظام مهام Windows مرة واحدة باستخدام ملف": "After selecting the external drive path, the HR Manager installs the Windows tasks once using the file",
"الاستعادة تستبدل بيانات النظام الحالية ببيانات تاريخ النسخة المختارة. ينشئ النظام نسخة كاملة من الحالة الحالية أولًا، ويتحقق منها، ثم ينفذ الاستعادة. بعد نجاحها ستحتاج إلى تسجيل الدخول مرة أخرى باستخدام بيانات المسؤول الموجودة في النسخة المستعادة.": "Restoring replaces current system data with data from the selected backup date. The system first creates and verifies a full backup of the current state, then performs the restore. After a successful restore, sign in again using the administrator credentials contained in the restored backup.",
"تاريخ سريان التعديل": "Change Effective Date",
"لا توجد تغييرات مسجلة.": "No changes recorded.",
"أرشفة": "Archive",
"إعادة التوظيف": "Rehire",
"لا يوجد موظفون مسجلون بعد. أضف أول موظف من النموذج أعلاه.": "No employees have been registered yet. Add the first employee using the form above.",
"طلبات تصحيح البيانات الشخصية": "Personal Data Correction Requests",
"القيمة المطلوبة:": "Requested Value:",
"سبب القرار": "Decision Reason",
"تاريخ السريان (للموافقة)": "Effective Date (for Approval)",
"تطبيق التعديل": "Apply Change",
"رفض الطلب": "Reject Request",
"لا توجد طلبات تصحيح بيانات.": "No data correction requests.",
"الهيكل": "Organization Structure",
"الفروع الحالية": "Current Branches",
"إضافة القسم": "Add Department",
"حفظ القسم": "Save Department",
"إضافة فرع": "Branch created",
"حفظ الفرع": "Save Branch",
"يحسب النظام أيام الفترة التقويمية شاملًا يوم البداية والنهاية. أدخل أيام الخصم الفعلية يدويًا؛ لا يتم افتراض أيام الراحة الأسبوعية أو العطلات.": "The system counts calendar days including the start and end dates. Enter actual charged days manually; weekly rest days and holidays are not assumed.",
"تسوية": "Adjustment",
"المساعد التنفيذي": "AI Workspace",
"يفهم أوامرك، يجهّز العملية، ويعرض التفاصيل قبل أي تنفيذ. التنفيذ يتم فقط بعد تأكيدك الصريح.": "Understands your requests, prepares each operation, and shows the details before execution. Nothing is executed without your explicit confirmation.",
"النموذج:": "Model:",
"— الاتصال بالنموذج مقصور على الجهاز المحلي.": "— model connections are restricted to this local device.",
"السؤال العادي يُجاب عنه مباشرة. أي أمر تعديل يُحوَّل إلى خطة واضحة ثم تختار أنت الموافقة أو الرفض.": "Questions are answered directly. Any change request is turned into a clear plan for your approval or rejection.",
"البيانات الحالية قبل التنفيذ": "Current data before execution",
"التغييرات المطلوبة بعد التنفيذ": "Proposed changes",
"الآثار والتنبيهات": "Effects and warnings",
"تفاصيل خطة التنفيذ": "Execution plan details",
"أمثلة سريعة": "Quick examples",
"اعتمد الإجازة رقم 12 — للمعاينة فقط.": "Approve leave request 12 — preview only.",
"أضف سلفة تقسيط للموظف MY-0004 بمبلغ 3000 على 6 أشهر.": "Add an installment advance of EGP 3,000 for employee MY-0004 over 6 months.",
"الأصل بالعربية": "Original in Arabic",
"الأصل بالإنجليزية": "Original in English",
"الأصل بالصينية": "Original in Chinese",
"مثال: نفذ: اعتمد مسير الرواتب رقم 3": "Example: Execute: approve payroll run number 3",
"المبلغ": "Amount",
"تم حفظ مسار النسخ الاحتياطي.": "Backup location saved.",
"الرواتب": "Payroll",
"تنزيل ملف PDF": "Download PDF",
"تعذر إكمال العملية:": "Operation could not be completed:",
"تسجيل «تم إطلاع الموظف» هو توثيق إداري بواسطة مسؤول الموارد البشرية بعد إطلاع الموظف أو توقيعه على المستند الورقي. هذا الإجراء ليس توقيعًا إلكترونيًا من الموظف.": "Recording “Employee Informed” is an administrative record made by the HR administrator after informing the employee or obtaining a signature on the paper document. It is not an electronic signature by the employee.",
"ارفع ملف .xlsx يحتوي على التاريخ وأسماء موظفي الأمن المسجلين. اكتب وقت بداية الوردية أو OFF. المعاينة لا تحفظ أي ورديات.": "Upload an .xlsx file containing the date and names of registered security staff. Enter each shift start time or OFF. Preview does not save any shifts.",
"مساعد الموارد البشرية المحلي — M.Y. Business Hotel HR": "Local HR Assistant — M.Y. Business Hotel HR",
"نظام الموارد البشرية — M.Y. BUSINESS HOTEL": "HR System — M.Y. Business Hotel",
"السلف | M.Y. Business Hotel": "Advances | M.Y. Business Hotel",
"النسخ الاحتياطي والاستعادة | M.Y. Business Hotel": "Backup & Restore | M.Y. Business Hotel",
"إدارة الإجازات | M.Y. Business Hotel": "Leave Management | M.Y. Business Hotel",
"إدارة الرواتب | M.Y. Business Hotel": "Payroll Management | M.Y. Business Hotel",
"مسير الرواتب | M.Y. Business Hotel": "Payroll Run | M.Y. Business Hotel",
"التقارير | M.Y. Business Hotel": "Reports | M.Y. Business Hotel",
"الجزاءات والمكافآت | M.Y. Business Hotel": "Sanctions & Rewards | M.Y. Business Hotel",
"المساعد المحلي جاهز.": "The local assistant is ready.",
"خادم الذكاء المحلي يعمل، لكن النموذج المطلوب غير مثبت.": "The local AI server is running, but the required model is not installed.",
"اعتماد شهور الحضور": "Attendance Month Approval",
"مثال: study": "Example: study",
"مثال: E:\\M.Y. Business Hotel Backups": "Example: E:\\M.Y. Business Hotel Backups",
"مثال: استعادة بعد تلف قاعدة البيانات": "Example: restore after database corruption",
"إرشادات الاستخدام": "Usage Guidance",
"راجع الإجابة والبيانات المقترحة قبل الاعتماد عليها.": "Review the answer and suggested data before relying on them.",
"أي إجراء يؤثر في بيانات النظام يحتاج إلى مراجعتك وتأكيدك قبل التنفيذ.": "Any action that changes system data requires your review and confirmation before it is carried out.",
"إذا لم يكن المساعد متاحًا، يمكنك متابعة العمل من أقسام النظام الأساسية.": "If the assistant is unavailable, you can continue working in the system’s main sections.",
"كلمتا السر الجديدتان غير متطابقتين.": "The two new passphrases do not match.",
"كلمة سر التشفير قصيرة؛ استخدم 12 حرفًا على الأقل.": "The backup passphrase is too short; use at least 12 characters.",
"كلمة سر التشفير غير صحيحة.": "The backup passphrase is incorrect.",
"تم حفظ كلمة سر تشفير النسخ الاحتياطي.": "The backup encryption passphrase was saved.",
"التشفير مفعّل.": "Encryption is on.",
"كل النسخ الجديدة تُحفظ مشفّرة، وتطلب الاستعادة كلمة سر التشفير.": "New backups are stored encrypted, and restoring asks for the backup passphrase.",
"التشفير غير مفعّل بعد.": "Encryption is not set up yet.",
"عيّن كلمة سر لحماية النسخ على القرص الخارجي.": "Set a passphrase to protect the backups on the external drive.",
"كلمة سر التشفير هي طريقة فتح النسخ المشفّرة وقت الاستعادة. احفظها في مكان آمن تعرفه أنت فقط: لو نسيتها فلن نستطيع فتح النسخ المشفّرة نهائيًا، ولا توجد طريقة لاسترجاعها.": "The backup passphrase is how encrypted backups are opened during a restore. Keep it somewhere safe that only you know: if you forget it, encrypted backups can never be opened and there is no way to recover it.",
"تشفير النسخ الاحتياطية": "Backup Encryption",
"كلمة السر الحالية": "Current Passphrase",
"كلمة السر الجديدة": "New Passphrase",
"تأكيد كلمة السر الجديدة": "Confirm New Passphrase",
"حفظ كلمة سر التشفير": "Save passphrase",
"كلمة سر التشفير": "Backup Passphrase",
"تنبيهات تيليجرام": "Telegram alerts",
"تصلك تنبيهات الدخول الناجح وإيقاف الدخول المؤقت على تيليجرام مجانًا. أنشئ بوتًا من @BotFather والصق الرمز واحفظ، ثم اضغط «إنشاء رابط ربط» وافتح الرابط في تيليجرام واضغط Start، ثم اضغط «تأكيد الربط» خلال 15 دقيقة.": "Get successful-sign-in and lockout alerts on Telegram for free. Create a bot with @BotFather, paste the token and save, then press \"Create binding link\", open the link in Telegram and tap Start, then press \"Confirm binding\" within 15 minutes.",
"تم حفظ إعدادات تيليجرام.": "Telegram settings saved.",
"رمز البوت غير صحيح؛ تأكد من نسخه كاملًا من @BotFather.": "The bot token is invalid; make sure you copied it in full from @BotFather.",
"تم إنشاء رابط ربط جديد. افتحه في تيليجرام واضغط Start خلال 15 دقيقة ثم اضغط «تأكيد الربط».": "A new binding link was created. Open it in Telegram, tap Start within 15 minutes, then press \"Confirm binding\".",
"تم ربط محادثتك الخاصة بنجاح.": "Your private chat was bound successfully.",
"انتهت صلاحية رابط الربط؛ أنشئ رابطًا جديدًا.": "The binding link expired; create a new one.",
"رابط الربط هذا مستخدم بالفعل؛ أنشئ رابطًا جديدًا.": "This binding link was already used; create a new one.",
"لم يصل الرمز بعد. افتح رابط الربط في تيليجرام واضغط Start ثم أعد الضغط على «تأكيد الربط».": "The code has not arrived yet. Open the binding link in Telegram, tap Start, then press \"Confirm binding\" again.",
"وصل الرمز من أكثر من محادثة فأُلغي الربط حمايةً لك؛ أنشئ رابطًا جديدًا واستخدمه من محادثتك الخاصة فقط.": "The code arrived from more than one chat, so binding was cancelled for your protection; create a new link and use it from your private chat only.",
"وصل الرمز من مجموعة أو قناة؛ الربط مسموح من محادثتك الخاصة بالبوت فقط.": "The code arrived from a group or channel; binding is only allowed from your private chat with the bot.",
"تعذر الوصول إلى تيليجرام الآن؛ تحقق من اتصال الإنترنت وأعد المحاولة.": "Telegram could not be reached right now; check the internet connection and try again.",
"أنشئ رابط ربط أولًا.": "Create a binding link first.",
"رابط الربط الحالي، صالح حتى:": "Current binding link, valid until:",
"البوت:": "Bot:",
"تم إرسال رسالة تجريبية إلى تيليجرام.": "A test message was sent to Telegram.",
"فشل إرسال الرسالة التجريبية؛ راجع الرمز والمحادثة واتصال الإنترنت.": "The test message failed; check the token, the chat, and the internet connection.",
"احفظ رمز البوت أولًا.": "Save the bot token first.",
"الحالة الحالية:": "Current status:",
"رمز البوت محفوظ": "bot token saved",
"المحادثة مربوطة": "chat linked",
"التنبيهات مفعّلة": "alerts on",
"التنبيهات متوقفة": "alerts off",
"رمز البوت": "Bot token",
"اترك رمز البوت فارغًا للإبقاء على الرمز المحفوظ الحالي.": "Leave the bot token blank to keep the currently saved token.",
"معرّف المحادثة": "Chat ID",
"لغة التنبيهات": "Alert language",
"تفعيل التنبيهات": "Enable alerts",
"حفظ إعدادات تيليجرام": "Save Telegram settings",
"إنشاء رابط ربط": "Create binding link",
"تأكيد الربط": "Confirm binding",
"إرسال رسالة تجريبية": "Send a test message",
"ابحث بالاسم أو الكود أو الرقم القومي أو الهاتف": "Search by name, code, national ID, or phone",
"كل الأقسام": "All departments",
"كل الفروع": "All branches",
"كل الحالات": "All statuses",
"مؤرشف": "Archived",
"مسح البحث والفلاتر": "Clear search and filters",
"عدد النتائج:": "Results:",
"لا توجد نتائج مطابقة للبحث أو الفلاتر الحالية.": "No results match the current search or filters.",
"إعداد تقرير جديد": "New Report Setup",
"اختر نوع التقرير والفترة والنطاق، ثم حدّد البيانات المطلوبة بدقة — ما تختاره فقط هو ما يظهر في العرض والتصدير.": "Choose the report type, period and scope, then pick exactly the data you want — only your selection appears in the preview and exports.",
"نوع التقرير والفترة": "Report Type & Period",
"رواتب": "Payroll",
"حضور وانصراف": "Attendance",
"سلف": "Advances",
"إجازات": "Leave",
"جزاءات ومكافآت": "Sanctions & Rewards",
"شامل": "Comprehensive",
"أرصدة الإجازات": "Leave balances",
"الأقسام": "Departments",
"هذا الشهر": "This Month",
"الشهر الماضي": "Last Month",
"آخر 3 شهور": "Last 3 Months",
"فترة مخصصة": "Custom Range",
"التاريخان يُستخدمان مع «فترة مخصصة» فقط.": "The two dates apply to the custom range only.",
"نطاق التقرير": "Report Scope",
"حالة الموظف": "Employee Status",
"النشطون فقط": "Active Only",
"الكل": "All",
"المؤرشفون": "Archived",
"فصل المنضمين والمغادرين في المقارنة (مقارنة مثل بمثل للمستمرين فقط)": "Separate joiners and leavers in the comparison (like-for-like for continuing employees only)",
"محتوى التقرير": "Report Content",
"حدّد البيانات المطلوب ظهورها في التقرير.": "Check the data you want to appear in the report.",
"التقرير الشامل يحتوي كل الأقسام والبيانات في ملف واحد، ولا يتأثر بهذه الاختيارات.": "The comprehensive report includes every section and dataset in one file and ignores these selections.",
"بيانات الموظف": "Employee Data",
"الحضور": "Attendance",
"تحديد الكل": "Select All",
"اسم الموظف": "Employee name",
"رقم الموظف": "Employee code",
"الجنسية (مصري / أجنبي)": "Nationality (Egyptian / Foreign)",
"إثبات الهوية — الرقم القومي للمصري، الباسبور للأجنبي": "ID Proof — National ID for Egyptians, passport for foreigners",
"السلف المخصومة": "Advances",
"صافي الراتب": "Net Pay",
"عدد أيام العمل": "Work Days",
"أيام الغياب": "Absent Days",
"التأخير (بالدقائق)": "Lateness (minutes)",
"الوقت الإضافي (بالساعات)": "Overtime (hours)",
"عرض التقرير": "View Report",
"تصدير Excel مباشر": "Export to Excel",
"تصدير PDF": "Export PDF",
"اختيارات جاهزة": "Saved Selections",
"لا توجد اختيارات محفوظة بعد.": "No saved selections yet.",
"اسم الاختيار…": "Selection name…",
"حفظ الاختيار الحالي": "Save Current Selection",
"حذف": "Delete",
"حذف هذا الاختيار؟": "Delete this selection?",
"التقرير قراءة فقط ولا يغيّر أي بيانات داخل النظام. «عرض التقرير» يعرض النتيجة مجمعة حسب القسم مع ملخص ومقارنة بالفترة السابقة، والتصدير يطابق ما اخترته بالضبط. المقارنة مثل بمثل تفصل الموظفين المستمرين عن المنضمين والمغادرين عند تفعيلها.": "Reports are read-only and never change system data. View Report shows the result grouped by department with a summary and a comparison to the previous period; exports match your exact selection. The like-for-like comparison separates continuing employees from joiners and leavers when enabled.",
"تعذر إنشاء التقرير بسبب خطأ في قاعدة البيانات.": "Could not build the report because of a database error.",
"تعذر حفظ الاختيار. راجع الاسم وحاول مرة أخرى.": "Could not save the selection. Check the name and try again.",
"التقرير الشامل يُصدَّر مباشرة بصيغة Excel أو PDF دون معاينة.": "The comprehensive report exports directly as Excel or PDF without a preview.",
"تم حفظ الاختيار.": "Selection saved.",
"تم حذف الاختيار.": "Selection deleted.",
"نوع التقرير": "Report Type",
"تقرير الرواتب": "Payroll Report",
"تقرير الحضور والانصراف": "Attendance Report",
"تقرير السلف": "Advances Report",
"تقرير الإجازات": "Leave Report",
"تقرير الجزاءات والمكافآت": "Sanctions and Rewards Report",
"تقرير الرواتب | M.Y. Business Hotel": "Payroll Report | M.Y. Business Hotel",
"تقرير الحضور والانصراف | M.Y. Business Hotel": "Attendance Report | M.Y. Business Hotel",
"تقرير السلف | M.Y. Business Hotel": "Advances Report | M.Y. Business Hotel",
"تقرير الإجازات | M.Y. Business Hotel": "Leave Report | M.Y. Business Hotel",
"تقرير الجزاءات والمكافآت | M.Y. Business Hotel": "Sanctions and Rewards Report | M.Y. Business Hotel",
"يناير": "January",
"فبراير": "February",
"مارس": "March",
"أبريل": "April",
"مايو": "May",
"يونيو": "June",
"يوليو": "July",
"أغسطس": "August",
"سبتمبر": "September",
"أكتوبر": "October",
"نوفمبر": "November",
"ديسمبر": "December",
"النشطون": "Active",
"موظف محدد": "Selected employee",
"قسم محدد": "Selected department",
"بدون قسم": "No department",
"موظف": "Employee",
"إعداد:": "Prepared by:",
"مراجعة:": "Reviewed by:",
"اعتماد:": "Approved by:",
"تنبيه:": "Note:",
"تعديل الإعداد": "Edit setup",
"طباعة": "Print",
"التفاصيل مجمعة حسب القسم": "Details grouped by department",
"الملخص": "Summary",
"الإجمالي": "Total",
"البند": "Item",
"مقابل": "vs",
"مقارنة بالفترة السابقة": "Comparison with the previous period",
"لا توجد بيانات كافية للمقارنة في الفترة السابقة.": "Not enough data to compare with the previous period.",
"لا توجد بيانات مطابقة لهذا الاختيار في الفترة المحددة.": "No data matches this selection in the selected period.",
"مثل بمثل — المستمرون في الفترتين فقط (": "Like-for-like — continuing employees in both periods only (",
"صافي": "net",
"صافيهم السابق": "previous net",
"منضمون في الفترة الحالية": "Joined in the current period",
"غير موجودين في الفترة الحالية": "Not present in the current period",
"ممن لا يظهرون في الفترة الحالية ما زالوا نشطين؛ قد يعني ذلك عدم إصدار مسير الفترة بعد وليس مغادرتهم.": "of those not shown in the current period are still active; this may mean the period payroll has not been issued yet, not that they left.",
"صافي المستمرين": "Continuing employees net",
"كيف تم التجميع؟": "How was this calculated?",
"إخفاء التفصيل": "Hide detail",
"موظف بدون راتب مسجل في الفترة:": "employees with no payroll recorded in the period:",
"يوم حضور غير محسوم في الفترة لا يدخل في أيام العمل.": "unreviewed attendance day(s) in the period, not counted as work days.",
"يوم حضور بانتظار المراجعة؛ أيام الغياب والتأخير تُحسب من مسيرات الرواتب المعتمدة فقط.": "attendance day(s) pending review; absence and lateness are counted from approved payroll runs only.",
"صافي الرواتب": "Net pay",
"عدد الموظفين": "Employees",
"أيام الحضور المعتمدة": "Approved attendance days",
"أيام غير محسومة": "Unsettled days",
"إجمالي الأيام": "Total days",
"إجمالي المبالغ": "Total amounts",
"عدد الإجازات": "Leave requests",
"عدد الإجراءات": "Staff actions",
"عدد الطلبات": "Requests",
"الفترة الحالية": "Current period",
"التغير": "Change",
"التغير مثل بمثل": "Like-for-like change",
"المستحقات": "Earnings",
"المستمرون في الفترتين": "Continuing in both periods",
"عدد المستمرين": "Continuing count",
"صافي المستمرين — الفترة الحالية": "Continuing net — current period",
"صافي المستمرين — الفترة السابقة": "Continuing net — previous period",
"صافي المستمرين — حالية": "Continuing net — current",
"صافي المستمرين — سابقة": "Continuing net — previous",
"مقارنة مثل بمثل (المستمرون في الفترتين)": "Like-for-like comparison (continuing in both periods)",
"منضمون في الفترة الحالية (عدد / صافي)": "Joined in current period (count / net)",
"غير موجودين في الفترة الحالية (عدد / صافيهم السابق)": "Not in current period (count / previous net)",
"أساس الاحتساب": "Calculation basis",
"الأساسي بعد التناسب": "Basic after proration",
"بدل حضور": "Attendance allowance",
"بدل أداء": "Performance allowance",
"بدل إشغال": "Occupancy allowance",
"الوقت الإضافي": "Overtime",
"خصم غياب": "Absence deduction",
"خصم تأخير": "Lateness deduction",
"تأمينات": "Insurance",
"ضرائب": "Taxes",
"خصم السلفة": "Advance deduction",
"جزاءات مالية معتمدة": "Approved financial sanctions",
"مكافآت مالية معتمدة": "Approved financial rewards",
"إجمالي الإجراءات المعروضة (يشمل المسودات)": "Total actions shown (includes drafts)",
"صافي المطبوع {p} سدّد باقيًا مخزّنًا قدره {r}: {d} دُفعت زيادة عليه": "Printed net {p} settled a stored remainder of {r}: {d} paid above it",
"صافي المطبوع {p} سدّد باقيًا مخزّنًا قدره {r}: {d} تُركت غير مدفوعة": "Printed net {p} settled a stored remainder of {r}: {d} left unpaid",
"لازم شيت لكل شهر من الاثناشر. الناقص: {months}. الشيتات اللي في الملف: {found}.": "A sheet is required for each of the twelve months. Missing: {months}. Sheets in the file: {found}.",
"أكتر من شيت لنفس الشهر: {pairs}.": "More than one sheet for the same month: {pairs}.",
"{month}: {first} و {second}": "{month}: {first} and {second}",
"معتمدة": "Approved",
"مؤكدة": "Confirmed",
"مرفوضة": "Rejected",
"معلقة": "Pending",
"ملغاة": "Cancelled",
"مسودة": "Draft",
"معتمد": "Approved",
"ملغي": "Cancelled",
"مخصومة": "Deducted",
"مصروفة": "Paid",
"مصروفة أو مخصومة": "Paid or deducted",
"مقسطة": "Installment",
"شهرية": "Monthly",
"جزاء مالي": "Financial sanction",
"شهر الخصم": "Deduction month",
"التقرير الشامل يُصدَّر مباشرة دون معاينة مفصلة.": "The comprehensive report is exported directly without a detailed preview.",
"اسم الاختيار مطلوب.": "Preset name is required.",
"اسم الاختيار طويل جدًا.": "Preset name is too long.",
"تاريخ النهاية قبل تاريخ البداية.": "End date is before start date.",
"التقرير": "Report",
"المقارنة": "Comparison",
"تفصيل الحساب": "Pay Breakdown",
"تنبيهات": "Warnings",
"بيانات الاستخراج": "Extraction Info",
"تنبيه": "Note",
"الفترة السابقة": "Previous period",
"مقارنة مثل بمثل مع الفترة السابقة": "Like-for-like comparison with the previous period",
"تفصيل حساب كل موظف": "Per-employee pay breakdown",
"كيف تكوّن الصافي": "how the net is composed",
"استُخرج في:": "extracted at:",
"منهم ما زالوا نشطين؛ قد يعني غيابهم عدم إصدار مسير الفترة بعد.": "of them are still active; their absence may mean the period payroll has not been issued yet.",
"تم إيقاف الدخول مؤقتًا بعد كثرة المحاولات غير الصحيحة. حاول مرة أخرى بعد": "Sign-in is temporarily locked after too many incorrect attempts. Try again in",
"دقيقة.": "minutes.",
"تغيير كلمة المرور": "Change Password",
"تغيير كلمة مرور حسابك الشخصي. بعد التغيير تُغلق كل الجلسات الأخرى المفتوحة على الأجهزة.": "Change your personal account password. All other open sessions are signed out after the change.",
"كلمة المرور الحالية غير صحيحة.": "The current password is incorrect.",
"كلمة المرور الجديدة وتأكيدها غير متطابقين.": "The new password and its confirmation do not match.",
"كلمة المرور الجديدة يجب ألا تقل عن 12 حرفًا.": "The new password must be at least 12 characters.",
"كلمة المرور الجديدة يجب أن تختلف عن الحالية.": "The new password must differ from the current one.",
"تم تغيير كلمة المرور بنجاح.": "Password changed successfully.",
"كلمة المرور الحالية": "Current Password",
"كلمة المرور الجديدة": "New Password",
"تأكيد كلمة المرور الجديدة": "Confirm New Password",
"حفظ كلمة المرور الجديدة": "Save New Password",
"كلمة المرور يجب ألا تقل عن 12 حرفًا. احتفظ بها في مكان آمن؛ لا توجد طريقة استعادة من داخل النظام.": "The password must be at least 12 characters. Keep it somewhere safe; there is no recovery from inside the system.",
"سجل المراجعة": "Audit Log",
"كل إجراء مهم في النظام راتبًا من الأحدث للأقدم. السجل غير قابل للتعديل أو الحذف.": "Every important action in the system, newest first. The log cannot be edited or deleted.",
"بحث في الإجراء أو المعرّف": "Search action or ID",
"مثال: رواتب أو MY-0001": "e.g. payroll or MY-0001",
"نوع العنصر": "Entity Type",
"كل الأنواع": "All Types",
"تصفية": "Filter",
"إظهار الكل": "Show All",
"إجمالي الإدخالات:": "Total entries:",
"الوقت": "Time",
"المستخدم": "User",
"العنصر": "Entity",
"المعرّف": "ID",
"التفاصيل": "Details",
"السابق ←": "← Previous",
"→ التالي": "Next →",
"لا توجد إدخالات مطابقة.": "No matching entries.",
"تنبيهات مهمة": "Important Alerts",
"يحتاج انتباهك": "Needs Your Attention",
"لم يتم ضبط موقع النسخ الاحتياطي على قرص خارجي بعد.": "The backup location on an external drive is not set up yet.",
"لا توجد نسخة احتياطية ناجحة بعد.": "There is no successful backup yet.",
"آخر نسخة احتياطية ناجحة منذ": "Last successful backup:",
"أيام.": "days ago.",
"يومًا.": "days ago.",
"فشلت آخر محاولة نسخ احتياطي؛ راجع صفحة النسخ الاحتياطي.": "The last backup attempt failed; check the backup page.",
"موظفون نشطون بدون رقم بصمة:": "Active employees without a fingerprint ID:",
"فتح النسخ الاحتياطي ←": "Open Backup →",
"فتح الموظفين ←": "Open Employees →",
"قسيمة راتب": "Payslip",
"قسيمة الراتب": "Payslip",
"قسيمة PDF": "Payslip PDF",
"تاريخ الصرف:": "Pay Date:",
"كود الموظف": "Employee Code",
"الخصومات": "Deductions",
"قيمة الوقت الإضافي": "Overtime Pay",
"مكافآت الإجراءات": "Staff Rewards",
"خصم الغياب": "Absence Deduction",
"تفصيل الخصم اليومي": "Daily deduction detail",
"يوم": "days",
"خصم الجزاءات": "Sanction Deduction",
"لا توجد خصومات": "No deductions",
"الصافي والصرف": "Net & Payment",
"صافي المستحق": "Net Due",
"توقيع الموظف: ........................": "Employee Signature: ........................",
"اعتماد المدير: ........................": "Manager Approval: ........................",
"تغيير كلمة مرور المسؤول": "Admin password changed",
"قفل الدخول بعد محاولات غير صحيحة": "Login locked after failed attempts",
"اعتماد سلفة": "Advance approved",
"صرف سلفة": "Advance paid",
"رفض سلفة": "Advance rejected",
"طلب سلفة": "Advance request",
"قبول تقديم سلفة": "Advance submission accepted",
"اعتماد أمر مساعد الذكاء الاصطناعي": "AI command approved",
"تنفيذ أمر مساعد الذكاء الاصطناعي": "AI command executed",
"انتهاء صلاحية أمر مساعد الذكاء الاصطناعي": "AI command expired",
"فشل أمر مساعد الذكاء الاصطناعي": "AI command failed",
"إبطال أمر مساعد الذكاء الاصطناعي": "AI command invalidated",
"اقتراح أمر مساعد الذكاء الاصطناعي": "AI command proposed",
"رفض أمر مساعد الذكاء الاصطناعي": "AI command rejected",
"حذف مسودة إجازة من مساعد الذكاء الاصطناعي": "AI draft leave deleted",
"تسجيل إجازة بواسطة مساعد الذكاء الاصطناعي": "Leave recorded by AI assistant",
"اعتماد يوم حضور": "Attendance day approved",
"اقتراح يوم حضور": "Attendance day proposed",
"استبدال دفعة استيراد حضور": "Attendance import batch replaced",
"إنشاء استيراد حضور": "Attendance import created",
"حل موظف غير معروف في الاستيراد": "Unknown import employee resolved",
"إدخال حضور يدوي": "Manual attendance entry",
"اعتماد شهر حضور": "Attendance month approved",
"إنشاء مطابقة حضور شهرية": "Monthly attendance reconciliation created",
"التراجع عن استعادة نسخة": "Backup restore rolled back",
"استعادة نسخة احتياطية": "Backup restored",
"تعديل فرع": "Branch updated",
"تعديل قسم": "Department updated",
"تسجيل إقرار موظف بإجراء": "Employee action acknowledgement recorded",
"أرشفة موظف": "Employee archived",
"أرشفة موظف بواسطة مساعد الذكاء الاصطناعي": "Employee archived by AI assistant",
"إضافة موظف بواسطة مساعد الذكاء الاصطناعي": "Employee created by AI assistant",
"طلب تصحيح بيانات موظف": "Employee data change requested",
"إعادة توظيف موظف": "Employee rehired",
"إعادة توظيف موظف بواسطة مساعد الذكاء الاصطناعي": "Employee rehired by AI assistant",
"نقل موظف": "Employee transferred",
"نقل موظف بواسطة مساعد الذكاء الاصطناعي": "Employee transferred by AI assistant",
"تعديل بيانات موظف": "Employee updated",
"تعديل موظف بواسطة مساعد الذكاء الاصطناعي": "Employee updated by AI assistant",
"رصيد إجازات افتتاحي": "Opening leave balance",
"تسوية رصيد إجازات": "Leave balance adjustment",
"خصم استخدام إجازة من الرصيد": "Leave use deducted from balance",
"رد خصم إجازة للرصيد": "Leave deduction reversed to balance",
"إلغاء إجازة": "Leave cancelled",
"تأكيد إجازة": "Leave confirmed",
"تسجيل إجازة": "Leave recorded",
"إضافة نوع إجازة": "Leave type created",
"تم اعتماد ساعات الوقت الإضافي": "Overtime approved",
"تعديل بند راتب": "Payroll item updated",
"تسجيل دفعة راتب": "Payroll payment recorded",
"اعتماد مسير رواتب": "Payroll run approved",
"إغلاق مسير رواتب": "Payroll run closed",
"إنشاء مسير رواتب": "Payroll run created",
"إقرار مراجعة المصادر الثلاثة": "Three-source review acknowledged",
# Article 124 of law 14/2025: under six months of service there is no annual-leave entitlement.
"لم تكتمل مدة الخدمة المطلوبة قانونًا لاستحقاق الإجازة السنوية": "The statutory minimum service for annual-leave entitlement is not complete.",
# A leave-law flag on the employee file: the entitlement needs a manual confirmation before it is used
# (while the statutory review is open).
"استحقاق الإجازة لهذا الموظف يحتاج تأكيد يدوي قبل الاستخدام": "This employee's leave entitlement needs a manual confirmation before it is used.",
# The salary certificate's neutral heading, its passport line and its two refusals (CERT-B/D, 9 Dec 2026).
"بيان الراتب": "Salary statement",
"رقم جواز السفر": "Passport No.",
"رقم جواز السفر يجب أن يتكون من 5 إلى 20 حرفا أو رقما.": "A passport number must be 5 to 20 letters or digits.",
"نوع رقم الهوية غير معروف.": "The identity document kind is not recognised.",
"إعادة فتح مسير رواتب": "Payroll run reopened",
"اعتماد مكافأة": "Reward approved",
"إلغاء مكافأة": "Reward cancelled",
"تسجيل مكافأة": "Reward recorded",
"اعتماد جزاء": "Sanction approved",
"إلغاء جزاء": "Sanction cancelled",
"تسجيل جزاء": "Sanction recorded",
"اعتماد يوم جدول أمن": "Security roster day approved",
"حساب المسؤول": "Admin account",
"تقديم سلفة": "Advance submission",
"أمر مساعد الذكاء الاصطناعي": "AI command",
"سجل حضور يومي": "Daily attendance record",
"دفعة استيراد حضور": "Attendance import batch",
"مشكلة استيراد حضور": "Attendance import issue",
"شهر حضور": "Attendance month",
"أرشيف نسخة احتياطية": "Backup archive",
"عملية نسخ احتياطي": "Backup run",
"فرع": "Branch",
"قسم": "Department",
"رصيد إجازات": "Leave balance",
"سجل إجازة": "Leave record",
"نوع إجازة": "Leave type",
"بند راتب": "Payroll item",
"دفعة راتب": "Payroll payment",
"مسير رواتب": "Payroll run",
"جدول أمن": "Security roster",
"إجراء موظف": "Staff action",
"إعداد: ........................": "Prepared by: ........................",
"مراجعة: ........................": "Reviewed by: ........................",
"اختر موظفًا حاليًا ونوع إجازة نشطًا.": "Select a current employee and an active leave type.",
"الحقل": "Field",
"السجل المطلوب غير موجود.": "The requested record was not found.",
"المسير المطلوب غير موجود.": "The requested payroll run was not found.",
"النسخة المحددة غير موجودة أو لم يتم التحقق من سلامتها.": "The selected backup does not exist or has not passed integrity verification.",
"تعذر إضافة النوع. تأكد من عدم تكرار الكود وإدخال الأسماء.": "Could not add the type. Make sure the code is not duplicated and the names are entered.",
"تعذر إغلاق المسير. يجب اعتماده أولًا.": "Could not close the run. It must be approved first.",
"تعذر إلغاء الإجازة. أدخل سببًا واضحًا وتأكد أن السجل غير ملغى بالفعل.": "Could not cancel the leave. Enter a clear reason and make sure the record is not already canceled.",
"تعذر إلغاء الإجراء. يجب إدخال سبب واضح وألا يكون قد طُبق على الرواتب.": "Could not cancel the action. A clear reason is required and it must not have been applied to payroll.",
"تعذر إنشاء مسير الرواتب. يجب اعتماد الحضور للشهر نفسه، ولا يجوز تكرار مسير الشهر.": "Could not create the payroll run. Attendance for the same month must be approved, and the month cannot have duplicate runs.",
"تعذر اعتماد الإجازة. قد يكون الرصيد غير كافٍ أو أن السجل لم يعد مسودة.": "Could not approve the leave. The balance may be insufficient or the record is no longer a draft.",
"تعذر اعتماد الإجراء. تأكد أنه ما زال مسودة.": "Could not approve the action. Make sure it is still a draft.",
"تعذر اعتماد السلفة. تحقق من حالتها، ومن عدد الأقساط للسلفة المقسطة، ومن حد 25% إذا كانت عادية.": "Could not approve the advance. Check its status, the installment count for installment advances, and the 25% limit for regular advances.",
"تعذر اعتماد المسير. تأكد من اعتماد الحضور ووجود موظفين وبنود صحيحة.": "Could not approve the run. Make sure attendance is approved and there are valid employees and items.",
"تعذر تسجيل إفادة الموظف. يجب اعتماد الإجراء أولًا، وإدخال ملاحظة عند رفض الاطلاع.": "Could not record the employee statement. The action must be approved first, and a note is required when declining acknowledgment.",
"تعذر تسجيل الإجراء. راجع نوعه وتصنيفه والمبلغ وشهر الرواتب والسبب.": "Could not record the action. Check its type, category, amount, payroll month, and reason.",
"تعذر تسجيل الدفعة. تحقق من أن المسير مغلق وأن المبلغ لا يتجاوز المتبقي.": "Could not record the payment. Make sure the run is closed and the amount does not exceed the remainder.",
"تعذر تسجيل السلفة. تحقق من أن تاريخ الطلب بين يوم 15 و22، وأن الموظف نشط، وأن السلفة العادية ضمن حد 25% إذا كانت عادية.": "Could not record the advance. Check that the request date is between the 15th and 22nd, the employee is active, and a regular advance is within the 25% limit.",
"تعذر تسجيل حركة الرصيد. راجع الموظف ونوع الإجازة والقيمة والسبب، وتأكد من عدم تكرار الرصيد الافتتاحي.": "Could not record the balance transaction. Check the employee, leave type, value, and reason, and make sure the opening balance is not duplicated.",
"تعذر تعديل بند الراتب. تأكد أن المسير في حالة مسودة أو معاد فتحه وأن الخصومات لا تتجاوز المستحق.": "Could not edit the salary item. Make sure the run is draft or reopened and deductions do not exceed the entitlement.",
"تعذر تنفيذ العملية. راجع البيانات وحاول مرة أخرى.": "Could not complete the operation. Check the data and try again.",
"تعذر حفظ المسار. اختر مجلدًا موجودًا أو قابلًا للإنشاء على قرص خارجي مختلف عن قرص تشغيل النظام.": "Could not save the path. Choose an existing or creatable folder on an external drive different from the system drive.",
"تعذر رفض الطلب. يجب إدخال سبب الرفض وأن تكون الحالة معلقة.": "Could not reject the request. A rejection reason is required and the status must be pending.",
"تعذرت الاستعادة. حاول النظام الرجوع إلى نسخة ما قبل الاستعادة؛ راجع السجل قبل أي محاولة جديدة.": "Restore failed. The system attempted to roll back to the pre-restore backup; review the log before any new attempt.",
"راجع تاريخ البداية والنهاية والسبب.": "Check the start date, end date, and reason.",
"سبب إعادة التعيين": "Reinstatement reason",
"سبب الأرشفة": "Archive reason",
"سبب الرفض": "Rejection reason",
"صفحات مراجعة الحضور": "Attendance review pages",
"عادية": "Regular",
"عدد الأيام المحتسبة لا يمكن أن يزيد على عدد الأيام التقويمية في الفترة.": "Charged days cannot exceed the calendar days in the period.",
"غير مطبق": "Not applied",
"فشل إنشاء النسخة الاحتياطية. راجع سجل المحاولات وتأكد من توصيل القرص الخارجي وتوفر أدوات PostgreSQL.": "Backup creation failed. Check the run log and make sure the external drive is connected and PostgreSQL tools are available.",
"تاريخ الصرف الفعلي": "Actual payment date",
"سبب التسجيل المتأخر (مطلوب فقط إذا انتهت مهلة شهر التاريخ)": "Reason for late entry (needed only if the month of that date is past its cutoff)",
"يُحدد شهر الخصم بتاريخ الصرف الفعلي. يمكن تسجيل تاريخ شهر ما حتى اليوم الخامس من الشهر التالي (اليوم الخامس نفسه مشمول). بعد ذلك يُسجَّل القسط في الشهر الحالي مع السبب وعبارة بأثر رجعي.": "The deduction month follows the actual payment date. A date in a month can be entered until the 5th of the next month (the 5th included). After that the installment goes into the current month with the reason and a retroactive label.",
"تم تسجيل الصرف. يُخصم القسط الأول من راتب شهر": "Payment recorded. The first installment is deducted from the salary of",
"بأثر رجعي عن شهر": "retroactive for the month of",
"التواريخ بعد التحريك لشهر الوجهة تتعارض مع إجازة أخرى. السجل محفوظ بتواريخه الأصلية ويحتاج مراجعة.": "The dates after moving into the open month overlap another leave. The record is kept on its own dates and needs review.",
"تاريخ الصرف غير صحيح: لا يمكن أن يكون في المستقبل أو قبل تاريخ الطلب.": "Invalid payment date: it cannot be in the future or before the request date.",
"شهر تاريخ الصرف انتهت مهلته، لذلك يلزم كتابة سبب التسجيل المتأخر.": "The month of that payment date is past its cutoff, so a reason for the late entry is required.",
"لا يمكن تأكيد الصرف: سيتجاوز مبلغ السلفة الحد الشهري في شهر الخصم الفعلي، أو أن جدول أقساطها استُخدم بالفعل.": "Payment cannot be confirmed: the advance would exceed the monthly limit in its real deduction month, or its installment schedule was already used.",
"بدء الخصم": "Start deducting",
"في شهر تاريخ الصرف (الافتراضي)": "In the month of the payment date (default)",
"بعد شهر واحد": "1 month later",
"بعد شهرين": "2 months later",
"تسوية حضور بعد قفل الشهر": "Attendance adjustment after the month is closed",
"عند اكتشاف خطأ في حضور شهر سبق صرف راتبه، يُسجَّل التصحيح في الشهر الحالي ولا يُعاد فتح الشهر القديم.": "When a mistake is found in the attendance of a month whose salary was already paid, the correction is recorded in the current month. The old month is not reopened.",
"شهر الحضور الخاطئ": "Month of the wrong attendance",
"نوع التسوية": "Adjustment type",
"أيام احتُسبت حضورًا بالخطأ (خصم)": "Days counted as present by mistake (deduction)",
"أيام لم تُحتسب (إضافة)": "Days missed but not counted (addition)",
"عدد الأيام (يقبل نصف يوم)": "Number of days (half days allowed)",
"المبلغ المقترح (جنيه)": "Suggested amount (EGP)",
"المبلغ المقترح = عدد الأيام × الراتب الأساسي ÷ عدد أيام ذلك الشهر. يمكنك تعديله قبل الحفظ.": "Suggested amount = number of days x basic salary / days of that month. You can change it before saving.",
"السبب (مطلوب)": "Reason (required)",
"سيُسجَّل في الشهر الحالي بعبارة «بأثر رجعي عن» الشهر المختار، ويُصرف أو يُخصم مع راتب الشهر الحالي.": "It is recorded in the current month with the label \"retroactive for\" the chosen month, and paid or deducted with the current month's salary.",
"تسجيل التسوية": "Record adjustment",
"أيام الشهر التي وقع فيها الخطأ": "The days of the month where the error happened",
"المبلغ المرتجع (جنيه)": "Refunded amount (EGP)",
"(كل يوم في سطر، والمبلغ المرتجع لكل يوم من مسير ذلك الشهر)": "(one day per row; each day's refunded amount comes from that month's payroll)",
"+ إضافة يوم آخر": "+ Add another day",
"عدد الأيام:": "Number of days:",
"— الإجمالي:": "— Total:",
"يُصرف مع راتب الشهر الحالي، والمبلغ النهائي هو ما خصمه مسير ذلك الشهر فعلًا.": "Paid with the current month's salary; the final amount is what that month's payroll actually deducted.",
"تم تسجيل التسوية كمسودة. اعتمدها من السجل أدناه.": "The adjustment was recorded as a draft. Approve it from the list below.",
"تعذر تسجيل التسوية. تأكد من الموظف والشهر وعدد الأيام (أنصاف أيام) والسبب.": "The adjustment could not be recorded. Check the employee, the month, the number of days (half days) and the reason.",
"تسوية حضور": "Attendance adjustment",
"لا يمكن تسجيل الصرف إلا بعد اعتماد السلفة.": "Disbursement can only be recorded after the advance is approved.",
"للاستعادة أدخل كلمة RESTORE وسبب الاستعادة.": "To restore, enter the word RESTORE and the restore reason.",
"نوع النسخة الاحتياطية غير صالح.": "Invalid backup type.",
"هناك إجازة أخرى لهذا الموظف تتداخل مع هذه الفترة، ولا يمكن تسجيل فترتين متعارضتين.": "This employee has another leave overlapping this period; overlapping leaves cannot be recorded.",
"· إفادة الموظف:": "· Employee statement:",
"· سبب الإلغاء:": "· Cancellation reason:",
"· سبب الرفض:": "· Rejection reason:",
"اعتمد الشهر بواسطة:": "Month approved by:",
"اكتمل إنشاء النسخة الاحتياطية والتحقق منها. رقم العملية:": "Backup created and verified. Run ID:",
"السبب:": "Reason:",
"محاكاة ماذا لو": "What-if simulation",
"محاكاة افتراضية على نسخة مؤقتة من بنود المسير بنفس محرك الحساب. لا يتم حفظ أو تغيير أي بيانات، والنتائج استرشادية فقط.": "A hypothetical simulation on a temporary copy of the run's items using the same calculation engine. Nothing is saved or changed; results are advisory only.",
"الطريقة": "Mode",
"إضافة مبلغ": "Add amount",
"تعيين قيمة": "Set value",
"تشغيل المحاكاة": "Run simulation",
"تعذر تشغيل المحاكاة. تحقق من الحقل والطريقة والقيمة.": "Could not run the simulation. Check the field, mode and value.",
"نتيجة المحاكاة": "Simulation result",
"نتيجة استرشادية — لم يتغير أي بند محفوظ في المسير.": "Advisory result — no stored item in the run was changed.",
"القيمة الحالية": "Current value",
"القيمة الافتراضية": "Hypothetical value",
"الصافي قبل": "Net before",
"الصافي بعد": "Net after",
"الفرق": "Difference",
"غير ممكن: الخصومات تتجاوز المستحق": "Infeasible: deductions exceed earnings",
"غير ممكن: القيمة خارج نطاق أيام الشهر": "Infeasible: value outside the month's day range",
"غير ممكن: القيمة مرفوضة من محرك الرواتب": "Infeasible: value rejected by the payroll engine",
"غير مكتمل: توجد بنود غير ممكنة": "Incomplete: some items are infeasible",
"بنود غير ممكنة:": "Infeasible items:",


# Leave-type names: these had Chinese translations only, so the English UI fell back to Arabic.
'إجازة طارئة':'Emergency leave',
'إجازة غير مدفوعة':'Unpaid leave',
'إجازة أمومة':'Maternity leave',
'إجازة أبوة':'Paternity leave',
'إجازة حج':'Hajj leave',
'سنوية':'Annual',
'مرضية':'Sick',
'طارئة':'Emergency',
'غير مدفوعة':'Unpaid',
'عارضة':'Casual leave',
'إجازة عارضة':'Casual leave',
'إجازة عطلة رسمية':'Official holiday leave',
'عارضة / طارئة':'Casual / emergency',
'بدون أجر':'Unpaid',
})

ZH = _Catalog('ZH', {
    "بدل يوم راحة": "休息日补偿",
    "راحة بديلة": "替代休息",
    "تجاهل": "忽略",
"العربية": "阿拉伯语",
"English": "英语",
"中文": "中文",
"ماذا يستطيع المساعد؟": "助手能做什么？",
"يسأل ويجيب": "问答",
"أرقام وحالات مباشرة من قاعدة البيانات: الموظفون، الحضور، الإجازات، الرواتب.": "直接来自数据库的数据和状态：员工、考勤、休假、工资。",
"ينفذ بأمان": "安全执行",
"أوامر التعديل تتحول إلى خطة واضحة معروضة عليك، ولا يتم أي تنفيذ قبل موافقتك الصريحة.": "修改指令会变成清晰展示的计划，未经您明确同意不会执行。",
"خصوصية كاملة": "完全隐私",
"كل المعالجة تتم على جهازك المحلي، ولا تغادر بيانات الفندق إلى أي خدمة خارجية.": "所有处理都在本地设备完成，酒店数据不会发送到任何外部服务。",
"اضغط على أي مثال لنسخه في مربع السؤال.": "点击任意示例即可复制到问题框。",
"ما الذي يحتاج مراجعة في الحضور هذا الشهر؟": "本月考勤有哪些需要复核？",
"نظام الموارد البشرية والرواتب": "人力资源与工资管理系统",
"الرئيسية": "首页",
"العودة للرئيسية": "返回首页",
"الصفحة غير موجودة": "页面不存在",
"الرابط غير صحيح أو الصفحة انتقلت. ارجع إلى الرئيسية وأكمل من هناك.": "链接错误或页面已移动。请返回首页继续。",
"غير مسموح بهذا الإجراء": "不允许此操作",
"ليس لديك صلاحية تنفيذ هذا الإجراء. ارجع للرئيسية.": "您没有执行此操作的权限。请返回首页。",
"البيانات غير مكتملة أو غير صحيحة": "数据不完整或无效",
"ارجع وجرّب مرة أخرى.": "请返回并重试。",
"رقم الصفحة": "页码",
"تعذر الاعتماد: يوجد خصم غياب قد يتعارض مع إجازة مدفوعة معتمدة ولم تتم مراجعته بعد. راجع البنود المعلَّمة بالأسفل.": "无法批准：存在可能与已批准带薪休假冲突且尚未复核的缺勤扣款。请检查下方标记的项目。",
"تغيّرت الأرقام منذ المراجعة. لم يتم الاعتماد، وهذه الأرقام المحدَّثة. راجعها ثم اعتمد.": "自审核以来数据已变化，未批准；以下为更新后的数据，请重新审核后再批准。",
"تنبيه: تغيّرت بيانات الراتب أو ساعات العمل بعد تجهيز هذا الكشف للموظفين:": "提醒：以下员工的工资或工时在此工资条生成后发生变化：",
"الكشف مبني على اللقطة القديمة. راجع بنودهم قبل الاعتماد.": "工资条基于旧快照。批准前请复核其项目。",
"احتمال تعارض يحتاج مراجعة: لهذا الموظف إجازة مدفوعة معتمدة في نفس الشهر، ومسجل عليه": "需要复核的潜在冲突：该员工同月有已批准的带薪休假，同时记录了",
"يوم غياب. أيام الغياب تُسجل كعدد للشهر بدون تواريخ، فقد تتطابق مع أيام الإجازة وقد لا تتطابق. تأكد أن الخصم صحيح ثم أكّد المراجعة.": "天缺勤。缺勤按整月天数记录、无具体日期，因此可能与休假日期重叠也可能不重叠。请确认扣款无误后确认复核。",
"إجازة من": "休假从",
"تمت مراجعة التعارض. يمكن اعتماد المسير.": "冲突已复核。可以批准工资表。",
"تأكيد مراجعة التعارض": "确认冲突复核",
"لا يوجد تعارض غياب مع إجازة مدفوعة قائم لهذا البند.": "此项目没有需要复核的缺勤/带薪休假冲突。",
"لديك تعديلات غير محفوظة في بند الراتب. تأكيد المراجعة الآن سيتجاهلها ويراجع القيم المحفوظة فقط. احفظ التعديلات أولًا أو أكّد للمتابعة.": "您在工资项目中有未保存的修改。现在确认复核将忽略这些修改，仅复核已保存的值。请先保存，或确认继续。",
"تنبيه: موظفون لهم فترة خدمة نشطة في هذا الشهر غير مشمولين في هذا المسير:": "提醒：以下员工在本月有有效的服务期，但未包含在本次工资表中：",
"راجع إدراجهم قبل الاعتماد حتى لا تفوت مستحقاتهم.": "请在批准前检查他们的纳入情况，以免漏发其工资。",
"إجمالي الصافي": "实发合计",
"إجمالي المدفوع": "已付合计",
"إجمالي المتبقي": "未付合计",
"تعديل": "编辑",
"ابحث بالاسم أو الكود": "按姓名或工号搜索",
"الدفعات": "付款记录",
"تصحيح تسجيل دفعة": "更正付款记录",
"نشطة": "在职",
"تم تصحيحها بالقيد رقم": "已被更正，更正记录号",
"قيد تصحيح للدفعة رقم": "更正记录，对应原付款号",
"المبلغ الصحيح": "正确金额",
"تأكيد التصحيح": "确认更正",
"بعد التصحيح:": "更正后：",
"والمتبقي": "剩余",
"تعذر تصحيح الدفعة. تحقق من المبلغ والسبب وأن الدفعة لم تُصحح من قبل.": "无法更正付款。请检查金额和原因，并确认该付款尚未被更正。",
"لوحة التحكم": "仪表盘",
"مساعد الذكاء الاصطناعي": "智能助手",
"الموارد البشرية": "人力资源",
"الموظفون": "员工",
"الحضور والانصراف": "考勤",
"الإجازات": "休假",
"الجزاءات والمكافآت": "奖惩管理",
"جدول الأمن": "安保排班",
"الرواتب والمالية": "薪酬与财务",
"مسيرات الرواتب": "工资批次",
"السلف": "预支",
"التقارير": "报表",
"النظام": "系统",
"النسخ الاحتياطي": "备份",
"تسجيل الدخول — نظام الموارد البشرية": "登录 — 人力资源系统",
"تسجيل الدخول": "登录",
"شعار الفندق": "酒店标志",
"اسم المستخدم": "用户名",
"أدخل اسم المستخدم": "请输入用户名",
"كلمة المرور": "密码",
"أدخل كلمة المرور": "请输入密码",
"تعليمات": "说明",
"يعمل محليًا على Windows 10 و 11 — ولا يُعرض على الإنترنت.": "在 Windows 10 和 11 本地运行，不对互联网开放。",
"اسم المستخدم أو كلمة المرور غير صحيحة.": "用户名或密码不正确。",
"نظرة سريعة على حالة العمل والمهام التي تحتاج قرار مسؤول الموارد البشرية.": "快速查看运营情况以及需要人力资源管理员处理的事项。",
"نظرة سريعة على حالة العمل والمهام التي تحتاج قرار مدير المالية.": "快速查看运营情况以及需要财务经理处理的事项。",
"نظرة سريعة على حالة العمل والمهام التي تحتاج قرارك.": "快速查看运营情况以及需要你决定的事项。",
"تسجيل الخروج": "退出登录",
"الحالة الآن": "当前状态",
"أهلًا بك،": "欢迎，",
"كل الأرقام التالية مأخوذة مباشرة من قاعدة البيانات المحلية.": "以下数据均直接来自本地数据库。",
"فتح التقارير": "打开报表",
"مؤشرات رئيسية": "关键指标",
"ملخص النظام": "系统摘要",
"الموظفون النشطون": "在职员工",
"إدارة الموظفين ←": "管理员工 →",
"الموظفون السابقون": "离职员工",
"السجل الوظيفي ←": "员工档案 →",
"حضور يحتاج مراجعة": "待审核考勤",
"مراجعة الحضور ←": "审核考勤 →",
"إجازات غير مؤكدة": "待确认休假",
"فتح الإجازات ←": "查看休假 →",
"سلف قيد الإجراء": "处理中预支",
"فتح السلف ←": "查看预支 →",
"جزاءات ومكافآت للمراجعة": "待审核奖惩",
"فتح الإجراءات ←": "查看操作 →",
"مسيرات رواتب مفتوحة": "未关闭工资批次",
"فتح الرواتب ←": "查看工资 →",
"المهام": "任务",
"ما يحتاج متابعة": "需要跟进的事项",
"استيراد الحضور والبصمة": "导入考勤与指纹记录",
"رفع الملفات الأصلية ومراجعة مشاكل الاستيراد.": "上传源文件并检查导入问题。",
"مطابقة الحضور الشهرية": "月度考勤核对",
"مراجعة الفجوات والاستثناءات قبل الاعتماد.": "批准前检查缺失记录和异常情况。",
"مراجعة الرواتب": "审核工资",
"معاينة المسير قبل الاعتماد والإغلاق.": "批准和关闭前预览工资批次。",
"حماية البيانات والتحقق من النسخ.": "保护数据并验证备份。",
"الوحدات": "功能模块",
"الوصول السريع": "快速访问",
"البيانات والهيكل الإداري": "员工资料与组织架构",
"الاستيراد والمراجعة والمطابقة": "导入、审核与核对",
"الأرصدة والطلبات والسجل": "余额、申请与记录",
"المعاينة والاعتماد والصرف": "预览、批准与付款",
"الطلبات والأقساط والخصومات": "申请、分期与扣款",
"التسجيل والاعتماد والتاريخ": "记录、批准与历史",
"Excel وPDF وفترات مخصصة": "Excel、PDF 与自定义日期范围",
"الاستيراد والتحقق اليومي": "导入与每日验证",
"ذكاء محلي اختياري": "可选本地 AI",
"تحليل الأسئلة والبيانات بشكل محلي، مع مراجعة المسؤول قبل أي إجراء مؤثر.": "在本地分析问题和数据；任何重要操作都必须由管理员审核。",
"فتح المساعد": "打开助手",
"إدارة الموظفين": "员工管理",
"عرض بطاقات منظم: بيانات واضحة وإجراءات مرتبة دون جداول طويلة.": "使用清晰的员工卡片展示资料和操作，避免冗长表格。",
"تسجيل جديد": "新建记录",
"إضافة موظف": "员工已创建",
"الاسم بالكامل": "姓名",
"الجنسية": "国籍",
"مصري": "埃及籍",
"أجنبي": "外籍",
"رقم الباسبور (للأجانب)": "护照号码（外籍）",
"رقم الهاتف": "电话号码",
"العنوان": "地址",
"القسم": "部门",
"الفرع": "分支机构",
"بدون فرع": "无分支机构",
"المسمى الوظيفي": "职位",
"تاريخ التعيين": "入职日期",
"بداية فترة الاختبار": "试用期开始日期",
"سنوات خدمة سابقة": "以往服务年限",
"تاريخ الاحتساب": "起算日期",
"ذوو إعاقة (45 يومًا)": "残疾人员（45天）",
"تحذير المادة 125": "第125条警告",
"مستحق غير مصروف": "未付应计休假",
"سطور مسجلة يدويًا للعلم والقرار. لا تدخل في أي رصيد ولا في أي صرف ولا في أي مخالصة.": "手工登记的记录，仅供知悉与决定。不进入任何余额、任何支付或任何结算。",
"سجّله": "登记人",
"تحذير المادة 125: أيام الإجازة الفعلية أقل من 15 يومًا في السنة.": "第125条警告：本年度实际休假天数少于15天。",
"تحذير المادة 125: مفيش 6 أيام إجازة متصلة في السنة.": "第125条警告：本年度没有连续6天休假。",
"ده تحذير مش منع: الصرف بيكمل زي ما هو.": "这是警告而非阻止：支付照常进行。",
"ده تحذير مش منع: المخالصة بتكمل زي ما هي.": "这是警告而非阻止：结算照常进行。",
"أعمال خطرة أو مناطق نائية (+7 أيام)": "危险作业或偏远地区（+7天）",
"نهاية فترة الاختبار": "试用期结束日期",
"الراتب الأساسي بالجنيه": "基本工资（埃及镑）",
"ساعات العمل اليومية": "每日工作小时数",
"رقم البصمة": "指纹设备编号",
"الصورة الشخصية (اختياري JPG/PNG/WEBP، حد 5MB)": "个人照片（可选 JPG/PNG/WEBP，最大 5 MB）",
"حفظ الموظف": "保存员工",
"السجل": "记录",
"بطاقات الموظفين": "员工卡片",
"نشط": "在职",
"الراتب الأساسي": "基本工资",
"ج.م": "埃及镑",
"ساعة": "小时",
"ساعات يومية": "每日工时",
"تعديل البيانات": "编辑资料",
"حفظ التعديلات": "保存更改",
"نقل قسم / فرع": "调动部门 / 分支机构",
"القسم الجديد": "新部门",
"الفرع الجديد": "新分支机构",
"تاريخ سريان النقل": "调动生效日期",
"سبب النقل": "调动原因",
"تسجيل النقل": "记录调动",
"طلب تصحيح بيانات": "资料更正申请",
"البيان": "详情",
"القيمة المطلوبة": "申请更正的内容",
"سبب الطلب": "申请原因",
"تسجيل الطلب": "提交申请",
"سجل التغييرات": "变更记录",
"اسم القسم": "部门名称",
"إضافة قسم": "部门已创建",
"الأقسام الحالية": "现有部门",
"إضافة الفرع": "添加分支机构",
"الأقسام والفروع": "部门与分支机构",
"اسم الفرع": "分支机构名称",
"لا يوجد موظفون حاليون.": "目前没有在职员工。",
"تسجيل إجازة جديدة": "新建休假记录",
"الموظف": "员工",
"من تاريخ": "开始日期",
"إلى تاريخ": "结束日期",
"أيام الخصم من الرصيد": "余额扣减天数",
"السبب": "原因",
"حفظ كمسودة": "保存为草稿",
"تسجيل رصيد افتتاحي أو تسوية": "期初余额或调整",
"نوع الرصيد": "余额类型",
"نوع الحركة": "交易类型",
"تسجيل الحركة": "记录台账分录",
"أرصدة الموظفين الحالية": "员工当前余额",
"سجل الإجازات": "休假记录",
"النوع": "类型",
"الفترة": "期间",
"أيام تقويمية": "日历天数",
"أيام خصم": "扣减天数",
"الحالة": "状态",
"الإجراء": "操作",
"اعتماد وخصم الرصيد": "批准并扣减余额",
"سبب الإلغاء": "取消原因",
"إلغاء": "取消",
"لا توجد إجازات مسجلة بعد.": "尚无休假记录。",
"أنواع الإجازات": "请假类型",
"الكود": "代码",
"الاسم بالعربية": "阿拉伯语名称",
"الاسم بالإنجليزية": "英语名称",
"الاسم بالصينية (اختياري)": "中文名称（可选）",
"مدفوعة": "带薪",
"تخصم من رصيد": "扣减余额",
"إضافة نوع": "添加请假类型",
"آخر حركات الأرصدة": "最近余额交易",
"التاريخ": "日期",
"الأيام": "天",
"لا توجد حركات أرصدة بعد.": "尚无余额交易。",
"مراجعة واعتماد الحضور": "考勤审核与批准",
"إضافة حضور يدوي": "添加手动考勤",
"اختر الموظف": "选择员工",
"تاريخ العمل": "工作日期",
"وقت الدخول": "上班时间",
"وقت الخروج": "下班时间",
"سبب الإدخال اليدوي": "手动录入原因",
"إضافة الحضور للمراجعة": "添加考勤以供审核",
"لا توجد سجلات معلقة": "没有待处理记录",
"مطابقة شهر جديد": "核对新月份",
"اعتماد الشهور": "批准月份",
"السابق": "上一页",
"التالي": "下一页",
"الوردية:": "班次：",
"غير محددة": "未指定",
"غير موجود": "不可用",
"غير موجودة": "不可用",
"غير مسجل": "未记录",
"غير معروف": "未知",
"غير محسوبة": "未计算",
"تقرير البرنامج:": "系统报表：",
"إدخال HR اليدوي:": "人力资源手动录入：",
"سبب الإدخال:": "录入原因：",
"أدخله:": "录入人：",
"وقت التسجيل:": "记录时间：",
"الدقائق المقترحة:": "建议分钟数：",
"أحد وقتَي الحضور يقع داخل ساعة تغيير التوقيت الصيفي، لذلك لا يمكن تحديد اللحظة الفعلية؛ المدة معروضة بفرق الساعة المحلية الظاهرة وليست الزمن الفعلي المؤكد. راجع الوقتين قبل الاعتماد.": "其中一个考勤时间落在夏令时切换小时内，无法确定其实际时刻；所示时长为本地表显时差，并非确认的实际时长。请在批准前核对两个时间。",
"ملاحظات:": "备注：",
"وقت الدخول المعتمد بعد المراجعة": "审核后的批准上班时间",
"وقت الخروج المعتمد بعد المراجعة": "审核后的批准下班时间",
"سبب المراجعة والاعتماد": "审核与批准原因",
"اعتماد هذا اليوم": "批准当日",
"مراجعة واعتماد شهور الحضور": "考勤月份审核与批准",
"مراجعة الأيام": "审核日期",
"لا توجد شهور مستوردة": "没有已导入月份",
"سبب إغلاق الشهر": "月份关闭原因",
"اعتماد الشهر نهائيًا": "最终批准月份",
"تم اعتماد الشهر بواسطة:": "月份批准人：",
"استيراد جدول الأمن": "导入安保排班",
"رفع ملف Excel": "上传 Excel 文件",
"رفع ومعاينة": "上传并预览",
"ملاحظات الاستيراد": "导入问题",
"كل يوم يُراجع ويُعتمد منفصلًا.": "每天分别审核和批准。",
"تم اعتماد هذا اليوم بالفعل": "此日期已批准",
"جاهز للاعتماد بعد المراجعة": "审核后即可批准",
"يحتاج إلى مراجعة وتصحيح": "需要审核和更正",
"البداية": "开始",
"النهاية": "结束",
"المدة": "时长",
"راجعت ورديات هذا اليوم": "我已审核当天班次",
"اعتماد اليوم": "批准当日",
"لن يتم حفظ تعيينات هذا اليوم.": "此日期的排班不会保存。",
"استيراد الحضور والانصراف": "导入考勤",
"رفع تقرير الحضور أو البصمة": "上传考勤或指纹报表",
"نوع الملف": "文件类型",
"تقرير برنامج الحضور (المصدر الأساسي)": "考勤系统报表（主要来源）",
"تقرير جهاز البصمة (استكمال النواقص)": "指纹设备报表（补充缺失数据）",
"ملف الحضور": "考勤文件",
"استيراد وحفظ الأدلة للمراجعة": "导入并保存证据以供审核",
"الحد الأقصى لحجم الملف 5 ميجابايت. لا يتم تخمين هوية موظف غير معروف.": "文件最大为 5 MB。系统不会猜测未知员工身份。",
"تعذر الاستيراد:": "导入失败：",
"تم تسجيل دفعة الاستيراد": "导入批次已记录",
"تحميل نسخة الملف الأصلي المحفوظة": "下载已保存的原始文件",
"عدد الملاحظات التي تحتاج مراجعة:": "待审核问题数：",
"تم الاستيراد وتنتظر المطابقة": "已导入 — 等待核对",
"مراجعة مشكلات استيراد الحضور": "审核考勤导入问题",
"العودة للاستيراد": "返回导入",
"تعذر تنفيذ الإجراء:": "操作失败：",
"الملف:": "文件：",
"الملاحظات غير المحسومة:": "未解决问题：",
"تحميل الملف الأصلي": "下载原始文件",
"المشكلة رقم": "问题编号",
"الورقة:": "工作表：",
"الصف:": "行：",
"القيمة الأصلية:": "原始值：",
"غير محدد": "未指定",
"غير متاحة": "不可用",
"تم الحل:": "已解决：",
"بواسطة": "由",
"في": "于",
"اختر الموظف الصحيح بعد مراجعة الاسم/الكود الأصلي": "核对原始姓名/代码后选择正确员工",
"تأكيد ربط البصمات بهذا الموظف وتسجيل المراجعة": "确认将指纹记录关联到该员工并记录审核",
"لا توجد مشكلات مسجلة في هذه الدفعة.": "此批次没有记录问题。",
"إنشاء مسودة مراجعة الشهر": "创建月度审核草稿",
"دفعة تقرير البرنامج": "考勤系统报表批次",
"دفعة جهاز البصمة": "指纹设备批次",
"اختر ملف البرنامج": "选择系统报表",
"اختر ملف البصمة": "选择指纹文件",
"إنشاء مسودة المطابقة": "创建核对草稿",
"تعذر إنشاء المطابقة:": "无法创建核对：",
"تم إنشاء مسودة المراجعة": "审核草稿已创建",
"الفترة:": "期间：",
"إجمالي سجلات الأيام:": "每日记录总数：",
"تحتاج مراجعة أو استكمال:": "需要审核或补充：",
"لم يتم اعتماد أي يوم أو استخدامه في الرواتب.": "没有任何日期获批或用于工资计算。",
"فتح قائمة مراجعة الحضور": "打开考勤审核列表",
"تسجيل جزاء أو مكافأة": "记录奖惩",
"اختار نوع الإجراء الأول": "请先选择操作类型",
"🎖 مكافأة": "🎖 奖励",
"عادي": "常规",
"أقساط": "分期付款",
"تقدير أو مبلغ إضافي للموظف": "对员工的表彰或额外金额",
"⚠ جزاء": "⚠ 处罚",
"تنبيه أو خصم على الموظف": "对员工的提醒或扣款",
"يُضاف المبلغ إلى شهر الرواتب الذي تختاره": "金额将计入您选择的工资月份",
"تقدير غير مالي للموظف": "对员工的非金钱表彰",
"جزاء غير مالي على الموظف": "对员工的非金钱处罚",
"نوع الإجراء": "操作类型",
"جزاء": "处罚",
"مكافأة": "奖励",
"التصنيف": "类别",
"الجزاءات": "处罚",
"تنبيه شفهي": "口头提醒",
"إنذار أول": "第一次警告",
"إنذار نهائي": "最终警告",
"خصم من الراتب": "工资扣款",
"إيقاف عن العمل": "停职",
"المكافآت": "奖励",
"شهادة تقدير": "荣誉证书",
"إشادة": "表扬",
"توصية بالترقية": "晋升建议",
"نوع مخصص": "自定义",
"عنوان الإجراء": "操作标题",
"شهر الرواتب": "工资月份",
"المبلغ بالجنيه": "金额（埃及镑）",
"إجراء مالي": "财务项目",
"السبب والتفاصيل": "原因与详情",
"سجل الجزاءات والمكافآت": "奖惩记录",
"القيمة": "值",
"شهر الراتب": "工资月份",
"إفادة الموظف": "员工确认",
"الإجراءات": "操作",
"تم إطلاع الموظف": "已告知员工",
"رفض الاطلاع": "拒绝确认",
"اعتماد": "批准",
"سبب رفض الاطلاع": "拒绝确认的原因",
"ملاحظة اختيارية": "可选备注",
"رفض": "拒绝",
"مهم:": "重要：",
"لا توجد جزاءات أو مكافآت مسجلة.": "尚无奖惩记录。",
"إدارة الرواتب": "工资管理",
"إنشاء مسير شهر جديد": "创建新的月度工资批次",
"السنة": "年份",
"الشهر": "月份",
"إنشاء مسير الرواتب": "创建工资批次",
"تاريخ الصرف المخطط": "计划发薪日期",
"تاريخ الإنشاء": "创建日期",
"فتح المسير": "打开批次",
"لا توجد مسيرات رواتب حتى الآن.": "尚无工资批次。",
"كل المسيرات": "所有批次",
"موعد الصرف المخطط:": "计划发薪日期：",
"مراحل اعتماد المسير": "工资审批流程",
"اعتماد المسير": "批准工资批次",
"إغلاق الشهر": "关闭月份",
"الأساسي": "基本工资",
"بعد التناسب": "按比例折算",
"إجمالي المستحقات": "应发总额",
"إجمالي الخصومات": "扣款总额",
"فرق التقريب": "舍入差额",
"الصافي": "净额",
"المدفوع": "已支付",
"المتبقي": "剩余",
"حالة الصرف": "支付状态",
"غير مدفوع": "未支付",
"مدفوع جزئيًا": "部分支付",
"مدفوع بالكامل": "已全额支付",
"مكافأة حضور": "全勤奖",
"مكافأة أداء": "绩效奖金",
"مكافأة إشغال": "入住率奖金",
"ساعات الوقت الإضافي": "加班小时",
"مكافآت أخرى": "其他奖金",
"أيام غياب معتمدة": "已批准缺勤天数",
"خصم تأخير/انصراف مبكر": "迟到/早退扣款",
"تأخير / انصراف": "迟到/早退扣款",
"حصة التأمين": "保险缴款",
"الضرائب": "税款",
"خصومات أخرى": "其他扣款",
"ملاحظات": "备注",
"حفظ ومراجعة الصافي": "保存并审核实发工资",
"اعتماد ساعات الوقت الإضافي": "批准加班时间",
"المبلغ المدفوع": "支付金额",
"تاريخ الصرف": "支付日期",
"طريقة الصرف": "支付方式",
"نقدي": "现金",
"تحويل بنكي": "银行转账",
"مرجع / رقم إيصال": "参考编号 / 收据号码",
"تسجيل دفعة": "记录付款",
"لا توجد بنود رواتب في هذا المسير.": "此工资批次中没有工资项目。",
"تصدير تقرير Excel شامل": "导出完整 Excel 报表",
"كل الموظفين": "所有员工",
"تنزيل ملف Excel": "下载 Excel",
"تنزيل تقرير PDF": "下载 PDF",
"تصدير تقرير PDF": "导出 PDF 报表",
"محتويات التقرير": "报表内容",
"بيانات الموظفين الحالية والمؤرشفة.": "在职和已归档员工资料。",
"الإجازات وحركات أرصدتها.": "休假记录及余额交易。",
"الجزاءات والمكافآت والسلف وحالاتها.": "处罚、奖励、预支工资及其状态。",
"مسيرات الرواتب وحالة الصرف والمبالغ المدفوعة والمتبقية.": "工资批次、付款状态、已付金额和剩余金额。",
"عدد الموظفين النشطين وإجمالي رواتبهم الأساسية حسب القسم.": "按部门统计在职员工人数和基本工资总额。",
"النسخ الاحتياطي والاستعادة": "备份与恢复",
"مكان حفظ النسخ": "备份存储位置",
"مسار القرص الخارجي": "外部磁盘文件夹",
"حفظ المسار": "保存位置",
"المسار الحالي:": "当前路径：",
"لم يتم تحديد قرص النسخ الاحتياطي بعد.": "尚未选择备份磁盘。",
"إنشاء نسخة الآن": "立即创建备份",
"إنشاء والتحقق": "创建并验证",
"نوع النسخة": "备份类型",
"يدوية": "手动",
"يومية": "每日",
"أسبوعية": "每周",
"ربع سنوية": "每季度",
"سجل النسخ": "备份历史",
"الحجم": "大小",
"المسار": "路径",
"التحقق": "验证",
"سبب الاستعادة": "恢复原因",
"اكتب RESTORE للتأكيد": "输入 RESTORE 以确认",
"استعادة هذه النسخة": "恢复此备份",
"لا توجد نسخ احتياطية مسجلة.": "没有备份记录。",
"تنبيه قبل الاستعادة": "恢复前警告",
"اكتب أمرًا أو سؤالًا": "输入指令或问题",
"الفحص الذكي":"智能检查",
"ملخص بداية اليوم — الفحص الذكي":"每日简报 — 智能检查",
"فحص لحظي لطوابير العمل من قاعدة البيانات المحلية. «لا شيء معلّق» يعني أن الطابور فارغ الآن فقط، وأي فحص يتعذر إجراؤه يُعرض كغير مؤكد.":"基于本地数据库对工作队列的实时检查。“暂无待处理”仅表示当前队列为空，无法执行的检查会显示为未确认。",
"بانتظارك":"待处理",
"لا شيء معلّق":"暂无待处理",
"غير مؤكد — تعذر الفحص":"未确认 — 无法检查",
"المحادثة":"对话",
"أنت":"您",
"المساعد":"助手",
"الأمر أو السؤال": "指令或问题",
"إرسال": "发送",
"النتيجة": "结果",
"خطة تحتاج موافقتك": "需要您批准的计划",
"موافقة وتنفيذ": "批准并执行",
"رفض العملية": "拒绝操作",
"سياق المحادثة المحلي": "本地对话上下文",
"أمثلة": "示例",
"حدود الأمان": "安全限制",
"اسأل المساعد": "询问助手",
"سؤالك": "您的问题",
"تحليل السؤال": "分析问题",
"المساعد جاهز": "助手已就绪",
"المساعد غير متاح": "助手不可用",
"الإجابة": "回答",
"العودة للوحة التحكم": "返回控制面板",
"لا يتم إرسال البيانات إلى خدمة سحابية.": "数据不会发送到云服务。",
"المساعد لا يعتمد الرواتب أو الإجازات ولا يغيّر بيانات الموظفين.": "助手不会批准工资或休假，也不会更改员工资料。",
"أي إجراء مؤثر يحتاج مراجعة وتأكيد المسؤول داخل النظام.": "任何重要操作都需要管理员在系统中审核并确认。",
"إذا كان النموذج غير متاح، تظل كل وظائف HR والرواتب الأساسية قابلة للاستخدام.": "即使模型不可用，所有核心人力资源和工资功能仍可使用。",
"draft": "草稿",
"approved": "已批准",
"pending": "待处理",
"rejected": "已拒绝",
"cancelled": "已取消",
"closed": "已关闭",
"reopened": "已重新打开",
"under_review": "审核中",
"needs_review": "需要审核",
"ready_for_review": "待审核",
"success": "成功",
"failed": "失败",
"regular": "普通",
"installment": "分期",
"sanction": "处罚",
"reward": "奖励",
"viewed": "已告知",
"declined": "拒绝确认",
"unpaid": "未支付",
"partially_paid": "部分支付",
"paid": "已支付",
"إدارة السلف": "预支工资管理",
"تسجيل طلب سلفة": "提交预支工资申请",
"تُقبل الطلبات من يوم 15 إلى يوم 22 من الشهر فقط. السلفة الشهرية العادية فقط تخضع لحد 25% من الراتب الأساسي. السلفة المقسطة مستقلة عن هذا الحد ويمكن أن تتجاوز الراتب الشهري، ويحدد جدولها عدد الأقساط. يبدأ الخصم من راتب الشهر الذي يؤكد فيه المسؤول صرف السلفة، ويُدفع الراتب في اليوم الخامس من الشهر التالي.": "申请仅在每月15日至22日受理。只有普通月度预支受基本工资25%的上限限制。分期预支不受此限制，金额可以超过月薪；分期计划决定还款期数。扣款从管理员确认发放当月的工资开始，工资于次月5日发放。",
"تاريخ الطلب": "申请日期",
"يجب أن يكون تاريخ طلب السلفة من يوم 15 إلى يوم 22 من الشهر.": "预支申请日期必须是当月的15日至22日。",
"نوع السلفة": "预支类型",
"سلفة شهرية (تُخصم من راتب الشهر) — حد 25% من الأساسي": "月度预支（从当月工资扣除）— 基本工资的25%上限",
"سلفة مقسطة — بدون حد 25%": "分期预支 — 不受25%上限限制",
"ملخص السلف لكل موظف": "员工预支汇总",
"آخر سلفة": "最近一次预支",
"إجمالي السلف التاريخي": "历史预支总额",
"المخصوم": "已扣除",
"المتبقي من السلفة الشهرية": "月度预支余额",
"قائم مقسط": "分期未偿余额",
"الحد الأقصى 25% من الأساسي": "基本工资25%上限",
"المتاح للسلفة الشهرية": "月度预支可用额度",
"طلبات السلف والسجل": "预支申请与登记",
"أساس الراتب": "工资基数",
"حد 25%": "25%上限",
"خصم في راتب": "工资扣款",
"الأقساط": "分期",
"تأكيد الصرف": "确认发放",
"لا توجد طلبات سلف مسجلة.": "没有预支申请记录。",
"تقارير الموارد البشرية": "人力资源报表",
"اختر الفترة والموظف المطلوب يدويًا. سيحتوي الملف على أوراق منفصلة للموظفين، والحضور، والإجازات، وحركات الأرصدة، والجزاءات والمكافآت، والسلف، والرواتب، ومقارنة الأقسام.": "手动选择日期范围和员工。工作簿包含员工、考勤、休假、余额交易、奖惩、预支工资、工资和部门比较等独立工作表。",
"تعذر إنشاء التقرير. راجع التاريخين وحاول مرة أخرى.": "无法生成报表，请检查日期后重试。",
"نسخة للطباعة بنفس الفترة وبنفس بيانات تقرير Excel، مع دعم الخط العربي.": "可打印版本，日期范围和数据与 Excel 报表相同，并支持阿拉伯字体。",
"الحضور وحالات المراجعة كما هي مسجلة؛ لا يتم تحويل السجلات غير المحسومة إلى غياب.": "考勤和审核状态按记录显示；未解决的记录不会自动转换为缺勤。",
"التقرير قراءة فقط ولا يغيّر أي بيانات داخل النظام. التقرير بصيغة Excel يحتوي جميع الحقول، ونسخة PDF مناسبة للطباعة. التقرير يُنشأ يدويًا حسب الفترة والموظف المحددين ولا يتم تشغيله تلقائيًا.": "报表为只读，不会更改系统数据。Excel 报表包含所有字段，PDF 版本适合打印。报表根据所选日期范围和员工手动生成，不会自动运行。",
"مساعد موارد بشرية للمسؤول فقط، يعمل محليًا. أي عملية تعديل تتطلب موافقتك الصريحة قبل التنفيذ.": "仅供管理员使用的人力资源助手，在本地运行。任何更改都必须在执行前获得明确批准。",
"السؤال العادي يُجاب عنه فقط. أي أمر تعديل يُحوَّل أولًا إلى خطة واضحة، ثم تختار أنت الموافقة أو الرفض قبل أي تغيير.": "普通问题只会得到回答。任何修改指令都会先转换为清晰计划，之后由您决定批准或拒绝。",
"هذه الخطة محفوظة ببصمة. صلاحيتها محدودة، ولا يمكن إعادة استخدام الموافقة بعد التنفيذ.": "此计划已保存指纹且会过期。批准仅可使用一次。",
"كم عدد الموظفين النشطين؟": "目前有多少名在职员工？",
"اعتمد الإجازة رقم 12 — للمعاينة.": "预览批准休假申请12。",
"نفذ: اعتمد الإجازة رقم 12.": "执行：批准休假申请12。",
"نفذ: اعتمد مسير الرواتب رقم 3.": "执行：批准工资批次3。",
"مساعد الموارد البشرية المحلي": "本地人力资源助手",
"مساعد تحليلي يعمل محليًا فقط ولا ينفذ أي تعديل تلقائي.": "仅在本地运行的分析助手，不会自动执行任何更改。",
"مثال: ما عدد الموظفين النشطين؟ ما الذي يحتاج مراجعة في الحضور؟": "示例：目前有多少名在职员工？哪些考勤事项需要审核？",
"ارفع ملف البرنامج أولًا باعتباره المصدر الأساسي، ثم ارفع ملف البصمة لاستكمال النواقص. يدعم النظام CSV وXLS وXLSX، ويتعامل مع عناوين الأعمدة العربية والإنجليزية، ويقرأ كل أوراق الملف وكل أوقات البصمة الموجودة في الخلية الواحدة.": "请先上传考勤系统报表作为主要来源，再上传指纹文件以补充缺失数据。支持 CSV、XLS 和 XLSX，识别阿拉伯语和英语列标题，并读取工作簿中的所有工作表及单元格中的全部指纹时间。",
"الاستيراد يحفظ الأدلة الخام وملاحظات المطابقة فقط. لا يعتمد الحضور ولا يرسل بيانات إلى الرواتب.": "导入仅保存原始证据和核对备注，不会批准考勤，也不会将数据发送至工资模块。",
"مراجعة مشكلات هذه الدفعة وحل هوية الموظف المجهول": "审核此批次问题并确认未知员工身份",
"الانتقال إلى مطابقة الشهر": "前往月度核对",
"ملاحظات الملف": "文件问题",
"هذه المشكلة لا يمكن حلها بتغيير هوية الموظف. راجع المصدر الأصلي وصحح الملف ثم أعد استيراده.": "此问题不能通过更改员工身份解决。请检查原始来源、修正文件并重新导入。",
"استورد تقرير البرنامج وملف البصمة للفترة نفسها لإنشاء سجل الشهر.": "导入同一期间的考勤系统报表和指纹文件，以创建月度记录。",
"هذه فجوات تغطية تحتاج مراجعة التقرير الأساسي وملف البصمة. لا يصنفها النظام غيابًا أو راحة تلقائيًا.": "这些考勤缺口需要检查主要报表和指纹文件。系统不会自动将其分类为缺勤或休息。",
"أؤكد أنني راجعت تغطية جميع الموظفين والأيام، وراجعت النواقص بين التقرير والبصمة، ولم أعتبر الخانات الفارغة غيابًا تلقائيًا.": "我确认已检查所有员工和日期的考勤覆盖情况，核对报表与指纹记录中的缺失项，且未将空白单元格自动视为缺勤。",
"اختر تقرير البرنامج باعتباره المصدر الأساسي، وملف البصمة لاستكمال النواقص. يمكن متابعة المطابقة حتى مع وجود ملاحظات استيراد؛ لكن وجود أي ملاحظة سيحوّل جميع المقترحات إلى «تحتاج مراجعة» حتى يراجعها مسؤول الموارد البشرية.": "请选择考勤系统报表作为主要来源，并使用指纹文件补充缺失数据。即使存在导入问题，也可以继续核对；但任何问题都会使所有建议标记为“需要审核”，直到人力资源管理员完成检查。",
"يُنشئ النظام سجلات مقترحة لكل موظف وأيام الفترة، ويحدد الورديات الليلية بتاريخ بداية الوردية. أيام الأمن المعتمدة التي يظهر فيها الموظف OFF لا تُسجل كغياب.": "系统会为期间内每位员工和每天创建建议记录，并按夜班开始日期归属夜班。已批准的安保排班中标记为 OFF 的日期不会记为缺勤。",
"لا يمكن إنشاء المسير قبل اعتماد الحضور والانصراف للشهر نفسه بعد مراجعة ملف البرنامج وملف البصمة.": "审核考勤系统报表和指纹文件并批准同月考勤后，才能创建工资批次。",
"ملاحظات الحساب:": "计算说明：",
"الأساسي الشهري ثابت، وساعات العمل لا تخفضه. سعر الساعة = الأساسي ÷ (ساعات اليوم × 30). خصم الغياب = الأساسي ÷ أيام الشهر الفعلية × أيام الغياب. الوقت الإضافي بنفس سعر الساعة دون مضاعف، ولا يدخل في الصافي إلا بعد اعتماد ساعات الوقت الإضافي من الإدارة. التأمين والضرائب يدويان دون حساب قانوني تلقائي.": "月基本工资固定，不因实际工时减少。小时工资 = 基本工资 ÷（每日工时 × 30）。缺勤扣款 = 基本工资 ÷ 当月实际天数 × 缺勤天数。加班按相同小时工资计算，不使用倍数，且只有经管理层批准后才计入实发工资。保险和税款由人工录入，不自动进行法律计算。",
"خصم السلف والمكافآت والجزاءات المالية يظهر من السجلات المعتمدة للشهر. لا تعتبر السلفة مخصومة إلا بعد إغلاق المسير.": "预支扣款以及财务奖励和处罚取自该月已批准的记录。工资批次关闭前，预支不得视为已扣除。",
"يجب اختيار مجلد على قرص خارجي منفصل عن قرص تشغيل النظام. لا تحفظ النسخ على قرص C: إذا كان النظام مثبتًا عليه.": "请选择与系统运行磁盘分离的外部磁盘文件夹。如果系统安装在 C: 盘，请勿将备份保存在 C: 盘。",
"تحتوي النسخة على قاعدة بيانات PostgreSQL وصور الموظفين وملف تحقق ببصمات SHA-256. يتحقق النظام من سلامة ملف قاعدة البيانات قبل اعتبار النسخة ناجحة.": "备份包含 PostgreSQL 数据库、员工照片和 SHA-256 校验清单。系统会验证数据库文件完整性后才将备份标记为成功。",
"جدول النسخ": "备份计划",
"لا تُحذف أي نسخة تلقائيًا مهما قدُمت. حذف النسخ القديمة يتم يدويًا بمعرفتك من مجلد النسخ.": "任何备份都不会被自动删除，无论多旧。您可以在备份文件夹中手动删除旧备份。",
"المواعيد الافتراضية: يوميًا 14:00 (2 ظهرًا)، الأحد 14:30، وأول يوم من كل ربع سنة 15:00. يمكن تعديلها من برنامج جدولة مهام Windows.": "默认计划：每天14:00、每周日14:30，以及每季度首日15:00。可在 Windows 任务计划程序中修改。",
"بعد تحديد مسار القرص الخارجي، يثبت مسؤول النظام مهام Windows مرة واحدة باستخدام ملف": "选择外部磁盘路径后，人力资源经理只需使用以下文件安装一次 Windows 任务：",
"الاستعادة تستبدل بيانات النظام الحالية ببيانات تاريخ النسخة المختارة. ينشئ النظام نسخة كاملة من الحالة الحالية أولًا، ويتحقق منها، ثم ينفذ الاستعادة. بعد نجاحها ستحتاج إلى تسجيل الدخول مرة أخرى باستخدام بيانات المسؤول الموجودة في النسخة المستعادة.": "恢复操作会将当前系统数据替换为所选备份日期的数据。系统会先创建并验证当前状态的完整备份，然后执行恢复。恢复成功后，您需要使用恢复备份中的管理员凭据重新登录。",
"تاريخ سريان التعديل": "更改生效日期",
"سبب التعديل": "更改原因",
"لا توجد تغييرات مسجلة.": "没有变更记录。",
"أرشفة": "归档",
"إعادة التوظيف": "重新聘用",
"لا يوجد موظفون مسجلون بعد. أضف أول موظف من النموذج أعلاه.": "尚未登记员工。请使用上方表单添加第一位员工。",
"مراجعة": "审核",
"طلبات تصحيح البيانات الشخصية": "个人资料更正申请",
"القيمة المطلوبة:": "申请更正内容：",
"سبب القرار": "决定原因",
"تاريخ السريان (للموافقة)": "生效日期（批准时填写）",
"تطبيق التعديل": "应用更改",
"رفض الطلب": "拒绝申请",
"لا توجد طلبات تصحيح بيانات.": "没有资料更正申请。",
"الهيكل": "组织架构",
"الفروع الحالية": "现有分支机构",
"إضافة القسم": "添加部门",
"حفظ القسم": "保存部门",
"إضافة فرع": "分店已创建",
"حفظ الفرع": "保存分支机构",
"إدارة الإجازات والأرصدة": "休假与余额管理",
"يحسب النظام أيام الفترة التقويمية شاملًا يوم البداية والنهاية. أدخل أيام الخصم الفعلية يدويًا؛ لا يتم افتراض أيام الراحة الأسبوعية أو العطلات.": "系统按日历天数计算，包含开始和结束日期。请手动输入实际扣减天数；系统不会假设每周休息日或节假日。",
"الأرصدة الافتتاحية تدخل يدويًا حسب رصيد كل موظف. لا ينشئ النظام أي استحقاق تلقائي. التسوية الموجبة تزيد الرصيد والسالبة تخصمه.": "每位员工的期初余额均需手动录入。系统不会自动累计应得余额。正数调整增加余额，负数调整减少余额。",
"رصيد افتتاحي": "期初余额",
"تسوية": "调整",
"يمكن إضافة نوع مخصص. تفعيل تتبع الرصيد يعني أن اعتماد الإجازة يخصم الأيام من رصيد الموظف.": "可以添加自定义类型。启用余额跟踪后，批准休假时会从员工余额中扣减相应天数。",
"المساعد التنفيذي": "AI 工作台",
"يفهم أوامرك، يجهّز العملية، ويعرض التفاصيل قبل أي تنفيذ. التنفيذ يتم فقط بعد تأكيدك الصريح.": "理解您的指令，准备操作，并在执行前展示详细信息。只有在您明确确认后才会执行。",
"النموذج:": "模型：",
"— الاتصال بالنموذج مقصور على الجهاز المحلي.": "— 模型连接仅限于本机。",
"السؤال العادي يُجاب عنه مباشرة. أي أمر تعديل يُحوَّل إلى خطة واضحة ثم تختار أنت الموافقة أو الرفض.": "普通问题会直接回答。任何修改请求都会先生成清晰计划，由您决定批准或拒绝。",
"البيانات الحالية قبل التنفيذ": "执行前的当前数据",
"التغييرات المطلوبة بعد التنفيذ": "拟议更改",
"الآثار والتنبيهات": "影响与警告",
"تفاصيل خطة التنفيذ": "执行计划详情",
"أمثلة سريعة": "快速示例",
"اعتمد الإجازة رقم 12 — للمعاينة فقط.": "批准第 12 号休假申请 — 仅预览。",
"أضف سلفة تقسيط للموظف MY-0004 بمبلغ 3000 على 6 أشهر.": "添加员工 MY-0004 的 3,000 埃及镑分期预支，分 6 个月偿还。",
"الأصل بالعربية": "原文为阿拉伯语",
"الأصل بالإنجليزية": "原文为英语",
"الأصل بالصينية": "原文为中文",
"مثال: نفذ: اعتمد مسير الرواتب رقم 3": "示例：执行：批准第 3 号工资批次",
"المبلغ": "金额",
"ملاحظة:": "备注：",
"حالة الشهر:": "月份状态：",
"عرض أمثلة فجوات التغطية (حتى 20)": "显示考勤覆盖缺口示例（最多20项）",
"الشهر في انتظار اكتمال الاستيراد وإنشاء المطابقة.": "本月正在等待完成导入并创建考勤核对。",
"هذا الإدخال يسجل كحضور يدوي بواسطة مسؤول HR ولا يغيّر البصمة الأصلية. سيظل اليوم بحاجة إلى المراجعة والاعتماد قبل استخدامه في الرواتب.": "此记录由人力资源管理员手动录入，不会更改原始指纹数据。在用于工资计算之前，该日期仍需经过审核和批准。",
"بعد إنشاء مسودة المطابقة ستظهر هنا الأيام التي تحتاج مراجعة الموارد البشرية.": "创建月度核对草稿后，需要人力资源审核的日期将显示在这里。",
"تم حفظ مسار النسخ الاحتياطي.": "备份位置已保存。",
"الرواتب": "工资",
"المسودة ← اعتماد الموارد البشرية ← إغلاق الشهر ← تسجيل الصرف (نقدي أو تحويل بنكي أو محفظة أو WeChat). بعد الاعتماد يبقى المسير مقفلًا ولا يُعاد فتحه.": "草稿 → 人力资源批准 → 关闭月份 → 记录付款（现金、银行转账、手机钱包或微信）。批准后批次保持锁定，不能重新打开。",
"تنزيل ملف PDF": "下载 PDF 文件",
"تعذر إكمال العملية:": "无法完成操作：",
"ارفع ملف .xlsx يحتوي على التاريخ وأسماء موظفي الأمن المسجلين. اكتب وقت بداية الوردية أو OFF. المعاينة لا تحفظ أي ورديات.": "上传包含日期和已登记安保员工姓名的 .xlsx 文件。请填写每个班次的开始时间或 OFF。预览不会保存任何班次。",
"القيم المالية يحددها مسؤول الموارد البشرية يدويًا. لا توجد معادلات تلقائية للمكافآت أو الجزاءات. يجب تحديد شهر الرواتب للإجراء المالي.": "财务金额由人力资源管理员手动输入。奖励和处罚金额不使用自动计算公式。财务操作必须指定工资月份。",
"تسجيل «تم إطلاع الموظف» هو توثيق إداري بواسطة مسؤول الموارد البشرية بعد إطلاع الموظف أو توقيعه على المستند الورقي. هذا الإجراء ليس توقيعًا إلكترونيًا من الموظف.": "记录“已告知员工”是人力资源管理员在告知员工相关事项或员工签署纸质文件后所做的管理记录。此操作不是员工的电子签名。",
"مساعد الموارد البشرية المحلي — M.Y. Business Hotel HR": "本地人力资源助手 — M.Y. Business Hotel HR",
"نظام الموارد البشرية — M.Y. BUSINESS HOTEL": "人力资源系统 — M.Y. Business Hotel",
"السلف | M.Y. Business Hotel": "预支工资 | M.Y. Business Hotel",
"النسخ الاحتياطي والاستعادة | M.Y. Business Hotel": "备份与恢复 | M.Y. Business Hotel",
"إدارة الإجازات | M.Y. Business Hotel": "休假管理 | M.Y. Business Hotel",
"إدارة الرواتب | M.Y. Business Hotel": "工资管理 | M.Y. Business Hotel",
"مسير الرواتب | M.Y. Business Hotel": "工资批次 | M.Y. Business Hotel",
"التقارير | M.Y. Business Hotel": "报表 | M.Y. Business Hotel",
"الجزاءات والمكافآت | M.Y. Business Hotel": "奖惩管理 | M.Y. Business Hotel",
"المساعد المحلي جاهز.": "本地助手已就绪。",
"اعتماد شهور الحضور": "考勤月份批准",
"المسؤول:": "管理员：",
"مثال: study": "示例：study",
"مثال: E:\\M.Y. Business Hotel Backups": "示例：E:\\M.Y. Business Hotel Backups",
"مثال: استعادة بعد تلف قاعدة البيانات": "示例：数据库损坏后恢复",
"إرشادات الاستخدام": "使用指南",
"راجع الإجابة والبيانات المقترحة قبل الاعتماد عليها.": "在采用回答和建议的数据之前，请先进行检查。",
"أي إجراء يؤثر في بيانات النظام يحتاج إلى مراجعتك وتأكيدك قبل التنفيذ.": "任何会更改系统数据的操作，都必须先由您审核并确认后才能执行。",
"إذا لم يكن المساعد متاحًا، يمكنك متابعة العمل من أقسام النظام الأساسية.": "如果助手暂时不可用，您仍可继续使用系统的主要功能模块。",
"كلمتا السر الجديدتان غير متطابقتين.": "两次输入的新密码不一致。",
"كلمة سر التشفير قصيرة؛ استخدم 12 حرفًا على الأقل.": "备份加密密码太短，请至少使用 12 个字符。",
"كلمة سر التشفير غير صحيحة.": "备份加密密码不正确。",
"تم حفظ كلمة سر تشفير النسخ الاحتياطي.": "备份加密密码已保存。",
"التشفير مفعّل.": "加密已启用。",
"كل النسخ الجديدة تُحفظ مشفّرة، وتطلب الاستعادة كلمة سر التشفير.": "新备份将以加密方式保存，恢复时需要输入备份加密密码。",
"التشفير غير مفعّل بعد.": "加密尚未设置。",
"عيّن كلمة سر لحماية النسخ على القرص الخارجي.": "请设置密码以保护外部驱动器上的备份。",
"كلمة سر التشفير هي طريقة فتح النسخ المشفّرة وقت الاستعادة. احفظها في مكان آمن تعرفه أنت فقط: لو نسيتها فلن نستطيع فتح النسخ المشفّرة نهائيًا، ولا توجد طريقة لاسترجاعها.": "备份加密密码是在恢复时打开加密备份的唯一方式。请把它保存在只有您自己知道的安全位置：一旦忘记，加密备份将永远无法打开，也无法找回。",
"تشفير النسخ الاحتياطية": "备份加密",
"كلمة السر الحالية": "当前密码",
"كلمة السر الجديدة": "新密码",
"تأكيد كلمة السر الجديدة": "确认新密码",
"حفظ كلمة سر التشفير": "保存加密口令",
"كلمة سر التشفير": "备份加密密码",
"تنبيهات تيليجرام": "Telegram 提醒",
"تصلك تنبيهات الدخول الناجح وإيقاف الدخول المؤقت على تيليجرام مجانًا. أنشئ بوتًا من @BotFather والصق الرمز واحفظ، ثم اضغط «إنشاء رابط ربط» وافتح الرابط في تيليجرام واضغط Start، ثم اضغط «تأكيد الربط» خلال 15 دقيقة.": "免费在 Telegram 上接收登录成功和锁定提醒。通过 @BotFather 创建机器人，粘贴令牌并保存，然后点击“创建绑定链接”，在 Telegram 中打开该链接并点按 Start，再在 15 分钟内点击“确认绑定”。",
"تم حفظ إعدادات تيليجرام.": "Telegram 设置已保存。",
"رمز البوت غير صحيح؛ تأكد من نسخه كاملًا من @BotFather.": "机器人令牌无效；请确认已从 @BotFather 完整复制。",
"تم إنشاء رابط ربط جديد. افتحه في تيليجرام واضغط Start خلال 15 دقيقة ثم اضغط «تأكيد الربط».": "已创建新的绑定链接。请在 15 分钟内在 Telegram 中打开它并点按 Start，然后点击“确认绑定”。",
"تم ربط محادثتك الخاصة بنجاح.": "您的私聊已成功绑定。",
"انتهت صلاحية رابط الربط؛ أنشئ رابطًا جديدًا.": "绑定链接已过期；请创建新链接。",
"رابط الربط هذا مستخدم بالفعل؛ أنشئ رابطًا جديدًا.": "此绑定链接已被使用；请创建新链接。",
"لم يصل الرمز بعد. افتح رابط الربط في تيليجرام واضغط Start ثم أعد الضغط على «تأكيد الربط».": "验证码尚未到达。请在 Telegram 中打开绑定链接并点按 Start，然后再次点击“确认绑定”。",
"وصل الرمز من أكثر من محادثة فأُلغي الربط حمايةً لك؛ أنشئ رابطًا جديدًا واستخدمه من محادثتك الخاصة فقط.": "验证码来自多个聊天，为保护您的安全已取消绑定；请创建新链接并仅在您的私聊中使用。",
"وصل الرمز من مجموعة أو قناة؛ الربط مسموح من محادثتك الخاصة بالبوت فقط.": "验证码来自群组或频道；仅允许从您与机器人的私聊绑定。",
"تعذر الوصول إلى تيليجرام الآن؛ تحقق من اتصال الإنترنت وأعد المحاولة.": "暂时无法连接 Telegram；请检查网络连接后重试。",
"أنشئ رابط ربط أولًا.": "请先创建绑定链接。",
"رابط الربط الحالي، صالح حتى:": "当前绑定链接，有效期至:",
"البوت:": "机器人:",
"تم إرسال رسالة تجريبية إلى تيليجرام.": "测试消息已发送到 Telegram。",
"فشل إرسال الرسالة التجريبية؛ راجع الرمز والمحادثة واتصال الإنترنت.": "测试消息发送失败；请检查令牌、聊天和网络连接。",
"احفظ رمز البوت أولًا.": "请先保存机器人令牌。",
"الحالة الحالية:": "当前状态:",
"رمز البوت محفوظ": "令牌已保存",
"المحادثة مربوطة": "聊天已关联",
"التنبيهات مفعّلة": "提醒已开启",
"التنبيهات متوقفة": "提醒已关闭",
"رمز البوت": "机器人令牌",
"اترك رمز البوت فارغًا للإبقاء على الرمز المحفوظ الحالي.": "留空则保留当前已保存的令牌。",
"معرّف المحادثة": "聊天 ID",
"لغة التنبيهات": "提醒语言",
"تفعيل التنبيهات": "启用提醒",
"حفظ إعدادات تيليجرام": "保存 Telegram 设置",
"إنشاء رابط ربط": "创建绑定链接",
"تأكيد الربط": "确认绑定",
"إرسال رسالة تجريبية": "发送测试消息",
"ابحث بالاسم أو الكود أو الرقم القومي أو الهاتف": "按姓名、工号、身份证号或电话搜索",
"كل الأقسام": "所有部门",
"كل الفروع": "所有分店",
"كل الحالات": "所有状态",
"مؤرشف": "已归档",
"بحث": "搜索",
"مسح البحث والفلاتر": "清除搜索和筛选",
"عدد النتائج:": "结果数量:",
"من": "从",
"لا توجد نتائج مطابقة للبحث أو الفلاتر الحالية.": "没有符合当前搜索或筛选条件的结果。",
"إعداد تقرير جديد": "新建报表设置",
"اختر نوع التقرير والفترة والنطاق، ثم حدّد البيانات المطلوبة بدقة — ما تختاره فقط هو ما يظهر في العرض والتصدير.": "选择报表类型、期间和范围，然后精确勾选需要的数据——预览和导出只显示您选择的内容。",
"نوع التقرير والفترة": "报表类型与期间",
"رواتب": "工资",
"حضور وانصراف": "考勤",
"سلف": "预支",
"إجازات": "休假",
"جزاءات ومكافآت": "奖惩",
"شامل": "综合",
"أرصدة الإجازات": "休假余额",
"الأقسام": "部门",
"هذا الشهر": "本月",
"الشهر الماضي": "上月",
"آخر 3 شهور": "最近3个月",
"فترة مخصصة": "自定义期间",
"إلى": "至",
"التاريخان يُستخدمان مع «فترة مخصصة» فقط.": "起止日期仅用于自定义期间。",
"نطاق التقرير": "报表范围",
"حالة الموظف": "员工状态",
"النشطون فقط": "仅在职",
"الكل": "全部",
"المؤرشفون": "已归档",
"فصل المنضمين والمغادرين في المقارنة (مقارنة مثل بمثل للمستمرين فقط)": "在对比中区分新入职与离职员工（仅对两期均在岗员工进行同口径对比）",
"محتوى التقرير": "报表内容",
"حدّد البيانات المطلوب ظهورها في التقرير.": "勾选要在报表中显示的数据。",
"التقرير الشامل يحتوي كل الأقسام والبيانات في ملف واحد، ولا يتأثر بهذه الاختيارات.": "综合报表在一个文件中包含所有栏目和数据，不受这些选择影响。",
"بيانات الموظف": "员工数据",
"الحضور": "考勤",
"تحديد الكل": "全选",
"اسم الموظف": "员工姓名",
"رقم الموظف": "员工编号",
"الجنسية (مصري / أجنبي)": "国籍（埃及籍/外籍）",
"إثبات الهوية — الرقم القومي للمصري، الباسبور للأجنبي": "身份证明——埃及籍为国民身份证号，外籍为护照号",
"البدلات والحوافز": "津贴与奖金",
"الخصومات والجزاءات": "扣款与罚款",
"السلف المخصومة": "已扣预支款",
"صافي الراتب": "实发工资",
"عدد أيام العمل": "工作天数",
"أيام الحضور": "出勤天数",
"أيام الغياب": "缺勤天数",
"التأخير (بالدقائق)": "迟到（分钟）",
"الوقت الإضافي (بالساعات)": "加班（小时）",
"عرض التقرير": "查看报表",
"تصدير Excel مباشر": "导出到 Excel",
"تصدير PDF": "导出 PDF",
"اختيارات جاهزة": "已保存方案",
"لا توجد اختيارات محفوظة بعد.": "暂无已保存的方案。",
"اسم الاختيار…": "方案名称…",
"حفظ الاختيار الحالي": "保存当前方案",
"حذف": "删除",
"حذف هذا الاختيار؟": "删除此方案？",
"التقرير قراءة فقط ولا يغيّر أي بيانات داخل النظام. «عرض التقرير» يعرض النتيجة مجمعة حسب القسم مع ملخص ومقارنة بالفترة السابقة، والتصدير يطابق ما اخترته بالضبط. المقارنة مثل بمثل تفصل الموظفين المستمرين عن المنضمين والمغادرين عند تفعيلها.": "报表为只读，不会修改系统内任何数据。「查看报表」按部门分组显示结果并附摘要和与上一期间的对比；导出内容与您选择的一致。启用后，同口径对比会将持续在岗员工与新入职、离职员工分开。",
"تعذر إنشاء التقرير بسبب خطأ في قاعدة البيانات.": "由于数据库错误，无法生成报表。",
"تعذر حفظ الاختيار. راجع الاسم وحاول مرة أخرى.": "无法保存方案，请检查名称后重试。",
"التقرير الشامل يُصدَّر مباشرة بصيغة Excel أو PDF دون معاينة.": "综合报表直接导出为 Excel 或 PDF，不提供预览。",
"تم حفظ الاختيار.": "方案已保存。",
"تم حذف الاختيار.": "方案已删除。",
"نوع التقرير": "报表类型",
"تقرير الرواتب": "工资报表",
"تقرير الحضور والانصراف": "考勤报表",
"تقرير السلف": "预支款报表",
"تقرير الإجازات": "请假报表",
"تقرير الجزاءات والمكافآت": "奖惩报表",
"تقرير الرواتب | M.Y. Business Hotel": "工资报表 | M.Y. Business Hotel",
"تقرير الحضور والانصراف | M.Y. Business Hotel": "考勤报表 | M.Y. Business Hotel",
"تقرير السلف | M.Y. Business Hotel": "预支款报表 | M.Y. Business Hotel",
"تقرير الإجازات | M.Y. Business Hotel": "请假报表 | M.Y. Business Hotel",
"تقرير الجزاءات والمكافآت | M.Y. Business Hotel": "奖惩报表 | M.Y. Business Hotel",
"يناير": "一月",
"فبراير": "二月",
"مارس": "三月",
"أبريل": "四月",
"مايو": "五月",
"يونيو": "六月",
"يوليو": "七月",
"أغسطس": "八月",
"سبتمبر": "九月",
"أكتوبر": "十月",
"نوفمبر": "十一月",
"ديسمبر": "十二月",
"النشطون": "在职",
"موظف محدد": "指定员工",
"قسم محدد": "指定部门",
"بدون قسم": "无部门",
"موظف": "员工",
"إعداد:": "编制：",
"مراجعة:": "审核：",
"اعتماد:": "批准：",
"تنبيه:": "提示：",
"تعديل الإعداد": "修改设置",
"طباعة": "打印",
"التفاصيل مجمعة حسب القسم": "明细按部门分组",
"الملخص": "摘要",
"الإجمالي": "总计",
"البند": "项目",
"مقابل": "对比",
"مقارنة بالفترة السابقة": "与上一期间比较",
"لا توجد بيانات كافية للمقارنة في الفترة السابقة.": "上一期间数据不足，无法比较。",
"لا توجد بيانات مطابقة لهذا الاختيار في الفترة المحددة.": "所选期间内没有符合该选择的数据。",
"مثل بمثل — المستمرون في الفترتين فقط (": "同口径 — 仅两个期间均在职的员工 (",
"صافي": "净额",
"صافيهم السابق": "前期净额",
"منضمون في الفترة الحالية": "本期新入职",
"غير موجودين في الفترة الحالية": "当前期间不在职",
"ممن لا يظهرون في الفترة الحالية ما زالوا نشطين؛ قد يعني ذلك عدم إصدار مسير الفترة بعد وليس مغادرتهم.": "未出现在当前期间的人仍为在职状态；这可能只是本期工资表尚未发放，而非离职。",
"صافي المستمرين": "延续员工净额",
"كيف تم التجميع؟": "这笔金额是如何计算的？",
"إخفاء التفصيل": "隐藏明细",
"موظف بدون راتب مسجل في الفترة:": "名员工在本期无工资记录：",
"يوم حضور غير محسوم في الفترة لا يدخل في أيام العمل.": "天考勤未结算，未计入工作日。",
"يوم حضور بانتظار المراجعة؛ أيام الغياب والتأخير تُحسب من مسيرات الرواتب المعتمدة فقط.": "天考勤待审核；缺勤和迟到仅从已批准的工资表计算。",
"صافي الرواتب": "净工资",
"عدد الموظفين": "员工数",
"أيام الحضور المعتمدة": "已批准出勤天数",
"أيام غير محسومة": "未结算天数",
"إجمالي الأيام": "总天数",
"إجمالي المبالغ": "总金额",
"عدد الإجازات": "请假次数",
"عدد الإجراءات": "措施数量",
"عدد الطلبات": "申请数量",
"الفترة الحالية": "本期",
"التغير": "变化",
"التغير مثل بمثل": "同口径变化",
"المستحقات": "应发",
"المستمرون في الفترتين": "两期延续员工",
"عدد المستمرين": "延续人数",
"صافي المستمرين — الفترة الحالية": "延续员工净额 — 本期",
"صافي المستمرين — الفترة السابقة": "延续员工净额 — 上期",
"صافي المستمرين — حالية": "延续净额 — 本期",
"صافي المستمرين — سابقة": "延续净额 — 上期",
"مقارنة مثل بمثل (المستمرون في الفترتين)": "同口径比较（两期均在职）",
"منضمون في الفترة الحالية (عدد / صافي)": "本期入职（人数/净额）",
"غير موجودين في الفترة الحالية (عدد / صافيهم السابق)": "本期不在（人数/前期净额）",
"أساس الاحتساب": "计算基数",
"الأساسي بعد التناسب": "按比例折算后基本工资",
"بدل حضور": "出勤津贴",
"بدل أداء": "绩效津贴",
"بدل إشغال": "入住率津贴",
"الوقت الإضافي": "加班",
"خصم غياب": "缺勤扣款",
"خصم تأخير": "迟到扣款",
"تأمينات": "社保",
"ضرائب": "税费",
"خصم السلفة": "预支扣款",
"جزاءات مالية معتمدة": "已批准罚款",
"مكافآت مالية معتمدة": "已批准奖励",
"إجمالي الإجراءات المعروضة (يشمل المسودات)": "显示的操作合计（含草稿）",
"صافي المطبوع {p} سدّد باقيًا مخزّنًا قدره {r}: {d} دُفعت زيادة عليه": "打印净额 {p} 结清了 {r} 的存储余额：多付 {d}",
"صافي المطبوع {p} سدّد باقيًا مخزّنًا قدره {r}: {d} تُركت غير مدفوعة": "打印净额 {p} 结清了 {r} 的存储余额：{d} 未支付",
"لازم شيت لكل شهر من الاثناشر. الناقص: {months}. الشيتات اللي في الملف: {found}.": "十二个月每月都需要一张工作表。缺少：{months}。文件中的工作表：{found}。",
"أكتر من شيت لنفس الشهر: {pairs}.": "同一个月有多张工作表：{pairs}。",
"{month}: {first} و {second}": "{month}：{first} 和 {second}",
"معتمدة": "已批准",
"مؤكدة": "已确认",
"مرفوضة": "已拒绝",
"معلقة": "待处理",
"ملغاة": "已取消",
"مسودة": "草稿",
"معتمد": "已批准",
"ملغي": "已取消",
"مخصومة": "已扣除",
"مصروفة": "已发放",
"مصروفة أو مخصومة": "已发放或已扣除",
"مقسطة": "分期",
"شهرية": "每月",
"جزاء مالي": "罚款",
"شهر الخصم": "扣款月份",
"التقرير الشامل يُصدَّر مباشرة دون معاينة مفصلة.": "综合报表直接导出，不提供详细预览。",
"اسم الاختيار مطلوب.": "需要预设名称。",
"اسم الاختيار طويل جدًا.": "预设名称过长。",
"تاريخ النهاية قبل تاريخ البداية.": "结束日期早于开始日期。",
"التقرير": "报表",
"المقارنة": "比较",
"تفصيل الحساب": "工资明细",
"تنبيهات": "提醒",
"بيانات الاستخراج": "提取信息",
"تنبيه": "提示",
"الفترة السابقة": "上期",
"مقارنة مثل بمثل مع الفترة السابقة": "与上一期间的同口径比较",
"تفصيل حساب كل موظف": "员工工资明细",
"كيف تكوّن الصافي": "净额构成",
"استُخرج في:": "提取于：",
"منهم ما زالوا نشطين؛ قد يعني غيابهم عدم إصدار مسير الفترة بعد.": "其中仍为在职状态；未出现可能只是本期工资表尚未发放。",
"تم إيقاف الدخول مؤقتًا بعد كثرة المحاولات غير الصحيحة. حاول مرة أخرى بعد": "登录尝试次数过多，已暂时锁定。请等待",
"دقيقة.": "分钟后再试。",
"تغيير كلمة المرور": "修改密码",
"تغيير كلمة مرور حسابك الشخصي. بعد التغيير تُغلق كل الجلسات الأخرى المفتوحة على الأجهزة.": "修改您的个人账户密码。修改后，其他设备上所有已登录的会话都将退出。",
"كلمة المرور الحالية غير صحيحة.": "当前密码不正确。",
"كلمة المرور الجديدة وتأكيدها غير متطابقين.": "新密码与确认密码不一致。",
"كلمة المرور الجديدة يجب ألا تقل عن 12 حرفًا.": "新密码不得少于12个字符。",
"كلمة المرور الجديدة يجب أن تختلف عن الحالية.": "新密码必须与当前密码不同。",
"تم تغيير كلمة المرور بنجاح.": "密码修改成功。",
"كلمة المرور الحالية": "当前密码",
"كلمة المرور الجديدة": "新密码",
"تأكيد كلمة المرور الجديدة": "确认新密码",
"حفظ كلمة المرور الجديدة": "保存新密码",
"كلمة المرور يجب ألا تقل عن 12 حرفًا. احتفظ بها في مكان آمن؛ لا توجد طريقة استعادة من داخل النظام.": "密码不得少于12个字符。请妥善保管；系统内没有找回功能。",
"سجل المراجعة": "审计日志",
"كل إجراء مهم في النظام راتبًا من الأحدث للأقدم. السجل غير قابل للتعديل أو الحذف.": "系统中所有重要操作，按最新到最早排列。日志不可修改或删除。",
"بحث في الإجراء أو المعرّف": "搜索操作或编号",
"مثال: رواتب أو MY-0001": "例如：工资或 MY-0001",
"نوع العنصر": "对象类型",
"كل الأنواع": "所有类型",
"تصفية": "筛选",
"إظهار الكل": "显示全部",
"إجمالي الإدخالات:": "总记录数：",
"الوقت": "时间",
"المستخدم": "用户",
"العنصر": "对象",
"المعرّف": "编号",
"التفاصيل": "详情",
"السابق ←": "← 上一页",
"→ التالي": "下一页 →",
"لا توجد إدخالات مطابقة.": "没有匹配的记录。",
"تنبيهات مهمة": "重要提醒",
"يحتاج انتباهك": "需要您关注",
"لم يتم ضبط موقع النسخ الاحتياطي على قرص خارجي بعد.": "尚未设置外部驱动器上的备份位置。",
"لا توجد نسخة احتياطية ناجحة بعد.": "还没有成功的备份。",
"آخر نسخة احتياطية ناجحة منذ": "上次成功备份：",
"أيام.": "天前。",
"يومًا.": "天前。",
"فشلت آخر محاولة نسخ احتياطي؛ راجع صفحة النسخ الاحتياطي.": "上次备份尝试失败；请查看备份页面。",
"موظفون نشطون بدون رقم بصمة:": "没有指纹编号的在职员工：",
"فتح النسخ الاحتياطي ←": "打开备份 →",
"فتح الموظفين ←": "打开员工 →",
"قسيمة راتب": "工资条",
"قسيمة الراتب": "工资条",
"قسيمة PDF": "工资条 PDF",
"تاريخ الصرف:": "发薪日期：",
"كود الموظف": "员工编号",
"الخصومات": "扣款",
"قيمة الوقت الإضافي": "加班费",
"مكافآت الإجراءات": "员工奖励",
"خصم الغياب": "缺勤扣款",
"تفصيل الخصم اليومي": "每日扣款明细",
"يوم": "天",
"خصم السلف": "预支扣款",
"خصم الجزاءات": "处罚扣款",
"لا توجد خصومات": "无扣款",
"الصافي والصرف": "净额与支付",
"صافي المستحق": "应付净额",
"توقيع الموظف: ........................": "员工签名：........................",
"اعتماد المدير: ........................": "经理批准：........................",
"تغيير كلمة مرور المسؤول": "修改管理员密码",
"قفل الدخول بعد محاولات غير صحيحة": "多次失败后登录锁定",
"اعتماد سلفة": "预支已批准",
"صرف سلفة": "预支已支付",
"رفض سلفة": "预支已拒绝",
"طلب سلفة": "预支申请",
"قبول تقديم سلفة": "预支提交已受理",
"اعتماد أمر مساعد الذكاء الاصطناعي": "AI助手命令已批准",
"تنفيذ أمر مساعد الذكاء الاصطناعي": "AI助手命令已执行",
"انتهاء صلاحية أمر مساعد الذكاء الاصطناعي": "AI助手命令已过期",
"فشل أمر مساعد الذكاء الاصطناعي": "AI助手命令失败",
"إبطال أمر مساعد الذكاء الاصطناعي": "AI助手命令已作废",
"اقتراح أمر مساعد الذكاء الاصطناعي": "AI助手命令已提议",
"رفض أمر مساعد الذكاء الاصطناعي": "AI助手命令已拒绝",
"حذف مسودة إجازة من مساعد الذكاء الاصطناعي": "AI助手请假草稿已删除",
"تسجيل إجازة بواسطة مساعد الذكاء الاصطناعي": "AI助手记录请假",
"اعتماد يوم حضور": "考勤日已批准",
"اقتراح يوم حضور": "考勤日已提议",
"استبدال دفعة استيراد حضور": "考勤导入批次已替换",
"إنشاء استيراد حضور": "考勤导入已创建",
"حل موظف غير معروف في الاستيراد": "导入中未知员工已处理",
"إدخال حضور يدوي": "手动录入考勤",
"اعتماد شهر حضور": "考勤月份已批准",
"إنشاء مطابقة حضور شهرية": "月度考勤核对已创建",
"التراجع عن استعادة نسخة": "备份恢复已回滚",
"استعادة نسخة احتياطية": "备份已恢复",
"تعديل فرع": "分店已更新",
"تعديل قسم": "部门已更新",
"تسجيل إقرار موظف بإجراء": "员工确认记录已登记",
"أرشفة موظف": "员工已归档",
"أرشفة موظف بواسطة مساعد الذكاء الاصطناعي": "AI助手归档员工",
"إضافة موظف بواسطة مساعد الذكاء الاصطناعي": "AI助手创建员工",
"طلب تصحيح بيانات موظف": "员工资料更正申请",
"إعادة توظيف موظف": "员工已重新入职",
"إعادة توظيف موظف بواسطة مساعد الذكاء الاصطناعي": "AI助手重新入职员工",
"نقل موظف": "员工已调动",
"نقل موظف بواسطة مساعد الذكاء الاصطناعي": "AI助手调动员工",
"تعديل بيانات موظف": "员工资料已更新",
"تعديل موظف بواسطة مساعد الذكاء الاصطناعي": "AI助手更新员工",
"رصيد إجازات افتتاحي": "期初休假余额",
"تسوية رصيد إجازات": "休假余额调整",
"خصم استخدام إجازة من الرصيد": "休假使用已从余额扣减",
"رد خصم إجازة للرصيد": "休假扣减已返还余额",
"إلغاء إجازة": "请假已取消",
"تأكيد إجازة": "请假已确认",
"تسجيل إجازة": "请假已记录",
"إضافة نوع إجازة": "请假类型已创建",
"تم اعتماد ساعات الوقت الإضافي": "加班已批准",
"تعديل بند راتب": "工资项目已更新",
"تسجيل دفعة راتب": "工资支付已记录",
"اعتماد مسير رواتب": "工资表已批准",
"إغلاق مسير رواتب": "工资表已关闭",
"إنشاء مسير رواتب": "工资表已创建",
"إقرار مراجعة المصادر الثلاثة": "已确认三来源审核",
# 第124条：服务不满六个月不享有年休假（2026年12月9日）。
"لم تكتمل مدة الخدمة المطلوبة قانونًا لاستحقاق الإجازة السنوية": "尚未满足享有年休假所需的法定最低服务期限。",
# 员工档案中的休假法分类：使用前需人工确认该员工的休假额度（2026年12月9日）。
"استحقاق الإجازة لهذا الموظف يحتاج تأكيد يدوي قبل الاستخدام": "该员工的休假额度在使用前需要人工确认。",
# 工资证明的中性标题、护照号一行及其两条拒绝提示（2026年12月9日）。
"بيان الراتب": "薪资证明",
"رقم جواز السفر": "护照号",
"رقم جواز السفر يجب أن يتكون من 5 إلى 20 حرفا أو رقما.": "护照号必须由5至20个字母或数字组成。",
"نوع رقم الهوية غير معروف.": "证件类型无法识别。",
"إعادة فتح مسير رواتب": "工资表已重新打开",
"اعتماد مكافأة": "奖励已批准",
"إلغاء مكافأة": "奖励已取消",
"تسجيل مكافأة": "奖励已记录",
"اعتماد جزاء": "处罚已批准",
"إلغاء جزاء": "处罚已取消",
"تسجيل جزاء": "处罚已记录",
"اعتماد يوم جدول أمن": "安保排班日已批准",
"حساب المسؤول": "管理员账户",
"تقديم سلفة": "预支提交",
"أمر مساعد الذكاء الاصطناعي": "AI助手命令",
"سجل حضور يومي": "每日考勤记录",
"دفعة استيراد حضور": "考勤导入批次",
"مشكلة استيراد حضور": "考勤导入问题",
"شهر حضور": "考勤月份",
"أرشيف نسخة احتياطية": "备份存档",
"عملية نسخ احتياطي": "备份运行",
"فرع": "分店",
"قسم": "部门",
"رصيد إجازات": "休假余额",
"سجل إجازة": "请假记录",
"نوع إجازة": "请假类型",
"بند راتب": "工资项目",
"دفعة راتب": "工资支付",
"جدول أمن": "安保排班",
"إجراء موظف": "员工奖惩",
"إعداد: ........................": "编制：........................",
"مراجعة: ........................": "审核：........................",
"اختر موظفًا حاليًا ونوع إجازة نشطًا.": "请选择在职员工和有效的请假类型。",
"الحقل": "字段",
"السجل المطلوب غير موجود.": "未找到所请求的记录。",
"المسير المطلوب غير موجود.": "未找到所请求的工资批次。",
"النسخة المحددة غير موجودة أو لم يتم التحقق من سلامتها.": "所选备份不存在或尚未通过完整性验证。",
"تعذر إضافة النوع. تأكد من عدم تكرار الكود وإدخال الأسماء.": "无法添加类型。请确认代码不重复且已填写名称。",
"تعذر إغلاق المسير. يجب اعتماده أولًا.": "无法关闭批次。必须先批准。",
"تعذر إلغاء الإجازة. أدخل سببًا واضحًا وتأكد أن السجل غير ملغى بالفعل.": "无法取消休假。请输入明确原因，并确认记录尚未取消。",
"تعذر إلغاء الإجراء. يجب إدخال سبب واضح وألا يكون قد طُبق على الرواتب.": "无法取消该处理。需要明确原因，且尚未应用到工资。",
"تعذر إنشاء مسير الرواتب. يجب اعتماد الحضور للشهر نفسه، ولا يجوز تكرار مسير الشهر.": "无法创建工资批次。必须批准当月考勤，且当月批次不能重复。",
"تعذر اعتماد الإجازة. قد يكون الرصيد غير كافٍ أو أن السجل لم يعد مسودة.": "无法批准休假。余额可能不足，或记录已不再是草稿。",
"تعذر اعتماد الإجراء. تأكد أنه ما زال مسودة.": "无法批准该处理。请确认它仍是草稿。",
"تعذر اعتماد السلفة. تحقق من حالتها، ومن عدد الأقساط للسلفة المقسطة، ومن حد 25% إذا كانت عادية.": "无法批准预支。请检查其状态、分期预支的期数，以及普通预支的25%上限。",
"تعذر اعتماد المسير. تأكد من اعتماد الحضور ووجود موظفين وبنود صحيحة.": "无法批准批次。请确认考勤已批准，且存在有效的员工和条目。",
"تعذر تسجيل إفادة الموظف. يجب اعتماد الإجراء أولًا، وإدخال ملاحظة عند رفض الاطلاع.": "无法记录员工陈述。必须先批准该处理，并在拒绝确认时填写备注。",
"تعذر تسجيل الإجراء. راجع نوعه وتصنيفه والمبلغ وشهر الرواتب والسبب.": "无法记录该处理。请检查类型、分类、金额、工资月份和原因。",
"تعذر تسجيل الدفعة. تحقق من أن المسير مغلق وأن المبلغ لا يتجاوز المتبقي.": "无法记录付款。请确认批次已关闭，且金额不超过剩余金额。",
"تعذر تسجيل السلفة. تحقق من أن تاريخ الطلب بين يوم 15 و22، وأن الموظف نشط، وأن السلفة العادية ضمن حد 25% إذا كانت عادية.": "无法记录预支。请确认申请日期在15日至22日之间，员工为在职状态，普通预支不超过25%上限。",
"تعذر تسجيل حركة الرصيد. راجع الموظف ونوع الإجازة والقيمة والسبب، وتأكد من عدم تكرار الرصيد الافتتاحي.": "无法记录余额变动。请检查员工、请假类型、数值和原因，并确认期初余额不重复。",
"تعذر تعديل بند الراتب. تأكد أن المسير في حالة مسودة أو معاد فتحه وأن الخصومات لا تتجاوز المستحق.": "无法修改工资条目。请确认批次处于草稿或重新打开状态，且扣款不超过应得金额。",
"تعذر تنفيذ العملية. راجع البيانات وحاول مرة أخرى.": "无法完成操作。请检查数据后重试。",
"تعذر حفظ المسار. اختر مجلدًا موجودًا أو قابلًا للإنشاء على قرص خارجي مختلف عن قرص تشغيل النظام.": "无法保存路径。请选择不同于系统盘的外置磁盘上的现有或可创建文件夹。",
"تعذر رفض الطلب. يجب إدخال سبب الرفض وأن تكون الحالة معلقة.": "无法拒绝申请。需要填写拒绝原因，且状态必须为待处理。",
"تعذرت الاستعادة. حاول النظام الرجوع إلى نسخة ما قبل الاستعادة؛ راجع السجل قبل أي محاولة جديدة.": "恢复失败。系统已尝试回滚到恢复前备份；请查看日志后再试。",
"راجع تاريخ البداية والنهاية والسبب.": "请检查开始日期、结束日期和原因。",
"سبب إعادة التعيين": "重新入职原因",
"سبب الأرشفة": "归档原因",
"سبب الرفض": "拒绝原因",
"صفحات مراجعة الحضور": "考勤审核页面",
"عادية": "普通",
"عدد الأيام المحتسبة لا يمكن أن يزيد على عدد الأيام التقويمية في الفترة.": "计费天数不能超过该期间的日历天数。",
"غير مطبق": "未应用",
"فشل إنشاء النسخة الاحتياطية. راجع سجل المحاولات وتأكد من توصيل القرص الخارجي وتوفر أدوات PostgreSQL.": "备份创建失败。请查看运行日志，并确认已连接外置磁盘且PostgreSQL工具可用。",
"تاريخ الصرف الفعلي": "实际发放日期",
"سبب التسجيل المتأخر (مطلوب فقط إذا انتهت مهلة شهر التاريخ)": "延迟登记原因（仅当该日期所在月份已过截止日时需要）",
"يُحدد شهر الخصم بتاريخ الصرف الفعلي. يمكن تسجيل تاريخ شهر ما حتى اليوم الخامس من الشهر التالي (اليوم الخامس نفسه مشمول). بعد ذلك يُسجَّل القسط في الشهر الحالي مع السبب وعبارة بأثر رجعي.": "扣款月份按实际发放日期确定。某月的日期可登记至次月5日（含5日）。之后分期记入当月，并附原因和追溯标记。",
"تم تسجيل الصرف. يُخصم القسط الأول من راتب شهر": "已记录发放。第一期从以下月份的工资中扣除：",
"بأثر رجعي عن شهر": "追溯至月份",
"التواريخ بعد التحريك لشهر الوجهة تتعارض مع إجازة أخرى. السجل محفوظ بتواريخه الأصلية ويحتاج مراجعة.": "移入当前月份后的日期与另一条休假重叠。记录按原日期保留，需要复核。",
"تاريخ الصرف غير صحيح: لا يمكن أن يكون في المستقبل أو قبل تاريخ الطلب.": "发放日期无效：不能晚于今天或早于申请日期。",
"شهر تاريخ الصرف انتهت مهلته، لذلك يلزم كتابة سبب التسجيل المتأخر.": "该发放日期所在月份已过截止日，因此必须填写延迟登记原因。",
"لا يمكن تأكيد الصرف: سيتجاوز مبلغ السلفة الحد الشهري في شهر الخصم الفعلي، أو أن جدول أقساطها استُخدم بالفعل.": "无法确认发放：该预支在实际扣款月份将超出每月上限，或其分期计划已被使用。",
"بدء الخصم": "开始扣款",
"في شهر تاريخ الصرف (الافتراضي)": "在发放日期所在月份（默认）",
"بعد شهر واحد": "推迟1个月",
"بعد شهرين": "推迟2个月",
"تسوية حضور بعد قفل الشهر": "月份关闭后的考勤调整",
"عند اكتشاف خطأ في حضور شهر سبق صرف راتبه، يُسجَّل التصحيح في الشهر الحالي ولا يُعاد فتح الشهر القديم.": "发现已发工资月份的考勤有误时，更正记入当前月份，旧月份不重新打开。",
"شهر الحضور الخاطئ": "考勤有误的月份",
"نوع التسوية": "调整类型",
"أيام احتُسبت حضورًا بالخطأ (خصم)": "误记为出勤的天数（扣款）",
"أيام لم تُحتسب (إضافة)": "漏记的天数（补发）",
"عدد الأيام (يقبل نصف يوم)": "天数（可为半天）",
"المبلغ المقترح (جنيه)": "建议金额（埃及镑）",
"المبلغ المقترح = عدد الأيام × الراتب الأساسي ÷ عدد أيام ذلك الشهر. يمكنك تعديله قبل الحفظ.": "建议金额 = 天数 × 基本工资 ÷ 该月天数。保存前可修改。",
"السبب (مطلوب)": "原因（必填）",
"سيُسجَّل في الشهر الحالي بعبارة «بأثر رجعي عن» الشهر المختار، ويُصرف أو يُخصم مع راتب الشهر الحالي.": "将记入当前月份，并标注“追溯”所选月份，随当月工资发放或扣除。",
"تسجيل التسوية": "记录调整",
"أيام الشهر التي وقع فيها الخطأ": "发生错误的当月日期",
"المبلغ المرتجع (جنيه)": "退款金额（埃及镑）",
"(كل يوم في سطر، والمبلغ المرتجع لكل يوم من مسير ذلك الشهر)": "（每天一行；每日退款金额取自该月工资表）",
"+ إضافة يوم آخر": "+ 添加另一天",
"عدد الأيام:": "天数：",
"— الإجمالي:": "— 合计：",
"يُصرف مع راتب الشهر الحالي، والمبلغ النهائي هو ما خصمه مسير ذلك الشهر فعلًا.": "随当月工资发放；最终金额以该月工资表实际扣减的金额为准。",
"تم تسجيل التسوية كمسودة. اعتمدها من السجل أدناه.": "调整已记为草稿。请在下方列表中批准。",
"تعذر تسجيل التسوية. تأكد من الموظف والشهر وعدد الأيام (أنصاف أيام) والسبب.": "无法记录调整。请检查员工、月份、天数（半天为单位）和原因。",
"تسوية حضور": "考勤调整",
"لا يمكن تسجيل الصرف إلا بعد اعتماد السلفة.": "只有在预支批准后才能记录发放。",
"للاستعادة أدخل كلمة RESTORE وسبب الاستعادة.": "要恢复，请输入RESTORE一词和恢复原因。",
"نوع النسخة الاحتياطية غير صالح.": "备份类型无效。",
"هناك إجازة أخرى لهذا الموظف تتداخل مع هذه الفترة، ولا يمكن تسجيل فترتين متعارضتين.": "该员工已有与此期间重叠的休假，无法登记重叠的休假。",
"· إفادة الموظف:": "· 员工陈述：",
"· سبب الإلغاء:": "· 取消原因：",
"· سبب الرفض:": "· 拒绝原因：",
"اعتمد الشهر بواسطة:": "月份批准人：",
"اكتمل إنشاء النسخة الاحتياطية والتحقق منها. رقم العملية:": "备份已创建并验证。运行编号：",
"السبب:": "原因：",
"محاكاة ماذا لو": "假设模拟",
"محاكاة افتراضية على نسخة مؤقتة من بنود المسير بنفس محرك الحساب. لا يتم حفظ أو تغيير أي بيانات، والنتائج استرشادية فقط.": "使用相同计算引擎对批次条目的临时副本进行假设模拟。不会保存或更改任何数据，结果仅供参考。",
"الطريقة": "方式",
"إضافة مبلغ": "增加金额",
"تعيين قيمة": "设定数值",
"تشغيل المحاكاة": "运行模拟",
"تعذر تشغيل المحاكاة. تحقق من الحقل والطريقة والقيمة.": "无法运行模拟。请检查字段、方式和数值。",
"نتيجة المحاكاة": "模拟结果",
"نتيجة استرشادية — لم يتغير أي بند محفوظ في المسير.": "仅供参考的结果——批次中已保存的条目未做任何更改。",
"القيمة الحالية": "当前值",
"القيمة الافتراضية": "假设值",
"الصافي قبل": "调整前净额",
"الصافي بعد": "调整后净额",
"الفرق": "差额",
"غير ممكن: الخصومات تتجاوز المستحق": "不可行：扣款超过应得",
"غير ممكن: القيمة خارج نطاق أيام الشهر": "不可行：数值超出当月天数范围",
"غير ممكن: القيمة مرفوضة من محرك الرواتب": "不可行：数值被工资计算引擎拒绝",
"غير مكتمل: توجد بنود غير ممكنة": "不完整：存在不可行条目",
"بنود غير ممكنة:": "不可行条目：",

})

# Termination evidence: computed six-month classification (writer default arithmetic)
EN.update({
    'يُحسب تلقائيًا: تاريخ التعيين زائد ستة أشهر ميلادية، ويُقارن بتاريخ نهاية العمل.': 'Computed automatically: the hire date plus six calendar months, compared with the service end date.',
    'حد الستة أشهر:': 'Six-month boundary:',
    'غير مكتمل — تاريخ التعيين أو نهاية العمل غير متاح': 'Incomplete — hire date or service end not available',
    'حد الستة أشهر غير مكتمل — تاريخ التعيين أو نهاية العمل غير متاح': 'Six-month boundary incomplete — hire date or service end not available',
})
ZH.update({
    'يُحسب تلقائيًا: تاريخ التعيين زائد ستة أشهر ميلادية، ويُقارن بتاريخ نهاية العمل.': '自动计算：入职日期加六个日历月，与服务结束日期比较。',
    'حد الستة أشهر:': '六个月界限：',
    'غير مكتمل — تاريخ التعيين أو نهاية العمل غير متاح': '不完整——入职日期或服务结束日期不可用',
    'حد الستة أشهر غير مكتمل — تاريخ التعيين أو نهاية العمل غير متاح': '六个月界限不完整——入职日期或服务结束日期不可用',
})

# Termination annual-leave decision screen (information plus audit record)
EN.update({
    'قرار الإجازة السنوية عند إنهاء الخدمة': 'Annual leave decision at end of service',
    'تسجيل قرار فقط. لا يخصم من الرصيد ولا يرحل مبلغا ولا يغير الرواتب أو نموذج إخلاء الطرف. المبلغ المعروض للعلم فقط.': 'Decision record only. It does not deduct from the balance, post any amount, or change payroll or the clearance form. The amount shown is information only.',
    'هذا القرار يغذي شاشات إخلاء الطرف والمستحقات. سجل التدقيق هو مرجع ما تم تسجيله.': 'This decision feeds the clearance and dues screens. The audit record is the reference for what was recorded.',
    'تم حفظ القرار': 'Decision saved',
    'سجل تدقيق فقط. لم يُخصم أي رصيد ولم يُرحّل أي مبلغ ولم يُرسل إلى المستحقات.': 'Audit record only. No balance was deducted, no amount was posted and nothing was sent to dues.',
    'الرصيد السنوي المتبقي حتى آخر يوم عمل': 'Remaining annual balance through the last work day',
    'الرصيد حتى آخر يوم عمل (حسب قواعد الإجازات)': 'Balance through the last work day (by the leave rules)',
    'الحد الأعلى للأيام المقررة': 'Maximum days that can be decided',
    'للعلم: الرصيد المكتسب قبل الإفراج': 'For information: earned balance before release',
    'للعلم فقط: الرصيد الحالي في السجل (لا يحدد الحد)': 'For information only: current ledger balance (does not set the limit)',
    'الرصيد محسوب من الأرصدة الافتتاحية والاستحقاق والاستخدام المسجل حتى آخر يوم عمل، ويُحتسب منه الرصيد المُفرج عنه فقط بتاريخ تقييم الإفراج المعروض أعلاه. شاشة أدلة إنهاء الخدمة تقيّم الإفراج بتاريخ اليوم، فقد تختلف الأرقام.': 'The balance is computed from the opening balances, entitlement and recorded use through the last work day, and only the released balance as of the release evaluation date shown above counts. The termination evidence page evaluates release as of today, so the numbers can differ.',
    'لا يمكن تسجيل أيام موجبة قبل حل هذه النقاط': 'Positive days cannot be recorded until these points are resolved',
    'القرار': 'Decision',
    'لا شيء': 'None',
    'كل الرصيد المتبقي': 'All remaining balance',
    'عدد أيام محدد': 'A specific number of days',
    'عدد الأيام (عند اختيار عدد محدد)': 'Days (when a specific number is chosen)',
    'بند الراتب للأساس (للعلم)': 'Payroll item for the basis (information)',
    'بدون': 'None',
    'أؤكد أن هذا قراري عند مخالصة إنهاء الخدمة': 'I confirm this is my decision at the end-of-service settlement',
    'حفظ القرار': 'Save decision',
    'معاينة المبلغ حسب بند الراتب': 'Preview the amount by payroll item',
    'معاينة': 'Preview',
    'المبلغ للعلم فقط': 'Amount for information only',
    'غير مكتمل — الأيام غير صالحة أو تتجاوز الرصيد': 'Incomplete — days are invalid or exceed the balance',
    'الأيام المقررة': 'Decided days',
    'المبلغ للعلم (الأساسي فقط، على 30)': 'Amount for information (basic salary only, divided by 30)',
    'غير متاح — اختر بند راتب وأياما موجبة': 'Not available — choose a payroll item and positive days',
    'آخر قرار مسجل': 'Last recorded decision',
    'المبلغ للعلم': 'Amount for information',
    'غير متاح': 'Not available',
    'سجله': 'Recorded by',
})
ZH.update({
    'قرار الإجازة السنوية عند إنهاء الخدمة': '终止服务时的年假决定',
    'تسجيل قرار فقط. لا يخصم من الرصيد ولا يرحل مبلغا ولا يغير الرواتب أو نموذج إخلاء الطرف. المبلغ المعروض للعلم فقط.': '仅记录决定。不扣减余额，不过账任何金额，不更改工资或离职清算表。所示金额仅供参考。',
    'هذا القرار يغذي شاشات إخلاء الطرف والمستحقات. سجل التدقيق هو مرجع ما تم تسجيله.': '此决定会传入离职清算和应付款项页面。审计记录是已记录内容的依据。',
    'تم حفظ القرار': '决定已保存',
    'سجل تدقيق فقط. لم يُخصم أي رصيد ولم يُرحّل أي مبلغ ولم يُرسل إلى المستحقات.': '仅为审计记录。未扣减任何余额，未过账任何金额，也未传入应付款项。',
    'الرصيد السنوي المتبقي حتى آخر يوم عمل': '截至最后工作日的剩余年假余额',
    'الرصيد حتى آخر يوم عمل (حسب قواعد الإجازات)': '截至最后工作日的余额（按年假规则）',
    'الحد الأعلى للأيام المقررة': '可决定的最大天数',
    'للعلم: الرصيد المكتسب قبل الإفراج': '参考：释放前已累计余额',
    'للعلم فقط: الرصيد الحالي في السجل (لا يحدد الحد)': '仅供参考：账本当前余额（不决定上限）',
    'الرصيد محسوب من الأرصدة الافتتاحية والاستحقاق والاستخدام المسجل حتى آخر يوم عمل، ويُحتسب منه الرصيد المُفرج عنه فقط بتاريخ تقييم الإفراج المعروض أعلاه. شاشة أدلة إنهاء الخدمة تقيّم الإفراج بتاريخ اليوم، فقد تختلف الأرقام.': '余额由期初余额、应享天数和截至最后工作日的已记录使用天数计算，仅按上方显示的释放评估日期计入已释放余额。终止服务证据页按今天评估释放，因此数字可能不同。',
    'لا يمكن تسجيل أيام موجبة قبل حل هذه النقاط': '在解决这些问题之前不能记录正天数',
    'القرار': '决定',
    'لا شيء': '无',
    'كل الرصيد المتبقي': '全部剩余余额',
    'عدد أيام محدد': '指定天数',
    'عدد الأيام (عند اختيار عدد محدد)': '天数（选择指定天数时）',
    'بند الراتب للأساس (للعلم)': '工资基数所用工资项（仅供参考）',
    'بدون': '无',
    'أؤكد أن هذا قراري عند مخالصة إنهاء الخدمة': '我确认这是我在终止服务结算时的决定',
    'حفظ القرار': '保存决定',
    'معاينة المبلغ حسب بند الراتب': '按工资项预览金额',
    'معاينة': '预览',
    'المبلغ للعلم فقط': '金额仅供参考',
    'غير مكتمل — الأيام غير صالحة أو تتجاوز الرصيد': '不完整——天数无效或超过余额',
    'الأيام المقررة': '决定天数',
    'المبلغ للعلم (الأساسي فقط، على 30)': '参考金额（仅基本工资，除以30）',
    'غير متاح — اختر بند راتب وأياما موجبة': '不可用——请选择工资项和正天数',
    'آخر قرار مسجل': '最近记录的决定',
    'المبلغ للعلم': '参考金额',
    'غير متاح': '不可用',
    'سجله': '记录人',
})

EN.update({
    'أساس الراتب المختار': 'Selected payroll basis',
    'مكافأة الأداء': 'Performance bonus',
    'توجد قيود بتاريخ إفراج أو بداية إجازة بعد آخر يوم عمل — راجع المصدر': 'Entries exist with a release or leave-start date after the last work day. Review the source',
    'هذا ليس دليلا على استخدام بعد إنهاء الخدمة، ولا يغني عن الرصيد حتى آخر يوم عمل.': 'This is not proof of use after termination, and it does not replace the balance through the last work day.',
})
ZH.update({
    'أساس الراتب المختار': '所选工资基数',
    'حالة المسير': '工资批次状态',
    'مكافأة الأداء': '绩效奖金',
    'توجد قيود بتاريخ إفراج أو بداية إجازة بعد آخر يوم عمل — راجع المصدر': '存在释放日期或休假开始日期晚于最后工作日的记录，请核对来源',
    'هذا ليس دليلا على استخدام بعد إنهاء الخدمة، ولا يغني عن الرصيد حتى آخر يوم عمل.': '这不能证明终止服务后有使用，也不能替代截至最后工作日的余额。',
})

EN.update({
    'تاريخ تقييم الإفراج': 'Release evaluation date',
    'نوع الإجازة السنوية غير مفعل': 'Annual leave type is not active',
    'نوع الإجازة السنوية لا يتتبع الرصيد': 'Annual leave type does not track a balance',
    'فئة السجل الدقيقة للإجازة السنوية غير محسومة': 'Exact ledger category for annual leave is unresolved',
})
ZH.update({
    'تاريخ تقييم الإفراج': '释放评估日期',
    'نوع الإجازة السنوية غير مفعل': '年假类型未启用',
    'نوع الإجازة السنوية لا يتتبع الرصيد': '年假类型不跟踪余额',
    'فئة السجل الدقيقة للإجازة السنوية غير محسومة': '年假的精确账本类别未确定',
})

# Before-six-months leaver: entitlement cancelled, taken annual leave deducted (information only)
EN.update({
    'يُحسب تلقائيًا من تاريخ التعيين حتى آخر يوم عمل مع احتساب اليومين معًا (أول يوم وآخر يوم)، لكل الموظفين.': 'Computed automatically from the hire date to the last work day, counting both the first and the last day, for all employees.',
    'أقل من ستة أشهر (يُحسب يوم التعيين وآخر يوم عمل)': 'Under six months (hire day and last work day both counted)',
    'استحقاق الإجازة ملغى، والإجازة السنوية المأخوذة تُخصم من مستحقات التصفية. لا تُسجل أيام موجبة.': 'The leave entitlement is cancelled and the annual leave already taken is deducted from the clearance dues. No positive days can be recorded.',
    'الإجازة السنوية المأخوذة (تُخصم)': 'Annual leave taken (deducted)',
    'مبلغ الخصم للعلم (الأساسي فقط على 30، بدون أي علاوة)': 'Deduction amount for information (basic salary only, over 30; bonuses excluded)',
    'غير متاح — اختر بند راتب وأياما مأخوذة': 'Not available: choose a payroll item and taken days',
    'يُستخدم في شاشات المستحقات ولا يُرحّل.': 'It is used in the dues screens and is not posted.',
    'ستة أشهر أو أكثر — القرار عند المخالصة': 'Six months or more: decided at settlement',
    'خصم الإجازة السنوية المأخوذة (للعلم، لا يغذي المستحقات)': 'Deduction of annual leave taken (information, does not feed dues)',
})
ZH.update({
    'يُحسب تلقائيًا من تاريخ التعيين حتى آخر يوم عمل مع احتساب اليومين معًا (أول يوم وآخر يوم)، لكل الموظفين.': '根据入职日期至最后工作日自动计算，首日和末日都计入，适用于所有员工。',
    'أقل من ستة أشهر (يُحسب يوم التعيين وآخر يوم عمل)': '少于六个月（入职日和最后工作日都计入）',
    'استحقاق الإجازة ملغى، والإجازة السنوية المأخوذة تُخصم من مستحقات التصفية. لا تُسجل أيام موجبة.': '休假权益取消，已休年假从结算款项中扣减。不能记录正数天数。',
    'الإجازة السنوية المأخوذة (تُخصم)': '已休年假（扣减）',
    'مبلغ الخصم للعلم (الأساسي فقط على 30، بدون أي علاوة)': '扣除金额（仅供参考，仅基本工资除以30，不含任何津贴）',
    'غير متاح — اختر بند راتب وأياما مأخوذة': '不可用：请选择工资项并确认已休天数',
    'يُستخدم في شاشات المستحقات ولا يُرحّل.': '仅供参考：尚未接入结算款项页面（第9项），也不会过账。',
    'ستة أشهر أو أكثر — القرار عند المخالصة': '满六个月或以上：结算时决定',
    'خصم الإجازة السنوية المأخوذة (للعلم، لا يغذي المستحقات)': '已休年假扣减（仅供参考，不接入结算款项）',
})


EN.update({"اكتب الاسم بالعربية، ثم راجع الاسمين المقترحين بالإنجليزية والصينية وعدّلهما قبل الحفظ.":
    "Type the name in Arabic, then review and edit the suggested English and Chinese names before saving."})
ZH.update({"اكتب الاسم بالعربية، ثم راجع الاسمين المقترحين بالإنجليزية والصينية وعدّلهما قبل الحفظ.":
    "请先用阿拉伯语输入名称,然后在保存前检查并修改建议的英文和中文名称。"})

LANGUAGES = {"ar": "العربية", "en": "English", "zh": "中文"}

EN.update({
    'سنة سريان تغيير فئة الـ30 يومًا (2026 أو بعدها؛ اتركها فارغة لتبدأ من 2026)': 'Effective year of the 30-day tier change (2026 or later; leave empty to start in 2026)',
    'تسري من سنة': 'Applies from year',
    'السنوات قبل سنة السريان تبقى كما هي ولا يُعاد حسابها.': 'Years before the effective year stay as they are and are not recalculated.',
})
ZH.update({
    'سنة سريان تغيير فئة الـ30 يومًا (2026 أو بعدها؛ اتركها فارغة لتبدأ من 2026)': '30天档次变更的生效年份（2026年或以后；留空则从2026年开始）',
    'تسري من سنة': '生效年份',
    'السنوات قبل سنة السريان تبقى كما هي ولا يُعاد حسابها.': '生效年份之前的年份保持不变，不会重新计算。',
})

EN.update({
    'فئات الـ30 يومًا مأخوذة من الجدول المحفوظ، وتسري من سنة': 'The 30-day tiers come from the saved schedule, applying from year',
    'لم يتغير: الفئات فقط تأتي من الجدول، وبقية إعدادات السياسة من البند المؤكد عند الافتتاح.': 'Unchanged: only the tier switches come from the schedule; every other policy setting comes from the policy confirmed with the opening.',
    'إعدادات أخرى مختلفة في الجدول ولم تُطبَّق': 'Other settings that differ in the schedule and were not applied',
})
ZH.update({
    'فئات الـ30 يومًا مأخوذة من الجدول المحفوظ، وتسري من سنة': '30天档次取自已保存的计划表，自以下年份起生效',
    'لم يتغير: الفئات فقط تأتي من الجدول، وبقية إعدادات السياسة من البند المؤكد عند الافتتاح.': '不变：只有档次开关取自计划表，其余政策设置沿用开账时确认的政策。',
    'إعدادات أخرى مختلفة في الجدول ولم تُطبَّق': '计划表中不同但未采用的其他设置',
})

# EN/ZH for Arabic sentences that the app already prints; the Arabic is unchanged, only its translation is added
# (these were the leaks left on the friendly error page, the legacy leave import and the
# duplicate-value handler).
EN.update({
    "تعذرت قراءة ملف السجل القديم. راجع الملف والسنة.":
        "The old leave record file could not be read. Check the file and the year.",
    "القيمة المدخلة مستخدمة من قبل.": "The value entered is already in use.",
    "نوع الإجازة غير موجود.": "The leave type was not found.",
    "مفتاح إرسال غير صالح.": "Invalid submission key.",
    "تاريخ إعادة التعيين يجب أن يكون في يوم انتهاء فترة الخدمة السابقة أو بعده.":
        "The rehire date must be on or after the day the previous service period ended.",
})
ZH.update({
    "تعذرت قراءة ملف السجل القديم. راجع الملف والسنة.":
        "无法读取旧的休假记录文件。请检查文件和年份。",
    "القيمة المدخلة مستخدمة من قبل.": "输入的数值已被使用。",
    "نوع الإجازة غير موجود.": "休假类型不存在。",
    "مفتاح إرسال غير صالح.": "提交标识无效。",
    "تاريخ إعادة التعيين يجب أن يكون في يوم انتهاء فترة الخدمة السابقة أو بعده.":
        "重新入职日期必须为上一段服务期的结束日期或之后。",
})

_PREFIX_SOURCES: dict[str, tuple[int, tuple[str, ...]]] = {}


def _prefix_sources(table, language: str) -> tuple[str, ...]:
    """Catalog keys the prefix pass can match, longest first, built once instead of on every string.

    Only keys ending in ":" or an em dash can match (the loop tests that), so the order covers exactly the same
    candidates. The em dash is there for the labels a value follows directly, like «مخصوم بموافقة HR —»: the value is
    the dynamic part and the label before it still has to translate (test_i18n_template_language_purity, 9 Dec 2026).
    The cache is keyed on the catalog size so a catalog that gains keys later is not served a stale order.
    """
    cached = _PREFIX_SOURCES.get(language)
    if cached is None or cached[0] != len(table):
        cached = (len(table), tuple(sorted(
            (k for k in table if k.endswith(":") or k.endswith("—")), key=len, reverse=True)))
        _PREFIX_SOURCES[language] = cached
    return cached[1]


def _translate_value(value: str, language: str) -> str:
    table = EN if language == "en" else ZH if language == "zh" else {}
    if not table or not value:
        return value
    # Keep indentation and spacing exact; translate only authored text, never fuzzy user data.
    leading = value[:len(value) - len(value.lstrip())]
    trailing = value[len(value.rstrip()):]
    core = value.strip()
    if not core:
        return value
    translated = table.get(core)
    if translated is None:
        # Translate a known static label at the start, preserving dynamic suffixes and values.
        for source in _prefix_sources(table, language):
            if core.startswith(source + " "):
                suffix = core[len(source):]
                # A dynamic suffix stays as-is; a known static fallback (e.g.
                # "غير محسوبة" after "الدقائق المقترحة:") is itself translated.
                suffix_translation = table.get(suffix.strip())
                if suffix_translation is not None:
                    suffix = " " + suffix_translation
                translated = table[source] + suffix
                break
    if translated is None:
        return value
    return leading + translated + trailing


_VOID_TAGS = frozenset({"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"})


class _Translator(HTMLParser):
    def __init__(self, language: str):
        super().__init__(convert_charrefs=False)
        self.language = language
        self.parts: list[str] = []
        self.skip_stack: list[str] = []
        self.skip_depth = 0

    def handle_decl(self, decl: str) -> None:
        self.parts.append(f"<!{decl}>")

    def handle_comment(self, data: str) -> None:
        self.parts.append(f"<!--{data}-->")

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        raw = self.get_starttag_text()
        if tag in {"script", "style", "textarea", "pre", "code"} or any(
            name.lower() == "data-no-translate" for name, _ in attrs
        ):
            # Opt-out for user-entered and stored content: it must render
            # byte-identical, never catalog-translated.
            # A void element (br, input...) never gets an end tag, so it must not open a skip block;
            # a nested tag of the same name inside a block is counted so the first close does not end it.
            if tag not in _VOID_TAGS:
                if self.skip_stack and self.skip_stack[-1] == tag:
                    self.skip_depth += 1
                elif not self.skip_stack:
                    self.skip_stack.append(tag)
                    self.skip_depth = 1
        elif self.skip_stack and self.skip_stack[-1] == tag:
            self.skip_depth += 1
        # A sheet whose own language is fixed (Arabic and Chinese on one document) declares its lang and direction:
        # data-fixed-direction keeps them, so the interface language cannot turn an Arabic document left to right
        # (5 Dec 2026 19:10).
        if tag == "html" and not any(name.lower() == "data-fixed-direction" for name, _ in attrs):
            lang = "ar" if self.language == "ar" else "en" if self.language == "en" else "zh-CN"
            direction = "rtl" if self.language == "ar" else "ltr"
            raw = re.sub(r'\blang\s*=\s*("[^"]*"|\'[^\']*\'|[^\s>]+)', f'lang="{lang}"', raw, count=1, flags=re.IGNORECASE)
            raw = re.sub(r'\bdir\s*=\s*("[^"]*"|\'[^\']*\'|[^\s>]+)', f'dir="{direction}"', raw, count=1, flags=re.IGNORECASE)
        # Translate only authored presentation attributes. Never touch value/name/action/href.
        for name, value in attrs:
            if value is None or name.lower() not in {"placeholder", "title", "aria-label", "label", "data-label"}:
                continue
            translated = _translate_value(value, self.language)
            if translated == value:
                continue
            pattern = rf'(\b{re.escape(name)}\s*=\s*)(["\']){re.escape(value)}\2'
            raw = re.sub(pattern, lambda m: m.group(1) + m.group(2) + escape(translated, quote=True) + m.group(2), raw, count=1, flags=re.IGNORECASE)
        self.parts.append(raw)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.parts.append(self.get_starttag_text())

    def handle_endtag(self, tag: str) -> None:
        self.parts.append(f"</{tag}>")
        if self.skip_stack and self.skip_stack[-1] == tag:
            self.skip_depth -= 1
            if self.skip_depth <= 0:
                self.skip_stack.pop()
                self.skip_depth = 0

    def handle_data(self, data: str) -> None:
        self.parts.append(data if self.skip_stack else escape(_translate_value(data, self.language), quote=False))

    def handle_entityref(self, name: str) -> None:
        self.parts.append(f"&{name};")

    def handle_charref(self, name: str) -> None:
        self.parts.append(f"&#{name};")

    def get_html(self) -> str:
        return "".join(self.parts)


def translate_text(value: str, language: str) -> str:
    """Public helper: localize a single authored string (e.g. an error detail)."""
    return _translate_value(value, language)


def translate_html(source: str, language: str) -> str:
    if language == "ar":
        # Still normalize document language and direction for the default locale.
        language = "ar"
    parser = _Translator(language)
    parser.feed(source)
    parser.close()
    return parser.get_html()

# Reports redesign (request screen + result screen)
EN.update({
"التقارير":"Reports","إعداد تقرير جديد":"New Report Setup",
"اختر نوع التقرير والفترة والنطاق، ثم حدّد البيانات المطلوبة بدقة — ما تختاره فقط هو ما يظهر في العرض والتصدير.":"Choose the report type, period and scope, then pick exactly the data you want — only your selection appears in the preview and exports.",
"نوع التقرير والفترة":"Report Type & Period","رواتب":"Payroll","حضور وانصراف":"Attendance","سلف":"Advances","إجازات":"Leave","جزاءات ومكافآت":"Sanctions & Rewards","شامل":"Comprehensive",
"هذا الشهر":"This Month","الشهر الماضي":"Last Month","آخر 3 شهور":"Last 3 Months","فترة مخصصة":"Custom Range",
"من":"From","التاريخان يُستخدمان مع «فترة مخصصة» فقط.":"The two dates apply to the custom range only.",
"نطاق التقرير":"Report Scope","القسم":"Department","الموظف":"Employee","حالة الموظف":"Employee Status",
"النشطون فقط":"Active Only","الكل":"All","المؤرشفون":"Archived",
"فصل المنضمين والمغادرين في المقارنة (مقارنة مثل بمثل للمستمرين فقط)":"Separate joiners and leavers in the comparison (like-for-like for continuing employees only)",
"محتوى التقرير":"Report Content","حدّد البيانات المطلوب ظهورها في التقرير.":"Check the data you want to appear in the report.",
"التقرير الشامل يحتوي كل الأقسام والبيانات في ملف واحد، ولا يتأثر بهذه الاختيارات.":"The comprehensive report includes every section and dataset in one file and ignores these selections.",
"بيانات الموظف":"Employee Data","الرواتب":"Payroll","الحضور":"Attendance","تحديد الكل":"Select All",
"الجنسية (مصري / أجنبي)":"Nationality (Egyptian / Foreign)",
"إثبات الهوية — الرقم القومي للمصري، الباسبور للأجنبي":"ID Proof — National ID for Egyptians, passport for foreigners",
"الأساسي":"Basic",
"السلف المخصومة":"Advances","صافي الراتب":"Net Pay","عدد أيام العمل":"Work Days",
"أيام الحضور":"Present Days","أيام الغياب":"Absent Days","التأخير (بالدقائق)":"Lateness (minutes)","الوقت الإضافي (بالساعات)":"Overtime (hours)",
"عرض التقرير":"View Report","تصدير Excel مباشر":"Export to Excel","تصدير PDF":"Export PDF",
"اختيارات جاهزة":"Saved Selections","لا توجد اختيارات محفوظة بعد.":"No saved selections yet.","اسم الاختيار…":"Selection name…","حفظ الاختيار الحالي":"Save Current Selection","حذف":"Delete","حذف هذا الاختيار؟":"Delete this selection?",
"التقرير قراءة فقط ولا يغيّر أي بيانات داخل النظام. «عرض التقرير» يعرض النتيجة مجمعة حسب القسم مع ملخص ومقارنة بالفترة السابقة، والتصدير يطابق ما اخترته بالضبط. المقارنة مثل بمثل تفصل الموظفين المستمرين عن المنضمين والمغادرين عند تفعيلها.":"Reports are read-only and never change system data. View Report shows the result grouped by department with a summary and a comparison to the previous period; exports match your exact selection. The like-for-like comparison separates continuing employees from joiners and leavers when enabled.",
"تعذر إنشاء التقرير. راجع التاريخين وحاول مرة أخرى.":"Could not build the report. Check the dates and try again.",
"تعذر إنشاء التقرير بسبب خطأ في قاعدة البيانات.":"Could not build the report because of a database error.",
"تعذر حفظ الاختيار. راجع الاسم وحاول مرة أخرى.":"Could not save the selection. Check the name and try again.",
"التقرير الشامل يُصدَّر مباشرة بصيغة Excel أو PDF دون معاينة.":"The comprehensive report exports directly as Excel or PDF without a preview.",
"تم حفظ الاختيار.":"Selection saved.","تم حذف الاختيار.":"Selection deleted.",
})
ZH.update({
"التقارير":"报表","إعداد تقرير جديد":"新建报表设置",
"اختر نوع التقرير والفترة والنطاق، ثم حدّد البيانات المطلوبة بدقة — ما تختاره فقط هو ما يظهر في العرض والتصدير.":"选择报表类型、期间和范围，然后精确勾选需要的数据——预览和导出只显示您选择的内容。",
"نوع التقرير والفترة":"报表类型与期间","رواتب":"工资","حضور وانصراف":"考勤","سلف":"预支","إجازات":"休假","جزاءات ومكافآت":"奖惩","شامل":"综合",
"هذا الشهر":"本月","الشهر الماضي":"上月","آخر 3 شهور":"最近3个月","فترة مخصصة":"自定义期间",
"من":"从","إلى":"至","التاريخان يُستخدمان مع «فترة مخصصة» فقط.":"起止日期仅用于自定义期间。",
"نطاق التقرير":"报表范围","القسم":"部门","الموظف":"员工","حالة الموظف":"员工状态",
"النشطون فقط":"仅在职","الكل":"全部","المؤرشفون":"已归档",
"فصل المنضمين والمغادرين في المقارنة (مقارنة مثل بمثل للمستمرين فقط)":"在对比中区分新入职与离职员工（仅对两期均在岗员工进行同口径对比）",
"محتوى التقرير":"报表内容","حدّد البيانات المطلوب ظهورها في التقرير.":"勾选要在报表中显示的数据。",
"التقرير الشامل يحتوي كل الأقسام والبيانات في ملف واحد، ولا يتأثر بهذه الاختيارات.":"综合报表在一个文件中包含所有栏目和数据，不受这些选择影响。",
"بيانات الموظف":"员工数据","الرواتب":"工资","الحضور":"考勤","تحديد الكل":"全选",
"اسم الموظف":"员工姓名","رقم الموظف":"员工编号","الجنسية (مصري / أجنبي)":"国籍（埃及籍/外籍）",
"إثبات الهوية — الرقم القومي للمصري، الباسبور للأجنبي":"身份证明——埃及籍为国民身份证号，外籍为护照号",
"تاريخ التعيين":"入职日期","الأساسي":"基本工资","البدلات والحوافز":"津贴与奖金","الخصومات والجزاءات":"扣款与罚款",
"السلف المخصومة":"已扣预支款","صافي الراتب":"实发工资","عدد أيام العمل":"工作天数",
"أيام الحضور":"出勤天数","أيام الغياب":"缺勤天数","التأخير (بالدقائق)":"迟到（分钟）","الوقت الإضافي (بالساعات)":"加班（小时）",
"عرض التقرير":"查看报表","تصدير Excel مباشر":"导出到 Excel","تصدير PDF":"导出 PDF",
"اختيارات جاهزة":"已保存方案","لا توجد اختيارات محفوظة بعد.":"暂无已保存的方案。","اسم الاختيار…":"方案名称…","حفظ الاختيار الحالي":"保存当前方案","حذف":"删除","حذف هذا الاختيار؟":"删除此方案？",
"التقرير قراءة فقط ولا يغيّر أي بيانات داخل النظام. «عرض التقرير» يعرض النتيجة مجمعة حسب القسم مع ملخص ومقارنة بالفترة السابقة، والتصدير يطابق ما اخترته بالضبط. المقارنة مثل بمثل تفصل الموظفين المستمرين عن المنضمين والمغادرين عند تفعيلها.":"报表为只读，不会修改系统内任何数据。「查看报表」按部门分组显示结果并附摘要和与上一期间的对比；导出内容与您选择的一致。启用后，同口径对比会将持续在岗员工与新入职、离职员工分开。",
"تعذر إنشاء التقرير. راجع التاريخين وحاول مرة أخرى.":"无法生成报表，请检查日期后重试。",
"تعذر إنشاء التقرير بسبب خطأ في قاعدة البيانات.":"由于数据库错误，无法生成报表。",
"تعذر حفظ الاختيار. راجع الاسم وحاول مرة أخرى.":"无法保存方案，请检查名称后重试。",
"التقرير الشامل يُصدَّر مباشرة بصيغة Excel أو PDF دون معاينة.":"综合报表直接导出为 Excel 或 PDF，不提供预览。",
"تم حفظ الاختيار.":"方案已保存。","تم حذف الاختيار.":"方案已删除。",
})

EN.update({"نوع التقرير": "Report Type", "الفترة": "Period"})
ZH.update({"نوع التقرير": "报表类型", "الفترة": "期间"})

EN.update({
    "تقرير الرواتب": "Payroll Report",
    "تقرير الحضور والانصراف": "Attendance Report",
    "تقرير السلف": "Advances Report",
    "تقرير الإجازات": "Leave Report",
    "تقرير الجزاءات والمكافآت": "Sanctions and Rewards Report",
    "تقرير الرواتب | M.Y. Business Hotel": "Payroll Report | M.Y. Business Hotel",
    "تقرير الحضور والانصراف | M.Y. Business Hotel": "Attendance Report | M.Y. Business Hotel",
    "تقرير السلف | M.Y. Business Hotel": "Advances Report | M.Y. Business Hotel",
    "تقرير الإجازات | M.Y. Business Hotel": "Leave Report | M.Y. Business Hotel",
    "تقرير الجزاءات والمكافآت | M.Y. Business Hotel": "Sanctions and Rewards Report | M.Y. Business Hotel",
    "يناير": "January", "فبراير": "February", "مارس": "March", "أبريل": "April",
    "مايو": "May", "يونيو": "June", "يوليو": "July", "أغسطس": "August",
    "سبتمبر": "September", "أكتوبر": "October", "نوفمبر": "November", "ديسمبر": "December",
    "النشطون": "Active", "الكل": "All", "المؤرشفون": "Archived",
    "موظف محدد": "Selected employee", "قسم محدد": "Selected department",
    "كل الأقسام": "All departments", "بدون قسم": "No department",
    "الفترة:": "Period:", "إعداد:": "Prepared by:", "مراجعة:": "Reviewed by:", "اعتماد:": "Approved by:",
    "تنبيه:": "Note:",
    "تعديل الإعداد": "Edit setup", "طباعة": "Print",
    "التفاصيل مجمعة حسب القسم": "Details grouped by department",
    "الملخص": "Summary", "الإجمالي": "Total", "البند": "Item", "مقابل": "vs",
    "مقارنة بالفترة السابقة": "Comparison with the previous period",
    "لا توجد بيانات كافية للمقارنة في الفترة السابقة.": "Not enough data to compare with the previous period.",
    "لا توجد بيانات مطابقة لهذا الاختيار في الفترة المحددة.": "No data matches this selection in the selected period.",
    "مثل بمثل — المستمرون في الفترتين فقط (": "Like-for-like — continuing employees in both periods only (",
    "كل الموظفين": "All employees", "صافي": "net", "صافيهم السابق": "previous net",
    "منضمون في الفترة الحالية": "Joined in the current period",
    "غير موجودين في الفترة الحالية": "Not present in the current period",
    "ممن لا يظهرون في الفترة الحالية ما زالوا نشطين؛ قد يعني ذلك عدم إصدار مسير الفترة بعد وليس مغادرتهم.": "of those not shown in the current period are still active; this may mean the period payroll has not been issued yet, not that they left.",
    "صافي المستمرين": "Continuing employees net",
    "كيف تم التجميع؟": "How was this calculated?",
    "موظف بدون راتب مسجل في الفترة:": "employees with no payroll recorded in the period:",
    "يوم حضور غير محسوم في الفترة لا يدخل في أيام العمل.": "unreviewed attendance day(s) in the period, not counted as work days.",
    "يوم حضور بانتظار المراجعة؛ أيام الغياب والتأخير تُحسب من مسيرات الرواتب المعتمدة فقط.": "attendance day(s) pending review; absence and lateness are counted from approved payroll runs only.",
    "إجمالي المستحقات": "Total earnings",
    "صافي الرواتب": "Net pay", "الصافي": "Net", "عدد الموظفين": "Employees", "الموظفون": "Employees",
    "أيام الحضور المعتمدة": "Approved attendance days", "أيام غير محسومة": "Unsettled days",
    "إجمالي الأيام": "Total days", "إجمالي المبالغ": "Total amounts",
    "عدد الإجازات": "Leave requests", "عدد الإجراءات": "Staff actions", "عدد الطلبات": "Requests",
    "الفترة الحالية": "Current period", "التغير": "Change", "التغير مثل بمثل": "Like-for-like change",
    "المستحقات": "Earnings",
    "المستمرون في الفترتين": "Continuing in both periods", "عدد المستمرين": "Continuing count",
    "صافي المستمرين — الفترة الحالية": "Continuing net — current period",
    "صافي المستمرين — الفترة السابقة": "Continuing net — previous period",
    "صافي المستمرين — حالية": "Continuing net — current",
    "صافي المستمرين — سابقة": "Continuing net — previous",
    "مقارنة مثل بمثل (المستمرون في الفترتين)": "Like-for-like comparison (continuing in both periods)",
    "منضمون في الفترة الحالية (عدد / صافي)": "Joined in current period (count / net)",
    "غير موجودين في الفترة الحالية (عدد / صافيهم السابق)": "Not in current period (count / previous net)",
    "أساس الاحتساب": "Calculation basis", "الأساسي بعد التناسب": "Basic after proration",
    "بدل حضور": "Attendance allowance", "بدل أداء": "Performance allowance", "بدل إشغال": "Occupancy allowance",
    "الوقت الإضافي": "Overtime", "خصم غياب": "Absence deduction", "خصم تأخير": "Lateness deduction",
    "تأمينات": "Insurance", "ضرائب": "Taxes", "خصم السلفة": "Advance deduction",
    "جزاءات مالية معتمدة": "Approved financial sanctions", "مكافآت مالية معتمدة": "Approved financial rewards",
    "معتمدة": "Approved", "مؤكدة": "Confirmed", "مرفوضة": "Rejected", "معلقة": "Pending",
    "ملغاة": "Cancelled", "مسودة": "Draft", "معتمد": "Approved", "ملغي": "Cancelled",
    "مخصومة": "Deducted", "مصروفة": "Paid", "مصروفة أو مخصومة": "Paid or deducted",
    "مقسطة": "Installment", "شهرية": "Monthly",
    "جزاء": "Sanction", "مكافأة": "Reward", "جزاء مالي": "Financial sanction", "مكافأة مالية": "Financial reward",
    "نوع الإجازة": "Leave type", "شهر الخصم": "Deduction month",
    "التقرير الشامل يُصدَّر مباشرة دون معاينة مفصلة.": "The comprehensive report is exported directly without a detailed preview.",
    "اسم الاختيار مطلوب.": "Preset name is required.",
    "اسم الاختيار طويل جدًا.": "Preset name is too long.",
    "تاريخ النهاية قبل تاريخ البداية.": "End date is before start date.",
})
ZH.update({
    "تقرير الرواتب": "工资报表",
    "تقرير الحضور والانصراف": "考勤报表",
    "تقرير السلف": "预支款报表",
    "تقرير الإجازات": "请假报表",
    "تقرير الجزاءات والمكافآت": "奖惩报表",
    "تقرير الرواتب | M.Y. Business Hotel": "工资报表 | M.Y. Business Hotel",
    "تقرير الحضور والانصراف | M.Y. Business Hotel": "考勤报表 | M.Y. Business Hotel",
    "تقرير السلف | M.Y. Business Hotel": "预支款报表 | M.Y. Business Hotel",
    "تقرير الإجازات | M.Y. Business Hotel": "请假报表 | M.Y. Business Hotel",
    "تقرير الجزاءات والمكافآت | M.Y. Business Hotel": "奖惩报表 | M.Y. Business Hotel",
    "يناير": "一月", "فبراير": "二月", "مارس": "三月", "أبريل": "四月",
    "مايو": "五月", "يونيو": "六月", "يوليو": "七月", "أغسطس": "八月",
    "سبتمبر": "九月", "أكتوبر": "十月", "نوفمبر": "十一月", "ديسمبر": "十二月",
    "النشطون": "在职", "الكل": "全部", "المؤرشفون": "已归档",
    "موظف محدد": "指定员工", "قسم محدد": "指定部门",
    "كل الأقسام": "所有部门", "بدون قسم": "无部门",
    "الفترة:": "期间：", "إعداد:": "编制：", "مراجعة:": "审核：", "اعتماد:": "批准：",
    "تنبيه:": "提示：",
    "تعديل الإعداد": "修改设置", "طباعة": "打印",
    "التفاصيل مجمعة حسب القسم": "明细按部门分组",
    "الملخص": "摘要", "الإجمالي": "总计", "البند": "项目", "مقابل": "对比",
    "مقارنة بالفترة السابقة": "与上一期间比较",
    "لا توجد بيانات كافية للمقارنة في الفترة السابقة.": "上一期间数据不足，无法比较。",
    "لا توجد بيانات مطابقة لهذا الاختيار في الفترة المحددة.": "所选期间内没有符合该选择的数据。",
    "مثل بمثل — المستمرون في الفترتين فقط (": "同口径 — 仅两个期间均在职的员工 (",
    "كل الموظفين": "所有员工", "صافي": "净额", "صافيهم السابق": "前期净额",
    "منضمون في الفترة الحالية": "本期新入职",
    "غير موجودين في الفترة الحالية": "当前期间不在职",
    "ممن لا يظهرون في الفترة الحالية ما زالوا نشطين؛ قد يعني ذلك عدم إصدار مسير الفترة بعد وليس مغادرتهم.": "未出现在当前期间的人仍为在职状态；这可能只是本期工资表尚未发放，而非离职。",
    "صافي المستمرين": "延续员工净额",
    "كيف تم التجميع؟": "这笔金额是如何计算的？",
    "موظف بدون راتب مسجل في الفترة:": "名员工在本期无工资记录：",
    "يوم حضور غير محسوم في الفترة لا يدخل في أيام العمل.": "天考勤未结算，未计入工作日。",
    "يوم حضور بانتظار المراجعة؛ أيام الغياب والتأخير تُحسب من مسيرات الرواتب المعتمدة فقط.": "天考勤待审核；缺勤和迟到仅从已批准的工资表计算。",
    "إجمالي المستحقات": "应发总额",
    "صافي الرواتب": "净工资", "الصافي": "净额", "عدد الموظفين": "员工数", "الموظفون": "员工",
    "أيام الحضور المعتمدة": "已批准出勤天数", "أيام غير محسومة": "未结算天数",
    "أيام الحضور": "出勤天数", "إجمالي الأيام": "总天数", "إجمالي المبالغ": "总金额",
    "عدد الإجازات": "请假次数", "عدد الإجراءات": "措施数量", "عدد الطلبات": "申请数量",
    "الفترة الحالية": "本期", "التغير": "变化", "التغير مثل بمثل": "同口径变化",
    "المستحقات": "应发",
    "المستمرون في الفترتين": "两期延续员工", "عدد المستمرين": "延续人数",
    "صافي المستمرين — الفترة الحالية": "延续员工净额 — 本期",
    "صافي المستمرين — الفترة السابقة": "延续员工净额 — 上期",
    "صافي المستمرين — حالية": "延续净额 — 本期",
    "صافي المستمرين — سابقة": "延续净额 — 上期",
    "مقارنة مثل بمثل (المستمرون في الفترتين)": "同口径比较（两期均在职）",
    "منضمون في الفترة الحالية (عدد / صافي)": "本期入职（人数/净额）",
    "غير موجودين في الفترة الحالية (عدد / صافيهم السابق)": "本期不在（人数/前期净额）",
    "أساس الاحتساب": "计算基数", "الأساسي بعد التناسب": "按比例折算后基本工资",
    "بدل حضور": "出勤津贴", "بدل أداء": "绩效津贴", "بدل إشغال": "入住率津贴",
    "الوقت الإضافي": "加班", "خصم غياب": "缺勤扣款", "خصم تأخير": "迟到扣款",
    "تأمينات": "社保", "ضرائب": "税费", "خصم السلفة": "预支扣款",
    "جزاءات مالية معتمدة": "已批准罚款", "مكافآت مالية معتمدة": "已批准奖励",
    "معتمدة": "已批准", "مؤكدة": "已确认", "مرفوضة": "已拒绝", "معلقة": "待处理",
    "ملغاة": "已取消", "مسودة": "草稿", "معتمد": "已批准", "ملغي": "已取消",
    "مخصومة": "已扣除", "مصروفة": "已发放", "مصروفة أو مخصومة": "已发放或已扣除",
    "مقسطة": "分期", "شهرية": "每月",
    "جزاء": "处罚", "مكافأة": "奖励", "جزاء مالي": "罚款", "مكافأة مالية": "奖金",
    "نوع الإجازة": "请假类型", "شهر الخصم": "扣款月份",
    "التقرير الشامل يُصدَّر مباشرة دون معاينة مفصلة.": "综合报表直接导出，不提供详细预览。",
    "اسم الاختيار مطلوب.": "需要预设名称。",
    "اسم الاختيار طويل جدًا.": "预设名称过长。",
    "تاريخ النهاية قبل تاريخ البداية.": "结束日期早于开始日期。",
})

EN.update({"ج.م": "EGP"})
ZH.update({"ج.م": "埃及镑"})
EN.update({"الرقم القومي / رقم الجواز": "National ID / Passport No."})
ZH.update({"الرقم القومي / رقم الجواز": "身份证/护照号"})

# Wording 62f: a before/after comparison says what changed, not just "before"/"after".
EN.update({"قبل التعديل": "Before", "بعد التعديل": "After"})
ZH.update({"قبل التعديل": "修改前", "بعد التعديل": "修改后"})

EN.update({
    "التقرير": "Report", "المقارنة": "Comparison", "تفصيل الحساب": "Pay Breakdown",
    "تنبيهات": "Warnings", "بيانات الاستخراج": "Extraction Info", "القيمة": "Value",
    "تنبيه": "Note",
    "الفترة السابقة": "Previous period",
    "مقارنة مثل بمثل مع الفترة السابقة": "Like-for-like comparison with the previous period",
    "تفصيل حساب كل موظف": "Per-employee pay breakdown", "كيف تكوّن الصافي": "how the net is composed",
    "استُخرج في:": "extracted at:",
    "منهم ما زالوا نشطين؛ قد يعني غيابهم عدم إصدار مسير الفترة بعد.": "of them are still active; their absence may mean the period payroll has not been issued yet.",
    "الموظف": "Employee", "القسم": "Department", "رقم الموظف": "Employee code", "اسم الموظف": "Employee name",
})
ZH.update({
    "التقرير": "报表", "المقارنة": "比较", "تفصيل الحساب": "工资明细",
    "تنبيهات": "提醒", "بيانات الاستخراج": "提取信息", "القيمة": "值",
    "مراجعة": "审核", "تنبيه": "提示",
    "الفترة السابقة": "上期",
    "مقارنة مثل بمثل مع الفترة السابقة": "与上一期间的同口径比较",
    "تفصيل حساب كل موظف": "员工工资明细", "كيف تكوّن الصافي": "净额构成",
    "استُخرج في:": "提取于：",
    "منهم ما زالوا نشطين؛ قد يعني غيابهم عدم إصدار مسير الفترة بعد.": "其中仍为在职状态；未出现可能只是本期工资表尚未发放。",
    "الموظف": "员工", "القسم": "部门", "رقم الموظف": "员工编号", "اسم الموظف": "员工姓名",
})

# Security batch: login lockout, password page, audit viewer, dashboard alerts, payslip
EN.update({
'تم إيقاف الدخول مؤقتًا بعد كثرة المحاولات غير الصحيحة. حاول مرة أخرى بعد':'Sign-in is temporarily locked after too many incorrect attempts. Try again in',
'دقيقة.':'minutes.',
'تغيير كلمة المرور':'Change Password',
'تغيير كلمة مرور حسابك الشخصي. بعد التغيير تُغلق كل الجلسات الأخرى المفتوحة على الأجهزة.':'Change your personal account password. All other open sessions are signed out after the change.',
'كلمة المرور الحالية غير صحيحة.':'The current password is incorrect.',
'كلمة المرور الجديدة وتأكيدها غير متطابقين.':'The new password and its confirmation do not match.',
'كلمة المرور الجديدة يجب ألا تقل عن 12 حرفًا.':'The new password must be at least 12 characters.',
'كلمة المرور الجديدة يجب أن تختلف عن الحالية.':'The new password must differ from the current one.',
'تم تغيير كلمة المرور بنجاح.':'Password changed successfully.',
'كلمة المرور الحالية':'Current Password',
'كلمة المرور الجديدة':'New Password',
'تأكيد كلمة المرور الجديدة':'Confirm New Password',
'حفظ كلمة المرور الجديدة':'Save New Password',
'كلمة المرور يجب ألا تقل عن 12 حرفًا. احتفظ بها في مكان آمن؛ لا توجد طريقة استعادة من داخل النظام.':'The password must be at least 12 characters. Keep it somewhere safe; there is no recovery from inside the system.',
'سجل المراجعة':'Audit Log',
'كل إجراء مهم في النظام راتبًا من الأحدث للأقدم. السجل غير قابل للتعديل أو الحذف.':'Every important action in the system, newest first. The log cannot be edited or deleted.',
'بحث في الإجراء أو المعرّف':'Search action or ID',
'مثال: رواتب أو MY-0001':'e.g. payroll or MY-0001',
'نوع العنصر':'Entity Type',
'كل الأنواع':'All Types',
'من تاريخ':'From Date',
'إلى تاريخ':'To Date',
'تصفية':'Filter',
'إظهار الكل':'Show All',
'إجمالي الإدخالات:':'Total entries:',
'الوقت':'Time',
'المستخدم':'User',
'العنصر':'Entity',
'المعرّف':'ID',
'التفاصيل':'Details',
'السابق ←':'← Previous',
'→ التالي':'Next →',
'لا توجد إدخالات مطابقة.':'No matching entries.',
'تنبيهات مهمة':'Important Alerts',
'يحتاج انتباهك':'Needs Your Attention',
'لم يتم ضبط موقع النسخ الاحتياطي على قرص خارجي بعد.':'The backup location on an external drive is not set up yet.',
'لا توجد نسخة احتياطية ناجحة بعد.':'There is no successful backup yet.',
'آخر نسخة احتياطية ناجحة منذ':'Last successful backup:',
'أيام.':'days ago.',
'يومًا.':'days ago.',
'فشلت آخر محاولة نسخ احتياطي؛ راجع صفحة النسخ الاحتياطي.':'The last backup attempt failed; check the backup page.',
'موظفون نشطون بدون رقم بصمة:':'Active employees without a fingerprint ID:',
'فتح النسخ الاحتياطي ←':'Open Backup →',
'فتح الموظفين ←':'Open Employees →',
'قسيمة راتب':'Payslip',
'قسيمة الراتب':'Payslip',
'قسيمة PDF':'Payslip PDF',
'تاريخ الصرف:':'Pay Date:',
'كود الموظف':'Employee Code',
'المستحقات':'Earnings',
'الخصومات':'Deductions',
'البند':'Item',
'المبلغ':'Amount',
'قيمة الوقت الإضافي':'Overtime Pay',
'ساعة':'hours',
'مكافآت الإجراءات':'Staff Rewards',
'خصم الغياب':'Absence Deduction',
'يوم':'days',
'خصم الجزاءات':'Sanction Deduction',
'لا توجد خصومات':'No deductions',
'الصافي والصرف':'Net & Payment',
'صافي المستحق':'Net Due',
'المدفوع':'Paid',
'المتبقي':'Remaining',
'حالة الصرف':'Payment Status',
'مكافأة حضور':'Attendance Bonus',
'الضرائب':'Taxes',
'خصومات أخرى':'Other Deductions',
'القسم':'Department',
'توقيع الموظف: ........................':'Employee Signature: ........................',
'اعتماد المدير: ........................':'Manager Approval: ........................',
'تغيير كلمة مرور المسؤول':'Admin password changed',
'قفل الدخول بعد محاولات غير صحيحة':'Login locked after failed attempts',
'اعتماد سلفة':'Advance approved',
'صرف سلفة':'Advance paid',
'رفض سلفة':'Advance rejected',
'طلب سلفة':'Advance request',
'قبول تقديم سلفة':'Advance submission accepted',
'اعتماد أمر مساعد الذكاء الاصطناعي':'AI command approved',
'تنفيذ أمر مساعد الذكاء الاصطناعي':'AI command executed',
'انتهاء صلاحية أمر مساعد الذكاء الاصطناعي':'AI command expired',
'فشل أمر مساعد الذكاء الاصطناعي':'AI command failed',
'إبطال أمر مساعد الذكاء الاصطناعي':'AI command invalidated',
'اقتراح أمر مساعد الذكاء الاصطناعي':'AI command proposed',
'رفض أمر مساعد الذكاء الاصطناعي':'AI command rejected',
'حذف مسودة إجازة من مساعد الذكاء الاصطناعي':'AI draft leave deleted',
'تسجيل إجازة بواسطة مساعد الذكاء الاصطناعي':'Leave recorded by AI assistant',
'اعتماد يوم حضور':'Attendance day approved',
'اقتراح يوم حضور':'Attendance day proposed',
'استبدال دفعة استيراد حضور':'Attendance import batch replaced',
'إنشاء استيراد حضور':'Attendance import created',
'حل موظف غير معروف في الاستيراد':'Unknown import employee resolved',
'إدخال حضور يدوي':'Manual attendance entry',
'اعتماد شهر حضور':'Attendance month approved',
'إنشاء مطابقة حضور شهرية':'Monthly attendance reconciliation created',
'التراجع عن استعادة نسخة':'Backup restore rolled back',
'استعادة نسخة احتياطية':'Backup restored',
'إضافة فرع':'Branch created',
'تعديل فرع':'Branch updated',
'إضافة قسم':'Department created',
'تعديل قسم':'Department updated',
'تسجيل إقرار موظف بإجراء':'Employee action acknowledgement recorded',
'أرشفة موظف':'Employee archived',
'أرشفة موظف بواسطة مساعد الذكاء الاصطناعي':'Employee archived by AI assistant',
'إضافة موظف':'Employee created',
'إضافة موظف بواسطة مساعد الذكاء الاصطناعي':'Employee created by AI assistant',
'طلب تصحيح بيانات موظف':'Employee data change requested',
'إعادة توظيف موظف':'Employee rehired',
'إعادة توظيف موظف بواسطة مساعد الذكاء الاصطناعي':'Employee rehired by AI assistant',
'نقل موظف':'Employee transferred',
'نقل موظف بواسطة مساعد الذكاء الاصطناعي':'Employee transferred by AI assistant',
'تعديل بيانات موظف':'Employee updated',
'تعديل موظف بواسطة مساعد الذكاء الاصطناعي':'Employee updated by AI assistant',
'رصيد إجازات افتتاحي':'Opening leave balance',
'تسوية رصيد إجازات':'Leave balance adjustment',
'خصم استخدام إجازة من الرصيد':'Leave use deducted from balance',
'رد خصم إجازة للرصيد':'Leave deduction reversed to balance',
'إلغاء إجازة':'Leave cancelled',
'تأكيد إجازة':'Leave confirmed',
'تسجيل إجازة':'Leave recorded',
'إضافة نوع إجازة':'Leave type created',
'تم اعتماد ساعات الوقت الإضافي':'Overtime approved',
'تعديل بند راتب':'Payroll item updated',
'تسجيل دفعة راتب':'Payroll payment recorded',
'اعتماد مسير رواتب':'Payroll run approved',
'إغلاق مسير رواتب':'Payroll run closed',
'إنشاء مسير رواتب':'Payroll run created',
'إقرار مراجعة المصادر الثلاثة':'Three-source review acknowledged',
'إعادة فتح مسير رواتب':'Payroll run reopened',
'اعتماد مكافأة':'Reward approved',
'إلغاء مكافأة':'Reward cancelled',
'تسجيل مكافأة':'Reward recorded',
'اعتماد جزاء':'Sanction approved',
'إلغاء جزاء':'Sanction cancelled',
'تسجيل جزاء':'Sanction recorded',
'اعتماد يوم جدول أمن':'Security roster day approved',
'حساب المسؤول':'Admin account',
'تقديم سلفة':'Advance submission',
'أمر مساعد الذكاء الاصطناعي':'AI command',
'سجل حضور يومي':'Daily attendance record',
'دفعة استيراد حضور':'Attendance import batch',
'مشكلة استيراد حضور':'Attendance import issue',
'شهر حضور':'Attendance month',
'أرشيف نسخة احتياطية':'Backup archive',
'عملية نسخ احتياطي':'Backup run',
'فرع':'Branch',
'قسم':'Department',
'موظف':'Employee',
'طلب تصحيح بيانات':'Data change request',
'رصيد إجازات':'Leave balance',
'سجل إجازة':'Leave record',
'نوع إجازة':'Leave type',
'بند راتب':'Payroll item',
'دفعة راتب':'Payroll payment',
'مسير رواتب':'Payroll run',
'جدول أمن':'Security roster',
'إجراء موظف':'Staff action',
})
ZH.update({
'تم إيقاف الدخول مؤقتًا بعد كثرة المحاولات غير الصحيحة. حاول مرة أخرى بعد':'登录尝试次数过多，已暂时锁定。请等待',
'دقيقة.':'分钟后再试。',
'تغيير كلمة المرور':'修改密码',
'تغيير كلمة مرور حسابك الشخصي. بعد التغيير تُغلق كل الجلسات الأخرى المفتوحة على الأجهزة.':'修改您的个人账户密码。修改后，其他设备上所有已登录的会话都将退出。',
'كلمة المرور الحالية غير صحيحة.':'当前密码不正确。',
'كلمة المرور الجديدة وتأكيدها غير متطابقين.':'新密码与确认密码不一致。',
'كلمة المرور الجديدة يجب ألا تقل عن 12 حرفًا.':'新密码不得少于12个字符。',
'كلمة المرور الجديدة يجب أن تختلف عن الحالية.':'新密码必须与当前密码不同。',
'تم تغيير كلمة المرور بنجاح.':'密码修改成功。',
'كلمة المرور الحالية':'当前密码',
'كلمة المرور الجديدة':'新密码',
'تأكيد كلمة المرور الجديدة':'确认新密码',
'حفظ كلمة المرور الجديدة':'保存新密码',
'كلمة المرور يجب ألا تقل عن 12 حرفًا. احتفظ بها في مكان آمن؛ لا توجد طريقة استعادة من داخل النظام.':'密码不得少于12个字符。请妥善保管；系统内没有找回功能。',
'سجل المراجعة':'审计日志',
'كل إجراء مهم في النظام راتبًا من الأحدث للأقدم. السجل غير قابل للتعديل أو الحذف.':'系统中所有重要操作，按最新到最早排列。日志不可修改或删除。',
'بحث في الإجراء أو المعرّف':'搜索操作或编号',
'مثال: رواتب أو MY-0001':'例如：工资或 MY-0001',
'نوع العنصر':'对象类型',
'كل الأنواع':'所有类型',
'من تاريخ':'开始日期',
'إلى تاريخ':'结束日期',
'تصفية':'筛选',
'إظهار الكل':'显示全部',
'إجمالي الإدخالات:':'总记录数：',
'الوقت':'时间',
'المستخدم':'用户',
'العنصر':'对象',
'المعرّف':'编号',
'التفاصيل':'详情',
'السابق ←':'← 上一页',
'→ التالي':'下一页 →',
'لا توجد إدخالات مطابقة.':'没有匹配的记录。',
'تنبيهات مهمة':'重要提醒',
'يحتاج انتباهك':'需要您关注',
'لم يتم ضبط موقع النسخ الاحتياطي على قرص خارجي بعد.':'尚未设置外部驱动器上的备份位置。',
'لا توجد نسخة احتياطية ناجحة بعد.':'还没有成功的备份。',
'آخر نسخة احتياطية ناجحة منذ':'上次成功备份：',
'أيام.':'天前。',
'يومًا.':'天前。',
'فشلت آخر محاولة نسخ احتياطي؛ راجع صفحة النسخ الاحتياطي.':'上次备份尝试失败；请查看备份页面。',
'موظفون نشطون بدون رقم بصمة:':'没有指纹编号的在职员工：',
'فتح النسخ الاحتياطي ←':'打开备份 →',
'فتح الموظفين ←':'打开员工 →',
'قسيمة راتب':'工资条',
'قسيمة الراتب':'工资条',
'قسيمة PDF':'工资条 PDF',
'تاريخ الصرف:':'发薪日期：',
'كود الموظف':'员工编号',
'المستحقات':'应发',
'الخصومات':'扣款',
'البند':'项目',
'المبلغ':'金额',
'قيمة الوقت الإضافي':'加班费',
'ساعة':'小时',
'مكافآت الإجراءات':'员工奖励',
'خصم الغياب':'缺勤扣款',
'يوم':'天',
'خصم السلف':'预支扣款',
'خصم الجزاءات':'处罚扣款',
'لا توجد خصومات':'无扣款',
'الصافي والصرف':'净额与支付',
'صافي المستحق':'应付净额',
'المدفوع':'已支付',
'المتبقي':'剩余',
'حالة الصرف':'支付状态',
'مكافأة حضور':'全勤奖',
'الضرائب':'税款',
'خصومات أخرى':'其他扣款',
'القسم':'部门',
'توقيع الموظف: ........................':'员工签名：........................',
'اعتماد المدير: ........................':'经理批准：........................',
'تغيير كلمة مرور المسؤول':'修改管理员密码',
'قفل الدخول بعد محاولات غير صحيحة':'多次失败后登录锁定',
'اعتماد سلفة':'预支已批准',
'صرف سلفة':'预支已支付',
'رفض سلفة':'预支已拒绝',
'طلب سلفة':'预支申请',
'قبول تقديم سلفة':'预支提交已受理',
'اعتماد أمر مساعد الذكاء الاصطناعي':'AI助手命令已批准',
'تنفيذ أمر مساعد الذكاء الاصطناعي':'AI助手命令已执行',
'انتهاء صلاحية أمر مساعد الذكاء الاصطناعي':'AI助手命令已过期',
'فشل أمر مساعد الذكاء الاصطناعي':'AI助手命令失败',
'إبطال أمر مساعد الذكاء الاصطناعي':'AI助手命令已作废',
'اقتراح أمر مساعد الذكاء الاصطناعي':'AI助手命令已提议',
'رفض أمر مساعد الذكاء الاصطناعي':'AI助手命令已拒绝',
'حذف مسودة إجازة من مساعد الذكاء الاصطناعي':'AI助手请假草稿已删除',
'تسجيل إجازة بواسطة مساعد الذكاء الاصطناعي':'AI助手记录请假',
'اعتماد يوم حضور':'考勤日已批准',
'اقتراح يوم حضور':'考勤日已提议',
'استبدال دفعة استيراد حضور':'考勤导入批次已替换',
'إنشاء استيراد حضور':'考勤导入已创建',
'حل موظف غير معروف في الاستيراد':'导入中未知员工已处理',
'إدخال حضور يدوي':'手动录入考勤',
'اعتماد شهر حضور':'考勤月份已批准',
'إنشاء مطابقة حضور شهرية':'月度考勤核对已创建',
'التراجع عن استعادة نسخة':'备份恢复已回滚',
'استعادة نسخة احتياطية':'备份已恢复',
'إضافة فرع':'分店已创建',
'تعديل فرع':'分店已更新',
'إضافة قسم':'部门已创建',
'تعديل قسم':'部门已更新',
'تسجيل إقرار موظف بإجراء':'员工确认记录已登记',
'أرشفة موظف':'员工已归档',
'أرشفة موظف بواسطة مساعد الذكاء الاصطناعي':'AI助手归档员工',
'إضافة موظف':'员工已创建',
'إضافة موظف بواسطة مساعد الذكاء الاصطناعي':'AI助手创建员工',
'طلب تصحيح بيانات موظف':'员工资料更正申请',
'إعادة توظيف موظف':'员工已重新入职',
'إعادة توظيف موظف بواسطة مساعد الذكاء الاصطناعي':'AI助手重新入职员工',
'نقل موظف':'员工已调动',
'نقل موظف بواسطة مساعد الذكاء الاصطناعي':'AI助手调动员工',
'تعديل بيانات موظف':'员工资料已更新',
'تعديل موظف بواسطة مساعد الذكاء الاصطناعي':'AI助手更新员工',
'رصيد إجازات افتتاحي':'期初休假余额',
'تسوية رصيد إجازات':'休假余额调整',
'خصم استخدام إجازة من الرصيد':'休假使用已从余额扣减',
'رد خصم إجازة للرصيد':'休假扣减已返还余额',
'إلغاء إجازة':'请假已取消',
'تأكيد إجازة':'请假已确认',
'تسجيل إجازة':'请假已记录',
'إضافة نوع إجازة':'请假类型已创建',
'تم اعتماد ساعات الوقت الإضافي':'加班已批准',
'تعديل بند راتب':'工资项目已更新',
'تسجيل دفعة راتب':'工资支付已记录',
'اعتماد مسير رواتب':'工资表已批准',
'إغلاق مسير رواتب':'工资表已关闭',
'إنشاء مسير رواتب':'工资表已创建',
'إقرار مراجعة المصادر الثلاثة':'已确认三来源审核',
'إعادة فتح مسير رواتب':'工资表已重新打开',
'اعتماد مكافأة':'奖励已批准',
'إلغاء مكافأة':'奖励已取消',
'تسجيل مكافأة':'奖励已记录',
'اعتماد جزاء':'处罚已批准',
'إلغاء جزاء':'处罚已取消',
'تسجيل جزاء':'处罚已记录',
'اعتماد يوم جدول أمن':'安保排班日已批准',
'حساب المسؤول':'管理员账户',
'تقديم سلفة':'预支提交',
'أمر مساعد الذكاء الاصطناعي':'AI助手命令',
'سجل حضور يومي':'每日考勤记录',
'دفعة استيراد حضور':'考勤导入批次',
'مشكلة استيراد حضور':'考勤导入问题',
'شهر حضور':'考勤月份',
'أرشيف نسخة احتياطية':'备份存档',
'عملية نسخ احتياطي':'备份运行',
'فرع':'分店',
'قسم':'部门',
'موظف':'员工',
'طلب تصحيح بيانات':'资料更正申请',
'رصيد إجازات':'休假余额',
'سجل إجازة':'请假记录',
'نوع إجازة':'请假类型',
'بند راتب':'工资项目',
'دفعة راتب':'工资支付',

'جدول أمن':'安保排班',
'إجراء موظف':'员工奖惩',
})


# Language-isolation stage: status labels, field labels, subtitles, switcher, span fragments
EN.update({
"مطبق":"Applied",
"ملغى":"Cancelled",
"مغلق":"Closed",
"مؤكد":"Confirmed",
"مرفوض":"Rejected",
"مخصوم":"Deducted",
"فاشلة":"Failed",
"مستوردة":"Imported",
"تحتاج مراجعة":"Needs review",
"مفتوح":"Open",
"مدفوع":"Paid",
"مقروءة":"Parsed",
"مدفوع جزئيًا":"Partially paid",
"معلق":"Pending",
"معاد فتحه":"Reopened",
"مجدول":"Scheduled",
"ناجحة":"Successful",
"رصيد افتتاحي":"Opening balance",
"استهلاك إجازة":"Leave usage",
"استرجاع إجازة":"Leave reversal",

"الاسم الكامل":"Full name",
"الهاتف":"Phone",
"النسخ الاحتياطي والاستعادة · مسؤول الموارد البشرية فقط":"Backup & recovery · HR administrator only",
"HR والحسابات":"HR and Finance only",
"سلف الرواتب ·":"Salary advances ·",
"إدارة الرواتب ·":"Payroll management ·",
"الجزاءات والمكافآت ·":"Sanctions & rewards ·",
"مدير المالية — نفس صلاحيات مسؤول الموارد البشرية، ولا يدير الحسابات":"Finance manager — same permissions as the HR administrator; does not manage accounts",
"الوظيفة":"Position",
"الإنجليزية":"English",
"الصينية":"Chinese",
"اللغة":"Language",
"مساعد الذكاء الاصطناعي المحلي":"Local AI assistant",
"مساعد الذكاء الاصطناعي للموارد البشرية":"HR AI assistant",
"موعد الصرف المخطط:":"Scheduled pay date:",
"تم اعتماد الوقت الإضافي بواسطة":"Overtime approved by",
"في":"at",
"إلى":"to",
"حالة الشهر:":"Month status:",
"سجلات الأيام:":"Day records:",
"ورقة":"Sheet",
"صف":"Row",
"دفعة الاستيراد رقم":"Import batch #",
"الملاحظات غير المحسومة:":"Unresolved issues:",
"المشكلة رقم":"Issue #",
"تم الحل: الموظف رقم":"Resolved: employee #",
"بواسطة":"by",
"تاريخ العمل:":"Work date:",
"تقرير البرنامج:":"Program report:",
"دخول":"In",
"خروج":"Out",
"أول حركة":"First event",
"آخر حركة":"Last event",
"الإدخال اليدوي:":"Manual entry:",
"الإدخال اليدوي،":"Manual entry,",
"سبب الإدخال:":"Entry reason:",
"أدخله:":"Entered by:",
"وقت التسجيل:":"Recorded at:",
"طلب #":"Request #",
"الموظف #":"Employee #",
"قرار المراجعة:":"Review decision:",
"ج":"EGP",
"سجلًا":"records",
"صفحات السجل":"Record pages",
"سجلًا معلقًا":"pending records",
})
ZH.update({

"مطبق":"已应用",
"ملغى":"已取消",
"مغلق":"已关闭",
"مؤكد":"已确认",
"مرفوض":"已拒绝",
"مخصوم":"已扣除",
"فاشلة":"失败",
"مستوردة":"已导入",
"تحتاج مراجعة":"待审核",
"مفتوح":"未结",
"مدفوع":"已支付",
"مقروءة":"已解析",
"معلق":"待处理",
"معاد فتحه":"已重新打开",
"مجدول":"已排期",
"ناجحة":"成功",
"استهلاك إجازة":"休假使用",
"استرجاع إجازة":"请假冲销",
"الاسم الكامل":"姓名",
"الرقم القومي":"国民身份证号",
"الهاتف":"电话",
"النسخ الاحتياطي والاستعادة · مسؤول الموارد البشرية فقط":"备份与恢复 · 仅限人力资源管理员",
"HR والحسابات":"仅限人力资源和财务",
"سلف الرواتب ·":"预支工资 ·",
"إدارة الرواتب ·":"工资管理 ·",
"الجزاءات والمكافآت ·":"奖惩管理 ·",
"مدير المالية — نفس صلاحيات مسؤول الموارد البشرية، ولا يدير الحسابات":"财务经理 — 与人力资源管理员相同的权限，不管理账户",
"الوظيفة":"职位",
"الإنجليزية":"英语",
"الصينية":"中文",
"اللغة":"语言",
"مساعد الذكاء الاصطناعي المحلي":"本地AI助手",
"مساعد الذكاء الاصطناعي للموارد البشرية":"人力资源AI助手",
"مسير رواتب":"工资批次",
"تم اعتماد الوقت الإضافي بواسطة":"加班批准人",
"سجلات الأيام:":"日记录：",
"المعتمد:":"已批准：",
"المعلّق:":"待处理：",
"ورقة":"工作表",
"صف":"行",
"دفعة الاستيراد رقم":"导入批次号",
"تم الحل: الموظف رقم":"已解决：员工编号",
"صفحة":"页",
"تاريخ العمل:":"工作日期：",
"دخول":"上班",
"خروج":"下班",
"البصمة:":"指纹打卡：",
"أول حركة":"首次记录",
"آخر حركة":"末次记录",
"الإدخال اليدوي:":"手动录入：",
"الإدخال اليدوي،":"手动录入，",
"طلب #":"申请编号",
"الموظف #":"员工编号",
"قرار المراجعة:":"审核决定：",
"ج":"埃及镑",
"سجلًا":"条记录",
"صفحات السجل":"记录分页",
"سجلًا معلقًا":"条待处理记录",
})


# Language-isolation stage: colon-prefixed labels
EN.update({
"تحتاج مراجعة أو استكمال:":"Need review or completion:",
"جاهزة لمراجعة الموارد البشرية:":"Ready for HR review:",
"رقم الدفعة:":"Batch #:",
"عدد أحداث الدخول/الخروج المستخرجة:":"Extracted in/out events:",
"عدد الملاحظات التي تحتاج مراجعة:":"Issues needing review:",
"مساعد الموارد البشرية —":"HR assistant —",
"مشكلات استيراد البرنامج:":"Program import issues:",
"مشكلات استيراد البصمة:":"Fingerprint import issues:",
"ملاحظات الاستيراد في الملفين:":"Import issues in both files:",
"وقت الاستخراج:":"Generated at:",
})
ZH.update({
"جاهزة لمراجعة الموارد البشرية:":"待人力资源审核：",
"رقم الدفعة:":"批次号：",
"عدد أحداث الدخول/الخروج المستخرجة:":"提取的上下班打卡记录数：",
"مساعد الموارد البشرية —":"人力资源助手——",
"مشكلات استيراد البرنامج:":"系统导入问题：",
"مشكلات استيراد البصمة:":"指纹导入问题：",
"ملاحظات الاستيراد في الملفين:":"两个文件的导入问题：",
"وقت الاستخراج:":"生成时间：",
})


# Language-isolation stage: punctuation + default title
EN.update({
"،":",",
})
ZH.update({
"،":"，",
})


# Language-isolation stage: ZH parity for standalone labels
ZH.update({
"أيام موظفين بلا سجل مطابقة:":"无匹配记录的员工天数：",
"إضافة":"添加",
"اختر":"选择",
"اختياري":"可选",
"ارفع ملف .xlsx يحتوي على التاريخ وأسماء موظفي الأمن الثلاثة. اكتب وقت بداية الوردية أو OFF. المعاينة لا تحفظ أي ورديات.":"上传包含日期和三名保安姓名的 .xlsx 文件。填写班次开始时间或 OFF。预览不会保存任何班次。",
"الاسم":"姓名",
"الحالة:":"状态：",
"الراتب":"工资",
"العدد":"数量",
"المدة:":"时长：",
"الملف غير مكتمل":"文件不完整",
"تأكيد":"确认",
"تحديث":"更新",
"تحميل":"下载",
"تعذر تنفيذ العملية":"无法执行该操作",
"تعذر تنفيذ العملية.":"无法执行该操作。",
"لا يمكن اعتماد الرواتب قبل انتهاء الشهر. يبدأ الاعتماد من اليوم الأول من الشهر التالي.":"月份结束前不能批准工资。下月1日起可批准。",
"تم":"完成",
"تم الحفظ":"已保存",
"حفظ":"保存",
"فشل":"失败",
"لا توجد بيانات":"暂无数据",
"لا توجد سجلات":"暂无记录",
"مطلوب":"必填",
})


# Language-isolation stage: HTTP error detail localization
EN.update({
"Unsupported language":"Unsupported language",
"اسم الفرع مستخدم داخل هذا القسم.":"Branch name is already used in this department.",
"اسم الفرع مطلوب.":"Branch name is required.",
"اسم القسم مستخدم بالفعل.":"Department name is already in use.",
"اسم القسم مطلوب.":"Department name is required.",
"اسم الموظف والمسمى الوظيفي مطلوبان.":"Employee name and job title are required.",
"الاسم والمسمى وسبب التعديل حقول مطلوبة.":"Name, title and edit reason are required fields.",
"الجنسية يجب أن تكون مصري أو أجنبي.":"Nationality must be Egyptian or foreign.",
"الرقم القومي مستخدم لموظف آخر.":"National ID is already used by another employee.",
"الرقم القومي يجب أن يكون 14 رقمًا بتركيب صحيح: رقم القرن ثم تاريخ ميلاد صحيح ثم كود محافظة معروف.":"National ID must be 14 digits in a valid structure: century digit, then a valid birth date, then a known governorate code.",
"الجنسية يجب أن تكون egyptian أو foreign.":"Nationality must be egyptian or foreign.",
"الموظف الأجنبي يحتاج رقم جواز السفر.":"A foreign employee needs a passport number.",
"الصورة يجب أن تكون JPG أو PNG أو WEBP.":"Image must be JPG, PNG or WEBP.",
"الفرع الجديد غير تابع للقسم المختار أو غير متاح.":"The new branch does not belong to the selected department or is unavailable.",
"الفرع المحدد غير تابع للقسم المختار أو غير متاح.":"The selected branch does not belong to the selected department or is unavailable.",
"الفرع غير موجود.":"Branch not found.",
"القسم الجديد غير متاح.":"The new department is unavailable.",
"القسم المحدد غير متاح.":"The selected department is unavailable.",
"القسم غير موجود.":"Department not found.",
"القيمة المطلوبة وسبب الطلب مطلوبان.":"Amount and request reason are required.",
"الملف الأصلي لهذه الدفعة لم يُحفظ في النسخة القديمة من النظام.":"The original file for this batch was not saved by the old system version.",
"الملف فارغ.":"The file is empty.",
"يوجد تاريخ مكتوب بصيغة شهر/يوم (مثل 04/13/2026). التواريخ في الملف يجب أن تكون يوم/شهر/سنة. صحّح الملف وارفعه من جديد، ولم يُحفظ شيء.":"The file has a text date written month/day (for example 04/13/2026). Dates in the file must be day/month/year. Fix the file and upload it again. Nothing was saved.",
"الموظف المرتبط بالطلب غير موجود.":"The employee linked to the request was not found.",
"الموظف غير موجود.":"Employee not found.",
"الموظف ليس على رأس العمل.":"The employee is not currently employed.",
"الموظف موجود بالفعل في القسم والفرع المحددين.":"The employee is already in the selected department and branch.",
"انتهت صلاحية النموذج أو رمز الحماية غير صحيح. أعد تحميل الصفحة.":"The form expired or the security token is invalid. Reload the page.",
"انتهت صلاحية معاينة الملف. ارفع الملف مرة أخرى.":"The file preview expired. Upload the file again.",
"انقل الموظفين النشطين إلى قسم آخر قبل إيقاف هذا القسم.":"Move active employees to another department before disabling this one.",
"انقل الموظفين النشطين من هذا الفرع قبل إيقافه.":"Move active employees out of this branch before disabling it.",
"بيانات الراتب أو ساعات العمل غير صحيحة.":"Salary or working-hours data is invalid.",
"تاريخ إعادة التعيين يجب أن يكون بعد انتهاء فترة الخدمة السابقة.":"Rehire date must be after the previous service period ended.",
"تاريخ النقل لا يمكن أن يسبق تاريخ تعيين الموظف.":"Transfer date cannot be before the employee's hire date.",
"تاريخ سريان التعديل لا يمكن أن يسبق تاريخ تعيين الموظف.":"Effective date cannot be before the employee's hire date.",
"تاريخ سريان التعديل مطلوب.":"An effective date is required.",
"تاريخ سريان التعديل مطلوب عند الموافقة.":"An effective date is required when approving the edit.",
"تاريخ سريان تعديل بيانات الموظف لا يمكن أن يكون في المستقبل.":"The effective date of an employee data edit cannot be in the future.",
"تاريخ سريان نقل الموظف لا يمكن أن يكون في المستقبل.":"The effective date of an employee transfer cannot be in the future.",
"تاريخ آخر يوم عمل لا يمكن أن يكون في المستقبل.":"The last working day cannot be in the future.",
"غير مكتمل":"Incomplete",
"سبب تجاوز زيادة الحضور":"Reason for exceeding recorded attendance increase",
"مثال: اشتغل يوم 12 فبراير 8 ساعات زيادة بموافقة المدير، والساعات مسجلة شهريًا.":"Example: on 12 February the employee worked 8 extra hours with the manager's approval, and the hours are recorded monthly.",
"ساعات الأوفرتايم الشهري أكبر من زيادة الحضور المسجلة للشهر. سجّل الساعات يوم بيوم من شاشة مراجعة الأيام، أو اكتب سببًا مكتوبًا للموافقة على الشهر.":"Monthly overtime hours are more than the recorded attendance increase for the month. Record the hours day by day on the day review screen, or write a reason to approve the month.",
"افتح الشهر تاني وعدّل الساعات الشهرية أو سجّل سبب مكتوب، وبعدين ادفع.":"Reopen the month and adjust the monthly hours, or write a reason, then pay.",
"تعذّر تسجيل أرقام المراجعة":"The reviewed figures could not be recorded",
"تعذّر طباعة كشف الرواتب":"The payroll register could not be printed",
"تعذر إغلاق المسير. خصم السلفة محتاج تسوية قبل القفل.":"The payroll run could not be closed. The advance deduction needs a settlement before closing.",
"آخر يوم عمل":"Last working day",
"تعذر حفظ البدلات. راجع المبالغ وحالة المسير ثم أعد المحاولة.":"The allowances could not be saved. Check the amounts and the run status, then try again.",
"لم يُحفظ أي تغيير.":"No change was saved.",
"تنبيه: بدلات الشهر السابق لم تُسجَّل لهذا الشهر:":"Note: last month's allowances were not recorded for this month:",
"لا يمكن أرشفة الموظف وعليه أقساط سلفة مفتوحة: ":"The employee cannot be archived with open advance instalments: ",
"لا يمكن نقل الموظف بتاريخ سريان داخل شهر رواتب معتمد أو مغلق.":"The employee cannot be transferred with an effective date inside an approved or closed payroll month.",
"سنوات الخدمة السابقة لازم تكون عدد سنوات كاملة، صفر أو أكتر.":"Previous service must be a whole number of years, zero or more.",
"لازم تسجّل تاريخ سنوات الخدمة السابقة مع عدد السنوات.":"Record the previous service date together with the number of years.",
"تنبيه: بدلات الشهر السابق لم تُسجَّل لهذا الشهر":"Note: last month's allowances are not recorded for this month",
"تعديل البدلات متاح لمدير الموارد البشرية أو المدير المالي فقط.":"Allowances can be edited by the HR manager or the finance manager only.",
"لا يمكن تعديل البدلات: الشهر يرحّل مبلغاً إلى شهر لاحق موجود. اعتمد الشهر كما هو، أو عدّل الترحيل أولاً.":"Allowances cannot be edited: this month carries an amount into a later month that already exists. Approve the month as it is, or change the carry first.",
"كشف الرواتب غير مطابق للأرقام المخزّنة للبنود. راجع البنود المذكورة قبل الطباعة. لم يُطبع أي بند ولم يتغيّر أي شيء.":"The payroll register does not match the stored figures for these items. Review them before printing. Nothing was printed and nothing was changed.",
"الاعتماد محتاج سجل مراجعة":"Approval needs a review record",
"مفيش سجل مراجعة لأرقام البنود دي. افتح شاشة المسير عشان تتسجل الأرقام، وبعدين اعتمد.":"These items have no review record yet. Open the payroll run screen so the figures are recorded, then approve.",
"المسير مااتغيرش. جرّب تاني.":"The run did not change. Try again.",
"مقدرناش نسجل أرقام المراجعة، فالمسير مااتغيرش. جرّب تاني.":"We could not record the review figures, so the payroll run was not changed. Try again.",
"الأساسي المستحق":"Basic due",
"تاريخ الصرف الفعلي":"Actual payment date",
"تعذر حفظ نسخة التقرير محليًا. تحقق من صلاحيات ومساحة مجلد التقارير.":"Could not save the report copy locally. Check the reports folder permissions and space.",
"تمت مراجعة هذا الطلب من قبل.":"This request was already reviewed.",
"جلسة المسؤول غير صالحة. يرجى تسجيل الدخول مرة أخرى.":"Admin session is invalid. Please sign in again.",
"حجم الصورة يجب ألا يتجاوز 5 ميجابايت.":"Image size must not exceed 5 MB.",
"حجم ملف الحضور يجب ألا يتجاوز 5 ميجابايت.":"Attendance file size must not exceed 5 MB.",
"حجم ملف جدول الأمن غير صالح.":"Security roster file size is invalid.",
"حجم ملف جدول الأمن يجب ألا يتجاوز 5 ميجابايت.":"Security roster file size must not exceed 5 MB.",
"حقل التعديل غير مسموح.":"The requested edit field is not allowed.",
"دفعة الاستيراد غير موجودة.":"Import batch not found.",
"رقم الباسبور مطلوب للموظف الأجنبي.":"Passport number is required for foreign employees.",
"رمز المعاينة غير صالح.":"The preview token is invalid.",
"سبب إعادة التعيين مطلوب.":"Rehire reason is required.",
"سبب الأرشفة مطلوب.":"Archive reason is required.",
"سبب النقل مطلوب.":"Transfer reason is required.",
"سجل فترة الخدمة السابقة غير مكتمل؛ راجع بيانات الأرشفة أولاً.":"The previous service-period record is incomplete; review the archive data first.",
"صورة الموظف غير موجودة.":"Employee photo not found.",
"صيغة صورة الموظف غير مدعومة.":"Employee photo format is not supported.",
"طلب التعديل غير موجود.":"Edit request not found.",
"قرار المراجعة وسببه مطلوبان.":"Review decision and its reason are required.",
"قسيمة الراتب غير موجودة.":"Payslip not found.",
"لا توجد فترة خدمة مفتوحة لهذا الموظف.":"No open service period for this employee.",
"لا يمكن إعادة توظيف موظف غير مؤرشف.":"Cannot rehire an employee who is not archived.",
"لا يمكن إنهاء فترة خدمة قبل تاريخ بدايتها.":"A service period cannot end before its start date.",
"لا يمكن تغيير القسم التابع للفرع بعد ربط موظفين به؛ أنشئ فرعًا جديدًا للحفاظ على السجل التاريخي.":"Cannot change a branch's department after employees are linked to it; create a new branch to preserve history.",
"لا يمكن نقل موظف غير نشط.":"Cannot transfer an inactive employee.",
"ملف الاستيراد غير موجود.":"Import file not found.",
"ملف الصورة غير صالح.":"The image file is invalid.",
"ملف المعاينة غير موجود. ارفع الملف مرة أخرى.":"Preview file not found. Upload the file again.",
"نهاية فترة الاختبار لا يمكن أن تسبق بدايتها.":"Probation end date cannot be before its start.",
"نوع البيانات المطلوب تغييره غير مسموح.":"The requested data type change is not allowed.",
"يجب تأكيد مراجعة ورديات اليوم قبل الاعتماد.":"You must confirm the day's shift review before approving.",
"يجب تسجيل الدخول أولاً.":"You must sign in first.",
"يرجى رفع ملف Excel بصيغة .xlsx.":"Please upload an Excel file in .xlsx format.",
"يرجى رفع ملف حضور بصيغة CSV أو XLS أو XLSX.":"Please upload an attendance file in CSV, XLS or XLSX format.",
"إضافة موظف جديد":"Add a new employee",
"إغلاق":"Close",
})
ZH.update({
"Unsupported language":"不支持的语言",
"اسم الفرع مستخدم داخل هذا القسم.":"部门内已存在该分店名称。",
"اسم الفرع مطلوب.":"分店名称为必填项。",
"اسم القسم مستخدم بالفعل.":"该部门名称已被使用。",
"اسم القسم مطلوب.":"部门名称为必填项。",
"اسم الموظف والمسمى الوظيفي مطلوبان.":"员工姓名和职位为必填项。",
"اكتب أمرًا أو سؤالًا من 1 إلى 2000 حرف.":"请输入 1 到 2000 个字符的命令或问题。",
"الاسم والمسمى وسبب التعديل حقول مطلوبة.":"姓名、职位和修改原因为必填项。",
"الجنسية يجب أن تكون مصري أو أجنبي.":"国籍必须为埃及籍或外籍。",
"الرقم القومي مستخدم لموظف آخر.":"该身份证号已被其他员工使用。",
"الرقم القومي يجب أن يكون 14 رقمًا بتركيب صحيح: رقم القرن ثم تاريخ ميلاد صحيح ثم كود محافظة معروف.":"身份证号必须是 14 位数字，结构正确：世纪位、有效出生日期和已知省份代码。",
"الجنسية يجب أن تكون egyptian أو foreign.":"国籍必须为 egyptian 或 foreign。",
"الموظف الأجنبي يحتاج رقم جواز السفر.":"外籍员工需要护照号码。",
"الصورة يجب أن تكون JPG أو PNG أو WEBP.":"图片必须为 JPG、PNG 或 WEBP 格式。",
"الفرع الجديد غير تابع للقسم المختار أو غير متاح.":"新分店不属于所选部门或不可用。",
"الفرع المحدد غير تابع للقسم المختار أو غير متاح.":"所选分店不属于所选部门或不可用。",
"الفرع غير موجود.":"分店不存在。",
"القسم الجديد غير متاح.":"新部门不可用。",
"القسم المحدد غير متاح.":"所选部门不可用。",
"القسم غير موجود.":"部门不存在。",
"القيمة المطلوبة وسبب الطلب مطلوبان.":"金额和申请原因为必填项。",
"الملف الأصلي لهذه الدفعة لم يُحفظ في النسخة القديمة من النظام.":"旧版本系统未保存该批次的原始文件。",
"الملف فارغ.":"文件为空。",
"يوجد تاريخ مكتوب بصيغة شهر/يوم (مثل 04/13/2026). التواريخ في الملف يجب أن تكون يوم/شهر/سنة. صحّح الملف وارفعه من جديد، ولم يُحفظ شيء.":"文件中有按“月/日”书写的文本日期（例如 04/13/2026）。文件中的日期必须是“日/月/年”。请修正文件后重新上传。未保存任何内容。",
"الموظف المرتبط بالطلب غير موجود.":"找不到与该申请关联的员工。",
"الموظف غير موجود.":"员工不存在。",
"الموظف ليس على رأس العمل.":"该员工不在职。",
"الموظف موجود بالفعل في القسم والفرع المحددين.":"该员工已在所选部门和分店中。",
"انتهت صلاحية النموذج أو رمز الحماية غير صحيح. أعد تحميل الصفحة.":"表单已过期或安全令牌无效。请重新加载页面。",
"انتهت صلاحية معاينة الملف. ارفع الملف مرة أخرى.":"文件预览已过期。请重新上传文件。",
"انقل الموظفين النشطين إلى قسم آخر قبل إيقاف هذا القسم.":"停用此部门前，请将在职员工转移到其他部门。",
"انقل الموظفين النشطين من هذا الفرع قبل إيقافه.":"停用此分店前，请先移出在职员工。",
"بيانات الراتب أو ساعات العمل غير صحيحة.":"工资或工时数据无效。",
"تاريخ إعادة التعيين يجب أن يكون بعد انتهاء فترة الخدمة السابقة.":"重新入职日期必须晚于上一段服务期结束日期。",
"تاريخ النقل لا يمكن أن يسبق تاريخ تعيين الموظف.":"调动日期不能早于员工入职日期。",
"تاريخ سريان التعديل لا يمكن أن يسبق تاريخ تعيين الموظف.":"生效日期不能早于员工入职日期。",
"تاريخ سريان التعديل مطلوب.":"必须填写生效日期。",
"تاريخ سريان التعديل مطلوب عند الموافقة.":"批准修改时必须填写生效日期。",
"تاريخ سريان تعديل بيانات الموظف لا يمكن أن يكون في المستقبل.":"员工资料修改的生效日期不能是将来的日期。",
"تاريخ سريان نقل الموظف لا يمكن أن يكون في المستقبل.":"员工调动的生效日期不能是将来的日期。",
"تاريخ آخر يوم عمل لا يمكن أن يكون في المستقبل.":"最后工作日不能是将来的日期。",
"غير مكتمل":"未完成",
"سبب تجاوز زيادة الحضور":"超过已记录出勤增量的原因",
"مثال: اشتغل يوم 12 فبراير 8 ساعات زيادة بموافقة المدير، والساعات مسجلة شهريًا.":"示例：2月12日该员工经经理批准多工作了8小时，且这些小时已按月记录。",
"ساعات الأوفرتايم الشهري أكبر من زيادة الحضور المسجلة للشهر. سجّل الساعات يوم بيوم من شاشة مراجعة الأيام، أو اكتب سببًا مكتوبًا للموافقة على الشهر.":"每月加班小时数超过本月已记录的出勤增量。请在每日审核页面按天记录这些小时，或填写书面原因以批准本月。",
"افتح الشهر تاني وعدّل الساعات الشهرية أو سجّل سبب مكتوب، وبعدين ادفع.":"请重新打开本月并调整月度小时数，或填写书面原因，然后支付。",
"تعذّر تسجيل أرقام المراجعة":"无法记录审核数据",
"تعذّر طباعة كشف الرواتب":"无法打印工资明细表",
"تعذر إغلاق المسير. خصم السلفة محتاج تسوية قبل القفل.":"无法关闭工资表。预支扣款在关闭前需要先进行结算。",
"آخر يوم عمل":"最后工作日",
"تعذر حفظ البدلات. راجع المبالغ وحالة المسير ثم أعد المحاولة.":"无法保存补贴。请检查金额和工资表状态后重试。",
"لم يُحفظ أي تغيير.":"未保存任何更改。",
"تنبيه: بدلات الشهر السابق لم تُسجَّل لهذا الشهر:":"提示：上月的补贴未登记到本月：",
"لا يمكن أرشفة الموظف وعليه أقساط سلفة مفتوحة: ":"该员工尚有未结清的分期预支，无法归档：",
"لا يمكن نقل الموظف بتاريخ سريان داخل شهر رواتب معتمد أو مغلق.":"不能在已批准或已关闭的工资月份内设置调动生效日期。",
"سنوات الخدمة السابقة لازم تكون عدد سنوات كاملة، صفر أو أكتر.":"此前的服务年限必须是整年数，可为零或更多。",
"لازم تسجّل تاريخ سنوات الخدمة السابقة مع عدد السنوات.":"请同时记录此前服务的日期和年限。",
"تنبيه: بدلات الشهر السابق لم تُسجَّل لهذا الشهر":"提示：上月津贴未在本月记录",
"تعديل البدلات متاح لمدير الموارد البشرية أو المدير المالي فقط.":"仅限人力资源经理或财务经理编辑津贴。",
"لا يمكن تعديل البدلات: الشهر يرحّل مبلغاً إلى شهر لاحق موجود. اعتمد الشهر كما هو، أو عدّل الترحيل أولاً.":"无法编辑津贴：本月有金额结转到已存在的后续月份。请按当前状态批准本月，或先修改结转。",
"كشف الرواتب غير مطابق للأرقام المخزّنة للبنود. راجع البنود المذكورة قبل الطباعة. لم يُطبع أي بند ولم يتغيّر أي شيء.":"工资明细表与这些项目的存储数据不一致。打印前请先核对这些项目。未打印任何内容，也未做任何更改。",
"الاعتماد محتاج سجل مراجعة":"审批需要审核记录",
"مفيش سجل مراجعة لأرقام البنود دي. افتح شاشة المسير عشان تتسجل الأرقام، وبعدين اعتمد.":"这些项目尚无审核记录。请打开工资批次页面以记录数据，然后批准。",
"المسير مااتغيرش. جرّب تاني.":"本次工资批次未更改。请重试。",
"مقدرناش نسجل أرقام المراجعة، فالمسير مااتغيرش. جرّب تاني.":"无法记录审核数字，因此工资批次没有更改。请重试。",
"الأساسي المستحق":"应得基本工资",
"تعذر حفظ نسخة التقرير محليًا. تحقق من صلاحيات ومساحة مجلد التقارير.":"无法在本地保存报告副本。请检查报告文件夹的权限和空间。",
"تمت مراجعة هذا الطلب من قبل.":"该申请已审核过。",
"جلسة المسؤول غير صالحة. يرجى تسجيل الدخول مرة أخرى.":"管理员会话无效。请重新登录。",
"حجم الصورة يجب ألا يتجاوز 5 ميجابايت.":"图片大小不能超过 5 MB。",
"حجم ملف الحضور يجب ألا يتجاوز 5 ميجابايت.":"考勤文件大小不能超过 5 MB。",
"حجم ملف جدول الأمن غير صالح.":"安保排班文件大小无效。",
"حجم ملف جدول الأمن يجب ألا يتجاوز 5 ميجابايت.":"安保排班文件大小不能超过 5 MB。",
"حقل التعديل غير مسموح.":"不允许修改该字段。",
"دفعة الاستيراد غير موجودة.":"导入批次不存在。",
"رقم الباسبور مطلوب للموظف الأجنبي.":"外籍员工必须填写护照号码。",
"رمز المعاينة غير صالح.":"预览令牌无效。",
"سبب إعادة التعيين مطلوب.":"必须填写重新入职原因。",
"سبب الأرشفة مطلوب.":"必须填写归档原因。",
"سبب النقل مطلوب.":"必须填写调动原因。",
"سجل فترة الخدمة السابقة غير مكتمل؛ راجع بيانات الأرشفة أولاً.":"上一段服务期记录不完整；请先检查归档数据。",
"صورة الموظف غير موجودة.":"找不到员工照片。",
"صيغة صورة الموظف غير مدعومة.":"不支持该员工照片格式。",
"طلب التعديل غير موجود.":"修改申请不存在。",
"قرار المراجعة وسببه مطلوبان.":"审核决定及其原因为必填项。",
"قسيمة الراتب غير موجودة.":"工资条不存在。",
"لا توجد فترة خدمة مفتوحة لهذا الموظف.":"该员工没有未结束的服务期。",
"لا يمكن إعادة توظيف موظف غير مؤرشف.":"无法重新入职未归档的员工。",
"لا يمكن إنهاء فترة خدمة قبل تاريخ بدايتها.":"服务期不能早于其开始日期结束。",
"لا يمكن تغيير القسم التابع للفرع بعد ربط موظفين به؛ أنشئ فرعًا جديدًا للحفاظ على السجل التاريخي.":"分店关联员工后不能更改其所属部门；请创建新分店以保留历史记录。",
"لا يمكن نقل موظف غير نشط.":"无法调动非在职员工。",
"ملف الاستيراد غير موجود.":"导入文件不存在。",
"ملف الصورة غير صالح.":"图片文件无效。",
"ملف المعاينة غير موجود. ارفع الملف مرة أخرى.":"预览文件不存在。请重新上传文件。",
"نهاية فترة الاختبار لا يمكن أن تسبق بدايتها.":"试用期结束日期不能早于开始日期。",
"نوع البيانات المطلوب تغييره غير مسموح.":"不允许更改该数据类型。",
"يجب تأكيد مراجعة ورديات اليوم قبل الاعتماد.":"批准前必须确认当天的班次审核。",
"يجب تسجيل الدخول أولاً.":"请先登录。",
"يرجى رفع ملف Excel بصيغة .xlsx.":"请上传 .xlsx 格式的 Excel 文件。",
"يرجى رفع ملف حضور بصيغة CSV أو XLS أو XLSX.":"请上传 CSV、XLS 或 XLSX 格式的考勤文件。",
"إضافة موظف جديد":"添加新员工",
"إغلاق":"关闭",
})


# Language-isolation stage: 422 field labels and messages
EN.update({
"الأيام المحتسبة":"Charged days",
"الرمز":"Token",
"السؤال":"Question",
"الفئة":"Category",
"المرجع":"Reference",
"بدل الأداء":"Performance bonus",
"بدل الإشغال":"Occupancy bonus",
"بدلات أخرى":"Other bonuses",
"تأكيد التغطية":"Coverage confirmation",
"تأكيد عبارة المرور":"Confirm passphrase",
"تأكيد كلمة المرور":"Confirm password",
"تاريخ البداية":"Start date",
"تاريخ السريان":"Effective date",
"تاريخ النهاية":"End date",
"تمت المراجعة":"Reviewed",
"حصة التأمينات":"Insurance share",
"خصم التأخير":"Lateness deduction",
"دفعة البرنامج":"Program batch",
"دفعة البصمة":"Fingerprint batch",
"رقم الإجراء":"Action #",
"رقم الباسبور":"Passport number",
"رقم البند":"Item #",
"رقم الدفعة":"Batch #",
"رقم السجل":"Record #",
"رقم الطلب":"Request #",
"رقم المحادثة":"Chat ID",
"رقم النسخة":"Backup #",
"رمز المرحلة":"Stage token",
"ساعات الوقت الإضافي":"Overtime Hours",
"طريقة الدفع":"Payment method",
"عبارة المرور":"Passphrase",
"عبارة المرور الجديدة":"New passphrase",
"عبارة المرور الحالية":"Current passphrase",
"فرق الأيام":"Days delta",
"قيمة هذا الحقل غير صالحة.":"This field has an invalid value.",
"مالي":"Financial",
"مجلد النسخ":"Backup folder",
"مفتاح التقديم":"Submission key",
"مفعّل":"Enabled",
"ملاحظة":"Note",
"نص التأكيد":"Confirmation text",
"نوع المصدر":"Source type",
"هذا الحقل مطلوب.":"This field is required.",
"يتتبع الرصيد":"Tracks balance",
})
ZH.update({
"الأيام المحتسبة":"计费天数",
"الرمز":"令牌",
"السؤال":"问题",
"الفئة":"类别",
"المرجع":"参考号",
"بدل الأداء":"绩效奖金",
"بدل الإشغال":"入住率奖金",
"بدلات أخرى":"其他奖金",
"تأكيد التغطية":"覆盖确认",
"تأكيد عبارة المرور":"确认密码短语",
"تأكيد كلمة المرور":"确认密码",
"تاريخ البداية":"开始日期",
"تاريخ السريان":"生效日期",
"تاريخ النهاية":"结束日期",
"تمت المراجعة":"已审核",
"حصة التأمينات":"保险份额",
"خصم التأخير":"迟到扣款",
"دفعة البرنامج":"系统批次",
"دفعة البصمة":"指纹批次",
"رقم الإجراء":"操作编号",
"رقم الباسبور":"护照号码",
"رقم البند":"条目编号",
"رقم الدفعة":"批次号",
"رقم السجل":"记录编号",
"رقم الطلب":"申请编号",
"رقم المحادثة":"会话编号",
"رقم النسخة":"备份编号",
"رمز المرحلة":"阶段令牌",
"ساعات الوقت الإضافي":"加班小时",
"طريقة الدفع":"支付方式",
"عبارة المرور":"密码短语",
"عبارة المرور الجديدة":"新密码短语",
"عبارة المرور الحالية":"当前密码短语",
"فرق الأيام":"天数差",
"قيمة هذا الحقل غير صالحة.":"此字段的值无效。",
"مالي":"财务",
"مجلد النسخ":"备份文件夹",
"مفتاح التقديم":"提交密钥",
"مفعّل":"已启用",
"ملاحظة":"备注",
"نص التأكيد":"确认文本",
"نوع المصدر":"来源类型",
"هذا الحقل مطلوب.":"此字段为必填项。",
"يتتبع الرصيد":"跟踪余额",
})

# Standard leave type names: ZH has no stored column, so known Arabic names
# translate here; custom types fall back to their stored English name.
ZH.update({
    "إجازة سنوية": "年假",
    "إجازة مرضية": "病假",
    "إجازة طارئة": "紧急假",
    "إجازة غير مدفوعة": "无薪假",
    "إجازة أمومة": "产假",
    "إجازة أبوة": "陪产假",
    "إجازة حج": "朝觐假",
    "سنوية": "年假",
    "مرضية": "病假",
    "طارئة": "紧急假",
    "غير مدفوعة": "无薪假",
})

# Audit reason sources (audit_display.REASON_LABELS_AR canonical strings).
EN.update({
    "تم تأكيد الصرف بواسطة مسؤول الموارد البشرية.": "Payment confirmed by the HR administrator.",
    "مفتاح منع التكرار لنموذج طلب السلفة.": "Idempotency key for the advance request form.",
    "حفظ اقتراح مطابقة الحضور لمراجعة الموارد البشرية؛ غير معتمد": "Attendance reconciliation proposal saved for HR review; not approved",
    "استبدل مسؤول الموارد البشرية استيرادًا غير محسوم قبل المطابقة الشهرية": "HR replaced an unresolved source import before monthly reconciliation",
    "دليل حضور مستورد؛ بانتظار المطابقة ومراجعة الموارد البشرية": "Imported attendance evidence; pending reconciliation and HR review",
    "طابق مسؤول الموارد البشرية هوية مصدرية غير معروفة يدويًا؛ القيم المصدرية الخام محفوظة": "HR explicitly matched an unknown source identity; raw source values retained",
    "أُنشئت مطابقة حضور شهرية؛ بانتظار مراجعة واعتماد الموارد البشرية": "Monthly attendance reconciliation created; pending HR review and approval",
    "أُنشئ الفرع بواسطة الموارد البشرية": "Branch created by HR",
    "عُدلت إعدادات الفرع": "Branch settings updated",
    "أُنشئ القسم بواسطة الموارد البشرية": "Department created by HR",
    "عُدلت إعدادات القسم": "Department settings updated",
    "أُنشئ سجل الموظف المبدئي": "Initial employee record created",
    "أُنشئ بواسطة مسؤول الموارد البشرية": "Created by the HR administrator",
    "اعتمد مسؤول الموارد البشرية ساعات الوقت الإضافي.": "HR administrator approved overtime.",
    "عدّل مسؤول الموارد البشرية قيم الرواتب.": "HR administrator edited payroll values.",
    "اعتمد مسؤول الموارد البشرية الرواتب بعد المراجعة.": "HR administrator approved payroll after review.",
    "أُغلقت فترة الرواتب بعد الاعتماد.": "Payroll period closed after approval.",
    "أُنشئ بعد حضور معتمد للشهر نفسه.": "Created after approved attendance for the exact month.",
"أقر مسؤول الموارد البشرية ببنود مراجعة المصادر الثلاثة المفتوحة لهذا الشهر قبل إنشاء المسير.": "HR administrator acknowledged the open three-source review items for this month before creating the run.",
    "أكد المسؤول مراجعة يوم جدول الأمن": "Administrator confirmed reviewed security roster day",
    "موافقة صريحة من مسؤول الموارد البشرية.": "Explicit approval from the HR administrator.",
    "انتهت صلاحية طلب الموافقة.": "The approval request expired.",
    "تغيرت بيانات السجل بعد عرض المعاينة وقبل التأكيد.": "The record data changed after the preview was shown and before confirmation.",
    "خطة التنفيذ المخزنة غير صالحة أو لم تعد مطابقة للخطة المعروضة.": "The stored execution plan is invalid or no longer matches the displayed plan.",
})
ZH.update({
    "تم تأكيد الصرف بواسطة مسؤول الموارد البشرية.": "人力资源管理员已确认付款。",
    "مفتاح منع التكرار لنموذج طلب السلفة.": "预支申请表单的幂等键。",
    "حفظ اقتراح مطابقة الحضور لمراجعة الموارد البشرية؛ غير معتمد": "考勤核对提案已保存供人力资源审核；未批准",
    "استبدل مسؤول الموارد البشرية استيرادًا غير محسوم قبل المطابقة الشهرية": "人力资源在月度核对前替换了未解决的源导入",
    "دليل حضور مستورد؛ بانتظار المطابقة ومراجعة الموارد البشرية": "已导入的考勤证据；待核对和人力资源审核",
    "طابق مسؤول الموارد البشرية هوية مصدرية غير معروفة يدويًا؛ القيم المصدرية الخام محفوظة": "人力资源明确匹配了未知源身份；保留原始源值",
    "أُنشئت مطابقة حضور شهرية؛ بانتظار مراجعة واعتماد الموارد البشرية": "已生成月度考勤核对；待人力资源审核和批准",
    "أُنشئ الفرع بواسطة الموارد البشرية": "分支机构由人力资源创建",
    "عُدلت إعدادات الفرع": "分支机构设置已更新",
    "أُنشئ القسم بواسطة الموارد البشرية": "部门由人力资源创建",
    "عُدلت إعدادات القسم": "部门设置已更新",
    "أُنشئ سجل الموظف المبدئي": "初始员工记录已创建",
    "أُنشئ بواسطة مسؤول الموارد البشرية": "由人力资源管理员创建",
    "اعتمد مسؤول الموارد البشرية ساعات الوقت الإضافي.": "人力资源管理员批准了加班。",
    "عدّل مسؤول الموارد البشرية قيم الرواتب.": "人力资源管理员编辑了工资金额。",
    "اعتمد مسؤول الموارد البشرية الرواتب بعد المراجعة.": "人力资源管理员审核后批准了工资。",
    "أُغلقت فترة الرواتب بعد الاعتماد.": "工资周期在批准后关闭。",
    "أُنشئ بعد حضور معتمد للشهر نفسه.": "在当月考勤批准后创建。",
"أقر مسؤول الموارد البشرية ببنود مراجعة المصادر الثلاثة المفتوحة لهذا الشهر قبل إنشاء المسير.": "人力资源管理员在创建工资表前确认了本月未处理的三来源审核条目。",
    "أكد المسؤول مراجعة يوم جدول الأمن": "管理员已确认审核安保排班日",
    "موافقة صريحة من مسؤول الموارد البشرية.": "人力资源管理员明确批准。",
    "انتهت صلاحية طلب الموافقة.": "批准请求已过期。",
    "تغيرت بيانات السجل بعد عرض المعاينة وقبل التأكيد.": "记录数据在预览显示后、确认前发生了变化。",
    "خطة التنفيذ المخزنة غير صالحة أو لم تعد مطابقة للخطة المعروضة.": "存储的执行计划无效或不再与显示的计划匹配。",
})

# Additional standard leave type names for ZH rendering.
ZH.update({
    "عارضة": "事假",
    "إجازة عارضة": "事假",
    "عطلة رسمية": "法定假日",
    "إجازة عطلة رسمية": "法定假日",
    "راحة أسبوعية": "每周休息",
})

# Two refusals the app raises in Arabic and the screens print: a new-year leave before the previous year's reviewed
# close, and report dates that disagree with the chosen period. Both were Arabic only (12 Dec 2026).
EN.update({"قبل تأكيد إجازة في سنة جديدة، لازم إقفال مُراجَع للسنة السابقة. راجع إقفال السنة من شاشة الإجازات وبعدين أكّد الطلب.":
           "Before a leave in a new year can be confirmed, the previous year needs a reviewed close. Review the year "
           "close on the leave screen, then confirm the request."})
ZH.update({"قبل تأكيد إجازة في سنة جديدة، لازم إقفال مُراجَع للسنة السابقة. راجع إقفال السنة من شاشة الإجازات وبعدين أكّد الطلب.":
           "在确认新一年的休假之前，上一年度需要先完成已复核的结账。请在休假页面复核年度结账，然后确认申请。"})
EN.update({"التواريخ المطلوبة تخالف الفترة المختارة. اختر «فترة مخصصة» لاستخدام التواريخ، أو امسح التواريخ لاستخدام الفترة.":
           "The dates asked for disagree with the chosen period. Choose a custom period to use the dates, or clear the "
           "dates to use the period."})
ZH.update({"التواريخ المطلوبة تخالف الفترة المختارة. اختر «فترة مخصصة» لاستخدام التواريخ، أو امسح التواريخ لاستخدام الفترة.":
           "所选日期与所选期间不一致。请选择自定义期间以使用这些日期，或清除日期以使用该期间。"})
EN.update({"{n} محاولة دخول فاشلة": "{n} failed login attempts"})
ZH.update({"{n} محاولة دخول فاشلة": "{n} 次登录尝试失败"})
# The audit row for repeated failures says the count and that the account was not locked; it needs the same two
# languages as the row it replaced, or the English page prints Arabic (12 Dec 2026).
EN.update({"{n} محاولة دخول فاشلة متكررة": "{n} repeated failed login attempts"})
ZH.update({"{n} محاولة دخول فاشلة متكررة": "{n} 次重复登录失败"})
EN.update({"محاولات دخول فاشلة متكررة": "Repeated failed login attempts"})
ZH.update({"محاولات دخول فاشلة متكررة": "重复登录失败"})

# Exact official seed labels (alembic 0016 bulk_insert) for ZH rendering.
ZH.update({
    "عارضة / طارئة": "事假 / 紧急假",
    "بدون أجر": "无薪",
})
EN.update({
    "تعذر إلغاء الإجراء. اكتب سببًا واضحًا. الإجراء اللي اترحّل على مسير معتمد أو مقفول مش بيتشال من هنا: اعمل إجراءً عكسي بنفس المبلغ في مسير الشهر الجاي.": "The action could not be cancelled. Write a clear reason. An action already carried into an approved or closed run is not removed from here: record an opposite entry for the same amount in next month's run.",
    # The advance payment reversal, on the advances page (10 Dec 2026).
    "إلغاء تأكيد الصرف": "Reverse the payment confirmation",
    "إلغاء تأكيد الصرف متاح للسلفة المصروفة بس.": "Only a paid advance can have its payment confirmation reversed.",
    "اكتب سبب إلغاء تأكيد الصرف (٣٠٠ حرف أو أقل).": "Write the reason for reversing the payment confirmation (300 characters or fewer).",
    "تعذر إلغاء تأكيد الصرف. مفيش حاجة اتغيّرت.": "The payment confirmation could not be reversed. Nothing was changed.",
    "مش ممكن إلغاء تأكيد الصرف: قسط من السلفة دي اتخصم خلاص في مسير رواتب. الخصم قائم، والإلغاء من هنا مش هيمسحه.": "The payment confirmation cannot be reversed: an installment of this advance has already been deducted by payroll. That deduction stands, and reversing here would not remove it.",
    "يستخدم لو الصرف اتسجل بالغلط أو الفلوس مااتسلّمتش. السلفة بترجع «معتمدة» وجدول الأقساط يبقى حر تاني، وتقدر تسجّل الصرف بالتاريخ الصح. ممنوع لو قسط منها اتخصم في مسير.": "Use this when the payment was recorded by mistake or the money was never handed over. The advance goes back to approved, its installment schedule is free again, and you can record the payment with the right date. It is refused once an installment has been deducted by payroll.",
    # Screen sentences the translation gate found missing or stale (10 Dec 2026).
    "أيام هذا الموظف أكثر من %(limit)s: المعروض أحدث %(limit)s يومًا فقط، وما قبلها مش داخل القائمة.": "This employee has more days than the limit shown: only the latest days are listed, and anything before them is not in the list.",
    "إلغاء الدفعة": "Reverse the payment",
    "الإلغاء": "Reversal",
    "السطور بتقرّب كل يوم لوحده والمحرك بيقرّب الشهر كله، فالفرق بيظهر هنا بدل ما يتخفي.": "The lines round each day on its own and the engine rounds the whole month, so the difference is shown here instead of hidden.",
    "قائمة الموظفين أطول من %(limit)s: المعروض أول %(limit)s موظف بالكود فقط. لو الموظف المطلوب مش ظاهر هنا، فمش هيظهر في القائمة دي ولو كان موجود.": "The employee list is longer than the limit shown: only the first employees by code are listed. If the employee you need is not here, this list cannot show them even when they exist.",
    "لا يمكن تعديل البدلات: الشهر يرحّل مبلغاً إلى شهر لاحق موجود.": "The allowances cannot be edited: this month carries an amount into a later month that already exists.",
    "مسير أُعيد فتحه بعد النسخة:": "Payroll run reopened after the restore:",
    "نوافذ الإعداد المختارة متداخلة، حتى لو لم تقع بصمة في منطقة التداخل. ولو كانت النافذتان متلاصقتين (نهاية واحدة هي بداية التالية) فهما تتشاركان لحظة واحدة، والبصمة الواقعة على هذه اللحظة لا تُنسب إلى واحدة منهما؛ افصل بين النافذتين بدقيقة على الأقل.": "The selected configured windows overlap, even if there is no punch in the overlap. If the two windows touch (one ends where the next begins) they share one instant, and a punch on that instant belongs to neither of them; leave at least one minute between the two windows.",
    "يعرض أحدث %(limit)s سجل حضور للموظف المحدد. عدم وجود سجل لا يعني صفر ساعات.": "Shows the selected employee's latest attendance records. A missing record does not mean zero hours.",
    # The allowance refusal names the step that exists: cancelling a draft later month (10 Dec 2026).
    "الشهر ده بيرحّل مبلغاً إلى شهر لاحق لسه مسودة. الغِ مسير الشهر اللاحق من صفحته (سبب مكتوب، ومفيش دفعات)، وبعدها عدّل البدلات، وبعدها اعمل مسير الشهر اللاحق تاني.": "This month carries an amount into a later month that is still a draft. Cancel that later run from its page (a written reason, no payments), then edit the allowances, then create the later run again.",
    "الشهر ده بيرحّل مبلغاً إلى شهر لاحق معتمد أو مقفول. المبلغ اترحّل خلاص ومش بيتعدّل من هنا؛ اعتمد الشهر زي ما هو.": "This month carries an amount into a later month that is already approved or closed. That figure is committed and cannot be changed from here; approve this month as it stands.",
    # Payroll run cancellation, and the refusal that stops an empty run being created (10 Dec 2026).
    "مفيش موظف في الخدمة في الشهر المطلوب، فمفيش مسير يتعمل. راجع فترات الخدمة وتواريخ التعيين، وبعدها جرّب تاني.": "No employee is in service in the requested month, so there is no payroll run to create. Check the service periods and hire dates, then try again.",
    "إلغاء المسير": "Cancel the run",
    "حد تاني بيعمل شغل على صرف إجازات الموظف ده دلوقتي. جرّب تاني بعد لحظة.": "Someone else is working on this employee's leave cash-out right now. Try again in a moment.",
    "إيصالات الصرف النقدي المسجلة": "Recorded cash-out receipts",
    "مسجل غير مدفوع": "Recorded, not paid",
    "عكس الإيصال": "Reverse the receipt",
    "تم إلغاء الإيصال": "The receipt was reversed",
    "الأيام الراجعة": "Days returned",
    "القيد العكسي": "Reversing ledger row",
    "الأيام رجعت للرصيد بقيد عكسي مسجل، والإيصال الأصلي وخصمه باقيين في السجل. السبب مكتوب في سجل المراجعة.": "The days are back in the balance through a recorded reversing entry, and the original receipt and its debit stay in the ledger. The reason is written in the audit trail.",
    "العكس بيرجّع الأيام للرصيد بقيد عكسي، وبيتصرف كأن الإيصال ما اتعملش: بيطلع من التزامات بند الرواتب ومن سقف إنهاء الخدمة. الإيصال نفسه وخصمه مابيتمسحوش.": "Reversing puts the days back through a counter entry and the receipt stops counting: it leaves the payroll item's liabilities and the end-of-service cap. The receipt itself and its debit are never deleted.",
    "مرحَّل من الشهر السابق": "Carried from the previous month",
    "من مسير": "from the payroll run of",
    "إفراج عن الخصم المرحَّل": "Release the carried deduction",
    "الإفراج بيشيل الخصم المرحَّل من الشهر ده لأن الشهر اللي جاي منه مبقاش مستحق، والسبب بيتسجل في سجل المراجعة.": "Releasing takes the carried deduction off this month because the month it came from no longer owes it. The reason is recorded in the audit trail.",
    "سبب الإفراج": "Release reason",
    "إفراج": "Release",
    "تعذر الإفراج عن الخصم المرحَّل: مطلوب سبب مكتوب. مفيش حاجة اتغيّرت.": "The carried deduction could not be released: a written reason is required. Nothing was changed.",
    "تعذر الإفراج عن الخصم المرحَّل. مفيش حاجة اتغيّرت.": "The carried deduction could not be released. Nothing was changed.",
    "الإلغاء بيسيب الشهر فاضي تاني من غير ما يمسح أي سجل، وبيتسجل بسببه في سجل المراجعة. لو فيه دفعات مسجلة، صحّحها الأول من لوحة دفعات الموظف.": "Cancelling frees the month again without deleting any record, and the reason is written to the audit trail. If payments are recorded, correct them first on the employee's payments panel.",
    "تعذر إلغاء المسير: مطلوب سبب مكتوب، والمسودة بس هي اللي تتلغي. لو فيه دفعات مسجلة، صحّحها الأول من لوحة دفعات الموظف، وبعدها اتلغي المسير.": "The run could not be cancelled: a written reason is required and only a draft can be cancelled. If payments are recorded, correct them first on the employee's payments panel, then cancel the run.",
    "تعذر إلغاء المسير. مفيش حاجة اتغيّرت.": "The run could not be cancelled. Nothing was changed.",
    # Refusals raised by the termination and monthly-earning pages: authored in Arabic, localized when shown.
    "الموظف رقم %s: فيه كود حضور على %s بعد نهاية الخدمة أو في يوم مش داخل الخدمة. شيل الكود من اليوم ده أو صحّح فترة الخدمة، وبعدها اعرض الإثبات تاني.": "Employee %s: an attendance code on %s falls after the end of service, or on a day outside the service period. Remove the code from that day or correct the service period, then show the evidence again.",
    "مفيش استحقاق شهري محفوظ للموظف %s على المصدر المختار، فمش ممكن نعرض أدلة الإنهاء. احسب الاستحقاق الشهري للموظف على المصدر ده، وبعدها اعرض الإثبات تاني.": "There is no saved monthly earning for employee %s on the selected source, so the termination evidence cannot be shown. Calculate the monthly earning for this employee on that source, then show the evidence again.",
    "تعذر عرض أدلة الإنهاء للموظف %s: بيانات الإثبات ناقصة أو غير مقروءة. راجع تاريخ نهاية العمل وفترة الخدمة والسجل، وبعدها اعرض تاني.": "The termination evidence for employee %s could not be shown: the evidence data is missing or unreadable. Check the end-of-service date, the service period and the register, then show it again.",
    "المراجعة مشغولة بحفظ تاني في نفس اللحظة. استنى ثانيتين وجرب تاني.": "The review is busy with another save at this moment. Wait two seconds and try again.",
    "تعذرت مراجعة الاستحقاق: %s": "The earning review could not be completed: %s",
    "تعذرت مراجعة الاستحقاق بسبب خطأ في قاعدة البيانات. مفيش حاجة اتسجلت. جرب تاني.": "The earning review failed because of a database error. Nothing was recorded. Try again.",
    "المصدر المختار مش صالح. اختار الشهر والموظفين من شاشة اختيار المصدر تاني، وبعدها افتح المراجعة.": "The selected source is not valid. Choose the month and the employees again on the source selection screen, then open the review.",
    "المصدر المحفوظ مش متاح أو اتغيّر بعد ما اتعمل عليه الشهر. اختار المصدر من جديد وافتح المراجعة تاني.": "The saved source is unavailable, or it changed after the month was built on it. Choose the source again and reopen the review.",
    "الموظف ده مش موجود في المصدر المختار، أو متسجل فيه أكتر من مرة. راجع اختيار الموظفين في المصدر.": "This employee is not in the selected source, or appears in it more than once. Check the employee selection in the source.",
    "الطلب ناقص: لازم تاريخ التقييم وسبب مكتوب ونوع المراجعة، من غير أي حقل زيادة.": "The request is incomplete: it needs the evaluation date, a written reason and the review type, with no extra field.",
    "اكتب سبب المراجعة (أقل من ١٠٠٠ حرف) واختار نوع المراجعة، وبعدها ابعت تاني.": "Write the review reason (under 1,000 characters) and choose the review type, then send it again.",
    "التأكيد ناقص. راجع النتيجة المعروضة، واضغط زر التأكيد بعد ما تعلّم إنك راجعتها.": "The confirmation is missing. Review the result shown, tick that you reviewed it, then press the confirm button.",
    "المراجعة دي اتغيّرت أو انتهت صلاحيتها. اعمل المراجعة من الأول.": "This review changed or expired. Start the review again.",
    "أرصدة افتتاحية يدوية: {suffix}": "Manual HR opening: {suffix}",
    "تأكيد سجل الإجازة رقم {n}": "Confirmed leave record #{n}",
    "إلغاء سجل الإجازة رقم {n}: {suffix}": "Cancellation of leave record #{n}: {suffix}",
    "اعتماد الطلب رقم {n}: {suffix}": "Approved request #{n}: {suffix}",
    "فشلت الاستعادة وأُعيدت قاعدة البيانات السابقة: {suffix}": "Restore failed and previous database was restored: {suffix}",
    "التعيين المبدئي": "Initial employment",
    "سجلت الموارد البشرية أن الموظف اطلع على الإخطار.": "HR recorded that the employee viewed the notice.",
})
ZH.update({
    "تعذر إلغاء الإجراء. اكتب سببًا واضحًا. الإجراء اللي اترحّل على مسير معتمد أو مقفول مش بيتشال من هنا: اعمل إجراءً عكسي بنفس المبلغ في مسير الشهر الجاي.": "无法取消该操作。请填写明确原因。已进入已批准或已关闭工资单的操作不能在此撤销：请在下一个月的工资单中录入同金额的反向操作。",
    # The advance payment reversal, on the advances page (10 Dec 2026).
    "إلغاء تأكيد الصرف": "撤销付款确认",
    "إلغاء تأكيد الصرف متاح للسلفة المصروفة بس.": "只有已支付的预支款才能撤销付款确认。",
    "اكتب سبب إلغاء تأكيد الصرف (٣٠٠ حرف أو أقل).": "请填写撤销付款确认的原因（不超过 300 个字符）。",
    "تعذر إلغاء تأكيد الصرف. مفيش حاجة اتغيّرت.": "无法撤销付款确认。未作任何更改。",
    "مش ممكن إلغاء تأكيد الصرف: قسط من السلفة دي اتخصم خلاص في مسير رواتب. الخصم قائم، والإلغاء من هنا مش هيمسحه.": "无法撤销付款确认：该预支款的一期已由工资单扣除。该扣款继续有效，在此撤销不会删除它。",
    "يستخدم لو الصرف اتسجل بالغلط أو الفلوس مااتسلّمتش. السلفة بترجع «معتمدة» وجدول الأقساط يبقى حر تاني، وتقدر تسجّل الصرف بالتاريخ الصح. ممنوع لو قسط منها اتخصم في مسير.": "用于付款记录有误或款项未交付的情况。预支款将回到「已批准」，分期计划重新可用，可按正确日期重新记录付款。若某期已由工资单扣除，则不允许撤销。",
    # Screen sentences the translation gate found missing or stale (10 Dec 2026).
    "أيام هذا الموظف أكثر من %(limit)s: المعروض أحدث %(limit)s يومًا فقط، وما قبلها مش داخل القائمة.": "该员工的记录超过显示上限：仅列出最近的记录，之前的记录不在列表中。",
    "إلغاء الدفعة": "撤销付款",
    "الإلغاء": "撤销",
    "السطور بتقرّب كل يوم لوحده والمحرك بيقرّب الشهر كله، فالفرق بيظهر هنا بدل ما يتخفي.": "各行按日单独取整，引擎按整月取整，因此差额在此显示而不是被隐藏。",
    "قائمة الموظفين أطول من %(limit)s: المعروض أول %(limit)s موظف بالكود فقط. لو الموظف المطلوب مش ظاهر هنا، فمش هيظهر في القائمة دي ولو كان موجود.": "员工列表超过显示上限：仅按编号列出前几位员工。若需要的员工未出现，即使存在也不会显示在此列表中。",
    "لا يمكن تعديل البدلات: الشهر يرحّل مبلغاً إلى شهر لاحق موجود.": "无法修改津贴：本月将金额结转至已存在的后续月份。",
    "مسير أُعيد فتحه بعد النسخة:": "恢复后重新打开的工资单：",
    "نوافذ الإعداد المختارة متداخلة، حتى لو لم تقع بصمة في منطقة التداخل. ولو كانت النافذتان متلاصقتين (نهاية واحدة هي بداية التالية) فهما تتشاركان لحظة واحدة، والبصمة الواقعة على هذه اللحظة لا تُنسب إلى واحدة منهما؛ افصل بين النافذتين بدقيقة على الأقل.": "所选配置时间窗口重叠，即使重叠区没有打卡。若两个窗口相接（一个结束即另一个开始），它们共享同一瞬间，该瞬间的打卡不归属任一窗口；请在两窗口之间至少留出一分钟。",
    "يعرض أحدث %(limit)s سجل حضور للموظف المحدد. عدم وجود سجل لا يعني صفر ساعات.": "显示所选员工最近的考勤记录。缺少记录并不代表零工时。",
    # The allowance refusal names the step that exists: cancelling a draft later month (10 Dec 2026).
    "الشهر ده بيرحّل مبلغاً إلى شهر لاحق لسه مسودة. الغِ مسير الشهر اللاحق من صفحته (سبب مكتوب، ومفيش دفعات)، وبعدها عدّل البدلات، وبعدها اعمل مسير الشهر اللاحق تاني.": "本月将金额结转至仍为草稿的后续月份。请在该页面取消后续工资单（需填写书面原因且无付款记录），然后修改津贴，再重新生成后续月份的工资单。",
    "الشهر ده بيرحّل مبلغاً إلى شهر لاحق معتمد أو مقفول. المبلغ اترحّل خلاص ومش بيتعدّل من هنا؛ اعتمد الشهر زي ما هو.": "本月将金额结转至已批准或已关闭的后续月份。该金额已结转，无法在此修改；请按现状批准本月。",
    # Payroll run cancellation, and the refusal that stops an empty run being created (10 Dec 2026).
    "مفيش موظف في الخدمة في الشهر المطلوب، فمفيش مسير يتعمل. راجع فترات الخدمة وتواريخ التعيين، وبعدها جرّب تاني.": "所请求的月份没有在职员工，因此无法生成工资单。请检查服务期和入职日期后重试。",
    "إلغاء المسير": "取消工资单",
    "حد تاني بيعمل شغل على صرف إجازات الموظف ده دلوقتي. جرّب تاني بعد لحظة.": "另一位用户正在处理该员工的休假兑现。请稍后再试。",
    "إيصالات الصرف النقدي المسجلة": "已记录的现金兑现收据",
    "مسجل غير مدفوع": "已记录，未支付",
    "عكس الإيصال": "冲销收据",
    "تم إلغاء الإيصال": "收据已冲销",
    "الأيام الراجعة": "退回的天数",
    "القيد العكسي": "冲销分录",
    "الأيام رجعت للرصيد بقيد عكسي مسجل، والإيصال الأصلي وخصمه باقيين في السجل. السبب مكتوب في سجل المراجعة.": "天数已通过已记录的冲销分录退回余额，原始收据及其扣减仍保留在账目中。原因已写入审计日志。",
    "العكس بيرجّع الأيام للرصيد بقيد عكسي، وبيتصرف كأن الإيصال ما اتعملش: بيطلع من التزامات بند الرواتب ومن سقف إنهاء الخدمة. الإيصال نفسه وخصمه مابيتمسحوش.": "冲销通过反向分录把天数退回余额，该收据不再计入：它从工资项的负债和离职结算上限中移除。收据本身及其扣减不会被删除。",
    "مرحَّل من الشهر السابق": "从上月结转",
    "من مسير": "来自工资单",
    "إفراج عن الخصم المرحَّل": "解除结转扣款",
    "الإفراج بيشيل الخصم المرحَّل من الشهر ده لأن الشهر اللي جاي منه مبقاش مستحق، والسبب بيتسجل في سجل المراجعة.": "解除会把结转扣款从本月移除，因为其来源月份已不再欠这笔款项。原因会记录在审计日志中。",
    "سبب الإفراج": "解除原因",
    "إفراج": "解除",
    "تعذر الإفراج عن الخصم المرحَّل: مطلوب سبب مكتوب. مفيش حاجة اتغيّرت.": "无法解除结转扣款：必须填写书面原因。未做任何更改。",
    "تعذر الإفراج عن الخصم المرحَّل. مفيش حاجة اتغيّرت.": "无法解除结转扣款。未做任何更改。",
    "الإلغاء بيسيب الشهر فاضي تاني من غير ما يمسح أي سجل، وبيتسجل بسببه في سجل المراجعة. لو فيه دفعات مسجلة، صحّحها الأول من لوحة دفعات الموظف.": "取消后该月份重新为空，且不删除任何记录，原因会写入审计记录。若已有付款记录，请先在员工付款面板中更正。",
    "تعذر إلغاء المسير: مطلوب سبب مكتوب، والمسودة بس هي اللي تتلغي. لو فيه دفعات مسجلة، صحّحها الأول من لوحة دفعات الموظف، وبعدها اتلغي المسير.": "无法取消工资单：必须填写书面原因，且只有草稿可以取消。若已有付款记录，请先在员工付款面板中更正，然后取消工资单。",
    "تعذر إلغاء المسير. مفيش حاجة اتغيّرت.": "无法取消工资单。未作任何更改。",
    # Refusals raised by the termination and monthly-earning pages: authored in Arabic, localized when shown.
    "الموظف رقم %s: فيه كود حضور على %s بعد نهاية الخدمة أو في يوم مش داخل الخدمة. شيل الكود من اليوم ده أو صحّح فترة الخدمة، وبعدها اعرض الإثبات تاني.": "员工 %s：%s 的考勤代码在服务结束之后，或落在服务期之外的一天。请删除该日的代码或更正服务期，然后重新显示证明。",
    "مفيش استحقاق شهري محفوظ للموظف %s على المصدر المختار، فمش ممكن نعرض أدلة الإنهاء. احسب الاستحقاق الشهري للموظف على المصدر ده، وبعدها اعرض الإثبات تاني.": "所选来源中没有员工 %s 的已保存月度应计，因此无法显示离职证明。请先按该来源计算该员工的月度应计，然后重新显示证明。",
    "تعذر عرض أدلة الإنهاء للموظف %s: بيانات الإثبات ناقصة أو غير مقروءة. راجع تاريخ نهاية العمل وفترة الخدمة والسجل، وبعدها اعرض تاني.": "无法显示员工 %s 的离职证明：证明材料缺失或无法读取。请检查服务结束日期、服务期和登记簿，然后重新显示。",
    "المراجعة مشغولة بحفظ تاني في نفس اللحظة. استنى ثانيتين وجرب تاني.": "复核正在处理另一次保存。请等两秒后重试。",
    "تعذرت مراجعة الاستحقاق: %s": "无法复核应计：%s",
    "تعذرت مراجعة الاستحقاق بسبب خطأ في قاعدة البيانات. مفيش حاجة اتسجلت. جرب تاني.": "由于数据库错误，应计复核失败。未记录任何内容。请重试。",
    "المصدر المختار مش صالح. اختار الشهر والموظفين من شاشة اختيار المصدر تاني، وبعدها افتح المراجعة.": "所选来源无效。请在来源选择页面重新选择月份和员工，然后重新打开复核。",
    "المصدر المحفوظ مش متاح أو اتغيّر بعد ما اتعمل عليه الشهر. اختار المصدر من جديد وافتح المراجعة تاني.": "已保存的来源不可用，或在据此生成月份后发生了变化。请重新选择来源并重新打开复核。",
    "الموظف ده مش موجود في المصدر المختار، أو متسجل فيه أكتر من مرة. راجع اختيار الموظفين في المصدر.": "该员工不在所选来源中，或在其中重复出现。请检查来源中的员工选择。",
    "الطلب ناقص: لازم تاريخ التقييم وسبب مكتوب ونوع المراجعة، من غير أي حقل زيادة.": "请求不完整：需要评估日期、书面原因和复核类型，且不得有多余字段。",
    "اكتب سبب المراجعة (أقل من ١٠٠٠ حرف) واختار نوع المراجعة، وبعدها ابعت تاني.": "请填写复核原因（少于 1000 个字符）并选择复核类型，然后重新提交。",
    "التأكيد ناقص. راجع النتيجة المعروضة، واضغط زر التأكيد بعد ما تعلّم إنك راجعتها.": "缺少确认。请查看显示的结果，勾选已复核，然后按确认按钮。",
    "المراجعة دي اتغيّرت أو انتهت صلاحيتها. اعمل المراجعة من الأول.": "本次复核已变更或已过期。请重新开始复核。",
    "أرصدة افتتاحية يدوية: {suffix}": "手工录入的期初余额：{suffix}",
    "تأكيد سجل الإجازة رقم {n}": "已确认请假记录 #{n}",
    "إلغاء سجل الإجازة رقم {n}: {suffix}": "已取消请假记录 #{n}：{suffix}",
    "اعتماد الطلب رقم {n}: {suffix}": "已批准请求 #{n}：{suffix}",
    "فشلت الاستعادة وأُعيدت قاعدة البيانات السابقة: {suffix}": "恢复失败，已还原之前的数据库：{suffix}",
    "التعيين المبدئي": "初始入职",
    "سجلت الموارد البشرية أن الموظف اطلع على الإخطار.": "人力资源已记录员工已查看通知。",
})

EN.update({
    "من {d1} إلى {d2} · عدد الأيام: {days}": "From {d1} to {d2} · Days: {days}",
    "سبب الإلغاء:": "Cancellation reason:",
})
ZH.update({
    "من {d1} إلى {d2} · عدد الأيام: {days}": "从 {d1} 到 {d2} · 天数：{days}",
    "سبب الإلغاء:": "取消原因：",
    "سبب الإلغاء": "取消原因",
    "السبب:": "原因：",
})

# Attendance review note codes (stored review_notes tokens shown to HR)
EN.update({
"لا يوجد نمط وردية مطابق في جدول الأمن": "No matching shift pattern in the security roster",
"أول بصمة تطابق أكثر من وردية؛ راجع الوردية المقصودة": "The first punch matches more than one shift; review the intended shift",
"أحداث حضور متعددة في جدول البرنامج": "Multiple clock-in events in the program schedule",
"أحداث انصراف متعددة في جدول البرنامج": "Multiple clock-out events in the program schedule",
"أحداث مكررة في جدول البرنامج": "Duplicate events in the program schedule",
"بصمات مكررة في هذا اليوم": "Duplicate fingerprint punches on this day",
"بصمة واحدة فقط في هذا اليوم": "Only one fingerprint punch on this day",
"عدد البصمات فردي؛ قد تكون بصمة ناقصة": "Odd number of punches; one may be missing",
"اليوم أقصر من الوردية بأكثر من ساعتين": "Day is more than 2 hours shorter than the shift",
"لا توجد بصمة مثبتة لهذا اليوم": "No fingerprint evidence for this day",
"فرق بين وقت الحضور في البرنامج والبصمة": "Clock-in differs between the program schedule and the fingerprint",
"فرق بين وقت الانصراف في البرنامج والبصمة": "Clock-out differs between the program schedule and the fingerprint",
"وقت الانصراف ليس بعد وقت الحضور": "Clock-out is not after clock-in",
"أوقات الحضور أو الانصراف غير مكتملة": "Incomplete clock-in or clock-out times",
"المدة غير مؤكدة بسبب ساعة تغيير التوقيت الصيفي": "Duration uncertain because of the daylight-saving change hour",
"بصمة في يوم عطلة رسمية مسجّلة": "Punch on a registered official holiday",
"ملف الاستيراد فيه مشكلات لم تُحل بعد": "The import file still has unresolved issues",
"بصمة في يوم إجازة أو راحة مؤكدة مسجّلة، رقم السجل:": "Punch on a day with a registered confirmed leave or rest day, record no.:",
"إدخال حضور يدوي من الموارد البشرية في انتظار الاعتماد.": "Manual HR attendance entered and awaiting approval.",
"قرار الموارد البشرية": "HR decision",
})
ZH.update({
"لا يوجد نمط وردية مطابق في جدول الأمن": "保安排班表中没有匹配的班次模式",
"أول بصمة تطابق أكثر من وردية؛ راجع الوردية المقصودة": "第一次打卡匹配多个班次，请核对目标班次",
"أحداث حضور متعددة في جدول البرنامج": "排班表中有多条上班打卡记录",
"أحداث انصراف متعددة في جدول البرنامج": "排班表中有多条下班打卡记录",
"أحداث مكررة في جدول البرنامج": "排班表中有重复记录",
"بصمات مكررة في هذا اليوم": "当天有重复指纹打卡",
"بصمة واحدة فقط في هذا اليوم": "当天仅有一次指纹打卡",
"عدد البصمات فردي؛ قد تكون بصمة ناقصة": "打卡次数为奇数，可能漏打一次",
"اليوم أقصر من الوردية بأكثر من ساعتين": "当天时长比班次短超过2小时",
"لا توجد بصمة مثبتة لهذا اليوم": "当天没有指纹打卡记录",
"فرق بين وقت الحضور في البرنامج والبصمة": "排班表与指纹的上班时间不一致",
"فرق بين وقت الانصراف في البرنامج والبصمة": "排班表与指纹的下班时间不一致",
"وقت الانصراف ليس بعد وقت الحضور": "下班时间不在上班时间之后",
"أوقات الحضور أو الانصراف غير مكتملة": "上下班时间不完整",
"المدة غير مؤكدة بسبب ساعة تغيير التوقيت الصيفي": "因夏令时切换小时，时长无法确定",
"بصمة في يوم عطلة رسمية مسجّلة": "在已登记的法定假日有打卡",
"ملف الاستيراد فيه مشكلات لم تُحل بعد": "导入文件仍有未解决的问题",
"بصمة في يوم إجازة أو راحة مؤكدة مسجّلة، رقم السجل:": "在已登记的已确认休假或休息日有打卡，记录编号：",
"إدخال حضور يدوي من الموارد البشرية في انتظار الاعتماد.": "人工录入的考勤，等待批准。",
"قرار الموارد البشرية": "人事决定",
})

# AI assistant chrome and deterministic fallbacks
EN.update({
"الاتصال بالنموذج مسموح فقط على الجهاز المحلي.": "Connecting to the model is only allowed on the local machine.",
"خادم الذكاء المحلي يعمل، لكن النموذج المطلوب غير مثبت.": "The local AI server is running, but the required model is not installed.",
"المساعد المحلي غير متاح حاليًا. النظام الأساسي يعمل بشكل طبيعي.": "The local assistant is currently unavailable. The core system works normally.",
"سؤال المسؤول": "Administrator question",
"بيانات النظام الحالية (للقراءة فقط)": "Current system data (read-only)",
"عدد الموظفين النشطين حاليًا": "Current number of active employees",
"عدد سجلات الحضور التي تحتاج مراجعة حاليًا": "Attendance records currently needing review",
"عدد مسيرات الرواتب المفتوحة أو المعاد فتحها": "Open or reopened payroll runs",
"المساعد الذكي المحلي غير متاح حاليًا لأن النموذج المحلي غير مثبت أو غير مشغّل. يمكنك استخدام النظام كاملًا بشكل طبيعي. بعد تشغيل النموذج المحلي سأتمكن من تحليل السؤال باستخدام بيانات النظام المعروضة للمساعد، دون حفظ أي تغيير تلقائي.": "The local AI assistant is currently unavailable because the local model is not installed or not running. You can keep using the whole system normally. Once the local model is running I can analyze the question using the system data shown to the assistant, without saving any change automatically.",
})
ZH.update({
"الاتصال بالنموذج مسموح فقط على الجهاز المحلي.": "只允许连接本机上的模型。",
"خادم الذكاء المحلي يعمل، لكن النموذج المطلوب غير مثبت.": "本地 AI 服务器正在运行，但未安装所需模型。",
"المساعد المحلي غير متاح حاليًا. النظام الأساسي يعمل بشكل طبيعي.": "本地助手当前不可用，核心系统正常运行。",
"سؤال المسؤول": "管理员的问题",
"بيانات النظام الحالية (للقراءة فقط)": "当前系统数据（只读）",
"عدد الموظفين النشطين حاليًا": "当前在职员工数量",
"عدد سجلات الحضور التي تحتاج مراجعة حاليًا": "当前需要审核的考勤记录数量",
"عدد مسيرات الرواتب المفتوحة أو المعاد فتحها": "打开或重新打开的工资表数量",
"المساعد الذكي المحلي غير متاح حاليًا لأن النموذج المحلي غير مثبت أو غير مشغّل. يمكنك استخدام النظام كاملًا بشكل طبيعي. بعد تشغيل النموذج المحلي سأتمكن من تحليل السؤال باستخدام بيانات النظام المعروضة للمساعد، دون حفظ أي تغيير تلقائي.": "本地 AI 助手当前不可用，因为本地模型未安装或未运行。您可以继续正常使用整个系统。本地模型运行后，我将能够使用向助手展示的系统数据分析问题，而不会自动保存任何更改。",
})

EN.update({
"اكتب أمرًا أو سؤالًا من 1 إلى 2000 حرف.": "Write a command or question between 1 and 2000 characters.",
"تم إعداد خطة التنفيذ. لن يتم أي تعديل قبل موافقتك الصريحة.": "The execution plan is ready. Nothing will change before your explicit approval.",
"لم يتم إعداد العملية": "The operation could not be prepared",
"تعذر قراءة بيانات الموارد البشرية المطلوبة": "Could not read the required HR data",
})
ZH.update({
"اكتب أمرًا أو سؤالًا من 1 إلى 2000 حرف.": "请输入 1 到 2000 个字符的命令或问题。",
"تم إعداد خطة التنفيذ. لن يتم أي تعديل قبل موافقتك الصريحة.": "执行计划已准备好。在您明确批准之前不会有任何更改。",
"لم يتم إعداد العملية": "无法准备该操作",
"تعذر قراءة بيانات الموارد البشرية المطلوبة": "无法读取所需的人力资源数据",
})

# Account roles batch: login accounts page, role labels, account actions
EN.update({
"حسابات الدخول": "User accounts",
"إنشاء الحسابات الشخصية وصلاحياتها. كل حساب باسم صاحبه، وكل إنشاء أو تعطيل يتسجل بسببه ووقته ومنفذه في سجل المراجعة.": "Create personal accounts and their permissions. Each account is named after its person, and every creation or deactivation is recorded with its reason, time and actor in the audit log.",
"أكمل كل الحقول بما فيها سبب الإجراء.": "Complete all fields including the reason for the action.",
"الصلاحية غير معروفة. الحسابات الجديدة تكون مساعد مدير أو مدير مالية فقط.": "Unknown role. New accounts can only be assistant manager or finance manager.",
"كلمة المرور وتأكيدها غير متطابقين.": "The password and its confirmation do not match.",
"اسم المستخدم مستخدم بالفعل أو الحساب غير موجود.": "The username is already taken or the account does not exist.",
"كلمة المرور يجب ألا تقل عن 12 حرفًا.": "The password must be at least 12 characters.",
"لا يمكنك تعطيل حسابك الحالي.": "You cannot deactivate your current account.",
"لا يمكن تعطيل حساب مدير الموارد البشرية الوحيد.": "The sole HR Manager account cannot be deactivated.",
"تم إنشاء الحساب وتسجيل الإجراء.": "Account created and the action recorded.",
"تم تعطيل الحساب وإغلاق جلساته وتسجيل الإجراء.": "Account deactivated, its sessions closed and the action recorded.",
"تمت إعادة تفعيل الحساب وتسجيل الإجراء.": "Account reactivated and the action recorded.",
"الحسابات الحالية": "Current accounts",
"اسم المستخدم": "Username",
"الصلاحية": "Role",
"إجراء": "Action",
"معطّل": "Deactivated",
"سبب الإجراء": "Reason for the action",
"تعطيل": "Deactivate",
"إعادة تفعيل": "Reactivate",
"إنشاء حساب جديد": "Create a new account",
"يسلَّم الشخص كلمة المرور الأولية ويغيّرها بنفسه من صفحة «تغيير كلمة المرور» بعد أول دخول.": "Give the person the initial password; they change it themselves from the \"Change password\" page after first login.",
"اسم الشخص": "Person's name",
"اسم المستخدم (للدخول)": "Username (for login)",
"مساعد المدير — الحضور والإجازات وورديات الأمن فقط، دون أي ظهور للرواتب": "Assistant manager — attendance, leave and security rosters only, with no payroll visibility",
"مدير المالية — الرواتب والسلف والجزاءات كاملة، والحضور قراءة فقط": "Finance manager — full payroll, advances and sanctions, attendance read-only",
"كلمة مرور أولية": "Initial password",
"تأكيد كلمة المرور": "Confirm password",
"سبب الإنشاء": "Reason for creation",
"إنشاء الحساب": "Create account",
"مدير الموارد البشرية": "HR Manager",
"مدير المالية": "Finance manager",
"مساعد المدير": "Assistant manager",
"هذا الجزء غير متاح لصلاحية حسابك.": "This section is not available for your account's role.",
"الجلسة غير صالحة. يرجى تسجيل الدخول مرة أخرى.": "The session is invalid. Please sign in again.",
})
ZH.update({
"حسابات الدخول": "用户账户",
"إنشاء الحسابات الشخصية وصلاحياتها. كل حساب باسم صاحبه، وكل إنشاء أو تعطيل يتسجل بسببه ووقته ومنفذه في سجل المراجعة.": "创建个人账户及其权限。每个账户以其本人姓名命名，每次创建或停用都会在审计日志中记录原因、时间和操作人。",
"أكمل كل الحقول بما فيها سبب الإجراء.": "请填写所有字段，包括操作原因。",
"الصلاحية غير معروفة. الحسابات الجديدة تكون مساعد مدير أو مدير مالية فقط.": "未知角色。新账户只能是经理助理或财务经理。",
"كلمة المرور وتأكيدها غير متطابقين.": "密码与确认密码不一致。",
"اسم المستخدم مستخدم بالفعل أو الحساب غير موجود.": "用户名已被使用或账户不存在。",
"كلمة المرور يجب ألا تقل عن 12 حرفًا.": "密码不得少于 12 个字符。",
"لا يمكنك تعطيل حسابك الحالي.": "不能停用当前账户。",
"لا يمكن تعطيل حساب مدير الموارد البشرية الوحيد.": "不能停用唯一的人力资源经理账户。",
"تم إنشاء الحساب وتسجيل الإجراء.": "账户已创建，操作已记录。",
"تم تعطيل الحساب وإغلاق جلساته وتسجيل الإجراء.": "账户已停用，其会话已关闭，操作已记录。",
"تمت إعادة تفعيل الحساب وتسجيل الإجراء.": "账户已重新启用，操作已记录。",
"الحسابات الحالية": "当前账户",
"اسم المستخدم": "用户名",
"الصلاحية": "角色",
"إجراء": "操作",
"معطّل": "已停用",
"سبب الإجراء": "操作原因",
"تعطيل": "停用",
"إعادة تفعيل": "重新启用",
"إنشاء حساب جديد": "创建新账户",
"يسلَّم الشخص كلمة المرور الأولية ويغيّرها بنفسه من صفحة «تغيير كلمة المرور» بعد أول دخول.": "将初始密码告知本人；首次登录后由本人在“修改密码”页面自行更改。",
"اسم الشخص": "姓名",
"اسم المستخدم (للدخول)": "用户名（用于登录）",
"مساعد المدير — الحضور والإجازات وورديات الأمن فقط، دون أي ظهور للرواتب": "经理助理 — 仅考勤、休假和安保排班，完全不可见工资",
"مدير المالية — الرواتب والسلف والجزاءات كاملة، والحضور قراءة فقط": "财务经理 — 全部工资、预支和奖惩，考勤只读",
"كلمة مرور أولية": "初始密码",
"تأكيد كلمة المرور": "确认密码",
"سبب الإنشاء": "创建原因",
"إنشاء الحساب": "创建账户",
"مدير الموارد البشرية": "人力资源经理",
"مدير المالية": "财务经理",
"مساعد المدير": "经理助理",
"هذا الجزء غير متاح لصلاحية حسابك.": "此部分不适用于您账户的权限。",
"الجلسة غير صالحة. يرجى تسجيل الدخول مرة أخرى.": "会话无效，请重新登录。",
})

# Audit labels: payment correction and absence/leave conflict review actions
EN.update({
"تصحيح دفعة راتب": "Payroll payment correction",
"مراجعة تعارض غياب مع إجازة مدفوعة": "Absence vs paid leave conflict review",
"راجع مسؤول الموارد البشرية خصم الغياب مقابل إجازة مدفوعة مؤكدة.": "HR reviewed the absence deduction against confirmed paid leave.",
})
ZH.update({
"تصحيح دفعة راتب": "工资付款更正",
"مراجعة تعارض غياب مع إجازة مدفوعة": "缺勤与带薪休假冲突复核",
"راجع مسؤول الموارد البشرية خصم الغياب مقابل إجازة مدفوعة مؤكدة.": "人力资源已根据确认的带薪休假复核缺勤扣款。",
})

# Audit labels: login account management actions
EN.update({
"إعادة تفعيل حساب دخول": "Login account reactivated",
"إنشاء حساب دخول": "Login account created",
"تعطيل حساب دخول": "Login account deactivated",
})
ZH.update({
"إعادة تفعيل حساب دخول": "重新启用登录账户",
"إنشاء حساب دخول": "创建登录账户",
"تعطيل حساب دخول": "停用登录账户",
})

# Account password reset (per-account, by the HR Manager)
EN.update({
"كلمة مرور جديدة لحساب": "New password for the account",
"تظهر هذه الكلمة مرة واحدة فقط ولا تُحفظ مقروءة. سلّمها لصاحب الحساب، وسيغيّرها بنفسه من صفحة «تغيير كلمة المرور» بعد أول دخول.": "This password is shown once only and is never stored readable. Hand it to the account owner; they change it themselves from the \"Change password\" page after first login.",
"إعادة تعيين كلمة المرور": "Reset password",
"إعادة تعيين كلمة مرور حساب دخول": "Login account password reset",
})
ZH.update({
"كلمة مرور جديدة لحساب": "账户的新密码",
"تظهر هذه الكلمة مرة واحدة فقط ولا تُحفظ مقروءة. سلّمها لصاحب الحساب، وسيغيّرها بنفسه من صفحة «تغيير كلمة المرور» بعد أول دخول.": "此密码仅显示一次，不会以可读形式保存。请将其告知账户本人；首次登录后由本人在“修改密码”页面自行更改。",
"إعادة تعيين كلمة المرور": "重置密码",
"إعادة تعيين كلمة مرور حساب دخول": "登录账户密码重置",
})

# Forced password change after a reset
EN.update({
"مدير الموارد البشرية أعاد تعيين كلمة مرورك. غيّرها الآن بكلمة خاصة بك قبل متابعة العمل.": "The HR Manager reset your password. Change it now to a password of your own before continuing.",
})
ZH.update({
"مدير الموارد البشرية أعاد تعيين كلمة مرورك. غيّرها الآن بكلمة خاصة بك قبل متابعة العمل.": "人力资源经理已重置您的密码。请先设置您自己的新密码，然后再继续操作。",
})

EN.update({
"كلمة مرورك أنت": "Your own password",
"كلمة مرورك غير صحيحة؛ لم تتم إعادة التعيين.": "Your password is incorrect; the reset did not happen.",
})
ZH.update({
"كلمة مرورك أنت": "您本人的密码",
"كلمة مرورك غير صحيحة؛ لم تتم إعادة التعيين.": "您的密码不正确；未执行重置。",
})

EN.update({
"إدارة الإجازات والأرصدة": "Leave and balances management",
"اطلاع فقط": "View only",
})
ZH.update({
"إدارة الإجازات والأرصدة": "休假与余额管理",
"اطلاع فقط": "仅查看",
})

# Sole-sysadmin recovery codes
EN.update({
"رموز الاستعادة الجديدة": "New recovery codes",
"هذه الرموز تظهر مرة واحدة فقط ولا يمكن إعادة عرضها، ولا تُحفظ مقروءة في النظام. احفظها الآن في مكان آمن منفصل عن جهاز الفندق — كل رمز يعمل مرة واحدة لاستعادة دخول مدير الموارد البشرية إذا نسي كلمة المرور. إنشاء هذه الرموز أبطل كل الرموز السابقة.": "These codes are shown once only, cannot be displayed again, and are never stored readable. Save them now in a safe place away from the hotel PC — each code works once to recover the HR Manager's sign-in if the password is forgotten. Generating these codes invalidated all previous codes.",
"حفظت الرموز — العودة للحسابات": "I saved the codes — back to accounts",
"استعادة كلمة المرور": "Password recovery",
"لمدير الموارد البشرية فقط: أدخل اسم المستخدم وأحد رموز الاستعادة المحفوظة وكلمة مرور جديدة. كل رمز يعمل مرة واحدة.": "For the HR Manager only: enter the username, one saved recovery code, and a new password. Each code works once.",
"رمز الاستعادة": "Recovery code",
"استعادة الدخول": "Recover access",
"العودة لتسجيل الدخول": "Back to sign-in",
"نسيت كلمة المرور؟": "Forgot your password?",
"تمت استعادة كلمة المرور. سجّل الدخول بكلمة المرور الجديدة.": "Password recovered. Sign in with the new password.",
"بيانات الاستعادة غير صحيحة.": "The recovery details are incorrect.",
"تم إيقاف الاستعادة مؤقتًا بعد كثرة المحاولات. حاول مرة أخرى بعد": "Recovery is paused after too many attempts. Try again in",
"رموز استعادة مدير الموارد البشرية": "HR Manager recovery codes",
"لو نسيت كلمة مرورك، تستعيد الدخول من صفحة تسجيل الدخول برمز من رموز الاستعادة؛ كل رمز يعمل مرة واحدة. الرموز غير المستخدمة حاليًا:": "If you forget your password, you recover sign-in from the sign-in page with one of the recovery codes; each code works once. Currently unused codes:",
"إنشاء رموز جديدة يبطل كل الرموز السابقة.": "Generating new codes invalidates all previous codes.",
"إنشاء رموز استعادة جديدة": "Generate new recovery codes",
"كلمة المرور يجب ألا تقل عن 12 حرفًا. احتفظ بها في مكان آمن. لاستعادة دخول مدير الموارد البشرية عند نسيانها: رموز الاستعادة من صفحة «حسابات الدخول».": "The password must be at least 12 characters. Keep it somewhere safe. To recover the HR Manager's sign-in if forgotten: recovery codes from the \"Login accounts\" page.",
"إنشاء رموز استعادة مدير الموارد البشرية": "Recovery codes generated",
"استعادة كلمة مرور مدير الموارد البشرية برمز استعادة": "HR Manager password recovered with a recovery code",
"إيقاف الاستعادة مؤقتًا بعد كثرة المحاولات": "Recovery paused after too many attempts",
})
ZH.update({
"رموز الاستعادة الجديدة": "新的恢复代码",
"هذه الرموز تظهر مرة واحدة فقط ولا يمكن إعادة عرضها، ولا تُحفظ مقروءة في النظام. احفظها الآن في مكان آمن منفصل عن جهاز الفندق — كل رمز يعمل مرة واحدة لاستعادة دخول مدير الموارد البشرية إذا نسي كلمة المرور. إنشاء هذه الرموز أبطل كل الرموز السابقة.": "这些代码仅显示一次，无法再次查看，也不会以可读形式保存。请立即将其保存在酒店电脑以外的安全位置——每个代码只能使用一次，用于人力资源经理忘记密码时恢复登录。生成这些代码后，所有旧代码即刻失效。",
"حفظت الرموز — العودة للحسابات": "我已保存代码——返回账户",
"استعادة كلمة المرور": "找回密码",
"لمدير الموارد البشرية فقط: أدخل اسم المستخدم وأحد رموز الاستعادة المحفوظة وكلمة مرور جديدة. كل رمز يعمل مرة واحدة.": "仅限人力资源经理：输入用户名、一个已保存的恢复代码和新密码。每个代码只能使用一次。",
"رمز الاستعادة": "恢复代码",
"استعادة الدخول": "恢复访问",
"العودة لتسجيل الدخول": "返回登录",
"نسيت كلمة المرور؟": "忘记密码？",
"تمت استعادة كلمة المرور. سجّل الدخول بكلمة المرور الجديدة.": "密码已恢复。请使用新密码登录。",
"بيانات الاستعادة غير صحيحة.": "恢复信息不正确。",
"تم إيقاف الاستعادة مؤقتًا بعد كثرة المحاولات. حاول مرة أخرى بعد": "尝试次数过多，恢复功能已暂时停用。请稍后再试",
"رموز استعادة مدير الموارد البشرية": "人力资源经理恢复代码",
"لو نسيت كلمة مرورك، تستعيد الدخول من صفحة تسجيل الدخول برمز من رموز الاستعادة؛ كل رمز يعمل مرة واحدة. الرموز غير المستخدمة حاليًا:": "如果您忘记密码，可在登录页面使用恢复代码之一恢复登录；每个代码只能使用一次。当前未使用的代码数：",
"إنشاء رموز جديدة يبطل كل الرموز السابقة.": "生成新代码将使所有旧代码失效。",
"إنشاء رموز استعادة جديدة": "生成新的恢复代码",
"كلمة المرور يجب ألا تقل عن 12 حرفًا. احتفظ بها في مكان آمن. لاستعادة دخول مدير الموارد البشرية عند نسيانها: رموز الاستعادة من صفحة «حسابات الدخول».": "密码不得少于12个字符。请妥善保管。人力资源经理忘记密码时，可通过“登录账户”页面的恢复代码恢复登录。",
"إنشاء رموز استعادة مدير الموارد البشرية": "已生成恢复代码",
"استعادة كلمة مرور مدير الموارد البشرية برمز استعادة": "人力资源经理已使用恢复代码找回密码",
"إيقاف الاستعادة مؤقتًا بعد كثرة المحاولات": "尝试次数过多，恢复已暂停",
})

# Telegram settings reauthentication
EN.update({
"كلمة مرورك أنت (إثبات هوية قبل أي تغيير)": "Your own password (identity check before any change)",
"كلمة مرورك غير صحيحة؛ لم يُنفَّذ أي تغيير.": "Your password is incorrect; no change was made.",
})
ZH.update({
"كلمة مرورك أنت (إثبات هوية قبل أي تغيير)": "您本人的密码（任何更改前的身份验证）",
"كلمة مرورك غير صحيحة؛ لم يُنفَّذ أي تغيير.": "密码不正确；未做任何更改。",
})

# Server-side session inventory and manual termination
EN.update({
"الجلسات المفتوحة": "Open sessions",
"كل دخول ناجح يسجَّل هنا ويمكن إنهاؤه فورًا فيسقط حتى لو كان الكوكي ما زال صالحًا. بيانات المتصفح وعنوان IP وصفية من الطلب نفسه وقد لا تكون دقيقة، وليست إثباتًا لهوية جهاز.": "Every successful sign-in is recorded here and can be ended immediately; the session then dies even if its cookie is still valid. Browser and IP data are informational, taken from the request itself, may be inaccurate, and are not proof of a device's identity.",
"أنشئت": "Created",
"آخر ظهور": "Last seen",
"المتصفح": "Browser",
"عنوان IP": "IP address",
"جلستك الحالية": "your current session",
"إنهاء": "End",
"لا توجد جلسات مفتوحة.": "There are no open sessions.",
"إنهاء جلسة دخول": "Sign-in session ended",
})
ZH.update({
"الجلسات المفتوحة": "活动会话",
"كل دخول ناجح يسجَّل هنا ويمكن إنهاؤه فورًا فيسقط حتى لو كان الكوكي ما زال صالحًا. بيانات المتصفح وعنوان IP وصفية من الطلب نفسه وقد لا تكون دقيقة، وليست إثباتًا لهوية جهاز.": "每次成功登录都会记录在此，可立即终止；即使Cookie仍然有效，会话也会失效。浏览器和IP信息来自请求本身，仅供参考，可能不准确，不能作为设备身份的证明。",
"أنشئت": "创建时间",
"آخر ظهور": "最近活动",
"المتصفح": "浏览器",
"عنوان IP": "IP地址",
"جلستك الحالية": "您当前的会话",
"إنهاء": "终止",
"لا توجد جلسات مفتوحة.": "没有活动会话。",
"إنهاء جلسة دخول": "登录会话已终止",
})

# Reauthentication throttle
EN.update({
"أُوقفت هذه العملية مؤقتًا بعد كثرة محاولات كلمة المرور الخاطئة. حاول مرة أخرى بعد 30 دقيقة.": "This action is paused after too many wrong password attempts. Try again in 30 minutes.",
"إيقاف إثبات الهوية مؤقتًا بعد كثرة المحاولات": "Reauthentication paused after too many attempts",
})
ZH.update({
"أُوقفت هذه العملية مؤقتًا بعد كثرة محاولات كلمة المرور الخاطئة. حاول مرة أخرى بعد 30 دقيقة.": "密码错误次数过多，此操作已暂时停用。请30分钟后重试。",
"إيقاف إثبات الهوية مؤقتًا بعد كثرة المحاولات": "尝试次数过多，身份验证已暂停",
})

# Post-restore reconciliation
EN.update({
"مطلوب بعد استرجاع النسخة الاحتياطية": "Required after the backup restore",
"تم استرجاع نسخة احتياطية. لتأكيد هويتك، أدخل كلمة مرور النسخ الاحتياطية مع بيانات دخولك في أول تسجيل بعد الاسترجاع.": "A backup was restored. To confirm your identity, enter the backup passphrase together with your sign-in details the first time you sign in after the restore.",
"كلمة مرور النسخ الاحتياطية": "Backup passphrase",
"كلمة مرور النسخ الاحتياطية غير صحيحة.": "The backup passphrase is incorrect.",
"أُوقفت هذه العملية مؤقتًا بعد كثرة المحاولات. حاول لاحقًا.": "This operation is temporarily paused after too many attempts. Try again later.",
"مطلوب بعد ترقية النظام": "Required after the system upgrade",
"رموز الاستعادة الحالية أُنشئت قبل ترقية الأمان الأخيرة ولا تستفيد من حماية التوقيت الجديدة. أعد إنشاء رموز الاستعادة من الأسفل لإبطال كل الرموز الحالية واستبدالها برموز محمية بالكامل. لن تستطيع فتح صفحة أخرى حتى تُنجز هذا.": "The current recovery codes were created before the latest security upgrade and do not benefit from the new timing protection. Regenerate recovery codes below to invalidate every current code and replace them with fully protected ones. You cannot open another page until this is done.",
"استُرجعت نسخة احتياطية، فعادت كلمات المرور ورموز الاستعادة إلى حالتها وقت النسخة — أي رمز استُهلك بعدها قد يعمل مجددًا حتى الآن. أعد إنشاء رموز الاستعادة فورًا من الأسفل لإبطال كل الرموز القديمة، وسيُطلب من كل حساب تعيين كلمة مرور جديدة عند دخوله القادم. لن تستطيع فتح صفحة أخرى حتى تُنجز هذا.": "A backup was restored, so passwords and recovery codes returned to their state at backup time — any code consumed after it may work again until now. Regenerate the recovery codes immediately below to invalidate all old codes; every account will be asked to set a new password at its next sign-in. You cannot open any other page until this is done.",
"أعد إنشاء رموز الاستعادة أولًا بعد استرجاع النسخة الاحتياطية.": "Regenerate the recovery codes first after the backup restore.",
})
ZH.update({
"مطلوب بعد استرجاع النسخة الاحتياطية": "恢复备份后的必要操作",
"تم استرجاع نسخة احتياطية. لتأكيد هويتك، أدخل كلمة مرور النسخ الاحتياطية مع بيانات دخولك في أول تسجيل بعد الاسترجاع.": "已恢复备份。为确认您的身份，请在恢复后首次登录时连同登录信息一起输入备份密码。",
"كلمة مرور النسخ الاحتياطية": "备份密码",
"كلمة مرور النسخ الاحتياطية غير صحيحة.": "备份密码不正确。",
"أُوقفت هذه العملية مؤقتًا بعد كثرة المحاولات. حاول لاحقًا.": "尝试次数过多，此操作已暂时暂停。请稍后重试。",
"مطلوب بعد ترقية النظام": "系统升级后的必要操作",
"رموز الاستعادة الحالية أُنشئت قبل ترقية الأمان الأخيرة ولا تستفيد من حماية التوقيت الجديدة. أعد إنشاء رموز الاستعادة من الأسفل لإبطال كل الرموز الحالية واستبدالها برموز محمية بالكامل. لن تستطيع فتح صفحة أخرى حتى تُنجز هذا.": "当前恢复码是在最近一次安全升级之前创建的，无法受益于新的时间侧信道防护。请在下方重新生成恢复码，使所有现有恢复码失效并替换为完全受保护的新恢复码。在完成此操作之前，您无法打开其他页面。",
"استُرجعت نسخة احتياطية، فعادت كلمات المرور ورموز الاستعادة إلى حالتها وقت النسخة — أي رمز استُهلك بعدها قد يعمل مجددًا حتى الآن. أعد إنشاء رموز الاستعادة فورًا من الأسفل لإبطال كل الرموز القديمة، وسيُطلب من كل حساب تعيين كلمة مرور جديدة عند دخوله القادم. لن تستطيع فتح صفحة أخرى حتى تُنجز هذا.": "系统已恢复备份，密码和恢复代码已回到备份时的状态——备份后使用过的代码可能暂时再次有效。请立即在下方重新生成恢复代码以使所有旧代码失效；每个账户下次登录时都将被要求设置新密码。完成此操作前，您无法打开其他页面。",
"أعد إنشاء رموز الاستعادة أولًا بعد استرجاع النسخة الاحتياطية.": "恢复备份后请先重新生成恢复代码。",
})
EN.update({
"رصيد الإجازات": "Leave balance",
"حضور الشهر الحالي": "Attendance this month",
"آخر صافي راتب": "Latest net pay",
"سنوات الخدمة": "Years of service",
"سجل الحضور": "Attendance record",
"قسيمة الراتب": "Payslip",
})
ZH.update({
"رصيد الإجازات": "休假余额",
"حضور الشهر الحالي": "本月出勤",
"آخر صافي راتب": "最近实发工资",
"سنوات الخدمة": "工龄",
"سجل الحضور": "考勤记录",
"قسيمة الراتب": "工资条",
})
EN.update({
"اتجاهات": "Trends",
"آخر ستة أشهر": "Last six months",
"إجمالي صافي الرواتب المعتمدة (ج.م)": "Total approved net payroll (EGP)",
"أيام الحضور المعتمدة": "Approved attendance days",
"إجمالي صافي الرواتب المعتمدة خلال آخر ستة أشهر": "Total approved net payroll over the last six months",
"أيام الحضور المعتمدة خلال آخر ستة أشهر": "Approved attendance days over the last six months",
})
ZH.update({
"اتجاهات": "趋势",
"آخر ستة أشهر": "最近六个月",
"إجمالي صافي الرواتب المعتمدة (ج.م)": "已批准实发工资总额（埃及镑）",
"أيام الحضور المعتمدة": "已批准出勤天数",
"إجمالي صافي الرواتب المعتمدة خلال آخر ستة أشهر": "最近六个月已批准实发工资总额",
"أيام الحضور المعتمدة خلال آخر ستة أشهر": "最近六个月已批准出勤天数",
})
EN.update({
"القائمة": "Menu",
})
ZH.update({
"القائمة": "菜单",
})
EN.update({
"التقرير الشهري الجاهز": "Ready Monthly Report",
"تقرير شهري جاهز بخيارات محددة: علّم الأقسام المطلوبة واختر الشهر، وسيُصدَّر ملف PDF واحد يجمعها. التقرير قراءة فقط ولا يُرسَل تلقائيًا.": "A ready monthly report with set options: check the sections you want and pick the month; one PDF combines them. The report is read-only and is never sent automatically.",
"شهر التقرير": "Report month",
"محتويات التقرير الشهري": "Monthly report contents",
"تصدير PDF شهري": "Export monthly PDF",
"التقرير الشهري": "Monthly Report",
"الأقسام المختارة:": "Selected sections:",
"ملخص الرواتب": "Payroll summary",
"تفاصيل الرواتب": "Payroll detail",
"ملخص الحضور": "Attendance summary",
"تفاصيل الحضور": "Attendance detail",
"رسم إجمالي صافي الرواتب — آخر 6 أشهر": "Net payroll chart — last 6 months",
"رسم أيام الحضور المعتمدة — آخر 6 أشهر": "Approved attendance chart — last 6 months",
"مقارنة بالشهر السابق": "Previous-month comparison",
"تجميع حسب القسم": "Group by department",
"لا توجد بيانات معتمدة في هذه الفترة بعد.": "No approved data in this period yet.",
"اختر شهرًا صالحًا للتقرير الشهري.": "Choose a valid month for the monthly report.",
"خيارات التقرير الشهري غير صالحة.": "Invalid monthly report options.",
"صيغة التاريخ أو الوقت غير صحيحة.": "The date or time format is not valid.",
})
ZH.update({
"التقرير الشهري الجاهز": "月度报表",
"تقرير شهري جاهز بخيارات محددة: علّم الأقسام المطلوبة واختر الشهر، وسيُصدَّر ملف PDF واحد يجمعها. التقرير قراءة فقط ولا يُرسَل تلقائيًا.": "按月生成报表：勾选需要的部分并选择月份，将导出为一个 PDF。报表为只读，不会自动发送。",
"شهر التقرير": "报表月份",
"محتويات التقرير الشهري": "月度报表内容",
"تصدير PDF شهري": "导出月度 PDF",
"التقرير الشهري": "月度报表",
"الأقسام المختارة:": "已选部分：",
"ملخص الرواتب": "工资汇总",
"تفاصيل الرواتب": "工资明细",
"ملخص الحضور": "考勤汇总",
"تفاصيل الحضور": "考勤明细",
"رسم إجمالي صافي الرواتب — آخر 6 أشهر": "实发工资总额图表 — 最近6个月",
"رسم أيام الحضور المعتمدة — آخر 6 أشهر": "已批准出勤天数图表 — 最近6个月",
"مقارنة بالشهر السابق": "与上月比较",
"تجميع حسب القسم": "按部门分组",
"لا توجد بيانات معتمدة في هذه الفترة بعد.": "该期间尚无已批准的数据。",
"اختر شهرًا صالحًا للتقرير الشهري.": "请为月度报表选择有效月份。",
"خيارات التقرير الشهري غير صالحة.": "月度报表选项无效。",
"صيغة التاريخ أو الوقت غير صحيحة.": "日期或时间格式无效。",
})
EN.update({
"التحقق من كلمة مرور النسخ الاحتياطية بعد الاسترجاع": "Backup passphrase verified after restore",
})
ZH.update({
"التحقق من كلمة مرور النسخ الاحتياطية بعد الاسترجاع": "恢复后已验证备份密码",
})
EN.update({
"تم استرجاع نسخة احتياطية. لتأكيد هويتك، أدخل كلمة مرور النسخ الاحتياطية مع بيانات الاستعادة في أول استخدام بعد الاسترجاع.": "A backup was restored. To confirm your identity, enter the backup passphrase together with the recovery details the first time you recover after the restore.",
})
ZH.update({
"تم استرجاع نسخة احتياطية. لتأكيد هويتك، أدخل كلمة مرور النسخ الاحتياطية مع بيانات الاستعادة في أول استخدام بعد الاسترجاع.": "已恢复备份。为确认您的身份，请在恢复后首次使用恢复功能时连同恢复信息一起输入备份密码。",
})

EN.update({
    "رسم الحضور والغياب — آخر 6 أشهر": "Attendance and absence chart — last 6 months",
    "الغياب": "Absence",
    "الحضور (الشريط الأزرق): أيام بسجلات حضور معتمدة · الغياب (الشريط الأحمر): أيام غياب محتسبة في مسيرات رواتب معتمدة.": "Attendance (blue bar): days with approved attendance records · Absence (red bar): absence days charged in approved payroll runs.",
    "ملخص إجمالي للشهر — بدون تفاصيل الموظفين": "Month totals summary — no per-employee details",
    "الشهر الحالي": "Current month",
    "الشهر السابق": "Previous month",
    "لا توجد مسيرات في الفترة السابقة للمقارنة.": "No payroll runs in the previous period to compare.",
    "إجمالي الأساسي": "Total basic",
    "البدلات والحوافز": "Allowances and bonuses",
    "البدلات والحوافز وبدل الإجازات": "Allowances, bonuses and leave allowance",
    "الخصومات والجزاءات": "Deductions and sanctions",
    "السلف المخصومة": "Advances",
    "الفترة السابقة:": "Previous period:",
    "إجمالي الإجازات المؤكدة حسب النوع — بدون بيانات الموظفين": "Confirmed leave totals by type — no employee details",
    "لا توجد إجازات مؤكدة في هذا الشهر.": "No confirmed leave this month.",
        "الخصم من الرصيد": "Charged to balance",
    "التوزيع حسب القسم — صافي الرواتب": "Breakdown by department — net pay",
    "القسم": "Department",
})
ZH.update({
    "رسم الحضور والغياب — آخر 6 أشهر": "出勤与缺勤图表 — 近6个月",
    "الغياب": "缺勤",
    "الحضور (الشريط الأزرق): أيام بسجلات حضور معتمدة · الغياب (الشريط الأحمر): أيام غياب محتسبة في مسيرات رواتب معتمدة.": "出勤（蓝色柱）：有已批准考勤记录的天数 · 缺勤（红色柱）：在已批准工资表中计扣的缺勤天数。",
    "ملخص إجمالي للشهر — بدون تفاصيل الموظفين": "本月总额汇总 — 不含员工明细",
    "الشهر الحالي": "本月",
    "الشهر السابق": "上月",
    "لا توجد مسيرات في الفترة السابقة للمقارنة.": "上一期间没有工资表可供比较。",
    "إجمالي الأساسي": "基本工资总额",
    "البدلات والحوافز": "津贴与奖金",
    "البدلات والحوافز وبدل الإجازات": "津贴、奖金与假期津贴",
    "الخصومات والجزاءات": "扣款与罚款",
    "السلف المخصومة": "已扣预支款",
    "الفترة السابقة:": "上一期间：",
    "إجمالي الإجازات المؤكدة حسب النوع — بدون بيانات الموظفين": "按类型汇总的已确认请假 — 不含员工明细",
    "لا توجد إجازات مؤكدة في هذا الشهر.": "本月没有已确认的请假。",
    "عدد الإجازات": "请假次数",
    "الخصم من الرصيد": "扣减余额",
    "التوزيع حسب القسم — صافي الرواتب": "按部门分类 — 实发工资",
    "القسم": "部门",
})

# Item 47: upload picker labels + review statuses; item 48: known hotel
# department display names (display-only localization; stored names unchanged)
EN.update({
    "اختر الملف": "Choose File",
    "لم يُختر ملف بعد": "No file chosen yet",
    "جاهزة للاعتماد": "Ready for Approval",
    "قيد المراجعة": "Under Review",
    "الاستقبال": "Reception",
    "الأمن": "Security",
    "التدبير المنزلي": "Housekeeping",
    "المطبخ": "Kitchen",
    "الصيانة": "Maintenance",
    "الإدارة": "Management",
    "المطعم": "Restaurant",
    "المقهى": "Café",
    "الحسابات": "Accounts",
    "المشتريات": "Purchasing",
    "المخازن": "Stores",
    "الغسيل": "Laundry",
})
ZH.update({
    "اختر الملف": "选择文件",
    "لم يُختر ملف بعد": "尚未选择文件",
    "جاهزة للاعتماد": "待批准",
    "قيد المراجعة": "审核中",
    "الاستقبال": "前台",
    "الأمن": "安保",
    "التدبير المنزلي": "客房服务",
    "المطبخ": "厨房",
    "الصيانة": "工程维修",
        "المطعم": "餐厅",
    "المقهى": "咖啡厅",
    "الحسابات": "财务",
    "المشتريات": "采购",
    "المخازن": "仓库",
    "الغسيل": "洗衣房",
})

# Items 51/52: compact attendance review + approve-all-matching
EN.update({
    "اعتماد كل المطابق": "Approve All Matching",
    "سبب اعتماد كل المطابق": "Reason for approving all matching",
    "التفاصيل والاعتماد": "Details and Approval",
    "تم اعتماد": "Approved",
    "سجلًا جاهزًا": "ready records",
    "وتخطي": "and skipped",
    "بدون أوقات مكتملة": "without complete times",
    "اعتماد كل أيام الحضور الجاهزة": "Approve all ready attendance days",
    "يعتمد الزر السجلات «الجاهزة للاعتماد» فقط، بالأوقات المقترحة المعروضة لكل سجل، ولا يغيّر السجلات التي تحتاج مراجعة. كل يوم يُسجَّل في سجل المراجعة باسمك وبالسبب نفسه.": "The button approves only records marked Ready for Approval, using the suggested times shown for each record, and does not change records that need review. Each day is recorded in the audit log under your name with the same reason.",
})
ZH.update({
    "اعتماد كل المطابق": "批准全部匹配",
    "سبب اعتماد كل المطابق": "批准全部匹配的原因",
    "التفاصيل والاعتماد": "详情与批准",
    "تم اعتماد": "已批准",
    "سجلًا جاهزًا": "条就绪记录",
    "وتخطي": "并跳过",
    "بدون أوقات مكتملة": "因时间不完整",
    "اعتماد كل أيام الحضور الجاهزة": "批准全部就绪考勤日",
    "يعتمد الزر السجلات «الجاهزة للاعتماد» فقط، بالأوقات المقترحة المعروضة لكل سجل، ولا يغيّر السجلات التي تحتاج مراجعة. كل يوم يُسجَّل في سجل المراجعة باسمك وبالسبب نفسه.": "该按钮仅批准标记为“待批准”的记录，使用每条记录显示的提议时间，不会更改需要审核的记录。每一天都会以您的姓名和相同原因记录在审计日志中。",
})

# Item 53: advances tabs + cards
EN.update({
    "الحد": "Limit",
    "سبب الرفض:": "Rejection reason:",
    "لا توجد طلبات سلف في هذا التبويب.": "No advance requests in this tab.",
    "تبويبات السلف": "Advance tabs",
})
ZH.update({
    "الحد": "限额",
    "سبب الرفض:": "拒绝原因：",
    "لا توجد طلبات سلف في هذا التبويب.": "此标签页中没有预支申请。",
    "تبويبات السلف": "预支标签",
})

# Item 54: sidebar session group
EN.update({"الجلسة": "Session"})
ZH.update({"الجلسة": "会话"})

# Items 51/52 follow-up: bulk scope inspector + stale-scope message
EN.update({
    "يعتمد الزر كل السجلات «الجاهزة للاعتماد» ذات الأوقات المكتملة في النظام كله — وليس المعروضة في هذه الصفحة فقط — بالأوقات المقترحة المذكورة في القائمة التالية، ولا يغيّر السجلات التي تحتاج مراجعة. إن تغيّر أي سجل قبل الضغط يُرفض الاعتماد كاملًا وتُطلب مراجعة جديدة. كل يوم يُسجَّل في سجل المراجعة باسمك وبالسبب نفسه.": "The button approves ALL ready-for-review records with complete times across the whole system — not only the ones shown on this page — using the suggested times listed below, and does not change records that need review. If any record changes before you press it, the approval is refused entirely and a fresh review is required. Each day is recorded in the audit log under your name with the same reason.",
    "تغيّرت السجلات الجاهزة أو أوقاتها المقترحة بعد عرض هذه الصفحة، فلم يُعتمد أي سجل. راجع القائمة والأوقات من جديد ثم أعد المحاولة.": "The ready records or their suggested times changed after this page was displayed, so nothing was approved. Review the list and times again, then retry.",
    "السجلات التي سيعتمدها الزر": "Records the button will approve",
    "راجعها قبل الاعتماد": "review them before approving",
})
ZH.update({
    "يعتمد الزر كل السجلات «الجاهزة للاعتماد» ذات الأوقات المكتملة في النظام كله — وليس المعروضة في هذه الصفحة فقط — بالأوقات المقترحة المذكورة في القائمة التالية، ولا يغيّر السجلات التي تحتاج مراجعة. إن تغيّر أي سجل قبل الضغط يُرفض الاعتماد كاملًا وتُطلب مراجعة جديدة. كل يوم يُسجَّل في سجل المراجعة باسمك وبالسبب نفسه.": "该按钮将批准整个系统中所有时间完整的“待批准”记录——不仅仅是本页显示的记录——使用下列提议时间，不会更改需要审核的记录。如果在您点击之前任何记录发生变化，整个批准将被拒绝，需要重新审核。每一天都会以您的姓名和相同原因记录在审计日志中。",
    "تغيّرت السجلات الجاهزة أو أوقاتها المقترحة بعد عرض هذه الصفحة، فلم يُعتمد أي سجل. راجع القائمة والأوقات من جديد ثم أعد المحاولة.": "显示此页面后，待批准记录或其提议时间已发生变化，因此未批准任何记录。请重新查看列表和时间后重试。",
    "السجلات التي سيعتمدها الزر": "该按钮将批准的记录",
    "راجعها قبل الاعتماد": "批准前请查看",
})

# Item 86: security roster upcoming-week list
EN.update({
    "الورديات القادمة": "Upcoming shifts",
    "لا توجد ورديات معتمدة في هذه الفترة بعد. ارفع جدول Excel من الأعلى لإضافتها.": "No approved shifts in this period yet. Upload an Excel roster above to add them.",
    "العدد:": "Count:",
    "(قراءة فقط)": "(read-only)",
    "الوردية": "Shift",
})
ZH.update({
    "الورديات القادمة": "即将到来的班次",
    "لا توجد ورديات معتمدة في هذه الفترة بعد. ارفع جدول Excel من الأعلى لإضافتها.": "该期间暂无已批准的班次。请在上方上传 Excel 排班表以添加。",
    "العدد:": "数量：",
    "(قراءة فقط)": "（只读）",
    "الوردية": "班次",
})

# Item 87: reports library + latest files
EN.update({
    "مكتبة التقارير": "Reports library",
    "توليد التقرير": "Generate report",
    "مجاميع لكل مكون": "Totals per component",
    "مجاميع الرواتب لكل مكون، مع تفاصيل الموظفين مجمعة حسب القسم": "Payroll totals per component, with employee details grouped by department",
    "تنزيل": "Download",
    "آخر الملفات": "Latest files",
    "لا توجد ملفات محفوظة بعد. تُحفظ هنا نسخة من كل تقرير تُصدّره.": "No saved files yet. A copy of every report you export is kept here.",
    "مسيرات الرواتب ومكوناتها وصافي المستحقات": "Payroll runs, components and net dues",
    "سجلات الحضور والانصراف والغياب والوقت الإضافي": "Attendance, departure, absence and overtime records",
    "طلبات السلف وحالاتها وأقساط السداد": "Advance requests, statuses and repayment installments",
    "أرصدة الإجازات وسجلاتها": "Leave balances and records",
    "الجزاءات والمكافآت المسجلة": "Recorded penalties and bonuses",
    "كل الأقسام والبيانات في ملف واحد": "All sections and data in one file",
    "ك.ب": "KB",
})
ZH.update({
    "مكتبة التقارير": "报表库",
    "توليد التقرير": "生成报表",
    "مجاميع لكل مكون": "各构成合计",
    "مجاميع الرواتب لكل مكون، مع تفاصيل الموظفين مجمعة حسب القسم": "按构成汇总工资，员工明细按部门分组",
    "تنزيل": "下载",
    "آخر الملفات": "最新文件",
    "لا توجد ملفات محفوظة بعد. تُحفظ هنا نسخة من كل تقرير تُصدّره.": "暂无已保存的文件。您导出的每份报表都会在此保留副本。",
    "مسيرات الرواتب ومكوناتها وصافي المستحقات": "工资表、构成及应发净额",
    "سجلات الحضور والانصراف والغياب والوقت الإضافي": "出勤、下班、缺勤和加班记录",
    "طلبات السلف وحالاتها وأقساط السداد": "预支申请、状态及还款分期",
    "أرصدة الإجازات وسجلاتها": "休假余额和记录",
    "الجزاءات والمكافآت المسجلة": "已记录的处罚和奖励",
    "كل الأقسام والبيانات في ملف واحد": "所有栏目和数据在一个文件中",
    "ك.ب": "KB",
})

EN.update({"تقرير": "Report", "تقرير مخصص": "Custom report", "تقرير شهري": "Monthly report"})
ZH.update({"تقرير": "报表", "تقرير مخصص": "自定义报表", "تقرير شهري": "月度报表"})

# Item 91: clarified leave action labels (registration/confirmation/cancellation)
EN.update({
    "تسجيل الإجازة كمسودة": "Register leave as draft",
    "تأكيد الإجازة وخصم الرصيد": "Confirm leave and deduct balance",
    "إلغاء الإجازة": "Cancel leave",
})
ZH.update({
    "تسجيل الإجازة كمسودة": "登记休假为草稿",
    "تأكيد الإجازة وخصم الرصيد": "确认休假并扣减余额",
    "إلغاء الإجازة": "取消休假",
})

# Mandatory encryption for new backups: backup page error and notice.
EN.update({
    "النسخ الاحتياطي الجديد يتطلب تفعيل التشفير أولًا. عيّن كلمة سر التشفير من الأسفل.": "New backups require encryption first. Set the backup passphrase below.",
    "لن يُنشأ أي نسخ احتياطي جديد قبل إتمام هذه الخطوة.": "No new backup will be created until this step is completed.",
})
ZH.update({
    "النسخ الاحتياطي الجديد يتطلب تفعيل التشفير أولًا. عيّن كلمة سر التشفير من الأسفل.": "新备份需要先启用加密。请在下方设置备份加密密码。",
    "لن يُنشأ أي نسخ احتياطي جديد قبل إتمام هذه الخطوة.": "在完成此步骤之前,不会创建任何新备份。",
})

# Exact local AI review, owner-selected two-step confirmation.
EN.update({
'1. مراجعة التفاصيل':'1. Review details', '2. تأكيد مستقل':'2. Separate confirmation',
'المبالغ المعروضة للمراجعة':'Amounts presented for review',
'كل المبالغ بالجنيه المصري. أي تعديل بعد المراجعة يتطلب معاينة جديدة.':'All amounts are in EGP. Any change after review requires a new preview.',
'تأكيد نهائي':'Final confirmation',
'راجعت التفاصيل المعروضة وأؤكد تنفيذ هذه العملية.':'I reviewed the displayed details and confirm this operation.',
'راجعت التفاصيل وأعتمد التنفيذ':'I reviewed the details and approve execution',
'راجعت التفاصيل، انتقل للتأكيد':'Details reviewed, continue to confirmation',
'أؤكد بنفسي مراجعة تغطية كل الموظفين والأيام وحل الفجوات.':'I personally confirm reviewing all employee and day coverage and resolving gaps.',
'هذا أمر باللغة الصينية. أؤكد مرة أخرى أنني أريد تنفيذه.':'This is a Chinese-language command. I confirm again that I want it carried out.',
'هذا تأكيدك الشخصي، ولا يمكن للمساعد تحديده نيابة عنك.':'This is your personal attestation. The assistant cannot select it for you.',
'راجع التفاصيل قبل التأكيد.':'Review the details before confirmation.',
'تغيرت البيانات. جهز معاينة جديدة.':'Data changed. Prepare a new preview.',
'أساس الراتب':'Salary basis','مكافآت إدارية':'Staff rewards','جزاءات إدارية':'Staff sanctions',
'قيمة الوقت الإضافي':'Overtime Pay','خصم السلف':'Advance deduction',
})
ZH.update({
'1. مراجعة التفاصيل':'1. 审核明细', '2. تأكيد مستقل':'2. 独立确认',
'المبالغ المعروضة للمراجعة':'待审核金额',
'كل المبالغ بالجنيه المصري. أي تعديل بعد المراجعة يتطلب معاينة جديدة.':'所有金额均为埃及镑。审核后如有任何更改,必须重新生成预览。',
'تأكيد نهائي':'最终确认',
'راجعت التفاصيل المعروضة وأؤكد تنفيذ هذه العملية.':'我已审核显示的明细并确认执行此操作。',
'راجعت التفاصيل وأعتمد التنفيذ':'已审核明细并批准执行',
'راجعت التفاصيل، انتقل للتأكيد':'已审核明细,继续确认',
'أؤكد بنفسي مراجعة تغطية كل الموظفين والأيام وحل الفجوات.':'我本人确认已审核所有员工及日期的出勤覆盖情况并解决缺漏。',
'هذا أمر باللغة الصينية. أؤكد مرة أخرى أنني أريد تنفيذه.':'这是中文指令。我再次确认要执行。',
'هذا تأكيدك الشخصي، ولا يمكن للمساعد تحديده نيابة عنك.':'这是您本人的确认,助手不能代为勾选。',
'راجع التفاصيل قبل التأكيد.':'请先审核明细,再确认。',
'تغيرت البيانات. جهز معاينة جديدة.':'数据已变更。请重新生成预览。',
'أساس الراتب':'工资基数','مكافآت إدارية':'员工奖励','جزاءات إدارية':'员工处罚',
'قيمة الوقت الإضافي':'加班费','خصم السلف':'预支扣款',
})

EN.update({'الصافي بعد إعادة الحساب': 'Net pay after recalculation'})
ZH.update({'الصافي بعد إعادة الحساب': '重新计算后的实发金额'})
EN.update({'مكافأة الحضور':'Attendance bonus','مكافأة الأداء':'Performance bonus','مكافأة الإشغال':'Occupancy bonus','إضافات أخرى':'Other additions','التأمينات':'Insurance','استقطاعات أخرى':'Other deductions','صافي الراتب':'Net Pay'})
ZH.update({'مكافأة الحضور':'出勤奖金','مكافأة الأداء':'绩效奖金','مكافأة الإشغال':'入住率奖金','إضافات أخرى':'其他补贴','التأمينات':'保险','استقطاعات أخرى':'其他扣款','صافي الراتب':'实发工资'})
EN.update({'بداية الفترة':'Period start','نهاية الفترة':'Period end'})
ZH.update({'بداية الفترة':'期间开始','نهاية الفترة':'期间结束'})

# Owner-selected overtime day-list preparation interface.
EN.update({
'مراجعة أيام الوقت الإضافي': 'Overtime Days Review',
'قائمة الأيام ثم تفاصيل اليوم والتأكيد المستقل': 'Day list, then day details and separate confirmation',
'هذه شاشة تجهيز فقط. لا تحفظ ساعات أو تعتمد أو تصرف مبالغ، ولا تغير حسابات الرواتب الحالية.': 'Preparation only. This screen does not save hours, approve or pay amounts, or change existing payroll calculations.',
'اختار الموظف': 'Choose an employee', 'عرض الأيام': 'View days',

'دقائق العمل المسجلة': 'Recorded worked minutes', 'تفاصيل اليوم': 'Day details',
'لا توجد أيام مسجلة لهذا الموظف.': 'No recorded days for this employee.',
'بداية الفترة المجدولة': 'Scheduled start', 'نهاية الفترة المجدولة': 'Scheduled end',
'سجل حضور هذا اليوم غير متاح.': 'Attendance for this day is unavailable.',
'دقائق العمل ليست ساعات الوقت الإضافي المعتمدة. المقارنة تحتاج دليل حضور لنفس اليوم.': 'Worked minutes are not approved overtime hours. Comparison needs attendance evidence for the same day.',
'قبل إدخال الساعات والمراجعة النهائية': 'Before entering hours and final review',
'يلزم تحديد مصدر ومبلغ مكافأة الأداء الفعلية للشهر المختار.': 'The source and amount of the actual performance award for the selected month must be specified.',
'يلزم تحديد طريقة اختيار قاسم الساعة للأمن، 8 أو 12، دون افتراض جدول شيفتات.': 'The way to select the security hourly divisor, 8 or 12, must be specified without assuming a shift schedule.',
'الساعات اليدوية الزائدة عن دليل نفس اليوم تحتاج سببًا ثم مراجعة المسؤول المخول.': 'Manual hours above the same-day evidence need a reason and then authorized review.',
'التأكيد غير متاح حتى استكمال المدخلات': 'Confirmation unavailable until inputs are complete',
'القيم الناقصة تظل غير معروفة. لا مبلغ تقديري أو اعتماد تلقائي.': 'Missing values stay unknown. No estimated amount or automatic approval.',
})
ZH.update({
'مراجعة أيام الوقت الإضافي': '加班日期审核',
'قائمة الأيام ثم تفاصيل اليوم والتأكيد المستقل': '日期列表，然后查看当日详情并单独确认',
'هذه شاشة تجهيز فقط. لا تحفظ ساعات أو تعتمد أو تصرف مبالغ، ولا تغير حسابات الرواتب الحالية.': '此页面仅用于准备。不保存工时、不批准或支付金额，也不更改现有工资计算。',
'اختار الموظف': '选择员工', 'عرض الأيام': '查看天数',

'دقائق العمل المسجلة': '已记录的工作分钟数', 'تفاصيل اليوم': '当日详情',
'لا توجد أيام مسجلة لهذا الموظف.': '该员工暂无日期记录。',
'بداية الفترة المجدولة': '计划开始时间', 'نهاية الفترة المجدولة': '计划结束时间',
'سجل حضور هذا اليوم غير متاح.': '此日期的考勤记录不可用。',
'دقائق العمل ليست ساعات الوقت الإضافي المعتمدة. المقارنة تحتاج دليل حضور لنفس اليوم.': '工作分钟数不是已批准的加班工时。比较需要同一天的考勤依据。',
'قبل إدخال الساعات والمراجعة النهائية': '输入工时和最终审核之前',
'يلزم تحديد مصدر ومبلغ مكافأة الأداء الفعلية للشهر المختار.': '必须指定所选月份实际绩效奖金的来源和金额。',
'يلزم تحديد طريقة اختيار قاسم الساعة للأمن، 8 أو 12، دون افتراض جدول شيفتات.': '必须明确保安小时费率除数8或12的选择方式，不推定排班。',
'الساعات اليدوية الزائدة عن دليل نفس اليوم تحتاج سببًا ثم مراجعة المسؤول المخول.': '手工输入超出当日依据的工时需要原因，然后由授权人员审核。',
'التأكيد غير متاح حتى استكمال المدخلات': '输入完整之前无法确认',
'القيم الناقصة تظل غير معروفة. لا مبلغ تقديري أو اعتماد تلقائي.': '缺失数值保持未知。不估算金额，也不自动批准。',
})
EN.update({'اليوم': 'Day', 'المراجعة': 'Review'})
ZH.update({'اليوم': '日期', 'المراجعة': '审核', 'غير متاح': '不可用'})
EN.update({'تعذر اعتماد الإجازة. راجع حالة المسودة والبيانات. الرصيد السالب مسموح ولا يمنع الاعتماد.': 'Could not confirm leave. Check the draft status and data. A negative balance is allowed and does not block confirmation.'})
ZH.update({'تعذر اعتماد الإجازة. راجع حالة المسودة والبيانات. الرصيد السالب مسموح ولا يمنع الاعتماد.': '无法确认休假。请检查草稿状态和数据。允许负余额，不会因此阻止确认。'})
EN.update({'تنبيه قبل التشغيل:': 'Before you switch this on:'})
ZH.update({'تنبيه قبل التشغيل:': '启用前请注意：'})
EN.update({'تشغيل تنبيهات تيليجرام يبعت أحداث الدخول (اسم المستخدم ووقت الدخول، وإيقاف الدخول المؤقت، وأحداث النسخ الاحتياطي) إلى خدمة تيليجرام على الإنترنت على العنوان api.telegram.org. البرنامج نفسه لا يخرج إلى الإنترنت في أي وظيفة أخرى، والذكاء الاصطناعي محلي بالكامل. التنبيهات مقفولة افتراضيًا؛ لا تشغّلها إلا إذا كان صاحب الفندق موافقًا على خروج هذه الأحداث لجهة خارجية.': ' Switching Telegram alerts on sends sign-in events (the user name and the time, a temporary lockout, and backup events) to Telegram over the internet at api.telegram.org. Nothing else in the program reaches the internet, and the AI runs entirely on this computer. The alerts are off by default; switch them on only if the hotel owner agrees that these events leave the hotel.'})
ZH.update({'تشغيل تنبيهات تيليجرام يبعت أحداث الدخول (اسم المستخدم ووقت الدخول، وإيقاف الدخول المؤقت، وأحداث النسخ الاحتياطي) إلى خدمة تيليجرام على الإنترنت على العنوان api.telegram.org. البرنامج نفسه لا يخرج إلى الإنترنت في أي وظيفة أخرى، والذكاء الاصطناعي محلي بالكامل. التنبيهات مقفولة افتراضيًا؛ لا تشغّلها إلا إذا كان صاحب الفندق موافقًا على خروج هذه الأحداث لجهة خارجية.': '启用 Telegram 提醒会把登录事件（用户名与登录时间、临时锁定、备份事件）通过互联网发送到 api.telegram.org。程序的其他功能不会访问互联网，人工智能完全在本机运行。提醒默认关闭；只有在酒店业主同意这些事件发送到外部时才启用。'})
EN.update({'من أين جاء الخصم': 'Where the deduction came from', 'صفحة قراءة فقط. لا تعدّل رقمًا ولا تعتمد ولا تصرف. الأرقام من بند الراتب المحفوظ في المسير، ومن سعر كل يوم محفوظ معه.': 'Read-only. Nothing here changes a figure, approves or pays. The figures come from the saved payroll item and the price stored with each of its days.', 'سعر الدقيقة': 'Price of a minute', 'الدقائق المحتسبة': 'Charged minutes', 'مجموع السطور': 'Sum of the lines', 'المحفوظ في البند': 'Stored on the item', 'سعر اليوم': 'Price of the day', 'لا يوجد تفصيل محفوظ لهذا النوع في هذا البند.': 'No stored detail for this kind on this item.', 'إجمالي الخصومات على الكارت': 'Total deductions on the card', 'تعذر عرض تفصيل الخصم.': 'Could not show the deduction detail.'})
ZH.update({'من أين جاء الخصم': '扣减从哪里来', 'صفحة قراءة فقط. لا تعدّل رقمًا ولا تعتمد ولا تصرف. الأرقام من بند الراتب المحفوظ في المسير، ومن سعر كل يوم محفوظ معه.': '只读页面，不修改数字、不批准、不支付。数字来自已保存的工资条目及与其一同保存的每日价格。', 'سعر الدقيقة': '每分钟价格', 'الدقائق المحتسبة': '计入分钟', 'مجموع السطور': '各行合计', 'المحفوظ في البند': '条目中保存的金额', 'سعر اليوم': '当日价格', 'لا يوجد تفصيل محفوظ لهذا النوع في هذا البند.': '此条目没有保存该类型的明细。', 'إجمالي الخصومات على الكارت': '卡片上的扣减合计', 'تعذر عرض تفصيل الخصم.': '无法显示扣减明细。'})
EN.update({'أساس الأجر المحفوظ': 'Saved pay basis', 'أيام الشهر': 'Days in the month', 'الكمية': 'Quantity', 'دقيقة': 'minute', 'ساعات اليوم': 'Hours in a day'})
ZH.update({'أساس الأجر المحفوظ': '已保存的工资基数', 'أيام الشهر': '当月天数', 'الكمية': '数量', 'دقيقة': '分钟', 'ساعات اليوم': '每日工时'})
EN.update({'الرصيد المتاح': 'Available balance'})
ZH.update({'الرصيد المتاح': '可用余额'})
EN.update({'الرصيد بعد التأكيد': 'Balance after confirming', 'تنبيه: سيصبح الرصيد سالبًا. يمكنك الاعتماد رغم ذلك.': 'Warning: the balance will become negative. You can still confirm.'})
ZH.update({'الرصيد بعد التأكيد': '确认后的余额', 'تنبيه: سيصبح الرصيد سالبًا. يمكنك الاعتماد رغم ذلك.': '提醒：余额将变为负数。仍可继续确认。'})

# Employee-first leave workbench labels.
EN.update({'ملف الإجازات للموظف': 'Employee leave profile', 'ابدأ بالموظف ثم راجع الأيام والأرصدة المتاحة لصلاحيتك.': 'Start with an employee, then review the days and balances available to your role.', 'تجهيز بيانات اليوم ليس طلب إجازة معتمدًا، ولا يخصم رصيدًا أو يصرف مبلغًا.': 'Preparing day evidence is not an approved leave request and does not debit a balance or pay money.', 'طلب الإجازة يخص الموظف المحدد. المساعد يجهز الطلب، ومدير الموارد البشرية يراجعه ويعتمده. هذه الصفحة لا تفعل دورة الطلب الجديدة بعد.': 'A leave request concerns the selected employee. The assistant prepares it and the HR manager reviews and approves it. This page does not yet enable the new request workflow.', 'عرض ملف الموظف': 'Show employee profile', 'الأرصدة المسجلة بالأيام': 'Recorded day balances', 'الرصيد من دفتر الحركات الحالي، وليس استحقاقًا جديدًا أو مبلغًا للصرف.': 'The balance is from the current transaction ledger, not a new entitlement or payout amount.', 'لا توجد أنواع رصيد مسجلة.': 'No balance types recorded.', 'بيانات الأيام المسجلة': 'Recorded day evidence', 'حضور مؤكد': 'Explicitly confirmed present', 'غير معروف': 'Unknown', 'لا توجد بيانات أيام مسجلة في الفترة. الأيام الناقصة تظل غير معروفة.': 'No day evidence recorded in this period. Missing days remain unknown.', 'حدد فترة صريحة لا تزيد عن سنة لعرض الأيام، دون افتراض دورة شهرية.': 'Select an explicit period of no more than one year to view days, without assuming a monthly cycle.', 'تعديل بيانات اليوم ومراجعته البشرية قيد الربط. لا يوجد اعتماد أو خصم تلقائي.': 'Day editing and human review are being integrated. There is no automatic approval or debit.'})
ZH.update({'ملف الإجازات للموظف': '员工休假档案', 'ابدأ بالموظف ثم راجع الأيام والأرصدة المتاحة لصلاحيتك.': '先选择员工，再查看您权限范围内的日期和余额。', 'تجهيز بيانات اليوم ليس طلب إجازة معتمدًا، ولا يخصم رصيدًا أو يصرف مبلغًا.': '准备当日资料并不代表已批准休假，不扣减余额也不支付款项。', 'طلب الإجازة يخص الموظف المحدد. المساعد يجهز الطلب، ومدير الموارد البشرية يراجعه ويعتمده. هذه الصفحة لا تفعل دورة الطلب الجديدة بعد.': '休假申请属于所选员工。助理准备申请，人力资源经理审核并批准。此页面尚未启用新的申请流程。', 'عرض ملف الموظف': '显示员工档案', 'الأرصدة المسجلة بالأيام': '已记录的天数余额', 'الرصيد من دفتر الحركات الحالي، وليس استحقاقًا جديدًا أو مبلغًا للصرف.': '余额来自现有流水账，不代表新增权益或应支付金额。', 'لا توجد أنواع رصيد مسجلة.': '暂无余额类型。', 'بيانات الأيام المسجلة': '已记录的日期资料', 'حضور مؤكد': '已明确确认出勤', 'غير معروف': '未知', 'لا توجد بيانات أيام مسجلة في الفترة. الأيام الناقصة تظل غير معروفة.': '此期间没有日期资料。缺失日期仍为未知。', 'حدد فترة صريحة لا تزيد عن سنة لعرض الأيام، دون افتراض دورة شهرية.': '请选择不超过一年的明确期间以查看日期，不推定月度周期。', 'تعديل بيانات اليوم ومراجعته البشرية قيد الربط. لا يوجد اعتماد أو خصم تلقائي.': '当日资料编辑及人工审核尚在接入中，不会自动批准或扣减。'})
EN.update({
'مراجعة تجهيز بيانات اليوم':'Day Evidence Preparation Review',
'هذا تسجيل بيانات يوم فقط، وليس طلب إجازة أو اعتماد خصم من الرصيد.':'This records day evidence only, not a leave request or approval to debit a balance.',
'لم يتم تسجيل أي تغيير.':'No change was recorded.',
'انتهت المراجعة أو تغيرت البيانات أو الصلاحية، أو توجد فترة مقفلة أو إجازة مرتبطة. افتح ملف الموظف وراجع البيانات من جديد. لا تعاد المحاولة تلقائيًا.':'The review expired, data or authority changed, or the period is closed or linked to leave. Open the employee profile and review again. No automatic retry.',
'تم تسجيل تجهيز بيانات اليوم.':'Day evidence preparation was recorded.',
'المراجعة المحفوظة:':'Saved revision:',
'لم يخصم رصيد ولم يعتمد طلب إجازة.':'No balance was debited and no leave request approved.',
'البيان السابق':'Previous day evidence','البيان المقترح':'Proposed day evidence',
'راجعت بيانات اليوم وأريد تسجيلها فقط.':'I reviewed the day evidence and want only to record it.',
'تأكيد تسجيل بيانات اليوم':'Confirm recording day evidence',
'تجهيز بيانات يوم للمراجعة':'Prepare day evidence for review',
'اختار بيان اليوم صراحة. تسجيله لا يعتمد طلب إجازة ولا يخصم الرصيد.':'Select the day evidence explicitly. Recording it does not approve a leave request or debit a balance.',
'خارج الخدمة':'Outside employment','الشهادة':'Certificate','مراجعة بيانات اليوم':'Review day evidence',
})
ZH.update({
'مراجعة تجهيز بيانات اليوم':'当日资料准备审核',
'هذا تسجيل بيانات يوم فقط، وليس طلب إجازة أو اعتماد خصم من الرصيد.':'此操作仅记录当日资料，不是休假申请，也不批准扣减余额。',
'لم يتم تسجيل أي تغيير.':'未记录任何更改。',
'انتهت المراجعة أو تغيرت البيانات أو الصلاحية، أو توجد فترة مقفلة أو إجازة مرتبطة. افتح ملف الموظف وراجع البيانات من جديد. لا تعاد المحاولة تلقائيًا.':'审核已过期、资料或权限已更改，或期间已关闭或关联休假。请打开员工档案重新审核，不会自动重试。',
'تم تسجيل تجهيز بيانات اليوم.':'已记录当日资料准备。',
'المراجعة المحفوظة:':'已保存版本：',
'لم يخصم رصيد ولم يعتمد طلب إجازة.':'未扣减余额，也未批准休假申请。',
'البيان السابق':'之前的当日资料','البيان المقترح':'拟议的当日资料',
'راجعت بيانات اليوم وأريد تسجيلها فقط.':'我已审核当日资料，仅希望记录这些资料。',
'تأكيد تسجيل بيانات اليوم':'确认记录当日资料',
'تجهيز بيانات يوم للمراجعة':'准备当日资料以供审核',
'اختار بيان اليوم صراحة. تسجيله لا يعتمد طلب إجازة ولا يخصم الرصيد.':'请明确选择当日资料。记录资料不会批准休假申请或扣减余额。',
'خارج الخدمة':'不在雇佣期间','الشهادة':'证明','مراجعة بيانات اليوم':'审核当日资料',
})
EN.update({'نعم':'Yes','لا':'No',
'المصدر المطلوب هو ملف البصمة وإكسلات الحضور والإجازات من الأقسام. المطابق يسجل بعد تحديد قواعد المطابقة، والمختلف يعرض للمراجعة. لا توجد دورة تقديم طلب إجازة جديدة.':'The inputs are a fingerprint file and department attendance and leave spreadsheets. Matching records will be registered after match rules are specified; discrepancies go to review. There is no new leave-request submission workflow.',
'استيراد الملفات ومراجعة الفروق قيد التجهيز. لا تسجيل تلقائي أو خصم رصيد من هذه الصفحة.':'File import and discrepancy review are being prepared. This page performs no automatic registration or balance debit.'})
ZH.update({'نعم':'是','لا':'否',
'المصدر المطلوب هو ملف البصمة وإكسلات الحضور والإجازات من الأقسام. المطابق يسجل بعد تحديد قواعد المطابقة، والمختلف يعرض للمراجعة. لا توجد دورة تقديم طلب إجازة جديدة.':'输入为指纹文件以及各部门的考勤和休假表格。明确匹配规则后将登记匹配记录，差异交由人工审核。不新增休假申请提交流程。',
'استيراد الملفات ومراجعة الفروق قيد التجهيز. لا تسجيل تلقائي أو خصم رصيد من هذه الصفحة.':'文件导入和差异审核正在准备中。此页面不会自动登记或扣减余额。'})

# Approved settings organization, no configuration scope beyond existing routes.
EN.update({
'الإعدادات':'Settings','اللغة والحساب وإدارة النظام في مكان واحد':'Language, account and system management in one place',
'عام':'General','تُحفظ على هذا المتصفح':'Saved in this browser','حسابي':'My account','تغيير':'Change','إعداد':'Set up',
'حماية البيانات':'Data protection','لمدير الموارد البشرية فقط':'HR Manager only','نسخة احتياطية مشفرة':'Encrypted backup',
'فتح':'Open','استعادة نسخة':'Restore a backup','الإدارة':'Management','حسابات المستخدمين':'User accounts',
'إدارة':'Manage','استرداد الحساب':'Account recovery','سجل العمليات على النظام':'System activity log',
'معلومات النظام':'System information','للعرض فقط':'Read only','الفندق':'Hotel','المنطقة الزمنية':'Time zone','القاهرة':'Cairo',
})
ZH.update({
'الإعدادات':'设置','اللغة والحساب وإدارة النظام في مكان واحد':'在一处管理语言、账户和系统',
'عام':'通用','تُحفظ على هذا المتصفح':'保存在此浏览器中','حسابي':'我的账户','تغيير':'更改','إعداد':'设置',
'حماية البيانات':'数据保护','لمدير الموارد البشرية فقط':'仅限人力资源经理','نسخة احتياطية مشفرة':'加密备份',
'فتح':'打开','استعادة نسخة':'恢复备份','الإدارة':'管理','حسابات المستخدمين':'用户账户',
'إدارة':'管理','استرداد الحساب':'账户恢复','سجل العمليات على النظام':'系统操作日志',
'معلومات النظام':'系统信息','للعرض فقط':'只读','الفندق':'酒店','المنطقة الزمنية':'时区','القاهرة':'开罗',
})

# Manual opening review, selected grouped entry. No apply endpoint.
EN.update({
'الأرصدة الافتتاحية اليدوية':'Manual opening balances','أرصدة الموظف الثلاثة معًا، ثم المراجعة.':'Enter all three employee balances, then review.',
'هذه الخطوة تحفظ مسودة للمراجعة فقط. لا تضيف رصيدًا معتمدًا ولا تغيّر دفتر الحركات.':'This saves a review draft only. It does not approve balances or change the ledger.',
'تاريخ البداية هو اليوم الذي يبدأ منه الحساب بعد الرصيد المدخل. ترحيل السالب منفصل، والخانة الفارغة ليست صفرًا.':'The start date is when calculation begins after the entered balance. Negative carry is separate. Blank is not zero.',
'لم تُحفظ المجموعة.':'The group was not saved.','راجع القيم والموظف والصلاحية، ثم أعد المراجعة. لا توجد محاولة تلقائية.':'Check the values, employee and permission, then review again. There is no automatic retry.',
'راجع الأرصدة الافتتاحية':'Review opening balances','بداية الرصيد':'Balance start','بداية الأرصدة':'Balances start','ملاحظة المراجعة':'Review note',
'سنوي A':'Annual A','أسبوعي W':'Weekly W','رسمي H':'Holiday H','مراجعة الأرصدة':'Review balances','إدخال مجموعة أخرى':'Enter another group',
'حُفظت مسودات المراجعة دون اعتماد الأرصدة. الاعتماد والربط النهائي بالحساب قيد التجهيز.':'Review drafts saved without approving balances. Approval and final calculation integration are being prepared.'})
ZH.update({
'الأرصدة الافتتاحية اليدوية':'手动期初余额','أرصدة الموظف الثلاثة معًا، ثم المراجعة.':'一起输入员工的三类余额，然后审核。',
'هذه الخطوة تحفظ مسودة للمراجعة فقط. لا تضيف رصيدًا معتمدًا ولا تغيّر دفتر الحركات.':'此步骤仅保存审核草稿，不批准余额，也不更改台账。',
'تاريخ البداية هو اليوم الذي يبدأ منه الحساب بعد الرصيد المدخل. ترحيل السالب منفصل، والخانة الفارغة ليست صفرًا.':'开始日期表示在所输入余额基础上开始计算的日期。负数结转单独处理，空白不表示零。',
'لم تُحفظ المجموعة.':'未保存此组数据。','راجع القيم والموظف والصلاحية، ثم أعد المراجعة. لا توجد محاولة تلقائية.':'请检查数值、员工和权限，然后重新审核。不会自动重试。',
'راجع الأرصدة الافتتاحية':'审核期初余额','بداية الرصيد':'余额起始日期','بداية الأرصدة':'余额开始日期','ملاحظة المراجعة':'审核备注',
'سنوي A':'年假 A','أسبوعي W':'周休 W','رسمي H':'节假日 H','مراجعة الأرصدة':'审核余额','إدخال مجموعة أخرى':'输入另一组',
'حُفظت مسودات المراجعة دون اعتماد الأرصدة. الاعتماد والربط النهائي بالحساب قيد التجهيز.':'已保存审核草稿，但未批准余额。批准流程和最终计算关联仍在准备中。'})

EN.update({'مجموعات المراجعة المحفوظة':'Saved review groups',
'آخر 20 مجموعة، دون اعتماد أو اختيار تلقائي للأحدث.':'Latest 20 groups, without approval or automatic latest-group selection.',
'وقت الحفظ':'Saved at','مرجع المجموعة':'Group reference','فتح المجموعة المحفوظة':'Open saved group'})
ZH.update({'مجموعات المراجعة المحفوظة':'已保存的审核组',
'آخر 20 مجموعة، دون اعتماد أو اختيار تلقائي للأحدث.':'最近20组，不代表批准，也不会自动选择最新组。',
'وقت الحفظ':'保存时间','مرجع المجموعة':'组编号','فتح المجموعة المحفوظة':'打开已保存组'})

EN.update({'وقت الحفظ بالقاهرة':'Saved at, Cairo'})
ZH.update({'وقت الحفظ بالقاهرة':'保存时间，开罗'})

EN.update({
'تأكيد مصدر الأرصدة':'Confirm opening source','تأكيد المصدر لا يضيف رصيدًا إلى دفتر الحركات ولا يسمح بالصرف. لا تُستبدل الحركات القديمة تلقائيًا.':'Confirming a source does not credit the ledger or permit cashout. Existing transactions are not replaced automatically.',
'الإعدادات المحددة: التأمين والعمر 50 مفعّلان، الغياب يخصم من السنوي، المرضي لا يخصم من السنوي ولا يضيف الرسمي، سنة ميلادية، أساس سنوي نسبي، تنبيهات مرضي 90 و180.':'Defined settings: insurance and age 50 enabled, unpaid absence reduces annual accrual, sick leave does not reduce annual accrual or credit holidays, calendar year, prorated annual basis, sick alerts at 90 and 180.',
'نسخة الإعدادات':'Policy version','اختر نسخة الإعدادات':'Choose a policy version','مراجعة المصدر والإعدادات':'Review source and settings','حفظ نسخة الإعدادات المحددة ومراجعتها':'Save and review the defined settings',
'تم تأكيد المصدر للمراجعة الحسابية فقط، دون ترحيل محاسبي إلى دفتر الحركات.':'Source confirmed for calculation review only. No ledger posting.',
'راجع الأرصدة والإعدادات قبل التأكيد. تعديل الإعدادات لا يعيد حساب الشهور المغلقة.':'Review balances and settings before confirming. Changing settings does not recalculate closed months.',
'يوجد مصدر مؤكد سابق. التأكيد يستبدل اختيار المصدر مع الاحتفاظ بالتاريخ، ولا يعدل دفتر الحركات.':'A confirmed source exists. Confirmation replaces the selection and preserves its history, without changing the ledger.',
'سبب تأكيد المصدر':'Source confirmation reason','أؤكد القيم واختيار المصدر، دون صرف أو ترحيل محاسبي':'I confirm the values and source selection, without cashout or posting',
'حُفظت قيم الأرصدة. تأكيد المصدر خطوة منفصلة ولا يغير دفتر الحركات.':'Opening values saved. Source confirmation is separate and does not change the ledger.'})
ZH.update({
'تأكيد مصدر الأرصدة':'确认期初余额来源','تأكيد المصدر لا يضيف رصيدًا إلى دفتر الحركات ولا يسمح بالصرف. لا تُستبدل الحركات القديمة تلقائيًا.':'确认来源不会增加台账余额，也不允许兑现。现有记录不会自动替换。',
'الإعدادات المحددة: التأمين والعمر 50 مفعّلان، الغياب يخصم من السنوي، المرضي لا يخصم من السنوي ولا يضيف الرسمي، سنة ميلادية، أساس سنوي نسبي، تنبيهات مرضي 90 و180.':'规定设置：启用保险年限及50岁规则，无薪缺勤减少年假累积，病假不减少年假累积且不增加节假日额度，自然年，按比例年度基数，病假提醒为90和180天。',
'نسخة الإعدادات':'政策版本','اختر نسخة الإعدادات':'选择政策版本','مراجعة المصدر والإعدادات':'审核来源和设置','حفظ نسخة الإعدادات المحددة ومراجعتها':'保存并审核规定设置',
'تم تأكيد المصدر للمراجعة الحسابية فقط، دون ترحيل محاسبي إلى دفتر الحركات.':'来源已确认，仅供计算审核，未记入台账。',
'راجع الأرصدة والإعدادات قبل التأكيد. تعديل الإعدادات لا يعيد حساب الشهور المغلقة.':'确认前请审核余额和设置。修改设置不会重新计算已关闭月份。',
'يوجد مصدر مؤكد سابق. التأكيد يستبدل اختيار المصدر مع الاحتفاظ بالتاريخ، ولا يعدل دفتر الحركات.':'已有确认来源。确认将替换来源选择并保留历史，不更改台账。',
'سبب تأكيد المصدر':'来源确认原因','أؤكد القيم واختيار المصدر، دون صرف أو ترحيل محاسبي':'确认数值及来源选择，不兑现也不记账',
'حُفظت قيم الأرصدة. تأكيد المصدر خطوة منفصلة ولا يغير دفتر الحركات.':'已保存期初数值。来源确认是独立步骤，不更改台账。'})

EN.update({
'تجهيز ومراجعة فقط. لا تسجيل حضور أو خصم رصيد أو صرف. ملف البصمة غير متاح في هذه الخطوة.':'Preparation and review only. No attendance registration, balance deduction or cashout. Fingerprint review is not available in this step.',
'تُستخدم المصادر المؤكدة صراحةً. الأيام المجهولة لا تعني حضورًا، والحقول الفارغة للتأمين لا تعني صفرًا.':'Uses explicitly confirmed sources. Unknown days do not mean presence, and blank insurance fields do not mean zero.',
'تعذر تجهيز الملف أو مراجعته. راجع المصدر والفترة والقيم ثم أعد المحاولة صراحةً.':'Could not prepare or review the workbook. Check the source, period and values, then retry explicitly.',
'تعذر الاعتماد: ملفات الأقسام التالية غير مستوردة لهذا الشهر:':'Cannot approve: these department files are not imported for this month:','يجب استيراد الملف قبل اعتماد الرواتب.':'Import the file before approving payroll.','أيام تنتظر قرار الموارد البشرية':'Days waiting for an HR decision','استيراد واعتماد من ملف القسم':'Import and approve from the department file','اعتماد الأيام من ملف القسم':'Approve days from the department file','تسجيل':'Register','تعذر استيراد الملف.':'The file could not be imported.','تفاصيل':'Details','دون تغيير':'Unchanged','قرار':'Decision','كل حرف يُعتمد حسب تصنيفه. ما يخالف البصمة أو الرصيد يُعرض للموارد البشرية ولا يُعتمد تلقائيًا. إعادة الاستيراد لا تغيّر ما سُجّل.':'Each code is approved by its classification. Anything that conflicts with the punch or the balance is shown to HR and is not approved automatically. Importing again does not change what was recorded.','للمراجعة':'For review','مرفوض لأن الشهر مغلق أو معتمد':'Refused because the month is closed or approved','معتمد من ملف القسم':'Approved from the department file','الرصيد غير كافٍ':'Balance not enough','رمز إجازة مع بصمة':'Leave code with a punch','رمز إجازة مع غياب في البصمة':'Leave code with a punch absence','حضور دون بصمة':'Presence without a punch','مشكلة في البصمة':'Punch problem','حضور 5 ساعات أو أقل':'Presence of 5 hours or less','إجازة رسمية غير مسجلة':'Official holiday not listed','يخالف المسجل':'Differs from the register','خارج مدة الخدمة':'Outside the service period','التسجيل ممنوع':'Registration blocked','خانة فارغة':'Blank cell','حُفظت مراجعة ملف القسم':'Department return review saved','مرجع المراجعة':'Review reference','عدد الأيام':'Day count',
'لم تُسجل الأيام في الحضور أو دفتر الحركات. مطابقة البصمة والمراجعة النهائية خطوة لاحقة.':'Days were not registered in attendance or the ledger. Fingerprint matching and final review are a later step.',
'اختر القسم':'Choose a department','عرض المصادر المؤكدة':'Show confirmed sources','مصادر الملف وأدلة الاستحقاق':'Workbook sources and entitlement evidence',
'اختر الموظفين صراحةً. تاريخ تقييم العمر داخل كل شهر مطلوب، وسنوات التأمين الحالية تُدخل من الدليل ولا تُحسب من مدة الخدمة.':'Select employees explicitly. An age evaluation date within each month is required. Enter current insurance years from evidence, not service tenure.',
'تاريخ تقييم العمر':'Age evaluation date','تنزيل ملف القسم للمراجعة':'Download department review workbook',
'لا توجد مصادر مؤكدة صالحة في القسم. أكمل الأرصدة الافتتاحية أولًا.':'No valid confirmed sources in this department. Complete opening sources first.',
'إعادة ملف القسم بعد التعبئة':'Return the completed department workbook',
'مرجع التصدير هو الجزء بين department- و.xlsx في اسم الملف. تعديل البيانات المحمية أو تغير المصدر يرفض الملف بدل التسجيل.':'The export reference is between department- and .xlsx in the filename. Protected-data edits or source changes cause refusal, not registration.',
'مرجع التصدير':'Export reference','ملف القسم':'Department workbook','مراجعة ملف القسم المعاد':'Review returned department workbook'})
ZH.update({
'ملفات الأقسام':'部门工作簿','تجهيز ومراجعة فقط. لا تسجيل حضور أو خصم رصيد أو صرف. ملف البصمة غير متاح في هذه الخطوة.':'仅供准备和审核。不登记考勤、不扣余额、不兑现。本步骤不提供指纹审核。',
'تُستخدم المصادر المؤكدة صراحةً. الأيام المجهولة لا تعني حضورًا، والحقول الفارغة للتأمين لا تعني صفرًا.':'仅使用明确确认的来源。未知日期不代表出勤，保险空白不代表零。',
'تعذر تجهيز الملف أو مراجعته. راجع المصدر والفترة والقيم ثم أعد المحاولة صراحةً.':'无法准备或审核工作簿。请检查来源、期间和数值后明确重试。',
'تعذر الاعتماد: ملفات الأقسام التالية غير مستوردة لهذا الشهر:':'无法批准：本月以下部门文件尚未导入：','يجب استيراد الملف قبل اعتماد الرواتب.':'批准工资前必须先导入该文件。','أيام تنتظر قرار الموارد البشرية':'等待人事决定的日期','استيراد واعتماد من ملف القسم':'从部门文件导入并批准','اعتماد الأيام من ملف القسم':'按部门文件批准日期','تسجيل':'登记','تعذر استيراد الملف.':'无法导入该文件。','تفاصيل':'详情','دون تغيير':'无变化','قرار':'决定','كل حرف يُعتمد حسب تصنيفه. ما يخالف البصمة أو الرصيد يُعرض للموارد البشرية ولا يُعتمد تلقائيًا. إعادة الاستيراد لا تغيّر ما سُجّل.':'每个代码按其分类批准。与打卡或余额冲突的日期会交给人事处理，不会自动批准。再次导入不会更改已登记的内容。','للمراجعة':'待审核','مرفوض لأن الشهر مغلق أو معتمد':'因本月已关闭或已批准而拒绝','معتمد من ملف القسم':'已按部门文件批准','الرصيد غير كافٍ':'余额不足','رمز إجازة مع بصمة':'请假代码但有打卡','رمز إجازة مع غياب في البصمة':'请假代码但打卡缺勤','حضور دون بصمة':'出勤但无打卡','مشكلة في البصمة':'打卡异常','حضور 5 ساعات أو أقل':'出勤5小时或以下','إجازة رسمية غير مسجلة':'未登记的法定假日','يخالف المسجل':'与已登记内容不一致','خارج مدة الخدمة':'不在服务期内','التسجيل ممنوع':'禁止登记','خانة فارغة':'空白单元格','حُفظت مراجعة ملف القسم':'部门回传审核已保存','مرجع المراجعة':'审核编号','عدد الأيام':'天数',
'لم تُسجل الأيام في الحضور أو دفتر الحركات. مطابقة البصمة والمراجعة النهائية خطوة لاحقة.':'日期未登记到考勤或台账。指纹匹配和最终审核将在后续步骤进行。',
'اختر القسم':'选择部门','عرض المصادر المؤكدة':'显示已确认来源','مصادر الملف وأدلة الاستحقاق':'工作簿来源和额度证据',
'اختر الموظفين صراحةً. تاريخ تقييم العمر داخل كل شهر مطلوب، وسنوات التأمين الحالية تُدخل من الدليل ولا تُحسب من مدة الخدمة.':'请明确选择员工。每月需填写当月年龄评估日期。当前保险年限须根据证据输入，不以工龄推算。',
'تاريخ تقييم العمر':'年龄评估日期','تنزيل ملف القسم للمراجعة':'下载部门审核工作簿',
'لا توجد مصادر مؤكدة صالحة في القسم. أكمل الأرصدة الافتتاحية أولًا.':'本部门没有有效的已确认来源。请先完成期初来源。',
'إعادة ملف القسم بعد التعبئة':'回传填写后的部门工作簿',
'مرجع التصدير هو الجزء بين department- و.xlsx في اسم الملف. تعديل البيانات المحمية أو تغير المصدر يرفض الملف بدل التسجيل.':'导出编号为文件名中 department- 与 .xlsx 之间的部分。修改受保护数据或来源变更将拒绝工作簿，而非登记。',
'مرجع التصدير':'导出编号','ملف القسم':'部门工作簿','مراجعة ملف القسم المعاد':'审核回传部门工作簿'})

EN.update({'أول 200 يوم محفوظ للمراجعة، لا تُعد موافقة على التسجيل.':'First 200 saved days for review, not approval to register.', 'مرجع الخلية':'Cell reference'})
ZH.update({'أول 200 يوم محفوظ للمراجعة، لا تُعد موافقة على التسجيل.':'前200个已保存日期仅供审核，不表示批准登记。', 'مرجع الخلية':'单元格位置'})

EN.update({'مرجع الخلية الأصلي':'Original source cell','إجازة سنوية':'Annual leave','راحة أسبوعية':'Weekly rest','إجازة رسمية':'Public holiday leave','إجازة مرضية':'Sick leave','غياب بدون أجر':'Unpaid absence'})
ZH.update({'مرجع الخلية الأصلي':'原始来源单元格','إجازة سنوية':'年假','راحة أسبوعية':'每周休息','إجازة رسمية':'节假日休假','إجازة مرضية':'病假','غياب بدون أجر':'无薪缺勤'})

EN.update({
'تجهيز ومراجعة فقط. لا تسجيل حضور أو خصم رصيد أو صرف. البصمات تجمع حسب التاريخ فقط دون تحديد الدخول والخروج أو الوردية.':'Preparation and review only. No attendance registration, balance deduction or cashout. Punches are grouped by calendar date, without assigning in/out direction or a shift.',
'مراجعة ملف القسم والبصمة':'Department and fingerprint review',
'لا توجد موافقة تسجيل. أول 200 يوم وأول 50 ملاحظة وبصمة غير مرتبطة للعرض، والأصل محفوظ للمراجعة.':'No registration approval. Shows the first 200 days and first 50 notes and unmatched punches. Original evidence is retained for review.',
'ملاحظات المصدر':'Source notes','بصمات غير مرتبطة':'Unmatched punches','البصمات حسب التاريخ':'Calendar-date punches',
'لا توجد بصمة مقروءة في هذا التاريخ':'No readable punch on this calendar date','مصدر غير مقروء، لا يعني غيابًا':'Unreadable source, not proof of absence',
'إجازة مسجلة بلا بصمة، ليست اختلافًا بذاتها':'Explicit leave without a punch is not itself a discrepancy','يوم القسم غير معروف':'Unknown department day',
'مؤكد بالمقارنة مع البصمة':'Confirmed by comparison with fingerprint','حالة المزامنة':'Sync status','مزامنة الأجهزة تجريبية ومغلقة افتراضيًا. هذه الصفحة تعرض الحالة فقط ولا تنقل أي بيانات.':'Device sync is experimental and off by default. This page only shows the status and moves no data.','دور هذا الجهاز':'Role of this device','الجهاز الرئيسي':'Main device','جهاز ثانوي':'Secondary device','رقم عصر الاستعادة':'Restore epoch','تحتاج مراجعة الوردية والاتجاه والمصدر':'Needs shift, direction and source review','ملاحظة من المصدر الأصلي':'Original source note','بصمة غير مرتبطة':'Unmatched punch','الوظيفة والقسم وساعات العمل اليومية تعدل من الجهاز الرئيسي فقط':'Position, department and daily hours are edited on the main device only','سنوات التأمينات وتاريخ الإدخال وتاريخ الميلاد تُدخل من الجهاز الرئيسي فقط':'Insurance years, the date entered and the birth date are entered on the main device only',
'ارفع ملف القسم المعاد وملف البصمة الأصلي. الربط بالكود أو رقم جهاز البصمة المسجل فقط، دون تخمين بالأسماء.':'Upload the returned department workbook and original fingerprint file. Links use registered employee codes or fingerprint IDs only, not name guesses.',
'ملف البصمة الأصلي':'Original fingerprint file','مراجعة المصدرين دون تسجيل':'Review both sources without registration'})
ZH.update({
'تجهيز ومراجعة فقط. لا تسجيل حضور أو خصم رصيد أو صرف. البصمات تجمع حسب التاريخ فقط دون تحديد الدخول والخروج أو الوردية.':'仅供准备和审核。不登记考勤、不扣余额、不兑现。指纹按自然日期分组，不指定上下班方向或班次。',
'مراجعة ملف القسم والبصمة':'部门与指纹审核',
'لا توجد موافقة تسجيل. أول 200 يوم وأول 50 ملاحظة وبصمة غير مرتبطة للعرض، والأصل محفوظ للمراجعة.':'未批准登记。显示前200个日期及前50条备注和未匹配指纹，原始证据已保存供审核。',
'ملاحظات المصدر':'来源备注','بصمات غير مرتبطة':'未匹配指纹','البصمات حسب التاريخ':'自然日期指纹',
'لا توجد بصمة مقروءة في هذا التاريخ':'此自然日期没有可读指纹','مصدر غير مقروء، لا يعني غيابًا':'来源不可读，不证明缺勤',
'إجازة مسجلة بلا بصمة، ليست اختلافًا بذاتها':'明确休假但无指纹本身不构成差异','يوم القسم غير معروف':'部门日期状态未知',
'مؤكد بالمقارنة مع البصمة':'已与指纹比对确认','حالة المزامنة':'同步状态','مزامنة الأجهزة تجريبية ومغلقة افتراضيًا. هذه الصفحة تعرض الحالة فقط ولا تنقل أي بيانات.':'设备同步为试验功能，默认关闭。本页只显示状态，不传输任何数据。','دور هذا الجهاز':'本设备角色','الجهاز الرئيسي':'主设备','جهاز ثانوي':'从设备','رقم عصر الاستعادة':'恢复纪元编号','تحتاج مراجعة الوردية والاتجاه والمصدر':'需要审核班次、方向和来源','ملاحظة من المصدر الأصلي':'原始来源备注','بصمة غير مرتبطة':'未匹配指纹','الوظيفة والقسم وساعات العمل اليومية تعدل من الجهاز الرئيسي فقط':'职位、部门和每日工时只能在主设备上修改','سنوات التأمينات وتاريخ الإدخال وتاريخ الميلاد تُدخل من الجهاز الرئيسي فقط':'保险年数、录入日期和出生日期只能在主设备上录入',
'ارفع ملف القسم المعاد وملف البصمة الأصلي. الربط بالكود أو رقم جهاز البصمة المسجل فقط، دون تخمين بالأسماء.':'请上传回传部门工作簿及原始指纹文件。仅按已登记员工编号或指纹编号匹配，不按姓名猜测。',
'ملف البصمة الأصلي':'原始指纹文件','مراجعة المصدرين دون تسجيل':'审核两个来源，不登记'})

EN.update({'لا توجد موافقة تسجيل. العرض مقسم إلى صفحات، وليس مراجعة كاملة. الأصل محفوظ للمراجعة.':'No registration approval. This is a paged view, not a complete review. Original evidence is retained.','الأيام':'Days'})
ZH.update({'لا توجد موافقة تسجيل. العرض مقسم إلى صفحات، وليس مراجعة كاملة. الأصل محفوظ للمراجعة.':'未批准登记。此为分页显示，并非完整审核。原始证据已保存。',})

EN.update({'المراجعات المحفوظة':'Saved reviews','السجل للمراجعة فقط، ولا يعني أن المصدر ما زال صالحًا أو أن التسجيل معتمد.':'History is for review only. It does not mean the source is still current or registration is approved.','فتح المراجعة':'Open review','لا توجد مراجعات محفوظة في الحالة الحالية.':'No saved reviews in the current state.','مراجعات أقدم':'Older reviews'})
ZH.update({'المراجعات المحفوظة':'已保存审核','السجل للمراجعة فقط، ولا يعني أن المصدر ما زال صالحًا أو أن التسجيل معتمد.':'历史记录仅供审核，不表示来源仍有效或已批准登记。','فتح المراجعة':'打开审核','لا توجد مراجعات محفوظة في الحالة الحالية.':'当前状态没有已保存审核。','مراجعات أقدم':'更早审核'})

EN.update({'العرض مقسم إلى صفحات من الأيام المحفوظة، ولا يُعد موافقة على التسجيل.':'Saved days are shown in pages. This is not registration approval.'})
ZH.update({'العرض مقسم إلى صفحات من الأيام المحفوظة، ولا يُعد موافقة على التسجيل.':'已保存日期分页显示，不代表批准登记。'})

EN.update({'مراجعات ملفات الأقسام المحفوظة':'Saved department workbook reviews','مراجعات البصمة المحفوظة':'Saved fingerprint reviews'})
ZH.update({'مراجعات ملفات الأقسام المحفوظة':'已保存部门工作簿审核','مراجعات البصمة المحفوظة':'已保存指纹审核'})

EN.update({'نسخ سياسة الإجازات':'Leave policy versions','حفظ نسخة إعدادات فقط. لا تفعيل تلقائي، ولا تغيير للمصادر المختارة أو الأشهر المغلقة أو الأرصدة. مراجعة أثر إعادة الحساب خطوة مستقلة لم تُنفذ هنا.':'Save a settings version only. No automatic activation or changes to selected sources, closed months or balances. Recalculation impact review is a separate step, not implemented here.','اختر نسخة البداية صراحةً. لا تُختار أحدث نسخة تلقائيًا.':'Choose a base version explicitly. The latest version is never selected automatically.','نسخة البداية':'Base version','اختر نسخة البداية':'Choose a base version','عرض الإعدادات':'Show settings','ابدأ بتهيئة الإعدادات المعتمدة من شاشة الأرصدة الافتتاحية.':'First initialize the approved defaults from manual opening balances.','سبب التعديل':'Reason for change','مراجعة التغييرات قبل الحفظ':'Review changes before saving','قبل':'Before','بعد':'After','حُفظت نسخة مستقلة. لم تُفعّل ولم تُبدّل المصادر السابقة.':'A separate version was saved. It was not activated and previous sources were not replaced.','أؤكد حفظ نسخة الإعدادات المعروضة فقط، دون تفعيل أو إعادة حساب':'I confirm saving only the displayed settings version, without activation or recalculation','تأكيد حفظ نسخة مستقلة':'Confirm separate version save','يناير إلى ديسمبر':'January to December','الاستحقاق الفعلي':'Actual earned entitlement','الفئة الكاملة':'Full annual tier','استحقاق 30 يومًا بعد 10 سنوات تأمين':'30-day tier after 10 insured years','استحقاق 30 يومًا من عمر 50 سنة':'30-day tier from age 50','استبعاد الغياب بدون أجر من استحقاق السنوي':'Exclude unpaid absence from annual accrual','استبعاد المرضي من استحقاق السنوي':'Exclude sick days from annual accrual','تصفير الرصيد عند المخالصة':'Zero the balance at settlement','هذا الخيار ملغى. الغياب بدون أجر والمرضي لا يخصمان من استحقاق السنوي.':'This option is retired. Unpaid absence and sick leave do not reduce annual entitlement.','أساس سنة الإجازات':'Leave year basis','أساس استحقاق نهاية السنة':'Year-end entitlement basis','إضافة الرسمي أثناء المرضي':'Credit public holidays during sick leave','حدود تنبيه المرضي':'Sick-day alert thresholds','تعذر تجهيز السياسة أو حفظها. راجع القيم والصلاحية ثم حاول صراحةً.':'Could not prepare or save the policy. Check the values and permission, then retry explicitly.','سنة الإجازة من 1 يناير إلى 31 ديسمبر.':'The leave year runs from 1 January to 31 December.'})
ZH.update({'نسخ سياسة الإجازات':'休假政策版本','حفظ نسخة إعدادات فقط. لا تفعيل تلقائي، ولا تغيير للمصادر المختارة أو الأشهر المغلقة أو الأرصدة. مراجعة أثر إعادة الحساب خطوة مستقلة لم تُنفذ هنا.':'仅保存设置版本，不自动启用，不改变已选来源、已关闭月份或余额。重新计算影响审核为尚未实现的独立步骤。','اختر نسخة البداية صراحةً. لا تُختار أحدث نسخة تلقائيًا.':'请明确选择基础版本，不自动选择最新版本。','نسخة البداية':'基础版本','اختر نسخة البداية':'选择基础版本','عرض الإعدادات':'显示设置','ابدأ بتهيئة الإعدادات المعتمدة من شاشة الأرصدة الافتتاحية.':'请先在期初余额页面初始化已批准默认设置。','سبب التعديل':'更改原因','مراجعة التغييرات قبل الحفظ':'保存前审核更改','قبل':'更改前','بعد':'更改后','حُفظت نسخة مستقلة. لم تُفعّل ولم تُبدّل المصادر السابقة.':'已保存独立版本，未启用，也未替换之前的来源。','أؤكد حفظ نسخة الإعدادات المعروضة فقط، دون تفعيل أو إعادة حساب':'我确认仅保存显示的设置版本，不启用，也不重新计算','تأكيد حفظ نسخة مستقلة':'确认保存独立版本','يناير إلى ديسمبر':'一月至十二月','الاستحقاق الفعلي':'实际累计权益','الفئة الكاملة':'完整年假档次','استحقاق 30 يومًا بعد 10 سنوات تأمين':'投保满十年后为三十天档次','استحقاق 30 يومًا من عمر 50 سنة':'年满五十岁后为三十天档次','استبعاد الغياب بدون أجر من استحقاق السنوي':'年假累计排除无薪缺勤','استبعاد المرضي من استحقاق السنوي':'年假累计排除病假','تصفير الرصيد عند المخالصة':'结算时清零余额','هذا الخيار ملغى. الغياب بدون أجر والمرضي لا يخصمان من استحقاق السنوي.':'此选项已停用。无薪缺勤和病假不扣减年假额度。','أساس سنة الإجازات':'休假年度依据','أساس استحقاق نهاية السنة':'年末权益依据','إضافة الرسمي أثناء المرضي':'病假期间累计法定假日','حدود تنبيه المرضي':'病假提醒阈值','تعذر تجهيز السياسة أو حفظها. راجع القيم والصلاحية ثم حاول صراحةً.':'无法准备或保存政策，请检查值和权限后明确重试。','سنة الإجازة من 1 يناير إلى 31 ديسمبر.':'休假年度为1月1日至12月31日。'})

EN.update({'حُفظت السياسة أو أُعيد استخدام النسخة المطابقة. لم تُفعّل ولم تُبدّل المصادر السابقة.':'The policy was saved or an identical version was reused. It was not activated and previous sources were not replaced.','تأكيد حفظ السياسة دون تفعيل':'Confirm policy save without activation'})
ZH.update({'حُفظت السياسة أو أُعيد استخدام النسخة المطابقة. لم تُفعّل ولم تُبدّل المصادر السابقة.':'政策已保存或已复用相同版本。未启用，也未替换之前的来源。','تأكيد حفظ السياسة دون تفعيل':'确认保存政策，不启用'})

EN.update({'الإعدادات مطابقة لنسخة محفوظة. التأكيد يعيد استخدام هذه النسخة ولا ينشئ نسخة إضافية.':'These settings match a saved version. Confirmation reuses that version and does not create another version.'})
ZH.update({'الإعدادات مطابقة لنسخة محفوظة. التأكيد يعيد استخدام هذه النسخة ولا ينشئ نسخة إضافية.':'这些设置与已保存版本相同。确认将复用该版本，不创建其他版本。'})

EN.update({
'معاينة أثر السياسة على الأيام المكتسبة':'Preview policy impact on earned days',
'مقارنة افتراضية بأثر رجعي، تشمل الأشهر المغلقة داخل الفترة. لا تعدل أي سجل مغلق، ولا تغير المصادر أو الأرصدة القابلة للاستخدام. لا تتضمن الإفراج أو التسوية أو تنبيهات المرضي.':'Hypothetical retroactive comparison, including closed months in the period. It changes no closed records, sources or usable balances. Release, settlement and sick alerts are excluded.',
'يلزم سجل كامل لكل أيام العمل ودليل الفئة لكل شهر من يناير إلى الشهر المختار، حتى الأشهر السابقة للتعيين أو رصيد البداية. القيمة الفارغة للتأمين تعني غير معلوم، وليست صفرًا.':'Complete employed-day records and tier evidence are required for every month from January through the selected month, including months before hire or the opening basis. Blank insurance means unknown, not zero.',
'عرض المصادر':'Show sources','تاريخ تقييم العمر':'Age evaluation date','سنوات التأمين الحالية':'Current insured years','معاينة الأيام فقط':'Preview days only',
'نتيجة افتراضية، ليست إعادة حساب معتمدة':'Hypothetical result, not an approved recalculation','الأشهر المغلقة المشمولة افتراضيًا':'Closed months included hypothetically','لا توجد سجلات إغلاق في الفترة.':'No closed-month records in this period.','الفرق':'Difference'})
ZH.update({
'معاينة أثر السياسة على الأيام المكتسبة':'预览政策对已累计天数的影响',
'مقارنة افتراضية بأثر رجعي، تشمل الأشهر المغلقة داخل الفترة. لا تعدل أي سجل مغلق، ولا تغير المصادر أو الأرصدة القابلة للاستخدام. لا تتضمن الإفراج أو التسوية أو تنبيهات المرضي.':'假设性追溯比较，包括期间内已关闭的月份。不更改已关闭记录、来源或可用余额。不包含释放、结算或病假提醒。',
'يلزم سجل كامل لكل أيام العمل ودليل الفئة لكل شهر من يناير إلى الشهر المختار، حتى الأشهر السابقة للتعيين أو رصيد البداية. القيمة الفارغة للتأمين تعني غير معلوم، وليست صفرًا.':'需要完整的在职日期记录，以及从一月到所选月份每个月的档次证据，包括入职或期初日期之前的月份。保险年限留空表示未知，不是零。',
'عرض المصادر':'显示来源','تاريخ تقييم العمر':'年龄评估日期','سنوات التأمين الحالية':'当前保险年限','معاينة الأيام فقط':'仅预览天数',
'نتيجة افتراضية، ليست إعادة حساب معتمدة':'假设结果，不是已批准的重新计算','الأشهر المغلقة المشمولة افتراضيًا':'假设比较包含的已关闭月份','لا توجد سجلات إغلاق في الفترة.':'该期间无已关闭月份记录。','الفرق':'差额'})

EN.update({'الأرقام المعروضة مقربة إلى منزلتين فقط؛ يُحسب الفرق قبل التقريب.':'Displayed numbers are rounded to two decimal places. The difference is calculated before rounding.'})
ZH.update({'الأرقام المعروضة مقربة إلى منزلتين فقط؛ يُحسب الفرق قبل التقريب.':'显示值四舍五入为两位小数。差额在四舍五入前计算。'})

EN.update({'أيام مكتسبة حتى':'Earned days through','ليست أرصدة متاحة أو مُفرجًا عنها.':'These are not available or released balances.'})
ZH.update({'أيام مكتسبة حتى':'截至该日的累计天数','ليست أرصدة متاحة أو مُفرجًا عنها.':'这些不是可用或已释放余额。'})

EN.update({'تغير غير صفري أقل من 0.01 يوم؛ القيمة الدقيقة أدناه.':'Nonzero change below 0.01 day. Exact value below.','القيم الدقيقة بالأيام':'Exact values in days'})
ZH.update({'تغير غير صفري أقل من 0.01 يوم؛ القيمة الدقيقة أدناه.':'变化不为零且小于0.01天。精确值如下。','القيم الدقيقة بالأيام':'精确天数'})

EN.update({'كل نموذج يعاين الموظف المعروض فقط. تُعرض المصادر الحالية المطابقة لنسخة البداية فقط؛ لا تُستعاد نسخة قديمة لمجرد المطابقة. الحد المحلي 300 مصدر.':'Each form previews only the displayed employee. Only current sources matching the base version are listed. Older matching sources are not restored. Local limit: 300 sources.','اختر القسم':'Choose a department'})
ZH.update({'كل نموذج يعاين الموظف المعروض فقط. تُعرض المصادر الحالية المطابقة لنسخة البداية فقط؛ لا تُستعاد نسخة قديمة لمجرد المطابقة. الحد المحلي 300 مصدر.':'每个表单仅预览显示的员工。仅列出与基础版本匹配的当前来源。不恢复旧的匹配来源。本地限制为300个来源。','اختر القسم':'选择部门'})

EN.update({'تفسير الرصيد والإفراج والمطابقة':'Balance, Release and Reconciliation','هذا تفسير للمصادر، وليس اعتماد رصيد متاح. يظهر الرصيد الافتتاحي مرة واحدة، والاستعمال المسجل مرة واحدة. دفتر الحركات مستقل ولا يُضاف إلى السيناريو أو يُخصم منه.':'This explains the sources, not approved available credit. Opening and registered usage appear once each. The ledger stays separate and is not added to or subtracted from the scenario.','تأكيد مصدر البداية لا يثبت الإفراج عن رصيده أو مطابقة تداخله مع دفتر الحركات. الرصيد الحالي والمتاح غير مثبتين حتى تُحسم هذه النقاط.':'Confirming the opening source does not establish its release or reconcile overlap with the ledger. Current and available balances remain unestablished until these points are settled.','عرض أدلة الفترة':'Show period evidence','يلزم سجل كامل للأيام وأدلة الفئة من يناير إلى الشهر المختار. التأمين الفارغ غير معلوم وليس صفرًا.':'Complete day records and tier evidence are required from January through the selected month. Blank insurance is unknown, not zero.','تاريخ تقييم الإفراج':'Release evaluation date','عرض تفسير الرصيد دون تسجيل':'Show balance explanation without posting','الرصيد الحالي والمتاح غير مثبتين':'Current and available balances are not established','بداية مختارة':'Selected opening','مكتسب':'Earned','مكتسب مؤهل للإفراج':'Earned eligible for release','مكتسب محتجز':'Held earned days','استعمال مسجل':'Registered usage','سيناريو المكتسب':'Earned scenario','سيناريو المؤهل للإفراج':'Release-eligible scenario','دفتر مستقل غير مضاف':'Separate ledger, not added','حتى التطابق المرتبط صراحةً مرشح مراجعة فقط، ولا يسمح بالمقاصة.':'Even an explicitly linked match is only a review candidate and does not permit netting.','عدد روابط التداخل المرشحة':'Overlap candidate count','عدد حركات الدفتر المستقل':'Separate ledger row count','كل روابط التداخل بما فيها غير المحسومة':'All overlap links, including unresolved links','لا تسجيل أو مقاصة أو تغيير في دفتر الحركات.':'No posting, netting or ledger changes.'})
ZH.update({'تفسير الرصيد والإفراج والمطابقة':'余额、释放与核对说明','هذا تفسير للمصادر، وليس اعتماد رصيد متاح. يظهر الرصيد الافتتاحي مرة واحدة، والاستعمال المسجل مرة واحدة. دفتر الحركات مستقل ولا يُضاف إلى السيناريو أو يُخصم منه.':'此处解释来源，不批准可用余额。期初和已登记使用各计一次。分类账独立保留，不加入或扣减假设结果。','تأكيد مصدر البداية لا يثبت الإفراج عن رصيده أو مطابقة تداخله مع دفتر الحركات. الرصيد الحالي والمتاح غير مثبتين حتى تُحسم هذه النقاط.':'确认期初来源不代表余额已释放，也不代表与分类账的重叠已核对。在这些问题解决之前，当前和可用余额仍未确定。','عرض أدلة الفترة':'显示期间证据','يلزم سجل كامل للأيام وأدلة الفئة من يناير إلى الشهر المختار. التأمين الفارغ غير معلوم وليس صفرًا.':'需要从一月到所选月份的完整日期记录和档次证据。保险留空表示未知，不是零。','تاريخ تقييم الإفراج':'释放评估日期','عرض تفسير الرصيد دون تسجيل':'显示余额说明，不记账','الرصيد الحالي والمتاح غير مثبتين':'当前和可用余额未确定','بداية مختارة':'所选期初','مكتسب':'已累计','مكتسب مؤهل للإفراج':'符合释放条件的累计天数','مكتسب محتجز':'暂扣累计天数','استعمال مسجل':'已登记使用','سيناريو المكتسب':'累计假设结果','سيناريو المؤهل للإفراج':'符合释放条件的假设结果','دفتر مستقل غير مضاف':'独立分类账，不加入','حتى التطابق المرتبط صراحةً مرشح مراجعة فقط، ولا يسمح بالمقاصة.':'即使明确关联的匹配也仅是待审候选，不允许抵销。','عدد روابط التداخل المرشحة':'重叠候选数量','عدد حركات الدفتر المستقل':'独立分类账行数','كل روابط التداخل بما فيها غير المحسومة':'全部重叠关联，包括未确定关联','لا تسجيل أو مقاصة أو تغيير في دفتر الحركات.':'不记账、不抵销、不更改分类账。'})
EN.update({'لم ينته أول شهر عمل تقويمي كامل؛ المكتسب السنوي محتجز.':'The first complete calendar work month has not ended. Annual earned days remain held.','دليل إكمال أول شهر عمل تقويمي غير محسوم؛ لا إفراج.':'Completion of the first calendar work month is not established. No release.','تصنيف دفتر الحركات غير محسوم؛ إجماليه غير معروف وليس صفرًا.':'The ledger category is unresolved. Its total is unknown, not zero.'})
ZH.update({'لم ينته أول شهر عمل تقويمي كامل؛ المكتسب السنوي محتجز.':'首个完整工作日历月尚未结束，累计年假仍暂扣。','دليل إكمال أول شهر عمل تقويمي غير محسوم؛ لا إفراج.':'尚未证明已完成首个完整工作日历月，不释放。','تصنيف دفتر الحركات غير محسوم؛ إجماليه غير معروف وليس صفرًا.':'分类账类别未确定，总数未知，不是零。'})

EN.update({'سيناريو افتراضي مع كامل البداية، ليس رصيدًا مفرجًا':'Hypothetical scenario with full opening, not released credit'})
ZH.update({'سيناريو افتراضي مع كامل البداية، ليس رصيدًا مفرجًا':'包含全部期初的假设结果，不是已释放余额'})
EN.update({'عدد رموز الاستعمال الخام، وليس استعمالًا متحققًا':'Raw usage-code count, not verified usage','عدد خام دون تعارض مرتبط مكتشف، ليس اعتمادًا':'Raw count with no detected linked conflict, not approval','غير محسوم':'Unresolved','توجد قيمة سالبة؛ لم تُحذف أو تُحوّل إلى صفر، ولا تُعد مطابقة معتمدة.':'A negative value is present. It was not removed or clamped to zero and is not an approved reconciliation.','سجل مرتبط للمراجعة':'Linked record for review','رابط صريح متوافق ظاهريًا، غير مُسوّى':'Apparently consistent explicit link, not reconciled','سجل ملغى يحتاج مراجعة':'Cancelled record requiring review','تعارض مرتبط غير محسوم':'Unresolved linked conflict','حركات مرتبطة':'Linked ledger rows','أيام سجل مرتبطة':'Linked register days','توجد أدلة مرتبطة متعارضة أو ناقصة؛ راجع السجل الأصلي.':'Linked evidence is conflicting or incomplete. Review the original record.','السجل ملغى، لكن أيامه ما زالت مرتبطة بسجل الأيام.':'The record is cancelled, but its days remain linked in the register.','الخصم كسري ولا يطابق عدد أيام كاملة دون توزيع صريح.':'The charge is fractional and cannot match whole days without explicit allocation.','السجل المرتبط غير مؤكد.':'The linked record is not confirmed.','كمية السجل غير صالحة؛ بقيت ظاهرة للمراجعة.':'The record amount is invalid and remains visible for review.','هوية الموظف أو نوع اليوم لا يطابق السجل المرتبط.':'The employee identity or day type does not match the linked record.','هوية حركة الدفتر لا تطابق السجل المرتبط.':'The ledger row identity does not match the linked record.','تغطية الأيام المرتبطة ناقصة أو متعارضة.':'Linked day coverage is incomplete or conflicting.','عدد حركات الاستعمال أو كميتها لا يطابق السجل.':'The usage row count or amount does not match the record.'})
ZH.update({'عدد رموز الاستعمال الخام، وليس استعمالًا متحققًا':'原始使用代码数量，不是已核实使用','عدد خام دون تعارض مرتبط مكتشف، ليس اعتمادًا':'未发现关联冲突的原始数量，不代表批准','غير محسوم':'未确定','توجد قيمة سالبة؛ لم تُحذف أو تُحوّل إلى صفر، ولا تُعد مطابقة معتمدة.':'存在负值，未删除或归零，不代表已批准核对。','سجل مرتبط للمراجعة':'待审关联记录','رابط صريح متوافق ظاهريًا، غير مُسوّى':'明确关联表面一致，尚未核对','سجل ملغى يحتاج مراجعة':'已取消记录，需要审查','تعارض مرتبط غير محسوم':'关联冲突未确定','حركات مرتبطة':'关联分类账行','أيام سجل مرتبطة':'关联登记日期','توجد أدلة مرتبطة متعارضة أو ناقصة؛ راجع السجل الأصلي.':'关联证据存在冲突或不完整，请审查原始记录。','السجل ملغى، لكن أيامه ما زالت مرتبطة بسجل الأيام.':'记录已取消，但日期仍关联在登记表中。','الخصم كسري ولا يطابق عدد أيام كاملة دون توزيع صريح.':'扣除数为小数，未经明确分配无法对应完整日期。','السجل المرتبط غير مؤكد.':'关联记录未确认。','كمية السجل غير صالحة؛ بقيت ظاهرة للمراجعة.':'记录数量无效，保留显示供审查。','هوية الموظف أو نوع اليوم لا يطابق السجل المرتبط.':'员工身份或日期类型与关联记录不符。','هوية حركة الدفتر لا تطابق السجل المرتبط.':'分类账行身份与关联记录不符。','تغطية الأيام المرتبطة ناقصة أو متعارضة.':'关联日期覆盖不完整或有冲突。','عدد حركات الاستعمال أو كميتها لا يطابق السجل.':'使用行数量或金额与记录不符。'})
EN.update({'السجل يتجاوز فترة المقارنة؛ لم يُوزع على الفترة تلقائيًا.':'The record crosses the comparison period. No automatic allocation was made.','نوع السجل لا يتتبع رصيدًا.':'The record type does not track a balance.','ربط نوع الإجازة بتصنيف الرصيد غير فريد.':'The leave-type to balance-category mapping is not unique.','تصنيف رصيد السجل غير محسوم.':'The record balance category is unresolved.','مدة السجل تتجاوز نطاق المراجعة المحلية.':'The record duration exceeds the local review scope.','الأيام المخصومة والتقويمية غير متطابقة.':'Charged days and calendar days disagree.','توجد حركة مرتبطة من نوع غير متوقع.':'A linked transaction has an unexpected type.','السجل مؤكد وله حركة عكسية مرتبطة.':'The record is confirmed but has a linked reversal.','الحركة العكسية للسجل الملغى ناقصة أو مختلفة.':'The cancelled record reversal is missing or differs.'})
ZH.update({'السجل يتجاوز فترة المقارنة؛ لم يُوزع على الفترة تلقائيًا.':'记录跨越比较期间，未自动分配。','نوع السجل لا يتتبع رصيدًا.':'记录类型不跟踪余额。','ربط نوع الإجازة بتصنيف الرصيد غير فريد.':'请假类型与余额类别的映射不唯一。','تصنيف رصيد السجل غير محسوم.':'记录余额类别未确定。','مدة السجل تتجاوز نطاق المراجعة المحلية.':'记录时长超出本地审查范围。','الأيام المخصومة والتقويمية غير متطابقة.':'扣除天数与日历天数不一致。','توجد حركة مرتبطة من نوع غير متوقع.':'关联交易类型异常。','السجل مؤكد وله حركة عكسية مرتبطة.':'记录已确认，但存在关联冲销。','الحركة العكسية للسجل الملغى ناقصة أو مختلفة.':'已取消记录的冲销缺失或不一致。'})
EN.update({'معاينة سياسة أساس الأجر':'Pay-Basis Policy Preview','معاينة افتراضية فقط، لا تعديل أو اعتماد أو دفع. لا تثبت أهلية صرف الإجازات أو اعتماد ساعات الوقت الإضافي أو اكتمال الحضور.':'Hypothetical preview only. No changes, approval or payment. It does not establish leave cashout eligibility, overtime approval or attendance completeness.','القيم من بند راتب محفوظ، وليست الراتب الحالي للموظف. مكافأة الأداء هي القيمة المحفوظة لهذا الشهر، وقد تكون صفرًا افتراضيًا؛ ليست دليل تقييم معتمد أو استحقاق مؤكد.':'Values come from a saved payroll item, not the employee current salary. Performance bonus is the saved amount for this month and may default to zero. It is not proof of an approved evaluation or confirmed entitlement.','مسير محفوظ':'Saved payroll run','بند محفوظ':'Saved payroll item','حالة المسير':'Run status','أيام الشهر الفعلية':'Actual calendar month days','أساسي الشهر المحفوظ':'Saved full-month basic salary','الأساسي المستحق المحفوظ':'Saved payable basic salary','الكاش والإضافي يُحسبان على الراتب الأساسي فقط؛ مكافأة الأداء ومكافآت الحضور والإشغال والأخرى ومكافآت الموظفين غير داخلة في هذا الأساس.':'Leave cashout and overtime are calculated on basic salary only. Performance, attendance, occupancy, other and staff bonuses are not part of this basis.','أيام كاش افتراضية، ليست رصيدًا معتمدًا':'Hypothetical cashout days, not approved credit','ساعات الوقت الإضافي يدوية، ليست معتمدة':'Manual overtime hours, not approved','مقسوم ساعات سعر الإضافي، ليس جدول ورديات':'Hourly-rate divisor, not a shift schedule','اختر صراحةً':'Choose explicitly','معاينة دون تعديل الراتب':'Preview without changing payroll','مقارنة افتراضية دون اعتماد':'Hypothetical comparison, no approval','سعر يوم الأساسي على أيام الشهر':'Basic daily rate using actual month days','أساس الكاش والإضافي':'Cashout and overtime basis','سعر يوم الكاش على 30':'Cashout daily rate using 30 days','قيمة الكاش الافتراضية قبل التقريب':'Hypothetical cashout amount before rounding','سعر ساعة الوقت الإضافي الافتراضي':'Hypothetical overtime hourly rate','الوقت الإضافي الافتراضي قبل التقريب':'Hypothetical overtime amount before rounding','الوقت الإضافي المحفوظ دون تعديل':'Stored overtime amount, unchanged','مكافآت أخرى مستبعدة من الأساس':'Other bonuses excluded from the basis','الساعات 8 و9 و12 مقسوم سعر فقط. الزيادة عن حضور نفس اليوم تحتاج مراجعة منفصلة وسببًا عند المنح؛ هذه الشاشة لا تمنحها.':'8, 9 and 12 are rate divisors only. Hours beyond same-day attendance need separate review and a reason when awarded. This screen awards nothing.','القيمة الدقيقة قبل التقريب':'Exact value before rounding'})
ZH.update({'معاينة سياسة أساس الأجر':'工资基数政策预览','معاينة افتراضية فقط، لا تعديل أو اعتماد أو دفع. لا تثبت أهلية صرف الإجازات أو اعتماد ساعات الوقت الإضافي أو اكتمال الحضور.':'仅为假设预览，不修改、不批准、不付款。不证明休假兑现资格、加班批准或考勤完整。','القيم من بند راتب محفوظ، وليست الراتب الحالي للموظف. مكافأة الأداء هي القيمة المحفوظة لهذا الشهر، وقد تكون صفرًا افتراضيًا؛ ليست دليل تقييم معتمد أو استحقاق مؤكد.':'数值来自已保存工资项，不是员工当前工资。绩效奖金是本月已保存数值，可能默认为零，不证明已批准评估或已确认权益。','مسير محفوظ':'已保存工资表','بند محفوظ':'已保存工资项','أيام الشهر الفعلية':'当月实际天数','أساسي الشهر المحفوظ':'已保存全月基本工资','الأساسي المستحق المحفوظ':'已保存应付基本工资','الكاش والإضافي يُحسبان على الراتب الأساسي فقط؛ مكافأة الأداء ومكافآت الحضور والإشغال والأخرى ومكافآت الموظفين غير داخلة في هذا الأساس.':'休假兑现和加班仅按基本工资计算。绩效、考勤、入住率、其他奖金和员工奖励均不计入此基数。','أيام كاش افتراضية، ليست رصيدًا معتمدًا':'假设兑现天数，不是已批准余额','ساعات الوقت الإضافي يدوية، ليست معتمدة':'手动加班小时，未批准','مقسوم ساعات سعر الإضافي، ليس جدول ورديات':'小时费率除数，不是排班','اختر صراحةً':'明确选择','معاينة دون تعديل الراتب':'预览，不更改工资','مقارنة افتراضية دون اعتماد':'假设比较，未批准','سعر يوم الأساسي على أيام الشهر':'按当月实际天数计算基本日薪','أساس الكاش والإضافي':'兑现和加班基数','سعر يوم الكاش على 30':'按30天计算兑现日薪','قيمة الكاش الافتراضية قبل التقريب':'舍入前假设兑现数额','سعر ساعة الوقت الإضافي الافتراضي':'假设加班小时费率','الوقت الإضافي الافتراضي قبل التقريب':'舍入前假设加班金额','الوقت الإضافي المحفوظ دون تعديل':'已保存加班金额，未更改','مكافآت أخرى مستبعدة من الأساس':'不计入基数的其他奖金','الساعات 8 و9 و12 مقسوم سعر فقط. الزيادة عن حضور نفس اليوم تحتاج مراجعة منفصلة وسببًا عند المنح؛ هذه الشاشة لا تمنحها.':'8、9、12仅为费率除数。超过同日考勤的小时数需单独审查并在发放时说明原因。本页面不发放任何款项。','القيمة الدقيقة قبل التقريب':'舍入前精确值'})

EN.update({'مكافأة الأداء المحفوظة لهذا الشهر (للعرض فقط)':'Saved performance bonus for this month (display only)'})
ZH.update({'مكافأة الأداء المحفوظة لهذا الشهر (للعرض فقط)':'本月已保存绩效奖金（仅供显示）'})

EN.update({'العرض مقرب إلى منزلتين؛ القيمة غير المقربة في التفاصيل.':'Display rounded to two decimals. Unrounded values are in the details.','قيمة الكاش الافتراضية، عرض مقرب':'Hypothetical cashout amount, rounded display','الوقت الإضافي الافتراضي، عرض مقرب':'Hypothetical overtime amount, rounded display'})
ZH.update({'العرض مقرب إلى منزلتين؛ القيمة غير المقربة في التفاصيل.':'显示值四舍五入至两位小数。未舍入值见详情。','قيمة الكاش الافتراضية، عرض مقرب':'假设兑现数额，已舍入显示','الوقت الإضافي الافتراضي، عرض مقرب':'假设加班金额，已舍入显示'})
EN.update({'مقارنة الوقت الإضافي اليوم دون اعتماد':'Same-Day Overtime Comparison (no approval)','هذه معاينة للمراجعة فقط. لا تحفظ ساعات أو سببًا، ولا تعتمد أو تمنح أو تدفع إضافيًا.':'Review preview only. No hours or reason are saved. No overtime is approved, awarded or paid.','مكافأة الأداء قيمة محفوظة قد تكون صفرًا افتراضيًا؛ ليست تقييمًا معتمدًا. المقسوم 8 أو9 أو12 للسعر فقط، وليس جدول ورديات.':'Performance is a saved amount that may default to zero, not an approved evaluation. 8, 9 and 12 are rate divisors only, not shift schedules.','اليوم داخل شهر المسير':'Day within the saved payroll month','سبب الساعات الزائدة، لا يعد اعتمادًا':'Reason for excess hours, not approval','عرض المقارنة دون حفظ':'Show comparison without saving','تفاصيل نفس اليوم قبل المراجعة المستقلة':'Same-day details before separate review','المقارنة التشخيصية هي دقائق العمل المعتمدة ناقص مدة الجدول المحفوظ، بحد أدنى صفر. ليست أهلية إضافي أو سياسة استراحات، ولا تعني اعتماد الساعات اليدوية.':'The diagnostic compares approved worked minutes minus the saved schedule duration, with a zero floor. It is not overtime eligibility or a break policy, and does not approve manual hours.','ساعات يدوية مطلوبة':'Requested manual hours','ساعات زيادة مدة العمل، ليست استحقاقًا':'Duration-surplus hours, not entitlement','فرق الساعات اليدوية عن المقارنة':'Manual hours minus comparison hours','غير معروف، ليس صفرًا':'Unknown, not zero','دليل نفس اليوم غير مكتمل أو غير متسق؛ لا تستخدم المقارنة كاعتماد.':'Same-day evidence is incomplete or inconsistent. Do not use the comparison as approval.','الساعات اليدوية أعلى من المقارنة؛ يلزم السبب ثم مراجعة المسؤول المخول.':'Manual hours exceed the comparison. A reason and then authorized review are required.','السبب موجود للمعاينة فقط؛ ما زالت الزيادة تحتاج مراجعة المسؤول المخول.':'The reason is preview-only. Excess hours still need authorized review.','المقارنة لا تعتمد الساعات حتى عندما لا توجد زيادة.':'The comparison does not approve hours even when there is no excess.','السبب المدخل، غير محفوظ':'Entered reason, not saved','تفاصيل مصدر الحضور المحفوظ':'Saved attendance source details','لا يوجد زر تأكيد أو منح في هذه المعاينة.':'There is no confirmation or award button in this preview.'})
ZH.update({'مقارنة الوقت الإضافي اليوم دون اعتماد':'同日加班比较（未批准）','هذه معاينة للمراجعة فقط. لا تحفظ ساعات أو سببًا، ولا تعتمد أو تمنح أو تدفع إضافيًا.':'仅供审查预览。不保存小时数或原因。不批准、发放或支付加班费。','مكافأة الأداء قيمة محفوظة قد تكون صفرًا افتراضيًا؛ ليست تقييمًا معتمدًا. المقسوم 8 أو9 أو12 للسعر فقط، وليس جدول ورديات.':'绩效为已保存金额，可能默认为零，并非已批准评估。8、9、12仅为费率除数，不是排班。','اليوم داخل شهر المسير':'已保存工资月份内的日期','سبب الساعات الزائدة، لا يعد اعتمادًا':'超出小时数的原因，不代表批准','عرض المقارنة دون حفظ':'显示比较，不保存','تفاصيل نفس اليوم قبل المراجعة المستقلة':'单独审查前的同日详情','المقارنة التشخيصية هي دقائق العمل المعتمدة ناقص مدة الجدول المحفوظ، بحد أدنى صفر. ليست أهلية إضافي أو سياسة استراحات، ولا تعني اعتماد الساعات اليدوية.':'诊断比较为已批准工作分钟数减去已保存排班时长，最小为零。不是加班资格或休息政策，也不批准手动小时数。','ساعات يدوية مطلوبة':'申请的手动小时数','ساعات زيادة مدة العمل، ليست استحقاقًا':'工作时长超出小时数，并非权益','فرق الساعات اليدوية عن المقارنة':'手动小时数减去比较小时数','غير معروف، ليس صفرًا':'未知，不是零','دليل نفس اليوم غير مكتمل أو غير متسق؛ لا تستخدم المقارنة كاعتماد.':'同日证据不完整或不一致。不得将比较作为批准。','الساعات اليدوية أعلى من المقارنة؛ يلزم السبب ثم مراجعة المسؤول المخول.':'手动小时数超过比较值。需要原因及授权人员审查。','السبب موجود للمعاينة فقط؛ ما زالت الزيادة تحتاج مراجعة المسؤول المخول.':'原因仅供预览。超出小时数仍需授权人员审查。','المقارنة لا تعتمد الساعات حتى عندما لا توجد زيادة.':'即使没有超出，比较也不批准小时数。','السبب المدخل، غير محفوظ':'已输入原因，未保存','تفاصيل مصدر الحضور المحفوظ':'已保存考勤来源详情','لا يوجد زر تأكيد أو منح في هذه المعاينة.':'此预览没有确认或发放按钮。'})
EN.update({'قائمة الأيام وتفاصيل الوردية':'Day list and shift details','مراجعة فقط. لا تسجيل حضور ولا تحديد دخول وخروج ولا اعتماد إضافي. الإعداد الحالي ليس إثبات تكليف قديم أو اكتمال المصدر.':'Review only. No attendance registration, IN/OUT direction or overtime approval. Current configuration does not prove a historical assignment or source completeness.','العودة إلى المصدر المحفوظ':'Back to saved source','أيام الموظف من ملف القسم':'Employee days from department file','رمز القسم المحفوظ':'Saved department code','اختر نوافذ إعداد حالية للمقارنة فقط. ليست ورديات مكلفًا بها الموظف. أضف النافذة المجاورة لكشف التداخل، دون اختيار تلقائي.':'Select current configured windows for comparison only. These are not employee assignments. Include adjacent windows to show overlaps. No automatic selection.','هوامش المطابقة':'Matching margins','لا يوجد إعداد وردية حالي متاح لهذا القسم.':'No current shift configuration is available for this department.','عرض البصمات الخام دون حفظ':'Show raw punches without saving','البصمات داخل النوافذ المختارة':'Punches within selected windows','الترتيب ترتيب المصدر، وليس اتجاه حركة أو زوج دخول وخروج. كل تكرار محفوظ منفصلًا. نقص البصمة لا يعني غيابًا.':'Source order, not movement direction or an IN/OUT pair. Every duplicate remains separate. A missing punch does not mean absence.','بصمة':'Punch','النوافذ المحتملة':'Candidate windows','اتجاه البصمة غير معروف':'Punch direction unknown','لا توجد بصمة مرتبطة بالموظف داخل النوافذ المختارة، وهذا لا يثبت الغياب.':'No employee-linked punch within selected windows. This does not prove absence.','بصمات بهوية غير محسومة، ليست للموظف تلقائيًا':'Unresolved-identity punches, not automatically this employee','ملاحظات مصدر غير مقروءة تحتاج مراجعة':'Unreadable source issues need review','تفاصيل النوافذ والمصدر':'Window and source details','نطاق تواريخ الملف كله، ليس تغطية الموظف':'Whole-file date span, not employee coverage','هذه المقارنة لا تمنح صلاحية تسجيل أو اعتماد.':'This comparison grants no registration or approval authority.'})
ZH.update({'قائمة الأيام وتفاصيل الوردية':'日期列表与班次详情','مراجعة فقط. لا تسجيل حضور ولا تحديد دخول وخروج ولا اعتماد إضافي. الإعداد الحالي ليس إثبات تكليف قديم أو اكتمال المصدر.':'仅供审查。不登记考勤，不确定进出方向，不批准加班。当前配置不证明历史排班或来源完整性。','العودة إلى المصدر المحفوظ':'返回已保存来源','أيام الموظف من ملف القسم':'部门文件中的员工日期','رمز القسم المحفوظ':'已保存部门代码','اختر نوافذ إعداد حالية للمقارنة فقط. ليست ورديات مكلفًا بها الموظف. أضف النافذة المجاورة لكشف التداخل، دون اختيار تلقائي.':'选择当前配置时间窗口，仅供比较。这些不是员工排班。可加入相邻窗口以显示重叠，不自动选择。','هوامش المطابقة':'匹配余量','لا يوجد إعداد وردية حالي متاح لهذا القسم.':'此部门没有可用的当前班次配置。','عرض البصمات الخام دون حفظ':'显示原始打卡，不保存','البصمات داخل النوافذ المختارة':'所选窗口内的打卡','الترتيب ترتيب المصدر، وليس اتجاه حركة أو زوج دخول وخروج. كل تكرار محفوظ منفصلًا. نقص البصمة لا يعني غيابًا.':'按来源顺序，不代表进出方向或上下班配对。每次重复均单独保留。缺少打卡不代表缺勤。','بصمة':'打卡','النوافذ المحتملة':'候选窗口','اتجاه البصمة غير معروف':'打卡方向未知','لا توجد بصمة مرتبطة بالموظف داخل النوافذ المختارة، وهذا لا يثبت الغياب.':'所选窗口内没有关联此员工的打卡。这不证明缺勤。','بصمات بهوية غير محسومة، ليست للموظف تلقائيًا':'身份未确定的打卡，不自动归属此员工','ملاحظات مصدر غير مقروءة تحتاج مراجعة':'无法读取的来源问题需要审查','تفاصيل النوافذ والمصدر':'窗口与来源详情','نطاق تواريخ الملف كله، ليس تغطية الموظف':'整个文件的日期范围，并非员工覆盖范围','هذه المقارنة لا تمنح صلاحية تسجيل أو اعتماد.':'此比较不授予登记或批准权限。'})

# Local synthetic source-bound operational attendance labels.
EN.update({'مراجعة الدخول والخروج': 'Review IN and OUT', 'بصمة الدخول': 'IN occurrence', 'بصمة الخروج': 'OUT occurrence', 'سبب المراجعة': 'Review reason', 'اختر بصمة': 'Choose an occurrence', 'نافذة اليوم المختارة': 'Selected workday window', 'عرض ملخص المراجعة دون تسجيل': 'Review summary without registration', 'راجع قبل التسجيل': 'Review before registration', 'تسجيل اليوم يحتاج مراجعة': 'Register day as needs review', 'تم تسجيل اليوم ويحتاج مراجعة': 'Day registered and needs review', 'لم يتم اعتماد الحضور نهائيًا أو منح إضافي أو ترحيل محاسبي.': 'No final attendance approval, overtime award or financial posting.', 'أؤكد اتجاه البصمتين والسبب المعروض': 'I confirm the occurrence directions and displayed reason', 'اختيارك الصريح، وليس تحديدًا تلقائيًا للدخول والخروج.': 'Your explicit choice, not automatic IN/OUT inference.', 'كل البصمات الأصلية والتكرارات محفوظة. إعداد المقارنة ليس تكليف وردية.': 'All original occurrences and duplicates are retained. Comparison configuration is not a roster assignment.', 'لا اختيار تلقائي. اختر بصمتين مختلفتين وحدد اتجاههما صراحة. التسجيل يحتاج شهر حضور قيد المراجعة وفترة خدمة مسجلة.': 'No automatic choice. Select two distinct occurrences and explicitly set their directions. Registration requires an under-review attendance month and a recorded service period.', 'التسجيل محلي تجريبي فقط. يعاد فحص الجلسة والمصدر والفترة قبل الحفظ.': 'Local synthetic registration only. Session, source and period are checked again before saving.', 'إذا استُخدمت البصمة في مراجعة أخرى يتوقف هذا الطلب وتبقى المراجعة المعلقة محفوظة. لا يوجد إلغاء حاليًا. الملف المعدل مصدر مختلف، ولا يوجد منع تلقائي للتكرار بين الملفات المختلفة.': 'If an occurrence was used by another review, this request stops and its pending review remains saved. Cancellation is not available. An edited file is a different source; duplicates across different files are not automatically prevented.'})
ZH.update({'مراجعة الدخول والخروج': '复核签到和签退', 'بصمة الدخول': '签到记录', 'بصمة الخروج': '签退记录', 'سبب المراجعة': '复核原因', 'اختر بصمة': '选择记录', 'نافذة اليوم المختارة': '所选工作日时间窗', 'عرض ملخص المراجعة دون تسجيل': '查看摘要但不登记', 'راجع قبل التسجيل': '登记前复核', 'تسجيل اليوم يحتاج مراجعة': '登记为待复核', 'تم تسجيل اليوم ويحتاج مراجعة': '已登记，待复核', 'لم يتم اعتماد الحضور نهائيًا أو منح إضافي أو ترحيل محاسبي.': '未最终批准考勤、加班或财务入账。', 'أؤكد اتجاه البصمتين والسبب المعروض': '我确认记录方向和所示原因', 'اختيارك الصريح، وليس تحديدًا تلقائيًا للدخول والخروج.': '由您明确选择，并非自动推断签到或签退。', 'كل البصمات الأصلية والتكرارات محفوظة. إعداد المقارنة ليس تكليف وردية.': '保留所有原始记录及重复项。比较设置并非排班安排。', 'لا اختيار تلقائي. اختر بصمتين مختلفتين وحدد اتجاههما صراحة. التسجيل يحتاج شهر حضور قيد المراجعة وفترة خدمة مسجلة.': '不会自动选择。请选择两条不同记录并明确方向。登记需要待复核的考勤月份和已记录的在职期间。', 'التسجيل محلي تجريبي فقط. يعاد فحص الجلسة والمصدر والفترة قبل الحفظ.': '仅限本地测试登记。保存前重新检查会话、来源和期间。', 'إذا استُخدمت البصمة في مراجعة أخرى يتوقف هذا الطلب وتبقى المراجعة المعلقة محفوظة. لا يوجد إلغاء حاليًا. الملف المعدل مصدر مختلف، ولا يوجد منع تلقائي للتكرار بين الملفات المختلفة.': '若记录已被其他复核使用，本请求将停止，待复核内容仍会保留。目前无法取消。修改后的文件是不同来源，不会自动阻止不同文件之间的重复。'})

EN['مقارنة البصمات لا تحدد الاتجاه تلقائيًا. التسجيل التجريبي المعلق يتطلب اختيارًا صريحًا وتأكيد الملخص، بلا اعتماد نهائي أو إضافي.']="Punch comparison does not infer direction. Pending synthetic registration requires explicit selection and summary confirmation, without final approval or overtime award."
ZH['مقارنة البصمات لا تحدد الاتجاه تلقائيًا. التسجيل التجريبي المعلق يتطلب اختيارًا صريحًا وتأكيد الملخص، بلا اعتماد نهائي أو إضافي.']="记录比较不会自动推断方向。测试登记需要明确选择并确认摘要，不会最终批准或授予加班。"

EN["سنوات التأمينات السابقة"] = "Previous insurance years"
ZH["سنوات التأمينات السابقة"] = "此前的保险年数"
EN["تاريخ إدخال سنوات التأمينات"] = "Date the insurance years were entered"
ZH["تاريخ إدخال سنوات التأمينات"] = "保险年数的录入日期"
EN["المقارنة الخام وحدها لا تسجل حضورًا ولا تمنح اعتمادًا."]="The raw comparison alone neither registers attendance nor grants approval."
ZH["المقارنة الخام وحدها لا تسجل حضورًا ولا تمنح اعتمادًا."]="仅原始记录比较不会登记考勤或授予批准。"

# Owner-selected dedicated month review.
EN['مراجعة الشهر']='Monthly Review'
ZH['مراجعة الشهر']='月度审核'
EN['صفحة واحدة لمراجعة ملفات الأقسام والسجل والأرصدة قبل القفل.']='Review department files, the register and balances before closing.'
ZH['صفحة واحدة لمراجعة ملفات الأقسام والسجل والأرصدة قبل القفل.']='在结账前复核部门文件、登记簿和余额。'
EN['ملفات الأقسام']='Department Workbooks'
ZH['ملفات الأقسام']='部门工作簿'
EN['مطابقة الأرصدة']='Balance reconciliation'
ZH['مطابقة الأرصدة']='余额核对'
EN['قفل الشهر']='Month close'
ZH['قفل الشهر']='月度结账'
EN['الشهر']='Month'
ZH['الشهر']='月份'
EN['عرض مراجعة الشهر']='Show monthly review'
ZH['عرض مراجعة الشهر']='查看月度复核'
EN['فتح ملفات الأقسام']='Open department files'
ZH['فتح ملفات الأقسام']='打开部门文件'
EN['التسجيل محلي تجريبي فقط، ولا يعتمد إجازة أو يخصم رصيدًا أو يعدل راتبًا.']='Registration is local and synthetic only. It does not approve leave, debit balances or change pay.'
ZH['التسجيل محلي تجريبي فقط، ولا يعتمد إجازة أو يخصم رصيدًا أو يعدل راتبًا.']='登记仅用于本地测试，不会批准休假、扣减余额或更改工资。'
EN['تم تسجيل أيام الملف']='File days registered'
ZH['تم تسجيل أيام الملف']='文件日期已登记'
EN['لم يتم اعتماد إجازة أو ترحيل محاسبي أو قفل الشهر.']='No leave approval, financial posting or month close occurred.'
ZH['لم يتم اعتماد إجازة أو ترحيل محاسبي أو قفل الشهر.']='未批准休假、进行财务过账或月度结账。'
EN['راجع قبل تسجيل أيام الملف']='Review before registering file days'
ZH['راجع قبل تسجيل أيام الملف']='登记前请复核'
EN['اليوم']='Day'
ZH['اليوم']='日期'
EN['بيان اليوم']='Day status'
ZH['بيان اليوم']='日期状态'
EN['خلية المصدر']='Source cell'
ZH['خلية المصدر']='来源单元格'
EN['حضور صريح']='Explicit presence'
ZH['حضور صريح']='明确出勤'
EN['الشهادات والملاحظات غير الموجودة في الملف تبقى غير معروفة. لا يتم استبدال يوم مسجل.']='Certificates and notes absent from the file remain unknown. Existing register days are not replaced.'
ZH['الشهادات والملاحظات غير الموجودة في الملف تبقى غير معروفة. لا يتم استبدال يوم مسجل.']='文件中没有的证明和备注仍为未知。不会替换已登记日期。'
EN['أؤكد الأيام والمصدر والسبب المعروض']='I confirm the displayed days, source and reason'
ZH['أؤكد الأيام والمصدر والسبب المعروض']='我确认所示日期、来源和原因'
EN['تسجيل أيام الملف بعد المراجعة']='Register reviewed file days'
ZH['تسجيل أيام الملف بعد المراجعة']='登记已复核日期'
EN['1. سجل الشهر']='1. Monthly register'
ZH['1. سجل الشهر']='1. 月度登记簿'
EN['موظفون في خدمة مسجلة خلال الشهر']='Employees with recorded service this month'
ZH['موظفون في خدمة مسجلة خلال الشهر']='本月有在职记录的员工'
EN['هذه مقارنات محفوظة، وليست قائمة الأقسام المكتملة. قد يظهر أكثر من ملف لنفس الموظف.']='These are saved comparisons, not a list of completed departments. An employee can appear in more than one file.'
ZH['هذه مقارنات محفوظة، وليست قائمة الأقسام المكتملة. قد يظهر أكثر من ملف لنفس الموظف.']='这些是已保存的比较，并非已完成部门清单。同一员工可能出现在多个文件中。'
EN['العرض محدود بأحدث المقارنات. افتح ملفات الأقسام لتضييق المصدر؛ لا يعد هذا إثبات اكتمال الشهر.']='Only the latest comparisons are shown. Narrow the source in department files. This is not proof that the month is complete.'
ZH['العرض محدود بأحدث المقارنات. افتح ملفات الأقسام لتضييق المصدر؛ لا يعد هذا إثبات اكتمال الشهر.']='仅显示最新比较。请在部门文件中缩小来源范围。这不能证明整月已完成。'
EN['تم تسجيل أيام هذه المقارنة']='Days from this comparison were registered'
ZH['تم تسجيل أيام هذه المقارنة']='此比较的日期已登记'
EN['يحتاج مراجعة المصدر قبل التسجيل']='Source review required before registration'
ZH['يحتاج مراجعة المصدر قبل التسجيل']='登记前需复核来源'
EN['تفاصيل الأيام والبصمات']='Day and punch details'
ZH['تفاصيل الأيام والبصمات']='日期和打卡详情'
EN['مراجعة الرصيد والحركات السابقة']='Review balance and past transactions'
ZH['مراجعة الرصيد والحركات السابقة']='复核余额和历史交易'
EN['سبب المراجعة']='Review reason'
ZH['سبب المراجعة']='复核原因'
EN['عرض ملخص التسجيل']='Show registration summary'
ZH['عرض ملخص التسجيل']='查看登记摘要'
EN['لا توجد مقارنة محفوظة ظاهرة لهذا الشهر. لا يعني ذلك اكتمال الشهر أو غياب الموظفين.']='No saved comparison is visible for this month. This does not mean the month is complete or employees were absent.'
ZH['لا توجد مقارنة محفوظة ظاهرة لهذا الشهر. لا يعني ذلك اكتمال الشهر أو غياب الموظفين.']='此月份未显示已保存的比较。这不代表整月已完成或员工缺勤。'
EN['اختر شهرًا صريحًا لعرض الملفات، دون افتراض الشهر الحالي.']='Choose a month to view files. The current month is not assumed.'
ZH['اختر شهرًا صريحًا لعرض الملفات، دون افتراض الشهر الحالي.']='请选择月份以查看文件，不会默认当前月份。'
EN['2. مراجعة الأرصدة']='2. Balance review'
ZH['2. مراجعة الأرصدة']='2. 余额复核'
EN['الرصيد المتاح: غير محسوم']='Available balance: unresolved'
ZH['الرصيد المتاح: غير محسوم']='可用余额：尚未确定'
EN['يلزم إثبات إتاحة الرصيد الافتتاحي ومطابقة الحركات السابقة. لا يُعامل الرصيد المجهول كصفر.']='Opening-balance availability and past transactions need evidence. An unknown balance is not treated as zero.'
ZH['يلزم إثبات إتاحة الرصيد الافتتاحي ومطابقة الحركات السابقة. لا يُعامل الرصيد المجهول كصفر.']='期初余额可用性和历史交易需要证据。未知余额不会视为零。'
EN['افتح تفسير الرصيد من ملف الموظف. السيناريو المحسوب ودفتر الحركات يعرضان منفصلين، ولا يمنحان رصيدًا متاحًا تلقائيًا.']='Open the employee balance explanation. Calculated scenarios and ledger transactions remain separate and do not automatically establish available credit.'
ZH['افتح تفسير الرصيد من ملف الموظف. السيناريو المحسوب ودفتر الحركات يعرضان منفصلين، ولا يمنحان رصيدًا متاحًا تلقائيًا.']='请打开员工余额说明。计算方案和交易账簿分别显示，不会自动产生可用额度。'
EN['3. جاهزية القفل']='3. Close readiness'
ZH['3. جاهزية القفل']='3. 结账准备'
EN['يوجد قفل مسجل لهذا الشهر. هذه الصفحة لا تعيد فتحه.']='This month has a recorded close. This page does not reopen it.'
ZH['يوجد قفل مسجل لهذا الشهر. هذه الصفحة لا تعيد فتحه.']='此月份已有结账记录。本页面不会重新开放。'
EN['قفل الشهر يخص الفندق كله، وليس ملف قسم واحد.']='Month close covers the entire hotel, not one department file.'
ZH['قفل الشهر يخص الفندق كله، وليس ملف قسم واحد.']='月度结账涵盖整个酒店，而非单个部门文件。'
EN['النسخة الاحتياطية تُتحقق قبل القفل، بعد اكتمال مراجعة السجل والمطابقة.']='The backup must be verified before closing, after register review and reconciliation are complete.'
ZH['النسخة الاحتياطية تُتحقق قبل القفل، بعد اكتمال مراجعة السجل والمطابقة.']='登记簿复核和余额核对完成后，结账前必须验证备份。'
EN['قفل الشهر غير متاح الآن']='Month close is unavailable'
ZH['قفل الشهر غير متاح الآن']='月度结账暂不可用'
EN['لا قفل فعلي أو صرف من هذه الصفحة. الأرصدة غير المحسومة تمنع تفعيل القفل هنا.']='This page cannot close a real month or release money. Unresolved balances keep closing disabled here.'
ZH['لا قفل فعلي أو صرف من هذه الصفحة. الأرصدة غير المحسومة تمنع تفعيل القفل هنا.']='此页面不能执行实际月度结账或发放资金。余额未确定时，结账保持禁用。'
EN['تعذرت مراجعة الشهر. راجع المصدر والفترة والجلسة.']='Monthly review unavailable. Recheck the source, period and session.'
ZH['تعذرت مراجعة الشهر. راجع المصدر والفترة والجلسة.']='无法复核月份。请检查来源、期间和会话。'

EN['اختر الشهر']='Choose month'
ZH['اختر الشهر']='选择月份'

EN['السنة']='Year'
ZH['السنة']='年份'

EN['الملخص معروض؛ لم يتم التسجيل بعد']='Summary shown; not registered yet'
ZH['الملخص معروض؛ لم يتم التسجيل بعد']='摘要已显示，尚未登记'

EN['لم يتم التسجيل؛ افتح المصدر أو اعرض الملخص']='Not registered; open source or show summary'
ZH['لم يتم التسجيل؛ افتح المصدر أو اعرض الملخص']='尚未登记；请打开来源或查看摘要'

EN['يناير']='January'
ZH['يناير']='一月'

EN['فبراير']='February'
ZH['فبراير']='二月'

EN['مارس']='March'
ZH['مارس']='三月'

EN['أبريل']='April'
ZH['أبريل']='四月'

EN['مايو']='May'
ZH['مايو']='五月'

EN['يونيو']='June'
ZH['يونيو']='六月'

EN['يوليو']='July'
ZH['يوليو']='七月'

EN['أغسطس']='August'
ZH['أغسطس']='八月'

EN['سبتمبر']='September'
ZH['سبتمبر']='九月'

EN['أكتوبر']='October'
ZH['أكتوبر']='十月'

EN['نوفمبر']='November'
ZH['نوفمبر']='十一月'

EN['ديسمبر']='December'
ZH['ديسمبر']='十二月'

EN['مسودة مطابقة الأرصدة']='Balance reconciliation draft'
ZH['مسودة مطابقة الأرصدة']='余额核对草稿'

EN['العودة إلى مراجعة الشهر']='Back to monthly review'
ZH['العودة إلى مراجعة الشهر']='返回月度复核'

EN['مسودة فقط؛ الرصيد المتاح غير مثبت']='Draft only; available balance is not established'
ZH['مسودة فقط؛ الرصيد المتاح غير مثبت']='仅为草稿；可用余额尚未确定'

EN['لا تحفظ هذه الصفحة قرارات أو تغير دفتر الحركات أو تقفل الشهر. الاختيارات أدلة للمراجعة وليست اعتمادًا لصحتها.']='This page does not save decisions, change the ledger or close a month. Selections are review assertions, not verification of their truth.'
ZH['لا تحفظ هذه الصفحة قرارات أو تغير دفتر الحركات أو تقفل الشهر. الاختيارات أدلة للمراجعة وليست اعتمادًا لصحتها.']='本页不保存决定、更改账簿或执行月度结账。选择仅为待复核陈述，不代表真实性已获验证。'

EN['لا تفترض أن الرصيد الافتتاحي مُفرج عنه، أو أن حركة قديمة محسوبة مرتين. اترك غير المحسوم واضحًا.']='Do not assume opening credit was released or a legacy transaction was counted twice. Keep unknowns explicit.'
ZH['لا تفترض أن الرصيد الافتتاحي مُفرج عنه، أو أن حركة قديمة محسوبة مرتين. اترك غير المحسوم واضحًا.']='不要默认期初额度已释放，或历史交易被重复计算。请明确保留未知状态。'

EN['تُستخدم أدلة العمر والتأمين المحفوظة مع مصدر هذا الملف، دون افتراض قيم جديدة.']='Use the age and insurance evidence saved with this file source. No new values are assumed.'
ZH['تُستخدم أدلة العمر والتأمين المحفوظة مع مصدر هذا الملف، دون افتراض قيم جديدة.']='使用此文件来源保存的年龄和保险证据，不会假设新值。'

EN['عرض مصادر المطابقة']='Show reconciliation sources'
ZH['عرض مصادر المطابقة']='查看核对来源'

EN['مصادر المراجعة']='Review sources'
ZH['مصادر المراجعة']='复核来源'

EN['الأرقام المقربة للعرض فقط. القيم الدقيقة محفوظة في حساب المسودة دون تقريب.']='Rounded numbers are display-only. Draft calculations keep exact values without rounding.'
ZH['الأرقام المقربة للعرض فقط. القيم الدقيقة محفوظة في حساب المسودة دون تقريب.']='四舍五入仅用于显示。草稿计算保留精确值，不进行舍入。'


EN['مرجع المصدر والقيم الدقيقة']='Source reference and exact values'
ZH['مرجع المصدر والقيم الدقيقة']='来源标识和精确值'

EN['التطابق المرتبط لا يثبت المطابقة. تعارض الهوية أو التغطية لا يحله اختيار يدوي.']='A linked match is not proof of reconciliation. A manual choice cannot fix identity or coverage conflicts.'
ZH['التطابق المرتبط لا يثبت المطابقة. تعارض الهوية أو التغطية لا يحله اختيار يدوي.']='关联匹配不能证明核对完成。手动选择无法解决身份或覆盖范围冲突。'

EN['أدلة إتاحة البداية']='Opening availability evidence'
ZH['أدلة إتاحة البداية']='期初可用性证据'

EN['حدد كل نوع على حدة، حتى إن كانت قيمته صفرًا. المرجع مطلوب، ويمكن أن يوضح أن الدليل ناقص.']='Review each category, even a zero opening. A reference is required and can state that evidence is missing.'
ZH['حدد كل نوع على حدة، حتى إن كانت قيمته صفرًا. المرجع مطلوب، ويمكن أن يوضح أن الدليل ناقص.']='请逐项复核各类别，包括零期初值。必须提供标识，也可说明证据缺失。'

EN['حالة إتاحة البداية']='Opening availability status'
ZH['حالة إتاحة البداية']='期初可用状态'

EN['يوجد دليل إفراج']='Release evidence supplied'
ZH['يوجد دليل إفراج']='已提供释放证据'

EN['غير مُفرج عنه']='Not released'
ZH['غير مُفرج عنه']='尚未释放'

EN['مرجع الدليل']='Evidence reference'
ZH['مرجع الدليل']='证据标识'

EN['كل حركات الدفتر في هذا النطاق']='Every ledger transaction in this scope'
ZH['كل حركات الدفتر في هذا النطاق']='此范围内的全部账簿交易'

EN['محسوبة داخل السيناريو تعني أن نفس هذه الحركة ممثلة فيه بالفعل. مستقلة تعني الاحتفاظ بها إضافةً إلى السيناريو. لا يُحذف أي سجل.']='Included means this exact transaction is already represented in the scenario. External means it remains additional to the scenario. No record is deleted.'
ZH['محسوبة داخل السيناريو تعني أن نفس هذه الحركة ممثلة فيه بالفعل. مستقلة تعني الاحتفاظ بها إضافةً إلى السيناريو. لا يُحذف أي سجل.']='已包含表示此笔交易已在方案中体现。独立表示保留并另计于方案之外。不会删除记录。'

EN['حركة']='Transaction'
ZH['حركة']='交易'

EN['القيمة الدقيقة بالأيام']='Exact value in days'
ZH['القيمة الدقيقة بالأيام']='精确天数'

EN['معاملة الحركة']='Transaction treatment'
ZH['معاملة الحركة']='交易处理方式'

EN['محسوبة داخل السيناريو']='Included in scenario'
ZH['محسوبة داخل السيناريو']='已包含在方案中'

EN['مستقلة عن السيناريو']='External to scenario'
ZH['مستقلة عن السيناريو']='独立于方案'

EN['لا توجد حركات دفتر ضمن المصادر المعروضة.']='No ledger transactions exist in the displayed source scope.'
ZH['لا توجد حركات دفتر ضمن المصادر المعروضة.']='显示的来源范围内没有账簿交易。'

EN['حساب مسودة دون حفظ أو ترحيل محاسبي']='Calculate draft without saving or posting'
ZH['حساب مسودة دون حفظ أو ترحيل محاسبي']='计算草稿，不保存或过账'

EN['نتيجة المسودة دون حفظ']='Unsaved draft result'
ZH['نتيجة المسودة دون حفظ']='未保存的草稿结果'

EN['توجد أدلة غير محسومة أو تعارضات. لا هدف أو فرق قابل للاعتماد.']='Evidence is unresolved or conflicting. No target or delta can be accepted.'
ZH['توجد أدلة غير محسومة أو تعارضات. لا هدف أو فرق قابل للاعتماد.']='证据尚未确定或存在冲突，无法确认目标值或差额。'

EN['الأدلة المختارة مكتملة حسابيًا فقط؛ لم يتم اعتماد صحتها أو إتاحة الرصيد.']='The selected assertions are computationally complete only. Their truth and available credit are not verified.'
ZH['الأدلة المختارة مكتملة حسابيًا فقط؛ لم يتم اعتماد صحتها أو إتاحة الرصيد.']='所选陈述仅在计算上完整。真实性和可用额度尚未验证。'

EN['الرقم بعد ≈ للعرض فقط؛ المعتمد هو القيمة الدقيقة.']='The number after ≈ is for display only; the exact value is what is approved.'
ZH['الرقم بعد ≈ للعرض فقط؛ المعتمد هو القيمة الدقيقة.']='≈ 之后的数字仅用于显示；批准的是精确值。'
EN['هدف افتراضي بالأيام']='Hypothetical target in days'
ZH['هدف افتراضي بالأيام']='假设目标天数'

EN['فرق افتراضي بالأيام']='Hypothetical delta in days'
ZH['فرق افتراضي بالأيام']='假设差额天数'

EN['الترحيل المحاسبي غير متاح']='Actual posting is unavailable'
ZH['الترحيل المحاسبي غير متاح']='实际过账不可用'

EN['تعذرت مسودة المطابقة. راجع المصدر والأدلة والجلسة.']='Reconciliation draft unavailable. Recheck source, evidence and session.'
ZH['تعذرت مسودة المطابقة. راجع المصدر والأدلة والجلسة.']='无法生成核对草稿。请检查来源、证据和会话。'

EN['أدلة المصدر المحفوظة']='Saved source evidence'
ZH['أدلة المصدر المحفوظة']='已保存的来源证据'

EN['القرارات والمراجع المستخدمة في المسودة']='Decisions and references used in this draft'
ZH['القرارات والمراجع المستخدمة في المسودة']='此草稿所用决定和标识'

EN['إتاحة الرصيد الافتتاحي غير مثبتة.']='Opening availability is not established.'
ZH['إتاحة الرصيد الافتتاحي غير مثبتة.']='期初可用性尚未确定。'

EN['نوع الرصيد غير نشط.']='Balance category is inactive.'
ZH['نوع الرصيد غير نشط.']='余额类别未启用。'

EN['نوع الإجازة لا يتتبع رصيدًا.']='Leave category does not track balances.'
ZH['نوع الإجازة لا يتتبع رصيدًا.']='此休假类别不跟踪余额。'

EN['تصنيف حركة الدفتر غير محسوم.']='Ledger category is unresolved.'
ZH['تصنيف حركة الدفتر غير محسوم.']='账簿交易类别尚未确定。'

EN['معاملة حركة الدفتر غير محسومة.']='Ledger treatment is unresolved.'
ZH['معاملة حركة الدفتر غير محسومة.']='账簿交易处理方式尚未确定。'

EN['تعارض تداخل المصدر يحتاج تصحيحًا.']='Source overlap conflict requires correction.'
ZH['تعارض تداخل المصدر يحتاج تصحيحًا.']='来源重叠冲突需要更正。'

EN['تعارض هوية المصدر يحتاج تصحيحًا.']='Source identity conflict requires correction.'
ZH['تعارض هوية المصدر يحتاج تصحيحًا.']='来源身份冲突需要更正。'

EN['حساب المسودة لا يحفظ قرارات. حفظ الإفادات خطوة صريحة منفصلة ولا يغير دفتر الحركات أو يقفل الشهر. الاختيارات ليست اعتمادًا لصحتها.']='Calculating a draft saves nothing. Recording assertions is a separate explicit step and does not change the ledger or close a month. Selections are not verified facts.'
ZH['حساب المسودة لا يحفظ قرارات. حفظ الإفادات خطوة صريحة منفصلة ولا يغير دفتر الحركات أو يقفل الشهر. الاختيارات ليست اعتمادًا لصحتها.']='计算草稿不会保存决定。记录陈述需要单独明确操作，不会更改账簿或结账。选择不代表已验证事实。'

EN['سبب حفظ إفادات المراجع']='Reason to record reviewer assertions'
ZH['سبب حفظ إفادات المراجع']='记录复核人陈述的原因'

EN['أؤكد حفظ إفاداتي ومراجعها فقط، دون اعتماد صحتها أو ترحيل محاسبي لرصيد']='I confirm recording my assertions and references only, without verifying their truth or posting credit'
ZH['أؤكد حفظ إفاداتي ومراجعها فقط، دون اعتماد صحتها أو ترحيل محاسبي لرصيد']='我确认仅记录陈述和标识，不验证真实性或过账额度'

EN['حفظ إفادات المراجعة فقط']='Record review assertions only'
ZH['حفظ إفادات المراجعة فقط']='仅记录复核陈述'

EN['إفادات مراجعة محفوظة، ليست اعتمادًا']='Review assertions recorded, not approved'
ZH['إفادات مراجعة محفوظة، ليست اعتمادًا']='复核陈述已记录，并非批准'

EN['لم يتم التحقق من صحة الإفادات أو إتاحة رصيد أو ترحيل محاسبي لحركة.']='Assertions were not verified. No credit was released or transaction posted.'
ZH['لم يتم التحقق من صحة الإفادات أو إتاحة رصيد أو ترحيل محاسبي لحركة.']='陈述未经验证，未释放额度或进行过账。'

EN['فتح إيصال الإفادات المحفوظة']='Open recorded assertion receipt'
ZH['فتح إيصال الإفادات المحفوظة']='打开已记录陈述凭据'

EN['هذا سجل تاريخي. لم تُفحص حداثة مصادره في هذا العرض. ابدأ مراجعة جديدة قبل أي استخدام لاحق.']='This is a historical record. Source freshness was not checked in this view. Start a new review before further use.'
ZH['هذا سجل تاريخي. لم تُفحص حداثة مصادره في هذا العرض. ابدأ مراجعة جديدة قبل أي استخدام لاحق.']='这是历史记录。本视图未检查来源是否最新。后续使用前请重新复核。'

EN['تسليم الأيام للرواتب، قراءة فقط']='Leave Days Handoff to Payroll (read only)'
ZH['تسليم الأيام للرواتب، قراءة فقط']='休假天数移交工资（只读）'

EN['العودة إلى ملف الموظف']='Back to employee file'
ZH['العودة إلى ملف الموظف']='返回员工档案'

EN['أعداد أيام الشهر وملاحظاته فقط. لا مبلغ أو خصم أو تعديل راتب أو اعتماد رصيد متاح.']='Monthly day counts and notes only. No money, deduction, salary change or available credit approval.'
ZH['أعداد أيام الشهر وملاحظاته فقط. لا مبلغ أو خصم أو تعديل راتب أو اعتماد رصيد متاح.']='仅显示每月日期计数和备注。不涉及金额、扣款、工资更改或可用额度批准。'

EN['هذا العرض لا يثبت اعتماد الحضور أو الإجازة نهائيًا. اكتمال التسجيل لا يعني اعتماد الصرف.']='This view does not establish final attendance or leave approval. Complete records do not authorize payment.'
ZH['هذا العرض لا يثبت اعتماد الحضور أو الإجازة نهائيًا. اكتمال التسجيل لا يعني اعتماد الصرف.']='此视图不代表考勤或休假已最终批准。记录完整不代表授权付款。'

EN['عرض أعداد الأيام']='Show day counts'
ZH['عرض أعداد الأيام']='查看日期计数'

EN['تغطية السجل مكتملة، ليست اعتمادًا نهائيًا']='Register coverage complete, not final approval'
ZH['تغطية السجل مكتملة، ليست اعتمادًا نهائيًا']='登记覆盖完整，并非最终批准'

EN['تسليم الأيام غير مكتمل']='Day handoff incomplete'
ZH['تسليم الأيام غير مكتمل']='日期交接不完整'

EN['راجع الخدمة والأيام غير المعروفة والتعارضات قبل استخدام الملخص.']='Review service, unknown days and conflicts before using this summary.'
ZH['راجع الخدمة والأيام غير المعروفة والتعارضات قبل استخدام الملخص.']='使用摘要前，请复核在职记录、未知日期和冲突。'

EN['لا توجد خدمة موثقة؛ لا نفترض أن الموظف غير موجود.']='No recorded service. We do not assume the employee was not employed.'
ZH['لا توجد خدمة موثقة؛ لا نفترض أن الموظف غير موجود.']='没有在职记录，不默认员工未在职。'

EN['توجد فترات خدمة متداخلة تحتاج تصحيحًا.']='Overlapping service periods require correction.'
ZH['توجد فترات خدمة متداخلة تحتاج تصحيحًا.']='在职期间存在重叠，需要更正。'

EN['أيام خدمة مسجلة']='Recorded service days'
ZH['أيام خدمة مسجلة']='已记录在职天数'

EN['أيام غير معروفة']='Unknown days'
ZH['أيام غير معروفة']='未知天数'

EN['ملاحظات مسجلة، دون تعديل']='Recorded notes, unchanged'
ZH['ملاحظات مسجلة، دون تعديل']='已记录备注，未修改'

EN['لا توجد ملاحظات مسجلة لهذا الشهر.']='No notes recorded for this month.'
ZH['لا توجد ملاحظات مسجلة لهذا الشهر.']='此月没有已记录备注。'

EN['تواريخ متعارضة']='Conflicting dates'
ZH['تواريخ متعارضة']='冲突日期'

EN['سيناريو الأرصدة وتفسير دفتر الحركات لهما مراجعة مصدر منفصلة؛ لا تُجمع الأرقام في راتب تلقائيًا.']='Balance scenarios and ledger explanations require separate source review. Figures are not automatically added to pay.'
ZH['سيناريو الأرصدة وتفسير دفتر الحركات لهما مراجعة مصدر منفصلة؛ لا تُجمع الأرقام في راتب تلقائيًا.']='余额方案和账簿说明需要单独复核来源。数字不会自动计入工资。'

EN['تعذر عرض تسليم الأيام. راجع الموظف والفترة والجلسة.']='Day handoff unavailable. Recheck employee, period and session.'
ZH['تعذر عرض تسليم الأيام. راجع الموظف والفترة والجلسة.']='无法查看日期交接。请检查员工、期间和会话。'
EN['مرجع المصدر']='Source reference'
ZH['مرجع المصدر']='来源标识'

# Owner-approved disabled monthly close preview
EN['3. ملخص القفل قبل التأكيد']='3. Close summary before confirmation'
ZH['3. ملخص القفل قبل التأكيد']='3. 确认前的月结摘要'
EN['3. جاهزية قفل الشهر']='3. Month-close readiness'
ZH['3. جاهزية قفل الشهر']='3. 月结准备情况'
EN['معاينة فقط، التنفيذ معطّل']='Preview only, execution disabled'
ZH['معاينة فقط، التنفيذ معطّل']='仅供预览，执行已禁用'
EN['لم تُنشأ نسخة احتياطية، ولم يُقفل الشهر من هذه الصفحة.']='No backup was created and no month was closed from this page.'
ZH['لم تُنشأ نسخة احتياطية، ولم يُقفل الشهر من هذه الصفحة.']='此页面未创建备份，也未执行月结。'
EN['هذه معاينة للخطوة التالية، وليست إقرارًا باكتمال المراجعة.']='This previews the next step. It does not confirm review completion.'
ZH['هذه معاينة للخطوة التالية، وليست إقرارًا باكتمال المراجعة.']='这是下一步的预览，不代表复核已完成。'
EN['الفترة والنطاق']='Period and scope'
ZH['الفترة والنطاق']='期间和范围'
EN['كل موظفي نطاق الشهر']='Every employee in the month scope'
ZH['كل موظفي نطاق الشهر']='本月范围内的所有员工'
EN['موظفون ضمن نطاق المراجعة']='Employees in the review scope'
ZH['موظفون ضمن نطاق المراجعة']='复核范围内的员工'
EN['آخر فحص للمصادر']='Latest source check'
ZH['آخر فحص للمصادر']='最新来源检查'
EN['عند تفعيل التنفيذ لاحقًا، يعاد فحص المصادر عند التأكيد؛ أي تغيير يتطلب مراجعة جديدة.']='If execution is enabled later, sources must be checked again at confirmation. Any change requires a new review.'
ZH['عند تفعيل التنفيذ لاحقًا، يعاد فحص المصادر عند التأكيد؛ أي تغيير يتطلب مراجعة جديدة.']='日后启用执行时，确认前必须重新检查来源。任何变化都需要重新复核。'
EN['أثر القفل المقترح']='Proposed close effect'
ZH['أثر القفل المقترح']='拟议月结影响'
EN['تسجيل قفل الشهر ومنع التعديل العادي عليه. التصحيح أو إعادة الفتح يحتاج مسار مراجعة منفصلًا.']='Record the month close and prevent ordinary changes. Corrections or reopening require a separate review workflow.'
ZH['تسجيل قفل الشهر ومنع التعديل العادي عليه. التصحيح أو إعادة الفتح يحتاج مسار مراجعة منفصلًا.']='记录月结并阻止常规修改。更正或重新开放需要单独的复核流程。'
EN['لا يمنح رصيدًا متاحًا، ولا يغيّر راتبًا، ولا يصرف مستحقات تلقائيًا.']='This does not establish an available balance, change pay or automatically pay entitlements.'
ZH['لا يمنح رصيدًا متاحًا، ولا يغيّر راتبًا، ولا يصرف مستحقات تلقائيًا.']='这不会确立可用余额、改变工资或自动支付应得款项。'
EN['سبب القفل']='Reason for closing'
ZH['سبب القفل']='月结原因'
EN['راجعت نطاق الفندق كله والموانع والمصادر، وأطلب قفل هذا الشهر فقط.']='I reviewed the whole-hotel scope, blockers and sources, and request closing this month only.'
ZH['راجعت نطاق الفندق كله والموانع والمصادر، وأطلب قفل هذا الشهر فقط.']='我已复核全酒店范围、阻碍和来源，仅请求结算本月。'
EN['إنشاء النسخة والتحقق ثم قفل الشهر · معطّل']='Create and verify backup, then close month · disabled'
ZH['إنشاء النسخة والتحقق ثم قفل الشهر · معطّل']='创建并验证备份，然后月结 · 已禁用'
EN['العودة إلى الجاهزية دون قفل']='Return to readiness without closing'
ZH['العودة إلى الجاهزية دون قفل']='返回准备情况，不执行月结'
EN['يوجد راتب معتمد أو مقفل يتداخل مع الشهر.']='An approved or closed payroll overlaps this month.'
ZH['يوجد راتب معتمد أو مقفل يتداخل مع الشهر.']='已批准或已关闭的工资期间与本月重叠。'
EN['مراجعة كل موظفي النطاق']='Review every employee in scope'
ZH['مراجعة كل موظفي النطاق']='复核范围内的每位员工'
EN['مطابقة المصدر وإتاحة الرصيد لم تُعتمدا في هذه المعاينة.']='Source reconciliation and balance availability are not approved by this preview.'
ZH['مطابقة المصدر وإتاحة الرصيد لم تُعتمدا في هذه المعاينة.']='此预览未批准来源对账或余额可用性。'
EN['فتح أيام الشهر']='Open month days'
ZH['فتح أيام الشهر']='查看本月日期'
EN['لا توجد أدلة موظفين في النطاق؛ لا يُستنتج اكتمال الشهر.']='No employee evidence in scope. Month completeness is not inferred.'
ZH['لا توجد أدلة موظفين في النطاق؛ لا يُستنتج اكتمال الشهر.']='范围内没有员工证据，不能推断本月已完整。'
EN['النسخة الاحتياطية شرط مستقل']='Backup is a separate requirement'
ZH['النسخة الاحتياطية شرط مستقل']='备份是单独的要求'
EN['عند تفعيل القفل لاحقًا: إنشاء نسخة مشفّرة جديدة والتحقق من نفس الملف قبل تسجيل القفل. وجود نسخة قديمة لا يكفي.']='If closing is enabled later, create a fresh encrypted backup and verify that exact file before recording the close. An older backup is not enough.'
ZH['عند تفعيل القفل لاحقًا: إنشاء نسخة مشفّرة جديدة والتحقق من نفس الملف قبل تسجيل القفل. وجود نسخة قديمة لا يكفي.']='日后启用月结时，必须创建新的加密备份，并在记录月结前验证该文件。旧备份不够。'
EN['اكتمال الأيام ليس اعتمادًا للمطابقة، ولا يثبت رصيدًا متاحًا أو يسمح بصرف راتب.']='Complete days do not approve reconciliation, establish available balances or authorize pay.'
ZH['اكتمال الأيام ليس اعتمادًا للمطابقة، ولا يثبت رصيدًا متاحًا أو يسمح بصرف راتب.']='日期完整不代表批准对账、确立可用余额或授权支付工资。'
EN['معاينة ملخص القفل، دون تنفيذ']='Preview close summary, no execution'
ZH['معاينة ملخص القفل، دون تنفيذ']='预览月结摘要，不执行'
EN['يمكن معاينة شكل الملخص مع بقاء الموانع؛ لا يعني ذلك السماح بالتأكيد.']='The summary layout can be previewed while blockers remain. Confirmation is not enabled.'
ZH['يمكن معاينة شكل الملخص مع بقاء الموانع؛ لا يعني ذلك السماح بالتأكيد.']='存在阻碍时仍可预览摘要布局，但确认未启用。'

# Explicit HR-only approval, no posting or independent verification.
EN['اعتماد مطابقة الأرصدة']='HR reconciliation approval'
ZH['اعتماد مطابقة الأرصدة']='人事对账批准'
EN['مراجعة اعتماد الموارد البشرية فقط']='Review HR approval only'
ZH['مراجعة اعتماد الموارد البشرية فقط']='仅复核人事批准'
EN['موافقة مسؤول، وليست إثباتًا آليًا لصحة المصدر']='An accountable decision, not automatic proof of source truth'
ZH['موافقة مسؤول، وليست إثباتًا آليًا لصحة المصدر']='这是负责人决策，不是系统自动证明来源真实'
EN['تُسجّل هوية المسؤول وقراراته ومصادره وسبب الموافقة وتوقيتها. لا تعني أن النظام تحقق بنفسه من صحة كل إقرار.']='Records the operator, decisions, sources, reason and time. This does not mean the system independently verified each assertion.'
ZH['تُسجّل هوية المسؤول وقراراته ومصادره وسبب الموافقة وتوقيتها. لا تعني أن النظام تحقق بنفسه من صحة كل إقرار.']='记录负责人、决策、来源、批准理由和时间。这不表示系统已独立核实每项声明。'
EN['لن تغيّر هذه الخطوة الأرصدة أو سجل الأيام أو الراتب. الترحيل المحاسبي مسار مستقل لم يُفعّل بعد.']='This step does not change balances, day registers or pay. Actual posting is a separate workflow that is not enabled.'
ZH['لن تغيّر هذه الخطوة الأرصدة أو سجل الأيام أو الراتب. الترحيل المحاسبي مسار مستقل لم يُفعّل بعد.']='此步骤不会更改余额、日期登记或工资。实际过账是独立流程，目前尚未启用。'
EN['إصدار رمز جديد يُلغي الرمز السابق.']='Issuing a new code cancels the earlier one.'
EN['مسودة (غير معتمد)']='Draft (not approved)'
EN['المتاح بعد خصم كل السلف القائمة (جميع الشهور)']='Available after all outstanding advances (all months)'
EN['اختر تقرير البرنامج باعتباره المصدر الأساسي، وملف البصمة لاستكمال النواقص.']='Choose the program report as the primary source and the fingerprint file to fill gaps.'
EN['لا يمكن بدء المطابقة وفي الدفعة أخطاء استيراد. عالج الأخطاء أولًا.']='Reconciliation cannot start while the batch has import issues. Fix the issues first.'
EN['. سعر الساعة = الراتب الأساسي ÷ (30 × ساعات اليوم)، دون أي مكافأة.']='. Hourly rate = basic salary ÷ (30 × day hours), no bonus of any kind.'
EN['تم الاطلاع']='Viewed'
EN['لا يوجد خصم لهذا اليوم حتى يُعفى منه.']='There is no deduction for this day to waive.'
EN['الاستعادة تستبدل بيانات النظام الحالية ببيانات تاريخ النسخة المختارة. ينشئ النظام نسخة كاملة من الحالة الحالية أولًا، ويتحقق منها، ثم ينفذ الاستعادة.']='Restoring replaces current system data with data from the selected backup date. The system first creates and verifies a full backup of the current state, then performs the restore.'
EN['بعد الاستعادة العادية سجّل الدخول بكلمة مرورك الحالية.']='After a normal restore, sign in with your current password.'
EN['عند الاستعادة على جهاز جديد سجّل الدخول ببيانات مدير النظام المحفوظة في النسخة.']='After restoring on a new device, sign in with the administrator details stored in the backup.'
EN['بيانات الإثبات غير متاحة، وليس السبب اختلاف التاريخ.']='The evidence is not available; this is not a date mismatch.'
EN['بدلات الكتالوج']='Catalog allowances'
EN['البدل النقدي للإجازات']='Leave cash'
EN['خصم مرحّل من الشهر السابق']='Carried-in deduction'
EN['معتمدة، غير مرحّلة محاسبيًا']='Approved, not posted'
ZH['إصدار رمز جديد يُلغي الرمز السابق.']='生成新代码会作废之前的代码。'
ZH['مسودة (غير معتمد)']='草稿（未批准）'
ZH['المتاح بعد خصم كل السلف القائمة (جميع الشهور)']='扣除所有未还预支后的可用额度（所有月份）'
ZH['اختر تقرير البرنامج باعتباره المصدر الأساسي، وملف البصمة لاستكمال النواقص.']='请选择考勤系统报表作为主要来源，并使用指纹文件补充缺失数据。'
ZH['لا يمكن بدء المطابقة وفي الدفعة أخطاء استيراد. عالج الأخطاء أولًا.']='批次存在导入问题时无法开始核对，请先处理问题。'
ZH['. سعر الساعة = الراتب الأساسي ÷ (30 × ساعات اليوم)، دون أي مكافأة.']='。小时费率 = 基本工资 ÷（30 × 每日小时数），不含任何奖金。'
ZH['تم الاطلاع']='已查看'
ZH['لا يوجد خصم لهذا اليوم حتى يُعفى منه.']='该日没有可免除的扣款。'
ZH['الاستعادة تستبدل بيانات النظام الحالية ببيانات تاريخ النسخة المختارة. ينشئ النظام نسخة كاملة من الحالة الحالية أولًا، ويتحقق منها، ثم ينفذ الاستعادة.']='恢复操作会将当前系统数据替换为所选备份日期的数据。系统会先创建并验证当前状态的完整备份，然后执行恢复。'
ZH['بعد الاستعادة العادية سجّل الدخول بكلمة مرورك الحالية.']='常规恢复后，请使用当前密码登录。'
ZH['عند الاستعادة على جهاز جديد سجّل الدخول ببيانات مدير النظام المحفوظة في النسخة.']='在新设备上恢复后，请使用备份中保存的管理员信息登录。'
ZH['بيانات الإثبات غير متاحة، وليس السبب اختلاف التاريخ.']='缺少证明材料，并非日期不一致。'
ZH['بدلات الكتالوج']='目录补贴'
ZH['البدل النقدي للإجازات']='休假折现'
ZH['خصم مرحّل من الشهر السابق']='上月结转扣款'
ZH['معتمدة، غير مرحّلة محاسبيًا']='已批准，未过账'
EN['تصحيح مرتبط بالموافقة السابقة']='Correction linked to the previous approval'
ZH['تصحيح مرتبط بالموافقة السابقة']='与上次批准关联的更正'
EN['المصدر تغيّر أو لم تعد مراجعته الحالية ممكنة']='Source changed or current review is unavailable'
ZH['المصدر تغيّر أو لم تعد مراجعته الحالية ممكنة']='来源已变更，或目前无法复核'
EN['هذا سجل تاريخي غير صالح للاستخدام الحالي. راجع المصادر وسجّل إفادات جديدة قبل أي موافقة جديدة. الموافقة السابقة لا تُحذف.']='Historical record, not valid for current use. Review sources and save new assertions before a new approval. The previous approval is not deleted.'
ZH['هذا سجل تاريخي غير صالح للاستخدام الحالي. راجع المصادر وسجّل إفادات جديدة قبل أي موافقة جديدة. الموافقة السابقة لا تُحذف.']='这是历史记录，不适用于当前使用。再次批准前，请复核来源并保存新声明。不会删除之前的批准。'
EN['الرجوع إلى الأدلة وتعديل الإقرارات']='Return to evidence and revise assertions'
ZH['الرجوع إلى الأدلة وتعديل الإقرارات']='返回证据并修改声明'
EN['نطاق القرار ومصدره']='Decision scope and source'
ZH['نطاق القرار ومصدره']='决策范围和来源'
EN['مصدر الإفادات المحفوظة']='Saved assertion source'
ZH['مصدر الإفادات المحفوظة']='已保存声明的来源'
EN['ما الذي ستعتمده؟']='What are you approving?'
ZH['ما الذي ستعتمده؟']='您将批准什么？'
EN['كل القرارات والمراجع مثبتة في إيصال الإفادات أعلاه. القيم الدقيقة أدناه دون تقريب؛ لا تعني رصيدًا متاحًا.']='All decisions and references are bound to the assertion receipt above. Exact values below are unrounded and are not available balances.'
ZH['كل القرارات والمراجع مثبتة في إيصال الإفادات أعلاه. القيم الدقيقة أدناه دون تقريب؛ لا تعني رصيدًا متاحًا.']='所有决策和参考均绑定到上述声明回执。以下为未经舍入的精确值，不代表可用余额。'
EN['ملخص الموافقة قبل التسجيل']='Approval summary before recording'
ZH['ملخص الموافقة قبل التسجيل']='记录前的批准摘要'
EN['سبب الموافقة']='Approval reason'
ZH['سبب الموافقة']='批准理由'
EN['راجعت الأدلة والقرارات المحددة، وأوافق على هذه المطابقة فقط، دون ترحيل محاسبي أو صرف.']='I reviewed the exact evidence and decisions and approve this reconciliation only, without posting or payment.'
ZH['راجعت الأدلة والقرارات المحددة، وأوافق على هذه المطابقة فقط، دون ترحيل محاسبي أو صرف.']='我已复核这些特定证据和决策，仅批准本次对账，不执行过账或付款。'
EN['تسجيل موافقة الموارد البشرية فقط']='Record HR approval only'
ZH['تسجيل موافقة الموارد البشرية فقط']='仅记录人事批准'
EN['أي تغيير بين المعاينة والتأكيد يوقف التسجيل. إعادة المحاولة المطابقة لا تنشئ موافقة ثانية.']='Any change between preview and confirmation blocks recording. An identical retry does not create a second approval.'
ZH['أي تغيير بين المعاينة والتأكيد يوقف التسجيل. إعادة المحاولة المطابقة لا تنشئ موافقة ثانية.']='预览与确认之间的任何变更都会阻止记录。相同请求的重试不会生成第二次批准。'
EN['المكتسب المحتجز لا يصبح رصيدًا قابلًا للاستخدام بمجرد الاعتماد.']='Held earned amounts do not become spendable credit merely through approval.'
ZH['المكتسب المحتجز لا يصبح رصيدًا قابلًا للاستخدام بمجرد الاعتماد.']='仅通过批准，不会使暂存的已获天数成为可用余额。'
EN['القرارات والمراجع المحددة']='Exact reviewed decisions and references'
ZH['القرارات والمراجع المحددة']='已复核的具体决策和参考'
EN['مرجع الموافقة الكامل']='Full approval reference'
ZH['مرجع الموافقة الكامل']='完整批准标识'
EN['مرجع الموافقة السابقة الكامل']='Full previous approval reference'
ZH['مرجع الموافقة السابقة الكامل']='完整的上次批准标识'
EN['عرض الهدف والفرق بالقيم الدقيقة دون تقريب']='Show exact target and delta, without rounding'
ZH['عرض الهدف والفرق بالقيم الدقيقة دون تقريب']='显示未经舍入的精确目标值和差额'

# Operational readiness diagnosis, not malformed-source or budget failure.
EN['قراءة ملف البصمة المعزولة غير متاحة على نظام التشغيل الحالي. لم يتم حفظ مراجعة أو تسجيل حضور. يلزم استكمال دعم ويندوز قبل المتابعة.']='Isolated fingerprint-file reading is unavailable on this operating system. No review or attendance registration was saved. Windows support must be completed before continuing.'
ZH['قراءة ملف البصمة المعزولة غير متاحة على نظام التشغيل الحالي. لم يتم حفظ مراجعة أو تسجيل حضور. يلزم استكمال دعم ويندوز قبل المتابعة.']='当前操作系统尚不支持隔离读取考勤指纹文件。未保存复核或考勤记录。必须先完成 Windows 支持才能继续。'

# Source-bound daily overtime review and append-only corrections.
for _ar,_en,_zh in [
('مراجعة الوقت الإضافي اليوم','Daily Overtime Review','每日加班审核'),
('العودة للمسير','Back to payroll run','返回工资表'),
('لم يتم التأكيد. تغير المصدر أو انتهت المراجعة أو أن البيانات غير مكتملة. راجع السجل الحالي وأعد المراجعة.','Not confirmed. The source changed, the review expired, or data is incomplete. Check the current record and review again.','未确认。来源已变更、复核已过期或数据不完整。请检查当前记录并重新复核。'),
('الساعات تدخل يدويًا وتقارن بحضور نفس اليوم. 8 و9 و12 أساس ساعات اليوم لحساب السعر فقط وليست جدول ورديات. الأساسي المحفوظ','Enter hours manually and compare with the same day attendance. 8, 9 and 12 are rate bases only, not a shift schedule. Stored basic salary','手动输入时数并与当天考勤比较。8、9、12仅用于计算时薪，不是排班表。已保存的基本工资'),
('ومكافأة الأداء','and performance bonus','及绩效奖金'),
('فقط يدخلان الحساب.','are the only pay inputs.','是仅有的工资计算输入。'),
('تأكيد اليوم ليس صرفًا ولا اعتمادًا نهائيًا للمسير. التصحيح يحفظ القرار السابق ويضيف بديلًا مع السبب.','Confirming a day does not record payment or final payroll approval. A correction keeps the previous decision and adds a replacement with a reason.','确认某天不代表付款或最终批准工资表。更正会保留原决定，并附理由新增替代记录。'),
('الساعات اليدوية','Manual hours','手动时数'),
('أساس ساعات اليوم لحساب السعر','Daily hours rate basis','计算时薪的每日小时基数'),
('السبب، مطلوب عند تجاوز زيادة الحضور','Reason, required when hours exceed the attendance surplus','理由，超出考勤增量时必须填写'),
('مراجعة يوم جديد قبل التأكيد','Review a new day before confirming','确认前复核新的一天'),
('أيام الشهر اللي فيها زيادة مدة عمل من البصمة','Days this month whose saved punch exceeds the saved schedule','本月指纹记录超出排班的日期'),
('الزيادة هي دقائق العمل المعتمدة ناقص دقائق الجدول المحفوظ، محسوبة بنفس دالة مقارنة الشهر، وبحد أدنى صفر.','The surplus is approved worked minutes minus the saved schedule minutes, computed by the same function the month comparison uses, with a floor of zero.','增量为已批准的工作分钟数减去已保存的排班分钟数，使用与月度比较相同的函数计算，最低为零。'),
('هي دليل من البصمة والجدول، ليست استحقاقًا ولا تُمنح تلقائيًا ولا يُحسب لها مبلغ هنا','It is evidence from the punch and the schedule, not an entitlement, is never granted automatically, and no amount is computed for it here','这是来自指纹和排班的证据，不是应得权益，不会自动发放，也不在此计算金额'),
('؛ الساعات اليدوية والقرار يفضلوا للمسؤول المخول. يوم دليله ناقص بيظهر في القسم التاني كـ«غير معروف»، مش صفرًا.','; manual hours and the decision stay with the authorized operator. A day whose evidence is incomplete appears in the second section as unknown, not as zero.','；手动时数和决定仍由获授权人员处理。证据不完整的日期会出现在第二部分并标为未知，而不是零。'),
('أيام فيها زيادة','Days with a surplus','有增量的日期'),
('إجمالي الزيادة بالساعات','Total surplus in hours','增量合计（小时）'),
('أيام زيادة صفر','Days with a zero surplus','增量为零的日期'),
('أيام دليلها ناقص، غير معروفة وليست صفرًا','Days with incomplete evidence, unknown and not zero','证据不完整的日期，未知而非零'),
('دقائق العمل المعتمدة','Approved worked minutes','已批准的工作分钟数'),
('دقائق الجدول','Schedule minutes','排班分钟数'),
('الزيادة بالساعات','Surplus in hours','增量（小时）'),
('قرار يومي مؤكد مسجل','A confirmed daily decision is recorded','已记录已确认的每日决定'),
('راجع هذا اليوم','Review this day','复核这一天'),
('مفيش يوم في الشهر فيه زيادة مدة عمل محسوبة.','No day this month has a computed duration surplus.','本月没有计算出工作时长增量的日期。'),
('الأيام اللي فوق مش مغطاة بقرار يومي مؤكد، فساعاتها مش داخلة في إجمالي الوقت الإضافي في المسير، والإجمالي بيفضل صفر لو مفيش قرارات تانية. القرار هنا مش تلقائي.','The days above are not covered by a confirmed daily decision, so their hours are not part of the payroll overtime total, and the total stays zero when there are no other decisions. The decision here is not automatic.','以上日期没有已确认的每日决定覆盖，因此其时数不计入工资表的加班合计；若没有其他决定，合计仍为零。这里的决定不是自动的。'),
('أيام فيها بصمة ودليلها ناقص، زيادتها غير معروفة وليست صفرًا','Days with a punch and incomplete evidence, surplus unknown and not zero','有指纹但证据不完整的日期，增量未知而非零'),
('سبب النقص','Why the evidence is incomplete','证据不完整的原因'),
('راجع ثم أكد','Review, then confirm','先复核，再确认'),
('زيادة مدة الحضور التشخيصية، ليست استحقاقًا','Attendance duration surplus for comparison, not entitlement','用于比较的考勤时长增量，不代表应得加班'),
('أساس ساعات اليوم','Daily hours rate basis','计算时薪的每日小时基数'),
('المبلغ للعرض فقط، ليس المبلغ النهائي للمسير','Display amount only, not the final payroll amount','仅展示金额，并非最终工资金额'),
('القيمة قبل التقريب','Value before rounding','舍入前数值'),
('انتهاء المراجعة','Review expires','复核到期时间'),
('هذا بديل لقرار سابق، يبقى القرار السابق في السجل.','This replaces a previous decision. The previous decision remains in history.','此记录替代先前决定。原决定仍保留在历史中。'),
('راجعت اليوم والساعات والسعر والسبب وأؤكد القرار','I reviewed the day, hours, rate and reason, and confirm this decision','我已复核日期、时数、时薪及理由，并确认本次决定'),
('تأكيد الوقت الإضافي لهذا اليوم','Confirm overtime for this day','确认当天加班'),
('القرارات الحالية لكل يوم','Current decisions by day','每天的当前决定'),
('مراجعة تصحيح هذا اليوم','Review a correction for this day','复核当天更正'),
('الساعات المصححة','Corrected hours','更正后的时数'),
('سبب التصحيح','Correction reason','更正理由'),
('عرض التصحيح قبل التأكيد','Preview correction before confirming','确认前预览更正'),
('لا توجد قرارات يومية مؤكدة.','No confirmed daily decisions.','尚无已确认的每日决定。'),
('مراجعة إجمالي الشهر من الأيام الحالية','Review monthly total from current days','根据当前每日记录复核月度合计'),
('. تجمع قيم الأيام دون تقريب، ثم يقرب إجمالي الشهر مرة واحدة.','. Daily values are added without rounding, then the monthly total is rounded once.','。每日数值不舍入直接相加，然后仅对月度合计舍入一次。'),
('راجعت قرارات الأيام الحالية وإجماليها','I reviewed the current daily decisions and their total','我已复核当前每日决定及其合计'),
('تحديث بند الشهر من الأيام المؤكدة','Update monthly item from confirmed days','根据已确认天数更新月度工资项'),
('يلزم تصحيح الأيام التي تغير مصدرها قبل تحديث إجمالي الشهر.','Correct days whose source changed before updating the monthly total.','更新月度合计前，必须更正来源已变更的天数。'),
('لا توجد زيادة تحتاج سببًا','No excess requiring a reason','无需要说明理由的超出时数'),
('· أساس ساعات اليوم','· Daily hours rate basis','· 计算时薪的每日小时基数'),
('· المبلغ للعرض','· Display amount','· 展示金额'),
('· المبلغ','· Amount','· 金额'),
('ساعات الوقت الإضافي من مراجعة الأيام:','Overtime hours from daily review:','来自每日复核的加班时数：'),
('مراجعة وتأكيد الأيام','Review and confirm days','复核并确认每日记录'),
]:
    EN[_ar]=_en;ZH[_ar]=_zh

EN['جنيه']='EGP';ZH['جنيه']='埃及镑'
EN['إلى']='to';ZH['إلى']='至'

EN['الأساسي المحفوظ']='Stored basic salary';ZH['الأساسي المحفوظ']='已保存的基本工资'
EN['سعر الساعة للعرض فقط']='Hourly rate for display only';ZH['سعر الساعة للعرض فقط']='仅展示时薪'
EN['السعر قبل التقريب']='Rate before rounding';ZH['السعر قبل التقريب']='舍入前时薪'

EN['تعذر عرض مراجعة الوقت الإضافي.']='Could not display the overtime review.'
ZH['تعذر عرض مراجعة الوقت الإضافي.']='无法显示加班复核。'

EN['المبلغ للعرض']='Display amount'
ZH['المبلغ للعرض']='展示金额'
EN['الساعات']='Hours'
ZH['الساعات']='时数'

EN['تعذر التحقق من قرارات الأيام الحالية مقابل مصادرها. هذا المسير للقراءة فقط هنا؛ لا يمكن تصحيح الأيام أو تحديث إجمالي الشهر من هذه الصفحة.']='The current daily decisions could not be verified against their sources. This payroll run is read-only here; daily corrections and monthly updates are not available on this page.'
ZH['تعذر التحقق من قرارات الأيام الحالية مقابل مصادرها. هذا المسير للقراءة فقط هنا؛ لا يمكن تصحيح الأيام أو تحديث إجمالي الشهر من هذه الصفحة.']='无法根据来源核验当前每日决定。此工资表在此处仅供查看；本页不能更正每日记录或更新月度合计。'

# Monthly leave status reporting, owner choices 2026-11-25.
for _ar, _en, _zh in [
 ("حالة الموظف الحالية", "Current status", "当前在职状态"),
 ("نشط", "Active", "在职"), ("غادر", "Left", "已离职"),
 ("كل حالات الإجازات حسب النوع والحالة — بدون بيانات الموظفين", "All leave statuses by type and status, without employee details", "按类型和状态列出全部休假，不含员工明细"),
 ("أيام الخصم المسجلة", "Recorded charge days", "登记扣减天数"),
 ("لا توجد إجازات في هذا الشهر.", "No leave records in this month.", "本月无休假记录。"),
 ("كل من له إجازة خلال الفترة مع حالته الحالية", "All employees with leave overlapping the period, with current status", "期间有休假记录的全部员工及当前在职状态"),
 ("المسودة والملغاة معروضتان منفصلتين؛ أيام الخصم المسجلة ليست خصمًا منفذًا من الرصيد.", "Draft and cancelled records are shown separately. Recorded charge days are not an executed balance deduction.", "草稿和已取消记录分别显示。登记扣减天数不等于已执行的余额扣减。"),
]:
 EN[_ar] = _en
 ZH[_ar] = _zh

EN["أيام كل شهر تُعرض في شهرها، وأيام الخصم تُحسب مرة واحدة في شهر بداية الإجازة"] = "Each month's calendar days appear in that month. Recorded charge days appear once, in the leave-start month."
ZH["أيام كل شهر تُعرض في شهرها، وأيام الخصم تُحسب مرة واحدة في شهر بداية الإجازة"] = "各月显示当月日历天数。登记扣减天数仅在休假开始月显示一次。"

EN['ترجمة نوع الإجازة غير متاحة'] = 'Leave type translation missing'
ZH['ترجمة نوع الإجازة غير متاحة'] = '缺少请假类型翻译'

EN['حالة موظف غير معروفة'] = 'Employment status unknown'
ZH['حالة موظف غير معروفة'] = '在职状态未知'


# Monthly report evidence and selected-comparison disclosure.
for _ar, _en, _zh in [
 ("مقارنة الشهر السابق غير متاحة لهذا القسم أو لا توجد بيانات سابقة قابلة للمقارنة.", "Previous-month comparison is unavailable for this section or there is no comparable prior data.", "本节不提供上月比较，或没有可比较的上期数据。"),
 ("هذا القسم يعرض اتجاه ستة أشهر؛ لا توجد مقارنة منفصلة بالشهر السابق.", "This section shows a six-month trend; there is no separate previous-month comparison.", "本节显示六个月趋势，不另行提供上月比较。"),
 ("لا توجد مسيرة رواتب معتمدة أو مغلقة لهذا الشهر؛ القيم غير متاحة وليست صفرًا.", "No approved or closed payroll run exists for this month; values are unavailable, not zero.", "本月没有已批准或已关闭的工资批次；数值不可用，并非零。"),
 ("توجد مسيرة معتمدة أو مغلقة بلا بنود موظفين لهذا الشهر.", "An approved or closed payroll run exists without employee items for this month.", "本月存在已批准或已关闭的工资批次，但没有员工明细。"),
 ("هذا القسم يعرض المعتمد فقط ولا يقيس السجلات غير المحسومة.", "This section shows approved data only and does not measure unresolved records.", "本节仅显示已批准数据，不统计尚未处理的记录。"),
]:
 EN[_ar] = _en
 ZH[_ar] = _zh

EN["لا توجد بنود رواتب معتمدة أو مغلقة لهذا الشهر؛ لا تُفترض قيم صفرية للمقارنة."] = "No approved or closed payroll items exist for this month; zero values are not assumed for comparison."
ZH["لا توجد بنود رواتب معتمدة أو مغلقة لهذا الشهر؛ لا تُفترض قيم صفرية للمقارنة."] = "本月没有已批准或已关闭的工资明细；比较时不假定其数值为零。"

EN["الشهر ده مفيش خصم غياب في راتبه، فمفيش مبلغ يترجع."] = "This month's payroll took no absence deduction, so there is no amount to refund."
ZH["الشهر ده مفيش خصم غياب في راتبه، فمفيش مبلغ يترجع."] = "本月工资没有扣过缺勤，因此没有可退的金额。"
EN["عدد الأيام أكبر من أيام الغياب المخصومة في راتب الشهر ده."] = "The number of days is more than the absence days deducted in this month's payroll."
ZH["عدد الأيام أكبر من أيام الغياب المخصومة في راتب الشهر ده."] = "天数多于本月工资中扣除的缺勤天数。"
EN["تعذر تسجيل الاسترداد. تأكد من الموظف والشهر والأيام المحددة والسبب."] = "The refund could not be recorded. Check the employee, the month, the chosen days and the reason."
ZH["تعذر تسجيل الاسترداد. تأكد من الموظف والشهر والأيام المحددة والسبب."] = "无法登记退款。请核对员工、月份、所选日期和原因。"

EN["يعرض المعتمد فقط"] = "Approved data only"
ZH["يعرض المعتمد فقط"] = "仅显示已批准数据"

EN["عدد الحضور هو عدد سجلات الموظف/اليوم المعتمدة ذات مدة عمل موجبة، وليس إثبات اكتمال سجل الشهر."] = "Attendance counts approved employee-day records with positive worked time, not proof that the month's register is complete."
ZH["عدد الحضور هو عدد سجلات الموظف/اليوم المعتمدة ذات مدة عمل موجبة، وليس إثبات اكتمال سجل الشهر."] = "出勤数统计工作时长为正的已批准员工日记录，并不证明本月记录完整。"
EN["شهر بلا مسيرة رواتب معتمدة لا يظهر له عمود غياب (فجوة وليست صفرًا)."] = "A month with no approved run has no absence bar, a gap rather than zero."
ZH["شهر بلا مسيرة رواتب معتمدة لا يظهر له عمود غياب (فجوة وليست صفرًا)."] = "没有已批准工资批次的月份不显示缺勤柱，表示数据空缺而非零。"
EN["شهر بلا مسيرة رواتب معتمدة لا يظهر له عمود (فجوة وليست صفرًا)."] = "A month with no approved run has no bar, a gap rather than zero."
ZH["شهر بلا مسيرة رواتب معتمدة لا يظهر له عمود (فجوة وليست صفرًا)."] = "没有已批准工资批次的月份不显示柱形，表示数据空缺而非零。"

EN["النظام مشغول مؤقتًا، أعد المحاولة بعد قليل."] = "The system is temporarily busy. Try again shortly."
ZH["النظام مشغول مؤقتًا، أعد المحاولة بعد قليل."] = "系统暂时繁忙，请稍后重试。"
EN["النظام مشغول الآن"] = "The system is busy right now"
ZH["النظام مشغول الآن"] = "系统当前繁忙"

for _ar, _en, _zh in [
('تم اعتماد الأرصدة الافتتاحية','Opening balances recorded','期初余额已记录'),
('سُجلت الأرصدة مرة واحدة في دفتر الحركات. لا يوجد صرف نقدي أو استحقاق شهري بهذه الخطوة.','Balances were recorded once in the ledger. This step does not pay cash or accrue monthly leave.','余额已一次性记入台账。本步骤不支付现金，也不增加每月应计休假。'),
('اعتماد الأرصدة في دفتر الحركات','Record opening balances in the ledger','将期初余额记入台账'),
('توجد بيانات تحتاج مراجعة قبل اعتماد الرصيد. لم يتغير دفتر الحركات.','Existing evidence needs review before recording opening balances. The ledger has not changed.','记录期初余额前需审核现有资料。台账未更改。'),
('راجع القيم وتاريخ بداية الرصيد والمصدر أعلاه. الاعتماد يسجل الأرصدة الثلاثة مرة واحدة، ولا ينفذ صرفًا نقديًا أو استحقاقًا شهريًا.','Review the values, opening basis date and source above. Confirmation records all three balances once, without cash payment or monthly accrual.','请审核上述数值、期初基准日期和来源。确认后将一次性记录三类余额，不支付现金，也不增加每月应计休假。'),
('سبب الاعتماد','Reason for confirmation','确认原因'),
('أؤكد القيم وتاريخ بداية الرصيد، وأوافق على تسجيل الأرصدة الثلاثة.','I confirm the values and opening basis date and agree to record all three balances.','我确认数值和期初基准日期，并同意记录三类余额。'),
]:
    EN[_ar]=_en
    ZH[_ar]=_zh

EN.update({
'تسجيل أيام الملف بعد المراجعة لا يعتمد إجازة أو يخصم رصيدًا أو يعدل راتبًا.':'Recording reviewed file days does not approve leave, debit balances or change pay.',
'مقارنة البصمات لا تحدد الاتجاه تلقائيًا. التسجيل المعلق يتطلب اختيارًا صريحًا وتأكيد الملخص، بلا اعتماد نهائي أو إضافي.':'Punch comparison does not infer direction. Pending registration requires explicit selection and summary confirmation, without final approval or overtime award.',
'يعاد فحص الجلسة والمصدر والفترة قبل حفظ التسجيل المعلق.':'Session, source and period are checked again before saving pending registration.'})
ZH.update({
'تسجيل أيام الملف بعد المراجعة لا يعتمد إجازة أو يخصم رصيدًا أو يعدل راتبًا.':'登记复核后的文件日期不会批准休假、扣减余额或更改工资。',
'مقارنة البصمات لا تحدد الاتجاه تلقائيًا. التسجيل المعلق يتطلب اختيارًا صريحًا وتأكيد الملخص، بلا اعتماد نهائي أو إضافي.':'记录比较不会自动推断方向。待复核登记需要明确选择并确认摘要，不会最终批准或授予加班。',
'يعاد فحص الجلسة والمصدر والفترة قبل حفظ التسجيل المعلق.':'保存待复核登记前会重新检查会话、来源和期间。'})

for _ar,_en,_zh in [
('الاستحقاق الشهري والإفراج','Monthly Earning and Release','每月应计与释放'),
('الاستحقاق المحتجز لا يدخل الرصيد حتى الإفراج. تسجيل الشهر يضيف الاستحقاق المفرج عنه ويخصم أيام الإجازات المسجلة صراحة مرة واحدة. لا يعتمد راتبًا ولا يقفل الشهر.','Held earning does not enter the balance until release. Posting the month adds released earning and debits explicitly recorded leave days once. It does not approve pay or close the month.','留存的应计休假在释放前不计入余额。每月过账会增加已释放应计额，并一次性扣减明确记录的休假天数，不批准工资或关闭月份。'),
('تم حفظ الاستحقاق والحركات','Earning and ledger entries saved','应计与台账记录已保存'),
('إيصال ثابت، دون قفل الشهر أو تعديل الرواتب.','Immutable receipt, without closing the month or changing payroll.','不可变更的凭证，不关闭月份或更改工资。'),
('مرجع الحركة','Ledger entry reference','台账记录编号'),
('لا توجد حركة غير صفرية','No nonzero ledger entry','没有非零台账记录'),
('راجع قبل الترحيل المحاسبي','Review before posting','过账前审核'),
('تاريخ تقييم الإفراج','Release evaluation date','释放评估日期'),
('الاستحقاق','Entitlement','应计'),
('أيام الاستخدام','Used days','已用天数'),
('القيمة الدقيقة','Exact value','精确值'),
('السنوي مستوفٍ لشرط الإفراج','Annual earning meets the release condition','年度应计额符合释放条件'),
('السنوي محتجز، لا يمنح رصيدًا متاحًا','Annual earning is held, not available credit','年度应计额被留存，不是可用余额'),
('الإفراج فقط، لا تكرار لاستحقاق الشهر أو خصم استخدامه.','Release only, without repeating monthly earning or usage debits.','仅释放，不重复每月应计或使用扣减。'),
('أؤكد المصدر والاستحقاق والاستخدام المعروض','I confirm the source, earning and usage shown','我确认所示来源、应计额和使用情况'),
('حفظ الحركات بعد المراجعة','Save ledger entries after review','审核后保存台账记录'),
('العملية','Operation','操作'),
('استحقاق الشهر واستخدامه','Monthly earning and usage','每月应计与使用'),
('الإفراج عن السنوي المحتجز فقط','Release held annual earning only','仅释放留存年度应计额'),
('عرض ملخص الاستحقاق','Review earning summary','审核应计摘要'),
('تعذرت مراجعة الاستحقاق. راجع المصدر والفترة والجلسة.','Earning review failed. Check the source, period and session.','应计审核失败。请检查来源、期间和会话。'),
('املأ الاسم اللاتيني للموظف الأول، وبعدها اطبع المستند.','Fill in the employee\'s Latin name first, then print the document.','请先填写员工的拉丁字母姓名，然后再打印文件。'),
('تحديث المسمى والقسم في بند الراتب عند الاعتماد','Employee position and department refreshed at payroll approval','审批时刷新工资条目中的职位和部门'),
('الجزاءات المالية','Financial deductions','财务扣款'),
('المكافآت المالية','Financial rewards','财务奖励'),
('تاريخ إدخال سنوات التأمين','Insurance years entry date','保险年限录入日期'),
('سنوات التأمين','Insurance years','保险年限'),
('سنوات التأمين السابقة','Previous insurance years','以往保险年限'),
('قيمة بدل الإجازات','Leave allowance value','假期津贴金额'),
('المسمى الوظيفي والقسم بيتابعوا الموظف لحد الاعتماد، وبيتجمّدوا ساعتها.','The position and department follow the employee until approval, and are frozen then.','职位和部门在审批前跟随员工信息，审批时冻结。'),
]:
    EN[_ar]=_en
    ZH[_ar]=_zh

EN['الاستخدام المسجل قد يجعل السنوي سالبًا مؤقتًا بينما الاستحقاق محتجز. لا يثبت ذلك وحده تجاوزًا أو موافقة على إجازة.']='Recorded usage can make the annual balance temporarily negative while earning is held. This alone does not establish an overdraft violation or leave approval.'
ZH['الاستخدام المسجل قد يجعل السنوي سالبًا مؤقتًا بينما الاستحقاق محتجز. لا يثبت ذلك وحده تجاوزًا أو موافقة على إجازة.']='应计额留存期间，记录的使用可能使年假余额暂时为负。这本身不代表透支违规或休假批准。'

for _ar,_en,_zh in [
('الاستحقاق المعروض تقريبًا','Earning, approximate display','应计额，近似显示'),
('الحركة','Ledger entry','台账记录'),
('استخدام مسجل','Recorded usage','已记录使用'),
('استحقاق مفرج عنه','Released earning','已释放应计额')]:
    EN[_ar]=_en
    ZH[_ar]=_zh

for _ar,_en,_zh in [
('صرف نقدي يدوي للإجازة','Manual leave cash-out','休假手动现金折算'),
('هذا الصرف يسجّل التزامًا مُراجَعًا وخصمًا دقيقًا من رصيد الإجازة، وهو ليس مدفوعًا. لا يوجد تحويل أموال ولا اعتماد رواتب ولا إقفال.','This cash-out records a reviewed liability and an exact debit from the leave balance; it is not paid. There is no money transfer, payroll approval or close.','此折算记录一项已审核负债，并从休假余额中精确扣减；它未付款。没有资金转移、工资批准或关闭。'),
('الرصيد المحتجز/غير المُفرج عنه مستبعد دائمًا، والرصيد السالب (دين) غير قابل للصرف.','Held/unreleased balance is always excluded, and a negative (debt) balance is never cashable.','被冻结/未释放的余额始终排除，负余额（欠额）不可折算。'),
('الأساس النقدي: الراتب الأساسي فقط (دون أي مكافأة) من بند رواتب مُختار صراحة، مقسومًا على 30 دائمًا.','Cash basis: basic salary only (no bonus of any kind), from an explicitly selected payroll item, always divided by 30.','现金基础：仅基本工资（不含任何奖金），来自明确选择的工资条目，始终除以 30。'),
('تم حفظ الصرف والخصم','Cash-out and debit saved','折算与扣减已保存'),
('إيصال ثابت: التزام مسجل غير مدفوع.','Immutable receipt: recorded liability, not paid.','不可变收据：已记录负债，未付款。'),
('الأيام الدقيقة','Exact days','精确天数'),
('المبلغ المُراجَع (جنيه)','Reviewed amount (EGP)','已审核金额（埃及镑）'),
('حركة الخصم','Debit entry','扣减记录'),
('الرصيد المتحقق المُفرج عنه','Verified released balance','已核实已释放余额'),
('المستبعد المحتجز','Held excluded','排除的冻结额'),
('الأيام الدقيقة المطلوبة','Exact days requested','要求的精确天数'),
('المعدل اليومي الدقيق','Exact daily rate','精确日费率'),
('الأداء','Performance','绩效'),
('تاريخ الأساس/المصدر','Basis/source date','基础/来源日期'),
('حالة دورة الرواتب','Payroll run status','工资周期状态'),
('أؤكد المصدر والرصيد والأساس والمبلغ المعروض','I confirm the source, balance, basis and amount shown','我确认所示来源、余额、基础和金额'),
('حفظ الخصم والإيصال بعد المراجعة','Save the debit and receipt after review','审核后保存扣减和收据'),
('نوع الإجازة المتعقَّب الرصيد','Balance-tracked leave type','计余额请假类型'),
('بند الرواتب المصدر (اختيار صريح)','Source payroll item (explicit selection)','来源工资条目（明确选择）'),
('الأيام الدقيقة (عشري أو كسر مثل 7/3)','Exact days (decimal or fraction, e.g. 7/3)','精确天数（小数或分数，如 7/3）'),
('تاريخ التقييم','Evaluation date','评估日期'),
('عرض ملخص الصرف','Review cash-out summary','审核折算摘要'),
('تعذرت مراجعة صرف الإجازة. راجع المصدر والرصيد والجلسة.','Cash-out review failed. Check the source, balance and session.','折算审核失败。请检查来源、余额和会话。'),
]:
    EN[_ar]=_en
    ZH[_ar]=_zh


for _ar,_en,_zh in [
('المخالصة السنوية','Annual Leave Settlement','年假结算'),
('نقد عن نصف ما استُحق فعلًا من السنوي خلال السنة (بالأيام) أو الرصيد المتبقي، أيهما أقل، ثم ترحيل الباقي. السنوي الخاص بمعيني نوفمبر وديسمبر محفوظ وفق الاستثناء.','Cash for half the annual days actually earned in the year (by days) or the unused balance, whichever is lower, then carry the remainder. The November/December new-hire exception remains.','按当年实际累计年假天数的一半（按天计）或未用余额中的较低者折算，剩余结转。保留十一月和十二月新入职员工的例外。'),
('المستحق فعليًا في السنة','Actually earned in the year','当年实际累计'),
('التأكيد يسجل خصم أيام النقد والتزامًا ماليًا غير مدفوع، ويحفظ باقي الترحيل دون إضافة رصيد ثانية. لا تحويل أموال ولا اعتماد راتب.','Confirmation records a cash-day debit and an unpaid liability, preserving the carry remainder without a second credit. No money transfer or payroll approval.','确认将记录折算天数扣减和未付款负债，保留结转余款，不重复增加余额。不转账或批准工资。'),
('الاستحقاق الكامل','Full entitlement','全年额度'),
('المتبقي','Remaining','剩余'),
('أيام النقد','Cash days','折算天数'),
('أيام الترحيل','Carried days','结转天数'),
('أؤكد مصدر السنة وأيام النقد والترحيل والالتزام المعروض','I confirm the year source, cash days, carry days and liability shown','我确认年度来源、折算天数、结转天数和所示负债'),
('حفظ المخالصة بعد المراجعة','Save settlement after review','审核后保存结算'),
('تم حفظ المخالصة السنوية','Annual settlement saved','年度结算已保存'),
('التزام مسجل غير مدفوع، دون إضافة رصيد ثانية.','Recorded unpaid liability, without a second balance credit.','记录的未付款负债，不重复增加余额。'),
('تاريخ المراجعة','Review date','审核日期'),
('بند الرواتب المصدر','Source payroll item','来源工资项目'),
('لا توجد أيام نقدية','No cash days','无折算天数'),
('الترحيل متاح من','Carry available from','结转可用起始日'),
('الترحيل متاح حتى','Carry available through','结转可用截止日'),
('حدد المدة فقط عند وجود باقي موجب للترحيل. لا نهاية مدة مفترضة ولا تصفير تلقائي.','Set dates only for a positive carry remainder. No assumed end date or automatic erasure.','仅在有正结转余额时设置日期。不假定截止日或自动清零。'),
('مراجعة المخالصة السنوية','Review annual settlement','审核年度结算'),
('تحتاج المخالصة السنوية إلى مصدر ديسمبر مكتمل ومراجع.','Annual settlement needs a complete reviewed December source.','年度结算需要完整并经审核的十二月来源。'),
('تعذرت المخالصة السنوية. راجع مصدر السنة والرصيد والجلسة؛ لا توجد تسوية جديدة محفوظة.','Annual settlement refused. Check the year source, balance and session. No new settlement was saved.','年度结算被拒绝。请检查年度来源、余额和会话。未保存新结算。'),
]:
    EN[_ar]=_en
    ZH[_ar]=_zh

EN['المبلغ بالجنيه']='Amount (EGP)'
ZH['المبلغ بالجنيه']='金额（埃及镑）'


for _ar,_en,_zh in [
('تخصيص استعمال الترحيل','Carry-Over Usage Allocation','结转使用分配'),
('اربط يوم إجازة مسجلًا بمنحة ترحيل محددة. لا خصم ثانٍ ولا صرف نقدي ولا إنشاء إجازة جديدة.','Link a recorded leave day to a chosen carry grant. No second debit, cash payment or new leave entry.','将已记录的休假日关联到选定的结转额度。不重复扣减、不支付现金或新增休假。'),
('المبلغ الأصلي للمنحة ليس رصيدًا متبقيًا؛ المراجعة تتحقق من الاستعمالات السابقة والمصدر قبل الحفظ.','The original grant is not a remaining balance. Review checks earlier allocations and source evidence before saving.','原始额度并非剩余额度。保存前将检查先前分配及来源证据。'),
('تم حفظ تخصيص الاستعمال','Usage allocation saved','使用分配已保存'),
('اليوم المسجل','Recorded day','记录日期'),
('الأيام المخصصة','Allocated days','分配天数'),
('المخصص من المنحة بعد الحفظ','Grant allocation after saving','保存后已分配额度'),
('المتبقي من سقف المنحة بعد الحفظ','Unallocated grant ceiling after saving','保存后未分配额度上限'),
('شهر خصم الاستعمال','Usage debit month','使用扣减月份'),
('تغير الرصيد الناتج عن هذا الحفظ: صفر. لا مبلغ نقدي.','Balance change from this save: zero. No cash amount.','本次保存引起的余额变化为零。无现金金额。'),
('أؤكد المنحة ويوم الاستعمال والكمية المعروضة','I confirm the grant, usage day and quantity shown','我确认所示额度、使用日期和数量'),
('حفظ التخصيص بعد المراجعة','Save allocation after review','审核后保存分配'),
('منحة الترحيل','Carry grant','结转额度'),
('اختر المنحة','Choose a grant','选择额度'),
('اختر خصم الشهر','Choose a monthly debit','选择月度扣减'),
('الأيام المخصصة، كسر أو عدد عشري','Allocated days, fraction or decimal','分配天数，可用分数或小数'),
('مراجعة تخصيص الاستعمال','Review usage allocation','审核使用分配'),
('تحتاج منحة ترحيل مثبتة وخصم استعمال شهري مسجل من النوع نفسه.','A verified carry grant and recorded monthly usage debit of the same type are required.','需要已验证的结转额度和同类型已记录的月度使用扣减。'),
('تعذر تخصيص الاستعمال. راجع المنحة واليوم والمصدر والجلسة؛ لم يحفظ تخصيص جديد.','Usage allocation refused. Check the grant, day, source and session. No new allocation was saved.','使用分配被拒绝。请检查额度、日期、来源和会话。未保存新分配。'),
]:
    EN[_ar]=_en
    ZH[_ar]=_zh

EN['راحة أسبوعية']='Weekly rest'
ZH['راحة أسبوعية']='每周休息'
EN['عطلة رسمية']='Official holiday'
ZH['عطلة رسمية']='法定假日'
ZH['سنوي']='年假'


for _ar,_en,_zh in [
('استبعاد الترحيل المنتهي','Expired Carry-Over Exclusion','已到期结转排除'),
('استبعاد صريح بعد نهاية مدة المنحة فقط، دون تصفير تلقائي أو صرف نقدي.','Explicit exclusion only after the grant window ends. No automatic erasure or cash payment.','仅在额度期限结束后明确排除。不自动清零或支付现金。'),
('تحتاج المراجعة إلى كل شهور العمل خلال مدة المنحة وتخصيص كل يوم استعمال مسجل، لمنع خصمه مرتين.','Review requires every employed month in the grant window and allocation of every recorded usage day to prevent a double debit.','审核需要额度期限内所有在职月份及每个已记录使用日的分配，以防重复扣减。'),
('تم حفظ استبعاد الترحيل','Carry exclusion saved','结转排除已保存'),
('استبعاد تلقائي لانتهاء مدة المنحة','Automatic exclusion: the grant window ended','自动排除：额度期限已结束'),
('نفّذ الاستبعاد المستحق','Post the due exclusion','执行到期排除'),
('أجزاء المديونية','Debt installments','债务分期'),
('تفاصيل المديونية','Debt details','债务详情'),
('مديونية مسجلة على الموظف','Debt recorded against the employee','员工已记录的债务'),
('مسودة الإجازة تبدأ داخل السنة الحالية، ويجوز أن تنتهي في السنة التالية. لا يمكن تسجيل تاريخ في سنة سابقة، ولا طلب كامل في سنة لم تبدأ بعد.','A leave draft starts inside the current year and may end in the following year. A date in a past year cannot be recorded, and a full request in a year that has not started yet is refused.','请假草稿从本年度内开始，可以结束于下一年。不能记录过去年份的日期，尚未开始的年份的完整申请会被拒绝。'),
('سقف المنحة الأصلي','Original grant ceiling','原始额度上限'),
('الاستعمال المثبت من المنحة','Verified grant usage','已验证额度使用'),
('الأيام المستبعدة','Excluded days','排除天数'),
('التغير في دفتر الرصيد','Balance ledger change','余额账簿变动'),
('خصم واحد للأيام غير المستعملة، بلا مبلغ نقدي أو تغيير راتب.','One debit for unused days, without cash or payroll changes.','未用天数仅扣减一次，不涉及现金或工资变更。'),
('أؤكد استبعاد الأيام غير المستعملة وخصمها المعروض','I confirm the exclusion of unused days and the debit shown','我确认排除未用天数及所示扣减'),
('حفظ الاستبعاد بعد المراجعة','Save exclusion after review','审核后保存排除'),
('مراجعة استبعاد الترحيل','Review carry exclusion','审核结转排除'),
('تحتاج منحة ترحيل موجبة مثبتة انتهت مدتها واكتملت أدلة استعمالها.','A verified positive expired carry grant with complete usage evidence is required.','需要已验证的正额到期结转额度及完整使用证据。'),
('تعذر استبعاد الترحيل المنتهي. راجع اكتمال الشهور وتخصيص كل الاستعمالات والمصدر والجلسة؛ لم يسجل خصم جديد.','Carry exclusion refused. Check monthly coverage, all usage allocations, source and session. No new debit was saved.','结转排除被拒绝。请检查月份覆盖、所有使用分配、来源和会话。未保存新扣减。'),
]:
    EN[_ar]=_en
    ZH[_ar]=_zh


for _ar,_en,_zh in [
('إعادة ربط المصدر بعد الاستعادة','Rebind source after restore','恢复后重新关联来源'),
('اربط مصدرًا مؤكدًا جديدًا بالمصدر المؤرشف بعد الاستعادة، بنفس الموظف والأرصدة وتاريخ البداية والسياسة.','Link a fresh confirmed source to its archived source after restore, with the same employee, balances, start date and policy.','恢复后，将新确认来源关联到归档来源，员工、余额、起始日期和规则必须相同。'),
('لا رصيد افتتاحي ثانٍ، ولا تغيير في بيانات الحسابات أو كلمات المرور أو سجلات المصدر القديمة.','No second opening credit and no changes to accounts, passwords or old source records.','不重复增加期初余额，不更改账户、密码或旧来源记录。'),
('المصدر المؤرشف','Archived source','归档来源'),
('المصدر المؤكد الجديد','Fresh confirmed source','新确认来源'),
('تاريخ بداية الرصيد','Balance start date','余额起始日期'),
('تغير دفتر الرصيد: صفر. محفوظ في سجل المراجعة فقط.','Balance ledger change: zero. Recorded in the audit log only.','余额账簿变动为零。仅记录在审计日志中。'),
('أؤكد تطابق المصدرين دون إضافة رصيد جديد','I confirm matching sources without a new balance credit','我确认来源匹配，不增加新余额'),
('حفظ إعادة الربط بعد المراجعة','Save rebind after review','审核后保存重新关联'),
('تم حفظ إعادة ربط المصدر','Source rebind saved','来源重新关联已保存'),
('اختر المصدر','Choose a source','选择来源'),
('مراجعة إعادة ربط المصدر','Review source rebind','审核来源重新关联'),
('تحتاج مصدرًا مؤرشفًا مطبقًا ومصدرًا جديدًا مؤكدًا في دورة الاستعادة الحالية.','An applied archived source and a fresh confirmed source in the current restore epoch are required.','需要已应用的归档来源和当前恢复周期中新确认的来源。'),
('تعذرت إعادة ربط المصدر. راجع مطابقة الأرصدة وتاريخ البداية والسياسة والجلسة؛ لم يضف رصيد جديد.','Source rebind refused. Check matching balances, start date, policy and session. No new balance was credited.','来源重新关联被拒绝。请检查余额、起始日期、规则和会话是否匹配。未增加新余额。'),
]:
    EN[_ar]=_en
    ZH[_ar]=_zh

# ADDITIVE: append after the carry-expiry translation loop in app/i18n.py
for _ar,_en,_zh in [
('عكس القرار','Reverse this decision','撤销此决定'),
('العكس يُبقي الإيصال القديم في السجل. بعده صحّح الشهر ثم أعد الترحيل.','Reversing keeps the old receipt in the history. After it, correct the month, then carry again.','撤销后旧凭证仍保留在记录中。之后请更正该月份,再重新结转。'),
('العكس يُبقي الإيصال القديم في السجل ويضيف قيدًا واحدًا يعيد الأيام المصفرة. بعده صحّح الشهر ثم أعد القرار.','Reversing keeps the old receipt in the history and adds one entry that gives the zeroed days back. After it, correct the month, then decide again.','撤销后旧凭证仍保留在记录中,并新增一条记录把清零的天数加回。之后请更正该月份,再重新决定。'),
('سبب العكس','Reason for the reversal','撤销原因'),
('أؤكد عكس هذا القرار','I confirm reversing this decision','我确认撤销此决定'),
('تم عكس القرار','Decision reversed','决定已撤销'),
('الإيصال القديم محفوظ في السجل.','The old receipt is kept in the history.','旧凭证已保留在记录中。'),
('تعذر عكس القرار. راجع أن الرصيد لم يُستخدم وأن السنة لم تُغلق؛ لم يُسجل شيء.','Reversal refused. Check that the balance was not used and the year is not closed; nothing was recorded.','撤销被拒绝。请检查余额尚未使用且该年度未关闭;未记录任何内容。'),
('تعذر عكس القرار. راجع أن السنة لم تُغلق وأن الرصيد لم يُستخدم؛ لم يُسجل شيء.','Reversal refused. Check that the year is not closed and the balance was not used; nothing was recorded.','撤销被拒绝。请检查该年度未关闭且余额尚未使用;未记录任何内容。'),
('تصفير رصيد الراحة والعطلة','Zero Weekly-Rest and Holiday Balance','每周休息与法定假日余额清零'),
('قرار صريح من الموارد البشرية لموظف واحد: تصفير المتبقي الموجب من الراحة الأسبوعية أو العطلة الرسمية لسنة مكتملة بدل ترحيله.','Explicit HR decision for one employee: zero the positive leftover weekly rest or official holiday of a completed year instead of carrying it.','人事为单个员工的明确决定:对已完成年度剩余的正数每周休息或法定假日清零,而不是结转。'),
('التصفير لا يدفع نقدًا. الصرف النقدي اليدوي لأي نوع يبقى منفصلًا. الرصيد السالب لا يُمحى ولا يصفّر.','Zeroing pays no cash. Manual cash-out of any type stays separate. A negative balance is never erased or zeroed.','清零不支付现金。任何类型的手动现金兑付仍然独立。负余额不会被抹除或清零。'),
('تم حفظ قرار التصفير','Zero decision saved','清零决定已保存'),
('الأيام المصفرة','Days zeroed','清零天数'),
('المبلغ النقدي','Cash amount','现金金额'),
('خصم واحد للأيام المصفرة، بلا مبلغ نقدي أو تغيير راتب.','One debit for the zeroed days, with no cash amount or salary change.','对清零天数只扣一次,不产生现金金额或工资变动。'),
('أؤكد تصفير الأيام المعروضة وعدم ترحيلها','I confirm zeroing the days shown and not carrying them','我确认清零所示天数且不结转'),
('حفظ التصفير بعد المراجعة','Save zero decision after review','审核后保存清零'),
('النوع والسنة المكتملة','Type and completed year','类型和已完成年度'),
('اختر النوع والسنة','Choose type and year','选择类型和年度'),
('مراجعة التصفير','Review zeroing','审核清零'),
('تحتاج سنة مكتملة بمصدر رصيد مثبت.','A completed year with a confirmed balance source is required.','需要有已确认余额来源的已完成年度。'),
('تعذر حفظ قرار التصفير. راجع مصدر السنة والخصومات اللاحقة والجلسة؛ لم يسجل خصم جديد.','Zero decision refused. Check the year source, later debits and session; no new debit was recorded.','清零被拒绝。请检查年度来源、后续扣减和会话;未记录新的扣减。'),
]:
    EN[_ar]=_en
    ZH[_ar]=_zh

# Language-purity gaps found by a render/template check: exact template text nodes
# that stayed Arabic in EN and ZH. Wording reuses the catalog's existing terms.
for _ar, _en, _zh in [
    # 9 Dec 2026, sync status skipped-rows block and the leave sheet's overdraft lines (i18n_audit).
    ('صفوف مستنية', 'Rows waiting', '待处理行'),
    ('صف نزل من الرئيسي ولم يستطع هذا الجهاز استخدامه، ولم يوقف بقية المزامنة.',
     'A row arrived from the main device that this device could not use; it did not stop the rest of the sync.',
     '一行从主设备传来，本设备无法使用；它没有中断其余同步。'),
    ('اعرض الصفوف المستنية', 'Show the waiting rows', '显示待处理行'),
    ('هذه الصفوف محتاجة إعادة دفع يدوي من الجهاز الرئيسي. العدد والقائمة ظاهران للمدير، والصفوف الباقية نزلت عادي.',
     'These rows need a manual re-push from the main device. The count and the list are visible to the manager; the other rows arrived normally.',
     '这些行需要从主设备手动重新推送。数量和清单对管理员可见；其余行已正常到达。'),
    ('تعذر اعتماد الإجازة. راجع حالة المسودة والبيانات.', 'The leave could not be approved. Check the draft status and the data.',
     '无法批准该休假。请检查草稿状态和数据。'),
    # The payslip's debt line: line_label() prints the Chinese line under the Arabic one, and this key had neither.
    ('مديونية', 'Debt', '债务'),
    # main.py builds this debt-row label; the label prints with a colon added, so both forms are here.
    ('أقساط سلفة غير مسددة', 'Unpaid advance installments', '未还预支分期'),
    ('أقساط سلفة غير مسددة:', 'Unpaid advance installments:', '未还预支分期：'),
    # 9 Dec 2026, leave_departments.html (review finding): the opening-date error and the day-decision row. Only the
    # nodes that were really absent are added; the rest of that page was already in the catalog.
    ('تعذر تجهيز ملف القسم: مفيش سجل حضور من تاريخ الفتحة',
     'The department file could not be prepared: there is no attendance record from the opening date',
     '无法准备部门文件：自开放日期起没有考勤记录'),
    ('— سجّل الحضور أو غيّر تاريخ الفتحة.', '— record attendance or change the opening date.',
     '——请录入考勤或更改开放日期。'),
    ('مفيش بصمة مسجلة يوم', 'No fingerprint recorded on', '当天没有指纹记录：'),
    ('وملف القسم بيقول حاضر. لو الموظف حضر سجّله «حاضر — إدخال يدوي»، ولو سجّلته غياب هيتخصم منه يوم.',
     'and the department file says present. If the employee attended, record "Present — manual entry"; recording absence deducts a day.',
     '部门文件显示出勤。若员工确实到岗，请选择“出勤——手工录入”；若记为缺勤将扣减一天。'),
    ('خانة اليوم فاضية في ملف القسم، ومفيش بصمة مسجلة يوم',
     'The day is blank in the department file and no fingerprint is recorded on',
     '部门文件中该日为空白，且没有指纹记录：'),
    ('حضور أقل من ٥ ساعات يوم', 'Fewer than 5 hours present on', '当天出勤不足 5 小时：'),
    ('محتاج قرار من الموارد البشرية يوم', 'Needs an HR decision on', '需要人力资源决定：'),
    ('حاضر — إدخال يدوي', 'Present — manual entry', '出勤——手工录入'),
    ('غياب (خصم)', 'Absence (deduction)', '缺勤（扣减）'),
    ('(جلستك الحالية)', '(your current session)', '（您当前的会话）'),
    ('. إنشاء رموز جديدة يبطل كل الرموز السابقة.', '. Generating new codes invalidates all previous codes.', '。生成新代码将使所有旧代码失效。'),
    ('· اطلاع فقط', '· View only', '· 仅查看'),
    ('استعادة كلمة المرور — نظام الموارد البشرية', 'Password Recovery — HR System', '找回密码 — 人力资源系统'),
    ('اسم المستخدم:', 'Username:', '用户名：'),
    ('اضغط أي سطر لفتح التفاصيل والإجراءات.', 'Click any row to open its details and actions.', '点击任意一行可打开详情和操作。'),
    ('الحساب', 'Account', '账户'),
    ('الصرف', 'Payment', '支付'),
    ('تغيرت بيانات الحسابات أثناء تنفيذ الإجراء (ربما بعد استرجاع نسخة احتياطية). راجع القائمة وأعد المحاولة.',
     'Account data changed while the action was running (possibly after a backup restore). Review the list and try again.',
     '操作执行期间账户数据发生了变化（可能是在恢复备份之后）。请查看列表后重试。'),
    ('تغيرت صلاحية حسابك أثناء تنفيذ الإجراء. سجل الدخول من جديد وأعد المحاولة.',
     'Your account permission changed while the action was running. Sign in again and retry.',
     '操作执行期间您的账户权限发生了变化。请重新登录后重试。'),
    ('رجع من نسخة قديمة — يُفعَّل فقط بإعادة تعيين كلمة مرور جديدة من الأسفل.',
     'Returned from an old backup — it is activated only by resetting a new password below.',
     '随旧备份恢复而回——只有在下方重置新密码后才会启用。'),
    ('هذا الحساب رجع من نسخة احتياطية قديمة وكلمة مروره القديمة غير موثوقة. لا يمكن تفعيله كما هو: اضغط «إعادة تعيين كلمة المرور» بجانبه، وسيُفعَّل تلقائيًا بكلمة المرور الجديدة.',
     'This account returned from an old backup and its old password is not trusted. It cannot be activated as is: press "Reset password" next to it, and it will be activated automatically with the new password.',
     '该账户随旧备份恢复而回，其旧密码不可信，无法直接启用：请点击其旁边的“重置密码”，系统将自动使用新密码启用。'),
    ('هذا الحساب كان مقفولًا بعد رجوعه من نسخة قديمة؛ أُعيد تفعيله الآن بكلمة المرور الجديدة وأُبطلت القديمة نهائيًا.',
     'This account was locked after returning from an old backup; it is now reactivated with the new password and the old one is permanently invalidated.',
     '该账户在随旧备份恢复后被锁定；现已使用新密码重新启用，旧密码已被永久作废。'),
    ('يحتاج إعادة تعيين كلمة مرور', 'Needs a password reset', '需要重置密码'),
    ('خيارات غير متاحة لصلاحية حسابك:', 'Options not available for your account role:', '您的账户权限无法使用以下选项：'),
    ('القيمة المدخلة في الرقم القومي مستخدمة لموظف آخر.', 'The national ID entered is already used by another employee.', '所填国民身份证号已被其他员工使用。'),
    ('القيمة المدخلة في رقم البصمة مستخدمة لموظف آخر.', 'The fingerprint number entered is already used by another employee.', '所填指纹编号已被其他员工使用。'),
    ('القيمة المدخلة في رقم الباسبور مستخدمة لموظف آخر.', 'The passport number entered is already used by another employee.', '所填护照号码已被其他员工使用。'),
    ('وقت استخراج التقرير', 'Report generated at', '报告生成时间'),
    ('باسبور', 'Passport', '护照'),
]:
    EN[_ar] = _en
    ZH[_ar] = _zh


# ADDITIVE: payslip lines for the leave cash-out and the carried deduction.
for _ar,_en,_zh in [
('بدل رصيد الإجازات','Leave balance cash-out','休假余额兑现'),
('مرحّل من الشهر السابق','Carried from previous month','上月结转'),
]:
    EN[_ar]=_en
    ZH[_ar]=_zh

# ADDITIVE: reward category labels (staff actions page).
for _ar,_en,_zh in [
('مكافأة أداء متميز','Outstanding performance reward','杰出表现奖励'),
('مكافأة حضور والتزام','Attendance and commitment reward','出勤与敬业奖励'),
('مكافأة إشغال/مبيعات','Occupancy / sales reward','入住率/销售奖励'),
('موظف الشهر','Employee of the month','月度最佳员工'),
('خدمة ضيف متميزة','Outstanding guest service','杰出宾客服务'),
('عمل إضافي استثنائي أو طوارئ','Exceptional or emergency overtime','特殊或紧急加班'),
('موسم أو عيد','Season or holiday reward','节令或节日奖励'),
('اقتراح تحسين أو توفير تكلفة','Improvement or cost-saving suggestion','改进或节约成本建议'),
('بدل أو مكافأة تدريب وتطوير','Training and development allowance or reward','培训与发展津贴或奖励'),
('هدية عينية أو قسيمة شراء','In-kind gift or voucher','实物礼品或购物券'),
('خطاب شكر في الملف','Thank-you letter in file','归档感谢信'),
]:
    EN[_ar]=_en
    ZH[_ar]=_zh

# Raw punch review screen (attendance_punch_review_routes). Existing keys keep their existing translation.
EN.update({
    'مراجعة البصمات الخام': 'Raw Punch Review',
    'للقراءة والمراجعة فقط. لا تُحذف أي بصمة ولا يُعتمد حضور من هذه الشاشة.': 'Read and review only. No punch is deleted and no attendance is approved from this screen.',
    'العودة للحضور': 'Back to Attendance',
    'ملف بصمات الجهاز (XLS أو XLSX)': 'Fingerprint device file (XLS or XLSX)',
    'عرض المراجعة': 'Review',
    'الأيام التي تحتاج مراجعة:': 'Days needing review:',
    'من أصل': 'out of',
    'بصمات محذوفة': 'punch(es) deleted',
    'بصمات بلا موظف معروف لم تُعرض هنا': 'punch(es) with no known employee are not shown here',
    'مكررة': 'Duplicate',
    'غير مقروءة': 'Unreadable',
    'الخلية الأصلية:': 'Original cell:',
    'البصمات المحفوظة:': 'Punches kept:',
    'المكرر:': 'Duplicated:',
    'عدد المرات:': 'Times:',
    'تم الإبقاء عليها للمراجعة.': 'Kept for review.',
    'الجزء غير المقروء:': 'Unreadable part:',
    'اقرأ الخلية من الملف الأصلي.': 'Read the cell from the original file.',
    'لا توجد أيام تحتاج مراجعة في هذا الملف.': 'No days need review in this file.',
    'صيغة الملف غير مدعومة. استخدم XLS أو XLSX.': 'This file type is not supported. Use XLS or XLSX.',
    'حجم الملف أكبر من الحد المسموح. قسّم الملف إلى ملفات أصغر ثم ارفعه من جديد.': 'The file is larger than the allowed limit. Split it into smaller files, then upload it again.',
    'لا يوجد موظف مسجّل بكود أو رقم بصمة لمطابقة الملف. سجّل الكود أو رقم البصمة في بيانات الموظفين ثم ارفع الملف من جديد.': 'No employee is registered with a code or fingerprint number to match the file. Save the code or fingerprint number in the employee records, then upload the file again.',
    'رقم البصمة أو الكود مسجّل لأكثر من موظف. صحّح بيانات أحدهما ثم ارفع الملف من جديد.': 'The same fingerprint number or code is saved for more than one employee. Correct one of them, then upload the file again.',
    'أسماء تطابق أكثر من موظف، لذلك لم تُطابَق البصمات المعرَّفة بالاسم فقط:': 'Names shared by more than one employee, so punches identified only by name were not matched:',
    'أكواد أو أسماء الموظفين متكررة ولا يمكن مطابقتها بأمان.': 'Employee codes or names are duplicated and cannot be matched safely.',
    'تعذر قراءة الملف كتقرير بصمات. راجع الملف الأصلي.': 'The file could not be read as a fingerprint report. Check the original file.',
})
ZH.update({
    'مراجعة البصمات الخام': '原始打卡审核',
    'للقراءة والمراجعة فقط. لا تُحذف أي بصمة ولا يُعتمد حضور من هذه الشاشة.': '仅供查看和审核。此页面不会删除任何打卡记录，也不会确认考勤。',
    'العودة للحضور': '返回考勤',
    'ملف بصمات الجهاز (XLS أو XLSX)': '打卡机文件（XLS 或 XLSX）',
    'عرض المراجعة': '查看审核',
    'الأيام التي تحتاج مراجعة:': '需要审核的天数：',
    'من أصل': '/',
    'بصمات محذوفة': '条打卡记录被删除',
    'بصمات بلا موظف معروف لم تُعرض هنا': '条打卡记录无已知员工，未在此显示',
    'مكررة': '重复',
    'غير مقروءة': '无法识别',
    'الخلية الأصلية:': '原始单元格：',
    'البصمات المحفوظة:': '已保留的打卡：',
    'المكرر:': '重复：',
    'عدد المرات:': '次数：',
    'تم الإبقاء عليها للمراجعة.': '已保留供审核。',
    'الجزء غير المقروء:': '无法识别的部分：',
    'اقرأ الخلية من الملف الأصلي.': '请从原始文件中查看该单元格。',
    'لا توجد أيام تحتاج مراجعة في هذا الملف.': '此文件中没有需要审核的日期。',
    'صيغة الملف غير مدعومة. استخدم XLS أو XLSX.': '不支持该文件格式。请使用 XLS 或 XLSX。',
    'حجم الملف أكبر من الحد المسموح. قسّم الملف إلى ملفات أصغر ثم ارفعه من جديد.': '文件超过允许的大小上限。请拆分成较小的文件，然后重新上传。',
    'لا يوجد موظف مسجّل بكود أو رقم بصمة لمطابقة الملف. سجّل الكود أو رقم البصمة في بيانات الموظفين ثم ارفع الملف من جديد.': '没有登记编号或指纹号的员工可用于匹配文件。请在员工资料中登记编号或指纹号，然后重新上传文件。',
    'أكواد أو أسماء الموظفين متكررة ولا يمكن مطابقتها بأمان.': '员工编号或姓名重复，无法安全匹配。',
    'رقم البصمة أو الكود مسجّل لأكثر من موظف. صحّح بيانات أحدهما ثم ارفع الملف من جديد.': '同一个指纹号或编号登记在多位员工名下。请更正其中一位的资料，然后重新上传文件。',
    'أسماء تطابق أكثر من موظف، لذلك لم تُطابَق البصمات المعرَّفة بالاسم فقط:': '以下姓名对应多名员工，因此仅凭姓名识别的打卡未做匹配：',
    'تعذر قراءة الملف كتقرير بصمات. راجع الملف الأصلي.': '无法将该文件读取为指纹报告。请检查原始文件。',
})

EN.update({'لا يمكن تسجيل تغيير في الراتب الأساسي بتاريخ سريان داخل شهر رواتب مقفل. اختر تاريخًا في الشهر الحالي، وسجّل الفرق كمكافأة أو خصم بأثر رجعي.': 'A basic salary change cannot be dated inside a closed payroll month. Choose a date in the current month and record the difference as a retroactive bonus or deduction.'})
ZH.update({'لا يمكن تسجيل تغيير في الراتب الأساسي بتاريخ سريان داخل شهر رواتب مقفل. اختر تاريخًا في الشهر الحالي، وسجّل الفرق كمكافأة أو خصم بأثر رجعي.': '不能登记生效日期在已关闭工资月份内的基本工资变更。请选择当月日期，并将差额记为追溯奖金或扣款。'})

EN['مرحَّل إلى الشهر التالي']='Carried to next month'
EN["تعذر تجهيز ملف القسم: تاريخ تقييم العمر ناقص للأشهر دي."] = "Could not prepare the department file: the age evaluation date is missing for these months."

EN.update({
    'أيام مدخلة في البرنامج ولم تُسجل بعد في إكسل الحضور': 'Days entered in the program but not yet recorded in the attendance Excel',
    'مرضية سنة': 'Sick leave, year',
    'تنبيه المرضي': 'Sick alert',
    'بلغ الحد': 'Threshold reached:',
    'لم يبلغ أي حد': 'No threshold reached',
    'أيام بلا شهادة طبية': 'Days without a medical certificate:',
    'تحذير فقط، لا يُرفض أي يوم مرضي. أيام مرضية بلا شهادة طبية هذه السنة:': 'Warning only, no sick day is rejected. Sick days without a medical certificate this year:',
    'غير معروف (لم تُسجَّل حالة الشهادة)': 'Unknown (certificate status not recorded)',
})
ZH['مرحَّل إلى الشهر التالي']='结转至下月'
ZH["تعذر تجهيز ملف القسم: تاريخ تقييم العمر ناقص للأشهر دي."] = "未能准备部门文件：以下月份缺少年龄评估日期。"

ZH.update({
    'أيام مدخلة في البرنامج ولم تُسجل بعد في إكسل الحضور': '已在程序中录入但尚未记入考勤 Excel 的天数',
    'مرضية سنة': '病假，年份',
    'تنبيه المرضي': '病假提醒',
    'بلغ الحد': '已达到阈值：',
    'لم يبلغ أي حد': '未达到任何阈值',
    'أيام بلا شهادة طبية': '无医疗证明的天数：',
    'تحذير فقط، لا يُرفض أي يوم مرضي. أيام مرضية بلا شهادة طبية هذه السنة:': '仅提醒，不会拒绝任何病假日。今年无医疗证明的病假天数：',
    'غير معروف (لم تُسجَّل حالة الشهادة)': '未知（未记录证明状态）',
})

EN.update({
"مطابق لملف القسم":"Matches department file",
"مرجع المقارنة:":"Comparison reference:",
})
ZH.update({
"مطابق لملف القسم":"与部门文件一致",
"مرجع المقارنة:":"比对编号：",
})

# Leave exact adjustment + carry grant screens (wired leave modules)
EN.update({
    'تعديل رصيد إجازات يدوي': 'Manual leave balance adjustment',
    'متاح لمدير الموارد البشرية فقط. التعديل يتم على مرحلتين: مراجعة ثم تأكيد، ولا يُحفظ أي شيء قبل التأكيد.': 'Available to the HR manager only. The adjustment happens in two steps: review then confirmation, and nothing is saved before confirmation.',
    'المراجعة قبل الحفظ': 'Review before saving',
    'القيمة': 'Value',
    'الرصيد الحالي': 'Current balance',
    'التعديل': 'Adjustment',
    'الرصيد بعد التعديل': 'Balance after adjustment',
    'بصمة الأدلة المراجعة': 'Reviewed evidence digest',
    'منفذ العملية': 'Operator',
    '(الجلسة الحالية)': '(current session)',
    'إذا تغيّر الرصيد أو أي بند بعد هذه المراجعة، يُرفض الحفظ وتُعاد المراجعة.': 'If the balance or any item changes after this review, saving is refused and the review is repeated.',
    'أؤكد بيانات التعديل والرصيد بعده كما هو معروض': 'I confirm the adjustment data and the resulting balance as shown',
    'تأكيد وحفظ التعديل': 'Confirm and save the adjustment',
    'إلغاء': 'Cancel',
    'تم حفظ التعديل': 'Adjustment saved',
    'الرصيد بعد التعديل:': 'Balance after adjustment:',
    'مفتاح العملية:': 'Operation key:',
    'بيانات التعديل': 'Adjustment data',
    'نوع الرصيد': 'Balance type',
    'عدد الأيام (+ إضافة / − خصم)': 'Number of days (+ add / − deduct)',
    'سنة الاستحقاق': 'Entitlement year',
    'تاريخ الإتاحة': 'Release date',
    'مفتاح العملية (يمنع التكرار)': 'Operation key (prevents duplicates)',
    'سبب التعديل (إلزامي)': 'Adjustment reason (required)',
    'مراجعة التعديل': 'Review the adjustment',
    'تعذر حفظ التعديل. راجع الرصيد والأدلة والجلسة؛ لا يوجد تعديل جديد محفوظ.': 'Could not save the adjustment. Check the balance, evidence and session; no new adjustment was saved.',
    'تتطلب العملية جلسة مدير موارد بشرية حالية.': 'The operation requires a current HR manager session.',
    'منح رصيد مرحّل': 'Grant carried balance',
    'منح رصيد مرحّل من سنة مكتملة': 'Grant carried balance from a completed year',
    'مدة المنح مفتوحة وتُحدد عند المنح، وليست ثابتة في يناير. انتهاء المدة لا يمسح الرصيد؛ خارج المدة يظهر الرصيد محفوظًا غير متاح، ولا يُخصم تلقائيًا.': 'The grant window is open and set at grant time, not fixed in January. Expiry never erases the balance; outside the window the balance stays recorded but unavailable, and is never deducted automatically.',
    'راجع قبل التأكيد': 'Review before confirming',
    'سنة المصدر': 'Source year',
    'المتبقي المرحّل': 'Carried remainder',
    'سنة الإتاحة': 'Availability year',
    'متاح من': 'Available from',
    'متاح حتى': 'Available until',
    'حتى': 'until',
    'لا رصيد موجبًا؛ لا مدة إتاحة.': 'No positive balance; no availability window.',
    'أؤكد مصدر السنة والمبلغ المرحّل والمدة المعروضة': 'I confirm the year source, the carried amount and the shown window',
    'تأكيد وحفظ المنح': 'Confirm and save the grant',
    'تم حفظ المنح': 'Grant saved',
    'المتبقي المرحّل:': 'Carried remainder:',
    'سنة الإتاحة:': 'Availability year:',
    'سُجل الترحيل دون إضافة رصيد ثانية.': 'The carry was recorded without crediting the balance a second time.',
    'تاريخ المنح': 'Grant date',
    'حدد المدة فقط عند وجود باقٍ موجب للترحيل. لا نهاية مدة مفترضة ولا تصفير تلقائي.': 'Set the window only when a positive remainder is carried. No assumed window end and no automatic zeroing.',
    'سبب المنح (إلزامي)': 'Grant reason (required)',
    'مراجعة المنح': 'Review the grant',
    'تعذر حفظ المنح. راجع مصدر السنة والمدة والجلسة؛ لا يوجد منح جديد محفوظ.': 'Could not save the grant. Check the year source, window and session; no new grant was saved.',
})
ZH.update({
    'تعديل رصيد إجازات يدوي': '手动调整休假余额',
    'متاح لمدير الموارد البشرية فقط. التعديل يتم على مرحلتين: مراجعة ثم تأكيد، ولا يُحفظ أي شيء قبل التأكيد.': '仅人力资源经理可用。调整分两步：先审核再确认，确认前不保存任何内容。',
    'المراجعة قبل الحفظ': '保存前审核',
    'القيمة': '值',
    'الرصيد الحالي': '当前余额',
    'التعديل': '调整',
    'الرصيد بعد التعديل': '调整后余额',
    'بصمة الأدلة المراجعة': '已审核证据摘要',
    'منفذ العملية': '经办人',
    '(الجلسة الحالية)': '（当前会话）',
    'إذا تغيّر الرصيد أو أي بند بعد هذه المراجعة، يُرفض الحفظ وتُعاد المراجعة.': '如果审核后余额或任何项目发生变化，保存将被拒绝并重新审核。',
    'أؤكد بيانات التعديل والرصيد بعده كما هو معروض': '我确认调整数据及调整后余额与所示一致',
    'تأكيد وحفظ التعديل': '确认并保存调整',
    'إلغاء': '取消',
    'تم حفظ التعديل': '调整已保存',
    'الرصيد بعد التعديل:': '调整后余额：',
    'مفتاح العملية:': '操作键：',
    'بيانات التعديل': '调整数据',
    'نوع الرصيد': '余额类型',
    'عدد الأيام (+ إضافة / − خصم)': '天数（+ 增加 / − 扣减）',
    'سنة الاستحقاق': '应享年份',
    'تاريخ الإتاحة': '生效日期',
    'مفتاح العملية (يمنع التكرار)': '操作键（防止重复）',
    'سبب التعديل (إلزامي)': '调整原因（必填）',
    'مراجعة التعديل': '审核调整',
    'تعذر حفظ التعديل. راجع الرصيد والأدلة والجلسة؛ لا يوجد تعديل جديد محفوظ.': '无法保存调整。请检查余额、证据和会话；未保存新调整。',
    'تتطلب العملية جلسة مدير موارد بشرية حالية.': '该操作需要当前的人力资源经理会话。',
    'منح رصيد مرحّل': '授予结转余额',
    'منح رصيد مرحّل من سنة مكتملة': '从已完成年度授予结转余额',
    'مدة المنح مفتوحة وتُحدد عند المنح، وليست ثابتة في يناير. انتهاء المدة لا يمسح الرصيد؛ خارج المدة يظهر الرصيد محفوظًا غير متاح، ولا يُخصم تلقائيًا.': '授予窗口是开放的，在授予时确定，不固定在一月。到期不会清除余额；窗口外余额保留记录但不可用，也不会自动扣减。',
    'راجع قبل التأكيد': '确认前审核',
    'سنة المصدر': '来源年份',
    'المتبقي المرحّل': '结转剩余',
    'سنة الإتاحة': '可用年份',
    'متاح من': '可用开始',
    'متاح حتى': '可用截止',
    'حتى': '至',
    'لا رصيد موجبًا؛ لا مدة إتاحة.': '无正余额；无可用窗口。',
    'أؤكد مصدر السنة والمبلغ المرحّل والمدة المعروضة': '我确认年度来源、结转金额和所示窗口',
    'تأكيد وحفظ المنح': '确认并保存授予',
    'تم حفظ المنح': '授予已保存',
    'المتبقي المرحّل:': '结转剩余：',
    'سنة الإتاحة:': '可用年份：',
    'سُجل الترحيل دون إضافة رصيد ثانية.': '结转已记录，未重复记入余额。',
    'تاريخ المنح': '授予日期',
    'حدد المدة فقط عند وجود باقٍ موجب للترحيل. لا نهاية مدة مفترضة ولا تصفير تلقائي.': '仅在有正余额结转时设置窗口。没有默认的窗口结束日期，也不会自动清零。',
    'سبب المنح (إلزامي)': '授予原因（必填）',
    'مراجعة المنح': '审核授予',
    'تعذر حفظ المنح. راجع مصدر السنة والمدة والجلسة؛ لا يوجد منح جديد محفوظ.': '无法保存授予。请检查年度来源、窗口和会话；未保存新授予。',
})

# Late-year new-hire annual preservation screen (read-only)
EN.update({
    'حفظ رصيد المعينين في نوفمبر وديسمبر': 'Late-year hire annual preservation',
    'مراجعة حفظ الرصيد السنوي للمعينين في نوفمبر وديسمبر': 'Annual preservation review for November and December hires',
    'عرض للقراءة فقط لمن عُين في سنة الاستحقاق. الحفظ لا يسرع الإتاحة ولا ينشئ رصيدا قابلا للصرف ولا أي إجراء نقدي.': 'A read-only view for employees hired during the earning year. Preservation never accelerates release and creates no spendable credit and no cash action.',
    'السنة': 'Year',
    'يُقيم حفظ أواخر السنة بعد نهاية سنة الاستحقاق.': 'Late-year preservation is evaluated after the earning year ends.',
    'الموظف': 'Employee',
    'تاريخ التعيين': 'Hire date',
    'المكتسب': 'Earned',
    'المستخدم منه': 'Used from it',
    'المحفوظ للسنة الجديدة': 'Preserved for the new year',
    'متاح منه فورا': 'Immediately available',
    'محجوز حتى الإتاحة': 'Held until release',
    'أقرب تاريخ إتاحة': 'Earliest release date',
    'الحالة': 'Status',
    'يُحفظ تلقائيا': 'Preserved automatically',
    'أدلة غير محسومة': 'Unresolved evidence',
    'خارج الاستثناء — تسوية عادية': 'Outside the exception — ordinary settlement',
    'من عُين في نوفمبر أو ديسمبر من سنة الاستحقاق يُحفظ كامل المتبقي السنوي تلقائيا للسنة الجديدة بلا صرف نقدي.': 'An employee hired in November or December of the earning year keeps the whole annual remainder automatically for the new year, with no cash payout.',
    'تعذر عرض حفظ رصيد أواخر السنة. راجع السنة المحددة.': 'Could not show late-year preservation. Check the selected year.',
})
ZH.update({
    'حفظ رصيد المعينين في نوفمبر وديسمبر': '11月/12月入职年假保留',
    'مراجعة حفظ الرصيد السنوي للمعينين في نوفمبر وديسمبر': '11月和12月入职员工年假保留审核',
    'عرض للقراءة فقط لمن عُين في سنة الاستحقاق. الحفظ لا يسرع الإتاحة ولا ينشئ رصيدا قابلا للصرف ولا أي إجراء نقدي.': '入职于应计年度员工的只读视图。保留不会加速释放，不产生可用额度，也不产生任何现金操作。',
    'السنة': '年份',
    'يُقيم حفظ أواخر السنة بعد نهاية سنة الاستحقاق.': '年末保留在应计年度结束后进行评估。',
    'الموظف': '员工',
    'تاريخ التعيين': '入职日期',
    'المكتسب': '应得',
    'المستخدم منه': '已使用',
    'المحفوظ للسنة الجديدة': '保留至新年度',
    'متاح منه فورا': '立即可用',
    'محجوز حتى الإتاحة': '保留至释放',
    'أقرب تاريخ إتاحة': '最早释放日期',
    'الحالة': '状态',
    'يُحفظ تلقائيا': '自动保留',
    'أدلة غير محسومة': '证据未决',
    'خارج الاستثناء — تسوية عادية': '不属于例外——按常规结算',
    'من عُين في نوفمبر أو ديسمبر من سنة الاستحقاق يُحفظ كامل المتبقي السنوي تلقائيا للسنة الجديدة بلا صرف نقدي.': '在应计年度的11月或12月入职的员工，其全年年假剩余自动保留至新年度，不进行现金支付。',
    'تعذر عرض حفظ رصيد أواخر السنة. راجع السنة المحددة.': '无法显示年末保留。请检查所选年份。',
})

# Termination evidence screen (read-only)
EN.update({
    'أدلة إنهاء الخدمة': 'Termination evidence',
    'عرض أدلة للقراءة فقط. لا يخصم ولا يسوي ولا يرحل أي مبلغ تلقائيا.': 'A read-only evidence view. It deducts, settles and carries no amount automatically.',
    'تاريخ نهاية العمل المسجل': 'Recorded final work date',
    'يجب أن يطابق نهاية آخر فترة خدمة مسجلة': 'It must match the end of the last recorded service period',
    'حد الستة أشهر — تحديد يدوي موثق': 'Six-month boundary — documented manual selection',
    'أقل من ستة أشهر': 'Under six months',
    'ستة أشهر أو أكثر': 'Six months or more',
    'تاريخ نهاية العمل لا يطابق نهاية آخر فترة خدمة مسجلة': 'The final work date does not match the last recorded service period end',
    'الخدمة والسجل': 'Service and register',
    'تاريخ التعيين الأصلي': 'Original hire date',
    'أيام الخدمة منذ التعيين': 'Service days since hire',
    'سنوي مستخدم منذ التعيين': 'Annual used since hire',
    'غير مكتمل — ليس صفرا': 'Incomplete — not zero',
    'أيام غير معروفة في السجل': 'Unknown register days',
    'بصمة حزمة الأدلة': 'Evidence bundle digest',
    'حد الستة أشهر': 'Six-month boundary',
    'بانتظار قرارك (س1)': 'Awaiting your decision (Q1)',
    'الشاشة لا تفترض القاعدة: يختارها مدير الموارد البشرية يدويا لكل حالة حتى يصدر القرار.': 'The screen assumes no rule: the HR manager selects it manually per case until the decision is issued.',
    'تنبيهات تحتاج مراجعة قبل الاعتماد': 'Alerts that need a review before approval',
    'سجل بعد نهاية الخدمة يحتاج مراجعة': 'Register entries after the service end need review',
    'فترات خدمة متعددة (إعادة تعيين) — نطاق احتساب الاستخدام غير محسوم (س2)': 'Multiple service periods (rehire) — usage scope unresolved (Q2)',
    'حد الستة أشهر لم يحدد يدويا بعد': 'Six-month boundary not manually selected yet',
    'أيام غير معروفة في السجل — الاستخدام غير مكتمل وليس صفرا': 'Unknown register days — usage is incomplete, not zero',
    'تاريخ التعيين الأصلي وبداية أول فترة خدمة غير متطابقين': 'Original hire date and first service period start disagree',
    'أدلة إجازات مرتبطة غير محسومة — لا استنتاج من السجل': 'Linked leave evidence unresolved — no register inference',
    'أرصدة سيناريو سالبة تحتاج مراجعة': 'Negative scenario balances need review',
    'تعذر عرض أدلة إنهاء الخدمة. راجع المصدر والتاريخ المحدد.': 'Could not show termination evidence. Check the source and selected date.',
})
ZH.update({
    'أدلة إنهاء الخدمة': '离职证据',
    'عرض أدلة للقراءة فقط. لا يخصم ولا يسوي ولا يرحل أي مبلغ تلقائيا.': '只读证据视图。不自动扣减、结算或结转任何金额。',
    'تاريخ نهاية العمل المسجل': '已记录的最后工作日期',
    'يجب أن يطابق نهاية آخر فترة خدمة مسجلة': '必须与最后一段已记录服务期的结束一致',
    'حد الستة أشهر — تحديد يدوي موثق': '六个月界限——手动记录选择',
    'أقل من ستة أشهر': '少于六个月',
    'ستة أشهر أو أكثر': '六个月或以上',
    'تاريخ نهاية العمل لا يطابق نهاية آخر فترة خدمة مسجلة': '最后工作日期与最后一段已记录服务期的结束不一致',
    'الخدمة والسجل': '服务与登记',
    'تاريخ التعيين الأصلي': '原始入职日期',
    'أيام الخدمة منذ التعيين': '入职以来服务天数',
    'سنوي مستخدم منذ التعيين': '入职以来已用年假',
    'غير مكتمل — ليس صفرا': '不完整——并非为零',
    'أيام غير معروفة في السجل': '登记中未知天数',
    'بصمة حزمة الأدلة': '证据包摘要',
    'حد الستة أشهر': '六个月界限',
    'بانتظار قرارك (س1)': '等待您的决定（问题1）',
    'الشاشة لا تفترض القاعدة: يختارها مدير الموارد البشرية يدويا لكل حالة حتى يصدر القرار.': '本界面不预设规则：在决定发布前由人力资源经理逐案手动选择。',
    'تنبيهات تحتاج مراجعة قبل الاعتماد': '需要在批准前复核的提醒',
    'سجل بعد نهاية الخدمة يحتاج مراجعة': '服务结束后的登记记录需要审核',
    'فترات خدمة متعددة (إعادة تعيين) — نطاق احتساب الاستخدام غير محسوم (س2)': '多段服务期（重新入职）——使用范围未决（问题2）',
    'حد الستة أشهر لم يحدد يدويا بعد': '六个月界限尚未手动选择',
    'أيام غير معروفة في السجل — الاستخدام غير مكتمل وليس صفرا': '登记中存在未知天数——使用记录不完整，并非为零',
    'تاريخ التعيين الأصلي وبداية أول فترة خدمة غير متطابقين': '原始入职日期与第一段服务期开始不一致',
    'أدلة إجازات مرتبطة غير محسومة — لا استنتاج من السجل': '关联休假证据未决——不从登记推断',
    'أرصدة سيناريو سالبة تحتاج مراجعة': '负的情景余额需要审核',
    'تعذر عرض أدلة إنهاء الخدمة. راجع المصدر والتاريخ المحدد.': '无法显示离职证据。请检查来源和所选日期。',
})

# Legacy department workbook import review (read-only, import disabled)
EN.update({
    'استيراد سجل إجازات قديم': 'Legacy leave register import',
    'استيراد سجل إجازات قديم (ملف إكسل)': 'Legacy leave register import (Excel file)',
    'يُحفظ الملف الأصلي كما هو مع بصمته قبل أي مراجعة. لا يُستورد شيء قبل حسم كل البنود.': 'The original file is preserved as-is with its digest before any review. Nothing is imported before every item is settled.',
    'الملف': 'File',
    'الملف:': 'File:',
    'مراجعة': 'Review',
    'الملف مطلوب.': 'The file is required.',
    'الملف فارغ.': 'The file is empty.',
    'يوجد تاريخ مكتوب بصيغة شهر/يوم (مثل 04/13/2026). التواريخ في الملف يجب أن تكون يوم/شهر/سنة. صحّح الملف وارفعه من جديد، ولم يُحفظ شيء.': 'The file has a text date written month/day (for example 04/13/2026). Dates in the file must be day/month/year. Fix the file and upload it again. Nothing was saved.',
    'سنة المصدر الصريحة مطلوبة.': 'The explicit source year is required.',
    'حجم الملف يتجاوز الحد.': 'The file size exceeds the bound.',
    'تعذرت قراءة ملف السجل القديم أو حفظ إثباته. راجع الملف والسنة وحاول تاني.': 'Could not read the legacy register file or save its evidence. Check the file and year and try again.',
    'الأصل محفوظ': 'Original preserved',
    '1 — الملف': '1 — File',
    '2 — مطابقة الموظفين (تطابق تام فقط، بلا تخمين)': '2 — Employee matching (exact match only, no guessing)',
    'كود الملف': 'File code',
    'اسم الملف': 'File name',
    'النتيجة': 'Result',
    'مطابق': 'Matched',
    'ملاحظات جودة المصدر': 'Source quality notes',
    'الملاحظة': 'Note',
    'الورقة': 'Sheet',
    'الخلية': 'Cell',
    '3 — أكواد الأيام': '3 — Day codes',
    'القيمة': 'Value',
    'القراءة': 'Reading',
    '(فارغ)': '(blank)',
    'غير مسجل — ليس غيابا': 'Unrecorded — not absence',
    'حضور (وفق قاعدة ملفات الأقسام المعتمدة)': 'Present (per the approved department-file rule)',
    'سنوي': 'Annual',
    'مرضي': 'Sick',
    'غياب': 'Absence',
    'راحة أسبوعية': 'Weekly rest',
    'عطلة رسمية': 'Official holiday',
    'أسبوعي': 'Weekly',
    'رسمي': 'Official',
    'كود يوم غير معروف': 'Unknown day code',
    'الكود غير موجود بالنظام': 'Code not found in the system',
    'كود مكرر — يُحسم يدويا': 'Duplicate code — settled manually',
    'الكود والاسم غير متطابقين': 'Code and name disagree',
    'اسم مكرر — يُحسم يدويا': 'Duplicate name — settled manually',
    'هوية الموظف غير موجودة في الملف': 'Employee identity missing from the file',
    'عدد القراءات المعروضة:': 'Readings shown:',
    'إجمالي القراءات:': 'Total readings:',
    'بنود غير محسومة:': 'Unsettled items:',
    'استيراد (معطّل)': 'Import (disabled)',
    'زر الاستيراد معطّل حتى تُحسم كل المطابقات والأكواد. الاستيراد الفعلي خطوة لاحقة بشاشة مراجعة وتأكيد مستقلة.': 'The import button stays disabled until every match and code is settled. Actual import is a later step with its own review and confirm screen.',
        })
ZH.update({
    'استيراد سجل إجازات قديم': '旧休假登记导入',
    'استيراد سجل إجازات قديم (ملف إكسل)': '旧休假登记导入（Excel文件）',
    'يُحفظ الملف الأصلي كما هو مع بصمته قبل أي مراجعة. لا يُستورد شيء قبل حسم كل البنود.': '原始文件在审核前按其摘要原样保存。在所有项目解决前不导入任何内容。',
    'الملف': '文件',
    'الملف:': '文件：',
    'مراجعة': '审核',
    'الملف مطلوب.': '必须提供文件。',
    'الملف فارغ.': '文件为空。',
    'يوجد تاريخ مكتوب بصيغة شهر/يوم (مثل 04/13/2026). التواريخ في الملف يجب أن تكون يوم/شهر/سنة. صحّح الملف وارفعه من جديد، ولم يُحفظ شيء.': '文件中有按“月/日”书写的文本日期（例如 04/13/2026）。文件中的日期必须是“日/月/年”。请修正文件后重新上传。未保存任何内容。',
    'سنة المصدر الصريحة مطلوبة.': '必须提供明确的来源年份。',
    'حجم الملف يتجاوز الحد.': '文件大小超过限制。',
    'تعذرت قراءة ملف السجل القديم أو حفظ إثباته. راجع الملف والسنة وحاول تاني.': '无法读取旧登记文件或保存其凭证。请检查文件和年份后重试。',
    'الأصل محفوظ': '原件已保存',
    '1 — الملف': '1——文件',
    '2 — مطابقة الموظفين (تطابق تام فقط، بلا تخمين)': '2——员工匹配（仅完全匹配，不做猜测）',
    'كود الملف': '文件编号',
    'اسم الملف': '文件姓名',
    'النتيجة': '结果',
    'مطابق': '已匹配',
    'ملاحظات جودة المصدر': '来源质量备注',
    'الملاحظة': '备注',
    'الورقة': '工作表',
    'الخلية': '单元格',
    '3 — أكواد الأيام': '3——日期代码',
    'القيمة': '值',
    'القراءة': '解读',
    '(فارغ)': '（空）',
    'غير مسجل — ليس غيابا': '未记录——并非缺勤',
    'حضور (وفق قاعدة ملفات الأقسام المعتمدة)': '出勤（依据已批准的部门文件规则）',
    'سنوي': '年假',
    'مرضي': '病假',
    'غياب': '缺勤',
    'راحة أسبوعية': '每周休息',
    'عطلة رسمية': '法定假日',
    'أسبوعي': '每周',
    'رسمي': '正式',
    'كود يوم غير معروف': '未知日期代码',
    'الكود غير موجود بالنظام': '系统中不存在该编号',
    'كود مكرر — يُحسم يدويا': '编号重复——需手动解决',
    'الكود والاسم غير متطابقين': '编号与姓名不一致',
    'اسم مكرر — يُحسم يدويا': '姓名重复——需手动解决',
    'هوية الموظف غير موجودة في الملف': '文件中缺少员工身份',
    'عدد القراءات المعروضة:': '已显示解读数：',
    'إجمالي القراءات:': '解读总数：',
    'بنود غير محسومة:': '未解决项目数：',
    'استيراد (معطّل)': '导入（已禁用）',
    'زر الاستيراد معطّل حتى تُحسم كل المطابقات والأكواد. الاستيراد الفعلي خطوة لاحقة بشاشة مراجعة وتأكيد مستقلة.': '在所有匹配和代码解决前，导入按钮保持禁用。实际导入是后续步骤，有独立的审核和确认界面。',
        })

# Leave month projection screen (read-only earned-balance preview)
EN.update({
    'الإسقاط الشهري للأرصدة': 'Monthly balance projection',
    'مراجعة الإسقاط الشهري للأرصدة المكتسبة': 'Monthly earned-balance projection review',
    'إسقاط للقراءة فقط مبني على أيام السجل المؤكدة وسياسة الإجازات الحالية. لا يُرحّل ولا يغيّر أي رصيد.': 'A read-only projection built on confirmed register days and the current leave policy. It posts nothing and changes no balance.',
    'الأرصدة المعروضة مكتسبة فقط وليست بالضرورة متاحة للصرف — إتاحة السنوي تتبع قاعدة الشهر الكامل.': 'The balances shown are earned only and not necessarily available for use — annual availability follows the full-month rule.',
    'الشهر': 'Month',
    'عرض': 'Show',
    'الكود': 'Code',
    'أيام العمل': 'Work days',
    'أسبوعي مكتسب': 'Weekly earned',
    'رسمي مكتسب': 'Holiday earned',
    'سنوي مكتسب': 'Annual earned',
    'رصيد أسبوعي بعد الشهر': 'Weekly balance after month',
    'رصيد رسمي بعد الشهر': 'Holiday balance after month',
    'رصيد سنوي بعد الشهر': 'Annual balance after month',
    'ملاحظات': 'Notes',
    'أيام غير محسومة أو أدلة ناقصة — تُحسم المراجعة أولًا': 'Unresolved days or missing evidence — settle the review first',
    'غير متاح على هذا الجهاز: سجل سنوات التأمينات على الجهاز الرئيسي. راجع الجهاز الرئيسي': 'Not available on this device: the insurance-years history is on the main device. Check the main device',
    'بيانات السن أو سنوات التأمينات ناقصة، فلا يُعرض رقم': 'Age or insurance-years evidence is missing, so no figure is shown',
    'فئة السنوي بأدلة ناقصة': 'Annual tier on incomplete evidence',
    'أي يوم غير معروف أو متعارض في السجل يمنع ظهور نتيجة ذلك الموظف حتى تُحسم المراجعة.': "Any unknown or conflicting register day hides that employee's result until the review is settled.",
    'تعذر عرض الإسقاط الشهري. راجع الشهر المحدد.': 'Could not show the monthly projection. Check the selected month.',
})
ZH.update({
    'الإسقاط الشهري للأرصدة': '月度余额预测',
    'مراجعة الإسقاط الشهري للأرصدة المكتسبة': '月度应得余额预测审核',
    'إسقاط للقراءة فقط مبني على أيام السجل المؤكدة وسياسة الإجازات الحالية. لا يُرحّل ولا يغيّر أي رصيد.': '基于已确认登记天数和当前休假政策的只读预测。不过账，也不改变任何余额。',
    'الأرصدة المعروضة مكتسبة فقط وليست بالضرورة متاحة للصرف — إتاحة السنوي تتبع قاعدة الشهر الكامل.': '所示余额仅为应得金额，不一定可用——年假可用性遵循整月规则。',
    'الشهر': '月份',
    'عرض': '查看',
    'الكود': '代码',
    'أيام العمل': '工作天数',
    'أسبوعي مكتسب': '周假应得',
    'رسمي مكتسب': '法定假应得',
    'سنوي مكتسب': '年假应得',
    'رصيد أسبوعي بعد الشهر': '月后周假余额',
    'رصيد رسمي بعد الشهر': '月后法定假余额',
    'رصيد سنوي بعد الشهر': '月后年假余额',
    'ملاحظات': '备注',
    'أيام غير محسومة أو أدلة ناقصة — تُحسم المراجعة أولًا': '存在未决天数或证据缺失——请先完成审核',
    'غير متاح على هذا الجهاز: سجل سنوات التأمينات على الجهاز الرئيسي. راجع الجهاز الرئيسي': '此设备上不可用：保险年限记录在主设备上。请查看主设备',
    'بيانات السن أو سنوات التأمينات ناقصة، فلا يُعرض رقم': '年龄或保险年限证据缺失，因此不显示数字',
    'فئة السنوي بأدلة ناقصة': '年假档次证据不完整',
    'أي يوم غير معروف أو متعارض في السجل يمنع ظهور نتيجة ذلك الموظف حتى تُحسم المراجعة.': '登记中任何未知或冲突的日期都会隐藏该员工的结果，直到审核完成。',
    'تعذر عرض الإسقاط الشهري. راجع الشهر المحدد.': '无法显示月度预测。请检查所选月份。',
})

# Leave workbench screen links (wired leave modules)
EN.update({
    'معاينة الأرصدة الشهرية': 'Monthly balances preview',
    'مراجعة رصيد أواخر السنة': 'Review late-year balance',
    'أدلة إجازات إنهاء الخدمة': 'Termination leave evidence',
})
ZH.update({
    'معاينة الأرصدة الشهرية': '月度余额预览',
    'مراجعة رصيد أواخر السنة': '年末余额审核',
    'أدلة إجازات إنهاء الخدمة': '离职休假凭据',
})

EN.update({
    'كلمة سر التشفير غير صحيحة أو ملف النسخة تالف.': 'The encryption passphrase is wrong, or the backup file is damaged.',
    'نسخة ما قبل الاستعادة محفوظة في هذا الملف، لا تحذفه:': 'The pre-restore copy is saved in this file. Do not delete it:',
})
ZH.update({
    'كلمة سر التشفير غير صحيحة أو ملف النسخة تالف.': '加密口令错误，或备份文件已损坏。',
    'نسخة ما قبل الاستعادة محفوظة في هذا الملف، لا تحذفه:': '恢复前的副本保存在此文件中，请勿删除：',
})

# HTTPException details that reached users in Arabic under EN/ZH (28 Nov review findings).
EN.update({
    'يجب تغيير كلمة المرور المؤقتة قبل المتابعة.': 'You must change the temporary password before continuing.',
    'الملف غير موجود.': 'File not found.',
    'اكتمل استرجاع نسخة احتياطية أثناء تنفيذ الطلب، راجع البيانات وأعد المحاولة.': 'A backup restore completed while this request was running; review the data and try again.',
})
ZH.update({
    'يجب تغيير كلمة المرور المؤقتة قبل المتابعة.': '必须先更改临时密码，然后再继续。',
    'الملف غير موجود.': '未找到文件。',
    'اكتمل استرجاع نسخة احتياطية أثناء تنفيذ الطلب، راجع البيانات وأعد المحاولة.': '请求处理期间备份恢复已完成，请检查数据后重试。',
})

# Cap exception screen (item 4): Mo chose the always-visible tick-box, 29 Nov 2026 1:58:45 AM
EN.update({
    'استثناء من حد 25%': 'Exception to the 25% limit',
    'استثناء من فترة الطلب (15 إلى 22)': 'Exception to the request window (day 15 to 22)',
    '(لمدير الموارد البشرية ومدير المالية فقط)': '(HR manager and finance manager only)',
    'سبب الاستثناء (إجباري عند الاستثناء)': 'Exception reason (required when the exception is ticked)',
    'الحد الأقصى مع الاستثناء: 100% من الراتب الأساسي.': 'Maximum with the exception: 100% of basic salary.',
    'الاستثناء من الحد غير مقبول: يخص مدير الموارد البشرية ومدير المالية فقط، ويلزم سبب مكتوب، وللسلفة العادية فقط، ولا يتجاوز مجموع سلف الشهر الحد الأعلى للاستثناء.': "The exception was not accepted: only the HR manager and the finance manager may use it, a written reason is required, it applies to regular advances only, and the month's advances may not pass the exception limit.",
    'الاستثناء من فترة الطلب غير مقبول: يخص مدير الموارد البشرية ومدير المالية فقط، ويلزم سبب مكتوب.': 'The window exception was not accepted: only the HR manager and the finance manager may use it, and a written reason is required.',
})

# Cap exception screen (item 4): Mo chose the always-visible tick-box, 29 Nov 2026 1:58:45 AM
ZH.update({
    'استثناء من حد 25%': '突破25%上限的例外',
    'استثناء من فترة الطلب (15 إلى 22)': '请求期间例外（每月15日至22日）',
    '(لمدير الموارد البشرية ومدير المالية فقط)': '（仅限人力资源经理和财务经理）',
    'سبب الاستثناء (إجباري عند الاستثناء)': '例外原因（勾选例外时必填）',
    'الحد الأقصى مع الاستثناء: 100% من الراتب الأساسي.': '例外后的最高限额：基本工资的100%。',
    'الاستثناء من الحد غير مقبول: يخص مدير الموارد البشرية ومدير المالية فقط، ويلزم سبب مكتوب، وللسلفة العادية فقط، ولا يتجاوز مجموع سلف الشهر الحد الأعلى للاستثناء.': '例外未被接受：仅人力资源经理和财务经理可使用，必须填写书面原因，仅适用于普通预支，且当月预支总额不得超过例外上限。',
    'الاستثناء من فترة الطلب غير مقبول: يخص مدير الموارد البشرية ومدير المالية فقط، ويلزم سبب مكتوب.': '期间例外未被接受：仅人力资源经理和财务经理可使用，且必须填写书面原因。',
})

# Four payment methods (item 4): Mo 29 Nov 2026 2:07:22 AM and 5:25:31 AM (mockup approved)
EN.update({
    'محفظة': 'Mobile Wallet',
    'WeChat': 'WeChat',
})

# Four payment methods (item 4): Mo 29 Nov 2026 2:07:22 AM and 5:25:31 AM (mockup approved)
ZH.update({
    'محفظة': '手机钱包',
    'WeChat': '微信',
})

# Employee debts page (item 4): Mo 29 Nov 2026 2:05:03 AM (own page linked from payroll), 2:08:38 AM (no write-off)
EN.update({
    'مديونيات الموظفين': 'Employee debts',
    'مديونيات الموظفين بعد انتهاء الخدمة': 'Employee debts after end of service',
    'ما تبقى على الموظف بعد خصم كل السلف غير المسددة من مستحقاته': 'What the employee still owes after all unpaid advance parts were deducted from his dues',
    'تم تسجيل السداد.': 'Payment recorded.',
    'تعذر تسجيل السداد. تحقق من المديونية، ومن أن المبلغ موجب ولا يزيد على المتبقي، ومن طريقة السداد.': 'Could not record the payment. Check the debt, that the amount is positive and not more than the remaining debt, and the payment method.',
    'المديونيات': 'Debts',
    'شهر آخر راتب': 'Last salary month',
    'قيمة المديونية': 'Debt amount',
    'المسدد': 'Paid',
    'المتبقي': 'Remaining',
    'مفتوحة': 'Open',
    'مسددة': 'Paid in full',
    'لا توجد مديونيات.': 'No debts.',
    'تسجيل سداد (مدير الموارد البشرية أو مدير المالية)': 'Record a payment (HR manager or finance manager)',
    'طريقة السداد': 'Repayment method',
    'رقم مرجعي (اختياري)': 'Reference (optional)',
    'تسجيل السداد': 'Record payment',
    'لا يوجد إعفاء أو شطب داخل النظام: المديونية تبقى مفتوحة حتى سداد آخر جنيه، وأي إعفاء يتقرر خارج النظام كتابةً.': 'There is no waiver or write-off inside the system: the debt stays open until the last pound is paid, and any waiver is decided outside the system in writing.',
})

# Employee debts page (item 4): Mo 29 Nov 2026 2:05:03 AM (own page linked from payroll), 2:08:38 AM (no write-off)
ZH.update({
    'مديونيات الموظفين': '员工欠款',
    'مديونيات الموظفين بعد انتهاء الخدمة': '员工离职后欠款',
    'ما تبقى على الموظف بعد خصم كل السلف غير المسددة من مستحقاته': '在所有未还预支部分从应得款项中扣除后，员工仍欠的金额',
    'تم تسجيل السداد.': '已记录还款。',
    'تعذر تسجيل السداد. تحقق من المديونية، ومن أن المبلغ موجب ولا يزيد على المتبقي، ومن طريقة السداد.': '无法记录还款。请检查欠款、金额须为正数且不超过剩余欠款，以及还款方式。',
    'المديونيات': '欠款',
    'شهر آخر راتب': '最后工资月份',
    'قيمة المديونية': '欠款金额',
    'المسدد': '已还',
    'المتبقي': '剩余',
    'مفتوحة': '未结清',
    'مسددة': '已结清',
    'لا توجد مديونيات.': '没有欠款。',
    'تسجيل سداد (مدير الموارد البشرية أو مدير المالية)': '记录还款（人力资源经理或财务经理）',
    'طريقة السداد': '还款方式',
    'رقم مرجعي (اختياري)': '参考编号（可选）',
    'تسجيل السداد': '记录还款',
    'لا يوجد إعفاء أو شطب داخل النظام: المديونية تبقى مفتوحة حتى سداد آخر جنيه، وأي إعفاء يتقرر خارج النظام كتابةً.': '系统内没有减免或核销：欠款保持未结清直到还清最后一分，任何减免须在系统外以书面决定。',
})

EN.update({
    'مديونيات الموظفين | M.Y. Business Hotel': 'Employee debts | M.Y. Business Hotel',
})

ZH.update({
    'مديونيات الموظفين | M.Y. Business Hotel': '员工欠款 | M.Y. Business Hotel',
})

EN.update({
    'المخالصة النهائية للموظفين المذكورين مفتوحة حتى سداد المديونية كاملة.': 'The final settlement of the employees listed stays open until the debt is paid in full.',
    'الدفعات المسجلة': 'Recorded payments',
    'لا توجد دفعات مسجلة بعد.': 'No payments recorded yet.',
})

ZH.update({
    'المخالصة النهائية للموظفين المذكورين مفتوحة حتى سداد المديونية كاملة.': '所列员工的最终结算保持未结状态，直到欠款全部还清。',
    'الدفعات المسجلة': '已记录的还款',
    'لا توجد دفعات مسجلة بعد.': '尚无已记录的还款。',
})

# Report section warnings: pending advances, draft leave, draft staff actions (item 8 gap-1 batch)
EN.update({
    'طلب سلفة معلق بانتظار الاعتماد في الفترة.': 'advance request(s) in the period still pending approval.',
    'إجازة مسودة غير مؤكدة في الفترة.': 'leave record(s) in the period are unconfirmed drafts.',
    'إجراء مسودة غير معتمد في الفترة لا يدخل في المبالغ المعتمدة.': 'draft staff action(s) in the period, not approved and excluded from approved totals.',
})
ZH.update({
    'طلب سلفة معلق بانتظار الاعتماد في الفترة.': '个预支申请在期间内仍待批准。',
    'إجازة مسودة غير مؤكدة في الفترة.': '条休假记录在期间内为未确认草稿。',
    'إجراء مسودة غير معتمد في الفترة لا يدخل في المبالغ المعتمدة.': '条草稿人事记录在期间内未获批准，不计入已批准金额。',
})

# Legacy leave import screen: the file digest label no longer reads "Fingerprint"
# (the attendance-review "البصمة:" keeps its own meaning and wording).
EN.update({"البصمة الرقمية:": "File ID:"})
ZH.update({"البصمة الرقمية:": "文件标识："})

# Audit action label for re-pairing a sync device.
EN.update({'إعادة ربط جهاز المزامنة': 'Sync device re-paired'})
ZH.update({'إعادة ربط جهاز المزامنة': '同步设备重新配对'})

EN.update({'طلب إعادة ربط جهاز المزامنة': 'Sync device re-pairing requested',
           'الموافقة على إعادة ربط جهاز المزامنة': 'Sync device re-pairing approved',
           'رفض إعادة ربط جهاز المزامنة': 'Sync device re-pairing rejected'})
ZH.update({'طلب إعادة ربط جهاز المزامنة': '已请求同步设备重新配对',
           'الموافقة على إعادة ربط جهاز المزامنة': '已批准同步设备重新配对',
           'رفض إعادة ربط جهاز المزامنة': '已拒绝同步设备重新配对'})
EN.update({'طلب جهاز المزامنة إعادة تأسيس بعد استرجاع': 'Sync device asked to rebaseline after a restore'})
ZH.update({'طلب جهاز المزامنة إعادة تأسيس بعد استرجاع': '同步设备在恢复备份后请求重新建立基线'})

# Re-pairing approval page (Mo Q22, mockup approved). Existing keys keep their older translation.
_REPAIR_PAGE_EN = {
    'طلبات إعادة ربط الأجهزة': 'Device re-pairing requests',
    'طلب إعادة ربط جهاز مزامنة': 'Sync device re-pairing request',
    'لا توجد طلبات إعادة ربط بانتظار الموافقة.': 'No re-pairing requests are waiting for approval.',
    'الجهاز': 'Device',
    'الدور المحدد عند إصدار الرمز': 'Role chosen when the code was issued',
    'وقت الطلب': 'Requested at',
    'ينتهي الطلب': 'expires',
    'رمز التأكيد (بصمة)': 'Confirmation number (fingerprint)',
    'قارن هذه الأرقام بالأرقام الظاهرة على شاشة الجهاز الجديد. إذا اختلفت فاضغط "رفض". لن يعمل الجهاز الجديد قبل أن تضغط "موافقة".': 'Compare these digits with the digits on the new device. If they differ, press "Reject". The new device will not work until you press "Approve".',
    'موافقة': 'Approve',
    'رفض': 'Reject',
}
_REPAIR_PAGE_ZH = {
    'طلبات إعادة ربط الأجهزة': '设备重新配对请求',
    'طلب إعادة ربط جهاز مزامنة': '同步设备重新配对请求',
    'لا توجد طلبات إعادة ربط بانتظار الموافقة.': '没有等待批准的重新配对请求。',
    'الجهاز': '设备',
    'الدور المحدد عند إصدار الرمز': '签发代码时选定的角色',
    'وقت الطلب': '请求时间',
    'ينتهي الطلب': '失效时间',
    'رمز التأكيد (بصمة)': '确认数字（指纹）',
    'قارن هذه الأرقام بالأرقام الظاهرة على شاشة الجهاز الجديد. إذا اختلفت فاضغط "رفض". لن يعمل الجهاز الجديد قبل أن تضغط "موافقة".': '请将这些数字与新设备上显示的数字对比。如果不同，请按“拒绝”。在您按“批准”之前，新设备无法使用。',
    'موافقة': '批准',
    'رفض': '拒绝',
}
EN.update({k: v for k, v in _REPAIR_PAGE_EN.items() if k not in EN})
ZH.update({k: v for k, v in _REPAIR_PAGE_ZH.items() if k not in ZH})

# Sync-now page (step 2, mockup B-m1b). Existing keys keep their older translation.
_NOW_PAGE_EN = {'ضغط زر المزامنة الآن': 'Sync now pressed', 'آخر مزامنة ناجحة': 'Last successful sync', 'الاتصال بالجهاز الرئيسي': 'Connection to the main device', 'الجهاز الرئيسي غير متاح الآن. لم يتغير شيء، وستعاد المحاولة في الموعد التالي.': 'The main device is not reachable now. Nothing changed, and it will try again at the next slot.', 'المزامنة التلقائية': 'Automatic sync', 'الموعد التلقائي القادم': 'Next automatic run', 'تغييرات لم تُرسل': 'Changes not sent yet', 'تمت المزامنة.': 'Sync finished.', 'تمت المزامنة جزئيًا: أُرسلت البيانات لكن تعذّر استلام التحديثات.': 'Sync was partial: the data was sent but updates could not be received.', 'زامن الآن': 'Sync now', 'غير متاح': 'Not available', 'كل 30 دقيقة من 08:00 إلى 18:00 بتوقيت القاهرة، فقط حين يكون الجهاز الرئيسي متاحا': 'Every 30 minutes from 08:00 to 18:00 Cairo time, only while the main device is reachable', 'لم تتم مزامنة منذ تشغيل البرنامج': 'no sync since the program started', 'لم تكتمل المزامنة. أبلغ مدير الموارد البشرية.': 'The sync did not finish. Tell the HR Manager.', 'لم يُجرَّب بعد': 'Not tried yet', 'متاح': 'Available', 'مزامنة أخرى قيد التنفيذ الآن.': 'Another sync is running now.', 'مزامنة هذا الجهاز': 'Sync this device'}
_NOW_PAGE_ZH = {'ضغط زر المزامنة الآن': '点击了立即同步', 'آخر مزامنة ناجحة': '上次成功同步', 'الاتصال بالجهاز الرئيسي': '与主设备的连接', 'الجهاز الرئيسي غير متاح الآن. لم يتغير شيء، وستعاد المحاولة في الموعد التالي.': '主设备暂时无法连接。没有任何改动，将在下一个时间点重试。', 'المزامنة التلقائية': '自动同步', 'الموعد التلقائي القادم': '下次自动同步', 'تغييرات لم تُرسل': '尚未发送的更改', 'تمت المزامنة.': '同步完成。', 'تمت المزامنة جزئيًا: أُرسلت البيانات لكن تعذّر استلام التحديثات.': '同步部分完成：数据已发送，但未能接收更新。', 'زامن الآن': '立即同步', 'غير متاح': '不可用', 'كل 30 دقيقة من 08:00 إلى 18:00 بتوقيت القاهرة، فقط حين يكون الجهاز الرئيسي متاحا': '开罗时间 08:00 至 18:00 每 30 分钟一次，仅在主设备可连接时进行', 'لم تتم مزامنة منذ تشغيل البرنامج': '程序启动后尚未同步', 'لم تكتمل المزامنة. أبلغ مدير الموارد البشرية.': '同步未完成。请告知人力资源经理。', 'لم يُجرَّب بعد': '尚未尝试', 'متاح': '可用', 'مزامنة أخرى قيد التنفيذ الآن.': '另一个同步正在进行。', 'مزامنة هذا الجهاز': '同步此设备'}
EN.update({k: v for k, v in _NOW_PAGE_EN.items() if k not in EN})
ZH.update({k: v for k, v in _NOW_PAGE_ZH.items() if k not in ZH})

# Refused-push list (step 3, mockup 2). Existing keys keep their older translation.
_REFUSED_PAGE_EN = {'رفض دفعة من جهاز بعد استرجاع نسخة': 'Device push refused after a restore', 'تأكيد إدخال تعديلات جهاز مرفوض يدويا': 'Refused device edits confirmed as entered by hand', 'تعديلات جهاز رُفضت بعد استرجاع نسخة': 'Device edits refused after a backup restore', 'لا توجد تعديلات مرفوضة تنتظر المراجعة.': 'No refused edits are waiting for review.', 'جهاز': 'Device', 'رُفض بعد استرجاع نسخة احتياطية': 'was refused after a backup restore', 'هذه التعديلات أُهملت ولم تُطبَّق. أدخلها يدويا إن أردت. القائمة تعرض الاسم والحقل فقط، لا القيم القديمة أو الجديدة.': 'These edits were discarded and not applied. Enter them by hand if you want. The list shows names and fields only, never old or new values.', 'السجل': 'Record', 'الحقل': 'Field', 'الحالة': 'Status', 'لم يُدخل': 'Not entered', 'تعديلات أخرى غير معروضة': 'More edits not shown', 'تم إدخالها يدويا': 'Entered by hand', 'الجهاز نفسه لا يعمل بعد الآن بهذا الرقم. الحل: رقم جهاز جديد ورمز ربط جديد، ويبدأ من نسخة من الرئيسي.': 'This device can no longer work under this number. The fix: a new device number and a new pairing code, starting from a copy of the main device.', 'جديد': 'New', 'موظف': 'Employee', 'قسم': 'Department', 'نوع إجازة': 'Leave type', 'طلب إجازة': 'Leave request', 'الاسم': 'Name', 'تاريخ البداية': 'Start date', 'تاريخ النهاية': 'End date', 'الجنسية': 'Nationality', 'القسم': 'Department', 'الوظيفة': 'Position'}
_REFUSED_PAGE_ZH = {'رفض دفعة من جهاز بعد استرجاع نسخة': '恢复备份后设备推送被拒绝', 'تأكيد إدخال تعديلات جهاز مرفوض يدويا': '已确认手动录入被拒绝的设备修改', 'تعديلات جهاز رُفضت بعد استرجاع نسخة': '恢复备份后被拒绝的设备修改', 'لا توجد تعديلات مرفوضة تنتظر المراجعة.': '没有等待审核的被拒绝修改。', 'جهاز': '设备', 'رُفض بعد استرجاع نسخة احتياطية': '在恢复备份后被拒绝', 'هذه التعديلات أُهملت ولم تُطبَّق. أدخلها يدويا إن أردت. القائمة تعرض الاسم والحقل فقط، لا القيم القديمة أو الجديدة.': '这些修改已被丢弃，未被应用。如需要请手动录入。列表只显示名称和字段，不显示旧值或新值。', 'السجل': '记录', 'الحقل': '字段', 'الحالة': '状态', 'لم يُدخل': '未录入', 'تعديلات أخرى غير معروضة': '另有未显示的修改', 'تم إدخالها يدويا': '已手动录入', 'الجهاز نفسه لا يعمل بعد الآن بهذا الرقم. الحل: رقم جهاز جديد ورمز ربط جديد، ويبدأ من نسخة من الرئيسي.': '该设备不能再使用此编号。解决办法：使用新的设备编号和新的配对码，并从主设备的副本开始。', 'جديد': '新', 'موظف': '员工', 'قسم': '部门', 'نوع إجازة': '请假类型', 'طلب إجازة': '请假申请', 'الاسم': '姓名', 'تاريخ البداية': '开始日期', 'تاريخ النهاية': '结束日期', 'الجنسية': '国籍', 'القسم': '部门', 'الوظيفة': '职位'}
EN.update({k: v for k, v in _REFUSED_PAGE_EN.items() if k not in EN})
ZH.update({k: v for k, v in _REFUSED_PAGE_ZH.items() if k not in ZH})

# Item 6 (a): pairing a new device in place of a refused one (Q6.1 option 2). Added only where the key is missing.
_PAIR_DEVICE_EN = {'ربط جهاز مزامنة': 'Pair a sync device', 'ربط جهاز جديد مكان': 'Pair a new device in place of', 'ربط جهاز جديد': 'Pair a new device', 'اسم الجهاز غير صالح. استخدم حروفا إنجليزية وأرقاما وشرطة فقط.': 'The device name is not valid. Use English letters, digits and dashes only.', 'هذا الاسم مستخدم من قبل. اختر اسما جديدا.': 'This name is already used. Choose a new name.', 'الدور غير صالح.': 'The role is not valid.', 'الدور:': 'Role:', 'نفس دور الجهاز القديم': 'same role as the old device', 'اسم الجهاز الجديد:': 'New device name:', '(اقتراح تلقائي، تقدر تغيره)': '(suggested automatically, you can change it)', 'تعديلات الجهاز القديم التي لم تصل إلى الرئيسي تعتبر ضائعة، ويدخلها المساعد يدويا على الجهاز الجديد. الجهاز القديم يتوقف نهائيا ولا يعود.': 'Edits on the old device that never reached the main device count as lost, and the assistant enters them by hand on the new device. The old device stops for good and never comes back.', 'الجهاز الجديد يبدأ من نسخة من الرئيسي. الرمز صالح لعشر دقائق ويستخدم مرة واحدة.': 'The new device starts from a copy of the main device. The code is valid for ten minutes and works once.', 'إنشاء رمز الربط': 'Create pairing code', 'إلغاء': 'Cancel', 'رمز ربط الجهاز الجديد': 'Pairing code for the new device', 'صالح': 'Valid for', 'دقائق، ويستخدم مرة واحدة. لن يظهر مرة أخرى بعد إغلاق الصفحة.': 'minutes, and works once. It will not be shown again after you close this page.', 'تم إيقاف الجهاز القديم.': 'The old device has been stopped.', 'على الجهاز الجديد، اكتب الرمز مع اسم الجهاز': 'On the new device, type the code with the device name', 'اكتب بصمة المفتاح الأمني:': 'Type the security key fingerprint:', 'اكتب بصمة المفتاح الأمني لهذا الكمبيوتر (تظهر عند تشغيل خدمة الشبكة المحلية).': 'Type the security key fingerprint of this computer (shown when the local network service starts).', 'بعد الربط يظهر الجهاز في قائمة الأجهزة بحالة "يعمل".': 'After pairing, the device appears in the device list with the status "Working".', 'تم': 'Done', 'أجهزة المزامنة': 'Sync devices', 'لا توجد أجهزة مربوطة بعد.': 'No devices are paired yet.', 'الجهاز': 'Device', 'الدور': 'Role', 'الحالة': 'Status', 'آخر مزامنة': 'Last sync', 'يعمل': 'Working', 'مرفوض بعد استرجاع نسخة': 'Refused after a backup restore', 'موقوف': 'Stopped', 'ربط جهاز جديد مكانه': 'Pair a new device in its place', '+ ربط جهاز جديد': '+ Pair a new device', 'الجهاز المرفوض لا يعمل بعد الآن بهذا الاسم. الجهاز الجديد يأخذ اسما جديدا ويبدأ من نسخة من الرئيسي.': 'A refused device can no longer work under this name. The new device gets a new name and starts from a copy of the main device.'}
_PAIR_DEVICE_ZH = {'ربط جهاز مزامنة': '配对同步设备', 'ربط جهاز جديد مكان': '配对新设备以替换', 'ربط جهاز جديد': '配对新设备', 'اسم الجهاز غير صالح. استخدم حروفا إنجليزية وأرقاما وشرطة فقط.': '设备名称无效。只能使用英文字母、数字和连字符。', 'هذا الاسم مستخدم من قبل. اختر اسما جديدا.': '此名称已被使用。请选择新名称。', 'الدور غير صالح.': '角色无效。', 'الدور:': '角色：', 'نفس دور الجهاز القديم': '与旧设备角色相同', 'اسم الجهاز الجديد:': '新设备名称：', '(اقتراح تلقائي، تقدر تغيره)': '（自动建议，可修改）', 'تعديلات الجهاز القديم التي لم تصل إلى الرئيسي تعتبر ضائعة، ويدخلها المساعد يدويا على الجهاز الجديد. الجهاز القديم يتوقف نهائيا ولا يعود.': '旧设备上未到达主设备的修改视为丢失，助理需在新设备上手动录入。旧设备将永久停用，不再恢复。', 'الجهاز الجديد يبدأ من نسخة من الرئيسي. الرمز صالح لعشر دقائق ويستخدم مرة واحدة.': '新设备从主设备的副本开始。配对码有效期十分钟，只能使用一次。', 'إنشاء رمز الربط': '生成配对码', 'إلغاء': '取消', 'رمز ربط الجهاز الجديد': '新设备的配对码', 'صالح': '有效', 'دقائق، ويستخدم مرة واحدة. لن يظهر مرة أخرى بعد إغلاق الصفحة.': '分钟，只能使用一次。关闭此页面后将不再显示。', 'تم إيقاف الجهاز القديم.': '旧设备已停用。', 'على الجهاز الجديد، اكتب الرمز مع اسم الجهاز': '在新设备上输入配对码和设备名称', 'اكتب بصمة المفتاح الأمني:': '输入安全密钥指纹：', 'اكتب بصمة المفتاح الأمني لهذا الكمبيوتر (تظهر عند تشغيل خدمة الشبكة المحلية).': '输入本电脑的安全密钥指纹（本地网络服务启动时显示）。', 'بعد الربط يظهر الجهاز في قائمة الأجهزة بحالة "يعمل".': '配对后，设备将在设备列表中显示为“正常运行”。', 'تم': '完成', 'أجهزة المزامنة': '同步设备', 'لا توجد أجهزة مربوطة بعد.': '尚未配对任何设备。', 'الجهاز': '设备', 'الدور': '角色', 'الحالة': '状态', 'آخر مزامنة': '最近同步', 'يعمل': '正常运行', 'مرفوض بعد استرجاع نسخة': '恢复备份后被拒绝', 'موقوف': '已停用', 'ربط جهاز جديد مكانه': '配对新设备替换它', '+ ربط جهاز جديد': '+ 配对新设备', 'الجهاز المرفوض لا يعمل بعد الآن بهذا الاسم. الجهاز الجديد يأخذ اسما جديدا ويبدأ من نسخة من الرئيسي.': '被拒绝的设备不能再使用此名称。新设备使用新名称，并从主设备的副本开始。'}
# Restore confirmation screen (Mo, 5 Dec 2026 00:43 and 00:46): what a restore would take back, the
# secondary-device warning, and the two confirmation buttons. Arabic is the source text in the templates.
_RESTORE_PREVIEW_EN = {
    'قبل الاستعادة: هذا ما سيُفقد': 'Before restoring: this is what will be lost',
    'قبل الاستعادة: هذا ما سيُفقد | M.Y. Business Hotel': 'Before restoring: this is what will be lost | M.Y. Business Hotel',
    'النسخة التي تستعيدها أقدم من آخر عمل محفوظ. سيُرجع النظام البيانات إلى تاريخ النسخة، وهذا ما سيضيع:': "The copy you are restoring is older than the latest saved work. The system will return the data to the copy's date, and this will be lost:",
    'آخر شهر مقفول:': 'Latest closed month:',
    'آخر مسير معتمد:': 'Latest approved run:',
    'عدد الموظفين:': 'Employees:',
    'آخر دفعة مسجلة:': 'Latest recorded payment:',
    'بمبلغ': 'amount',
    'لا يوجد شهر مقفول أو مسير معتمد أحدث من هذه النسخة.': 'Nothing closed or approved is newer than this copy.',
    'النسخة المختارة:': 'Selected copy:',
    'أفهم أن هذه البيانات ستضيع وأطلب الاستعادة': 'I understand this data will be lost and I ask for the restore',
    'تأكيد الاستعادة': 'Confirm restore',
    'استرجاع على جهاز فرعي': 'Restore on a secondary device',
    'بعد الاسترجاع سيتوقف هذا الجهاز عن المزامنة حتى يُربط من جديد بالجهاز الرئيسي. المزامنة عليه لن تعمل قبل ذلك.': 'After the restore this device stops syncing until it is paired with the main device again. Sync will not work on it before that.',
    'أفهم، أكمل الاسترجاع': 'I understand, continue the restore',
    'هذا الجهاز يحتاج إلى إعادة ربط بالجهاز الرئيسي قبل أن تعمل المزامنة مرة أخرى.': 'This device needs to be paired with the main device again before sync works.',
    'للاستعادة أكّد أنك فهمت ما سيضيع، واكتب سبب الاستعادة.': 'To restore, confirm that you understand what will be lost, and write the reason for the restore.',
}
_RESTORE_PREVIEW_ZH = {
    'قبل الاستعادة: هذا ما سيُفقد': '恢复前：以下内容将会丢失',
    'قبل الاستعادة: هذا ما سيُفقد | M.Y. Business Hotel': '恢复前：以下内容将会丢失 | M.Y. Business Hotel',
    'النسخة التي تستعيدها أقدم من آخر عمل محفوظ. سيُرجع النظام البيانات إلى تاريخ النسخة، وهذا ما سيضيع:': '你要恢复的副本早于最新保存的工作。系统会把数据恢复到该副本的日期，以下内容将会丢失：',
    'آخر شهر مقفول:': '最近关闭的月份：',
    'آخر مسير معتمد:': '最近已审核的工资单：',
    'عدد الموظفين:': '员工人数：',
    'آخر دفعة مسجلة:': '最近记录的付款：',
    'بمبلغ': '金额',
    'لا يوجد شهر مقفول أو مسير معتمد أحدث من هذه النسخة.': '没有比此副本更新的关闭月份或已审核工资单。',
    'النسخة المختارة:': '已选副本：',
    'أفهم أن هذه البيانات ستضيع وأطلب الاستعادة': '我明白这些数据将会丢失，并请求恢复',
    'تأكيد الاستعادة': '确认恢复',
    'استرجاع على جهاز فرعي': '在副设备上恢复',
    'بعد الاسترجاع سيتوقف هذا الجهاز عن المزامنة حتى يُربط من جديد بالجهاز الرئيسي. المزامنة عليه لن تعمل قبل ذلك.': '恢复后本设备将停止同步，直到重新与主设备配对。在此之前同步不会工作。',
    'أفهم، أكمل الاسترجاع': '我明白，继续恢复',
    'هذا الجهاز يحتاج إلى إعادة ربط بالجهاز الرئيسي قبل أن تعمل المزامنة مرة أخرى.': '本设备需要重新与主设备配对后，同步才会恢复工作。',
    'للاستعادة أكّد أنك فهمت ما سيضيع، واكتب سبب الاستعادة.': '恢复时请确认你已了解将丢失的内容，并填写恢复原因。',
}
EN.update({k: v for k, v in _RESTORE_PREVIEW_EN.items() if k not in EN})
ZH.update({k: v for k, v in _RESTORE_PREVIEW_ZH.items() if k not in ZH})
EN.update({k: v for k, v in _PAIR_DEVICE_EN.items() if k not in EN})
ZH.update({k: v for k, v in _PAIR_DEVICE_ZH.items() if k not in ZH})
_SALARY_NOTICE_EN = {'إشعارات الرواتب': 'Salary notices', 'إشعارات تعديل الرواتب': 'Salary change notices', 'تم تعديل الراتب وإرسال إشعار للطرف الآخر.': 'The salary was changed and a notice was sent to the other manager.', 'تم حفظ طلب تعديل الراتب على هذا الجهاز. سيسري على الجهاز الرئيسي عند المزامنة القادمة، ويصل الإشعار للطرف الآخر وقتها.': 'The salary change was saved on this device. It takes effect on the main device at the next sync, and the other manager gets the notice then.', 'لا توجد إشعارات.': 'There are no notices.', 'الموظف': 'Employee', 'الراتب': 'Salary', 'سريان من': 'Effective from', 'السبب': 'Reason', 'من عدّل': 'Edited by', 'متى': 'When', 'بانتظار المزامنة': 'Waiting for sync', 'تم الاطلاع': 'Mark as read', 'اطلع عليه:': 'Read by:', 'التعديل يسري فورا ويسجل في سجل الموظف وسجل المراجعة. هذا الإشعار للعلم فقط ولا يحتاج موافقة. كل طرف يرى إشعارات تعديلات الطرف الآخر. مساعد المدير لا يرى هذه الصفحة.': "The change takes effect at once and is recorded in the employee history and the audit log. This notice is for information only and needs no approval. Each manager sees notices of the other one's edits. The assistant manager does not see this page.", 'تعديل راتب': 'Edit a salary', 'على هذا الجهاز يحفظ الطلب ويسري على الجهاز الرئيسي عند المزامنة.': 'On this device the request is saved and takes effect on the main device at the next sync.', 'الراتب الأساسي الجديد': 'New basic salary', 'تاريخ السريان': 'Effective date', 'سبب التعديل': 'Reason for the change', 'حفظ التعديل': 'Save the change', 'الموظف غير موجود.': 'The employee does not exist.', 'سبب التعديل مطلوب.': 'A reason for the change is required.', 'قيمة الراتب غير صحيحة.': 'The salary amount is not valid.', 'بيانات هذا الموظف لم تكتمل بعد.': "This employee's data is not complete yet.", 'الراتب الجديد يساوي الراتب الحالي.': 'The new salary equals the current salary.', 'الإشعار غير موجود.': 'The notice does not exist.'}
_SALARY_NOTICE_ZH = {'إشعارات الرواتب': '工资通知', 'إشعارات تعديل الرواتب': '工资调整通知', 'تم تعديل الراتب وإرسال إشعار للطرف الآخر.': '工资已调整，并已向另一位经理发送通知。', 'تم حفظ طلب تعديل الراتب على هذا الجهاز. سيسري على الجهاز الرئيسي عند المزامنة القادمة، ويصل الإشعار للطرف الآخر وقتها.': '工资调整已保存在此设备上。下次同步时将在主设备生效，届时另一位经理会收到通知。', 'لا توجد إشعارات.': '暂无通知。', 'الموظف': '员工', 'الراتب': '工资', 'سريان من': '生效日期自', 'السبب': '原因', 'من عدّل': '调整人', 'متى': '时间', 'بانتظار المزامنة': '等待同步', 'تم الاطلاع': '标记为已读', 'اطلع عليه:': '已读：', 'التعديل يسري فورا ويسجل في سجل الموظف وسجل المراجعة. هذا الإشعار للعلم فقط ولا يحتاج موافقة. كل طرف يرى إشعارات تعديلات الطرف الآخر. مساعد المدير لا يرى هذه الصفحة.': '调整立即生效，并记录在员工历史和审计日志中。此通知仅供知悉，无需批准。每位经理都能看到另一位经理的调整通知。助理经理看不到此页面。', 'تعديل راتب': '调整工资', 'على هذا الجهاز يحفظ الطلب ويسري على الجهاز الرئيسي عند المزامنة.': '在此设备上，请求会先保存，并在下次同步时于主设备生效。', 'الراتب الأساسي الجديد': '新的基本工资', 'تاريخ السريان': '生效日期', 'سبب التعديل': '调整原因', 'حفظ التعديل': '保存调整', 'الموظف غير موجود.': '员工不存在。', 'سبب التعديل مطلوب.': '必须填写调整原因。', 'قيمة الراتب غير صحيحة.': '工资金额无效。', 'بيانات هذا الموظف لم تكتمل بعد.': '该员工的资料尚未完整。', 'الراتب الجديد يساوي الراتب الحالي.': '新工资与当前工资相同。', 'الإشعار غير موجود.': '通知不存在。'}
EN.update({k: v for k, v in _SALARY_NOTICE_EN.items() if k not in EN})
ZH.update({k: v for k, v in _SALARY_NOTICE_ZH.items() if k not in ZH})

# Print-only blank job application form (ledger item 11).
_BLANK_APPLICATION_EN = {
    'نموذج طلب توظيف (فاضل للطباعة)': 'Job application form (blank, for printing)',
    'عربي': 'Arabic', 'إنجليزي': 'English', 'صيني': 'Chinese',
}
_BLANK_APPLICATION_ZH = {
    'نموذج طلب توظيف (فاضل للطباعة)': '求职申请表(空白,供打印)',
    'عربي': '阿拉伯语', 'إنجليزي': '英语', 'صيني': '中文',
}
EN.update({k: v for k, v in _BLANK_APPLICATION_EN.items() if k not in EN})
ZH.update({k: v for k, v in _BLANK_APPLICATION_ZH.items() if k not in ZH})

# HR forms screens (clearance and work-start receipt). The printed sheets are not translated
# here: they are fixed Arabic (front) and Chinese (back) and carry data-no-translate.
_FORMS_LABELS = {
    "التاريخ": ("Date", "日期"), "اسم الموظف": ("Employee name", "员工姓名"),
    "المسمى الوظيفي": ("Job title", "职位"), "الرقم القومي": ("National ID", "身份证号"),
    "سبب آخر": ("Other reason", "其他原因"), "السلفة المخصومة": ("Advance deducted", "已扣预支款"),
    "الراتب الأساسي": ("Basic salary", "基本工资"), "المبلغ المستلم": ("Amount received", "实收金额"),
    "تاريخ مباشرة العمل": ("Work start date", "到岗日期"),
}
_FORMS_ERRORS = (
    ("«{}» يحتوي على أسطر أو رموز تحكم غير مسموحة.", "“{}” contains line breaks or control characters.", "“{}”含有换行或控制字符。"),
    ("«{}» أطول من 120 حرفًا.", "“{}” is longer than 120 characters.", "“{}”超过120个字符。"),
    ("«{}» مطلوب.", "“{}” is required.", "“{}”为必填项。"),
    ("«{}» بصيغة سنة-شهر-يوم.", "“{}” must be in year-month-day format.", "“{}”须为 年-月-日 格式。"),
    ("«{}» تاريخ غير صحيح.", "“{}” is not a valid date.", "“{}”不是有效日期。"),
    ("«{}» رقم موجب بحد أقصى منزلتين عشريتين.", "“{}” must be a positive number with at most two decimals.", "“{}”须为最多两位小数的正数。"),
)
_FORMS_EN = {
    "النماذج": "Forms",
    "نماذج جاهزة للطباعة: ورقة واحدة بالعربي والصيني.": "Ready-to-print forms: one sheet in Arabic and Chinese.",
    "اكتب القيم ثم اطبع. ورقة واحدة بالعربي والصيني. لا يُحفظ شيء ولا يتغير أي مبلغ في البرنامج.":
        "Type the values, then print. One sheet in Arabic and Chinese. Nothing is saved and no amount changes in the program.",
    "اكتب القيم ثم اطبع. ورقة واحدة بالعربي والصيني. لا يُحفظ شيء.":
        "Type the values, then print. One sheet in Arabic and Chinese. Nothing is saved.",
    "نماذج جاهزة للطباعة: العربية على الوجه والصينية على الظهر.": "Ready-to-print forms: Arabic on the front, Chinese on the back.",
    "تُكتب القيم يدويًا ولا تُحفظ في البرنامج ولا تغيّر أي راتب أو إجازة أو رصيد.": "Values are typed by hand. Nothing is saved in the program and no salary, leave or balance changes.",
    "نموذج إخلاء طرف موظف": "Employee clearance form",
    "صافي المستحقات المحسوب": "Calculated net dues",
    "تنبيه: المبلغ المكتوب يختلف عن صافي المستحقات المحسوب. راجعه قبل الطباعة.": "Warning: the typed amount differs from the calculated net dues. Check it before printing.",
    "نموذج استلام عمل": "Work-start receipt form",
    "اكتب القيم ثم اطبع. العربية على الوجه والصينية على الظهر. لا يُحفظ شيء ولا يتغير أي مبلغ في البرنامج.": "Type the values, then print. Arabic on the front, Chinese on the back. Nothing is saved and no amount changes in the program.",
    "اكتب القيم ثم اطبع. العربية على الوجه والصينية على الظهر. لا يُحفظ شيء.": "Type the values, then print. Arabic on the front, Chinese on the back. Nothing is saved.",
    "نص هذا النموذج مؤقت إلى أن تصل عينة المالك": "The wording of this form is provisional until the owner's sample arrives",
    "سبب انتهاء الخدمة": "Reason for end of service",
    "سبب آخر (عند اختيار أخرى)": "Other reason (when Other is chosen)",
    "استقالة": "Resignation", "انتهاء عقد": "Contract end", "إنهاء خدمة": "Termination", "أخرى": "Other",
    "معاينة وطباعة": "Preview and print", "تنزيل ملف Word": "Download Word file",
    "طباعة النموذج": "Print the form", "طباعة (وجهان)": "Print (both sides)", "رجوع": "Back",
    "العربية على الوجه والصينية على الظهر.": "Arabic on the front, Chinese on the back.",
    "اختر سبب انتهاء الخدمة.": "Choose the reason for end of service.",
    "سبب انتهاء الخدمة «أخرى» يحتاج نصًا توضيحيًا.": "The reason “Other” needs an explanatory text.",
    "«الرقم القومي» من 5 إلى 20 حرفًا أو رقمًا بلا مسافات.": "“National ID” must be 5 to 20 letters or digits with no spaces.",
}
_FORMS_ZH = {
    "النماذج": "表格",
    "نماذج جاهزة للطباعة: ورقة واحدة بالعربي والصيني.": "可打印表格：一页纸，阿拉伯文和中文。",
    "اكتب القيم ثم اطبع. ورقة واحدة بالعربي والصيني. لا يُحفظ شيء ولا يتغير أي مبلغ في البرنامج.":
        "输入数值后打印。一页纸，阿拉伯文和中文。不保存任何内容，也不更改程序中的任何金额。",
    "اكتب القيم ثم اطبع. ورقة واحدة بالعربي والصيني. لا يُحفظ شيء.": "输入数值后打印。一页纸，阿拉伯文和中文。不保存任何内容。",
    "نماذج جاهزة للطباعة: العربية على الوجه والصينية على الظهر.": "可打印表格：正面阿拉伯文，背面中文。",
    "تُكتب القيم يدويًا ولا تُحفظ في البرنامج ولا تغيّر أي راتب أو إجازة أو رصيد.": "数值需手动输入。程序不会保存，也不会更改任何工资、休假或余额。",
    "نموذج إخلاء طرف موظف": "员工离职清算表",
    "صافي المستحقات المحسوب": "计算出的应付净额",
    "تنبيه: المبلغ المكتوب يختلف عن صافي المستحقات المحسوب. راجعه قبل الطباعة.": "提醒：所填金额与计算出的应付净额不一致，打印前请核对。",
    "نموذج استلام عمل": "到岗确认表",
    "اكتب القيم ثم اطبع. العربية على الوجه والصينية على الظهر. لا يُحفظ شيء ولا يتغير أي مبلغ في البرنامج.": "输入数值后打印。正面阿拉伯文，背面中文。不保存任何内容，也不更改程序中的任何金额。",
    "اكتب القيم ثم اطبع. العربية على الوجه والصينية على الظهر. لا يُحفظ شيء.": "输入数值后打印。正面阿拉伯文，背面中文。不保存任何内容。",
    "نص هذا النموذج مؤقت إلى أن تصل عينة المالك": "在收到所有者样本之前，本表格文字为临时文本",
    "سبب انتهاء الخدمة": "离职原因",
    "سبب آخر (عند اختيار أخرى)": "其他原因（选择“其他”时填写）",
    "استقالة": "辞职", "انتهاء عقد": "合同期满", "إنهاء خدمة": "解除劳动关系", "أخرى": "其他",
    "معاينة وطباعة": "预览并打印", "تنزيل ملف Word": "下载 Word 文件",
    "طباعة النموذج": "打印表格", "طباعة (وجهان)": "打印（双面）", "رجوع": "返回",
    "العربية على الوجه والصينية على الظهر.": "正面阿拉伯文，背面中文。",
    "اختر سبب انتهاء الخدمة.": "请选择离职原因。",
    "سبب انتهاء الخدمة «أخرى» يحتاج نصًا توضيحيًا.": "原因选择“其他”时需要填写说明。",
    "«الرقم القومي» من 5 إلى 20 حرفًا أو رقمًا بلا مسافات.": "“身份证号”须为5至20位字母或数字，不含空格。",
}
for _ar, (_en, _zh) in _FORMS_LABELS.items():
    _FORMS_EN.setdefault(_ar, _en)
    _FORMS_ZH.setdefault(_ar, _zh)
    for _a, _e, _z in _FORMS_ERRORS:
        _FORMS_EN[_a.format(_ar)] = _e.format(_en)
        _FORMS_ZH[_a.format(_ar)] = _z.format(_zh)
for _k, _v in _FORMS_EN.items():
    EN.setdefault(_k, _v)
for _k, _v in _FORMS_ZH.items():
    ZH.setdefault(_k, _v)

# Experience certificate screen (5 Dec 2026). Screen labels only: the certificate paragraph itself lives in
# app/experience_certificate_text.py. The English and Chinese here are proposals, pending Mo's approval.
_EXPERIENCE_EN = {
    "شهادة خبرة": "Experience Certificate",
    "تاريخ نهاية الخدمة": "Service end date",
    "راجعت بيانات الموظف وفترات الخدمة، وأؤكد إصدار الشهادة.": "I reviewed the employee data and service periods, and I confirm issuing the certificate.",
    "لا تصدر شهادة الخبرة قبل ست شهور خدمة.": "The experience certificate is not issued before six months of service.",
    "تاريخ آخر يوم عمل غير مسجل لهذا الموظف.": "No last working day is recorded for this employee.",
    "اختر موظفا.": "Choose an employee.",
}
_EXPERIENCE_ZH = {
    "شهادة خبرة": "工作证明",
    "تاريخ نهاية الخدمة": "任职结束日期",
    "راجعت بيانات الموظف وفترات الخدمة، وأؤكد إصدار الشهادة.": "我已核对员工资料和任职期间，确认出具证明。",
    "لا تصدر شهادة الخبرة قبل ست شهور خدمة.": "任职不满六个月，不出具工作证明。",
    "تاريخ آخر يوم عمل غير مسجل لهذا الموظف.": "该员工未记录最后工作日。",
    "اختر موظفا.": "请选择员工。",
}
for _k, _v in _EXPERIENCE_EN.items():
    EN.setdefault(_k, _v)
for _k, _v in _EXPERIENCE_ZH.items():
    ZH.setdefault(_k, _v)

# Printed request forms (5 Dec 2026). Leave form labels approved 18:20 (Mo approved the mockup 18:15);
# permission title and employee signature added so every label on the three forms has a Chinese line.
_LEAVE_FORM_EN = {
    "استمارة طلب إجازة": "Leave Request Form",
    "تاريخ العودة": "Return Date",
    "الرصيد قبل الطلب": "Balance Before Request",
    "الرصيد بعد الطلب": "Balance After Request",
    "استمارة إذن تأخير وانصراف": "Late Arrival and Early Leave Permission Form",
    "توقيع الموظف": "Employee Signature",
}
_LEAVE_FORM_ZH = {
    "استمارة طلب إجازة": "请假申请表",
    "تاريخ العودة": "复工日期",
    "الرصيد قبل الطلب": "申请前余额",
    "الرصيد بعد الطلب": "申请后余额",
    "استمارة إذن تأخير وانصراف": "迟到和早退许可申请表",
    "توقيع الموظف": "员工签名",
}
_LEAVE_FORM_EN.update({"تصدير جدول الأمن الشهري": "Security month sheet exported", "جدول أمن شهري": "Security month sheet"})
_LEAVE_FORM_ZH.update({"تصدير جدول الأمن الشهري": "导出安保月度排班表", "جدول أمن شهري": "安保月度排班表"})
for _k, _v in _LEAVE_FORM_EN.items():
    EN.setdefault(_k, _v)
for _k, _v in _LEAVE_FORM_ZH.items():
    ZH.setdefault(_k, _v)

# Item 9: clearance dues wiring (connected screen).
_CLEARANCE_DUES_EN = {
    "هذا الدين مسدد بالفعل.": "This debt is already paid.",
    "الدين غير موجود لهذا الموظف.": "The debt does not exist for this employee.",
    "الملاحظة أطول من المسموح.": "The note is longer than allowed.",
    "اكتب ملاحظة عند اختيار طريقة سداد أخرى.": "Write a note when another repayment method is chosen.",
    "طريقة السداد غير صالحة.": "The repayment method is not valid.",
    "الحفظ لا يغيّر المبلغ ولا يعني أن الدين سُدّد.": "Saving does not change the amount and does not mean the debt was paid.",
    "حفظ طريقة السداد": "Save repayment method",
    "ملاحظة (عند اختيار أخرى)": "Note (when Other is chosen)",
    "اختر": "Choose",
    "طريقة السداد": "Repayment method",
    "أخرى": "Other",
    "خصم من مستحق لاحق": "Deduction from a later payment",
    "تحويل بنكي": "Bank transfer",
    "نقداً في المكتب": "Cash at the office",
    "طريقة السداد المسجلة:": "Recorded repayment method:",
    "الدين المتبقي على الموظف:": "Debt still owed by the employee:",
    "طريقة سداد الدين": "Debt repayment method",
    "المخالصة مفتوحة: على الموظف دين. لا تُطبع ورقة إخلاء الطرف النهائية حتى تحديد طريقة السداد.": "Settlement is open: the employee owes a debt. The final clearance sheet is not printed until the repayment method is set.",
    "لا يمكن طباعة ورقة إخلاء الطرف بدون موظف مرتبط: لا يمكن التحقق من المستحقات والدين. اختر الموظف أولا ثم أعد الطباعة.": "A clearance sheet cannot be printed without a linked employee: the dues and the debt cannot be checked. Choose the employee first, then print again.",
    "لا تُطبع ورقة إخلاء الطرف من هذه الشاشة بدون موظف. افتح النموذج من ملف الموظف أولا حتى يتحقق البرنامج من المستحقات والدين.": "A clearance sheet is not printed from this screen without an employee. Open the form from the employee record first so the program can check the dues and the debt.",
    "إجمالي هذا الشهر أكبر من أقصى مبلغ يقبله البرنامج. راجع البدلات والراتب قبل الحفظ.": "This month's total is larger than the largest amount the program accepts. Review the allowances and the salary before saving.",
    "بتاريخ": "on",
    "بواسطة": "by",
    "آخر يوم عمل غير مسجل في فترة خدمة الموظف. سجله أولاً.": "The last work day is not recorded in the employee's service period. Record it first.",
    "المخالصة مفتوحة: السلفة أكبر من المستحقات ويوجد دين على الموظف. لم يُملأ المبلغ المستلم.": "Settlement is open: the advance is larger than the dues and the employee owes a debt. The received amount was not filled in.",
    "الموظف غير صالح.": "The employee is not valid.",
    "الموظف غير موجود.": "The employee does not exist.",
    "تعذر احتساب المستحقات تلقائياً. راجع البيانات المصدر.": "The dues could not be calculated automatically. Check the source data.",
    "تعذر التأكد من المستحقات والدين. أكمل بيانات المصدر قبل الطباعة.": "The dues and debt could not be confirmed. Complete the source data before printing.",
    "تعذر حساب الراتب.": "The salary could not be calculated.",
    "تغيرت بيانات قرار الإجازة بعد حفظه. أعد حفظ القرار من شاشة قرار الإجازة.": "The leave decision data changed after it was saved. Save the decision again from the leave decision screen.",
    "تغيرت ساعات العمل اليومية داخل شهر الإخلاء ولا توجد قاعدة مسجلة. أدخل المبالغ بعد المراجعة.": "Daily working hours changed within the clearance month and no rule is recorded. Enter the amounts after review.",
    "رصيد السلفة غير معروف.": "The advance balance is unknown.",
    "سجل تغييرات الراتب غير متسق. راجع سجل الموظف قبل الحساب.": "The salary change history is inconsistent. Review the employee record before calculating.",
    "قرار الإجازة المحفوظ غير مقروء. أعد حفظه من شاشة قرار الإجازة.": "The saved leave decision cannot be read. Save it again from the leave decision screen.",
    "قرار الإجازة غير موجود أو غير مكتمل. احفظه من شاشة قرار الإجازة.": "The leave decision is missing or incomplete. Save it from the leave decision screen.",
    "لم يُتحقق من قرار الإجازة بعد.": "The leave decision has not been checked yet.",
    "يوجد قسط سلفة من شهر سابق لم يُخصم. راجع السلف قبل الحساب.": "An advance installment from an earlier month was not deducted. Review the advances before calculating.",
}
_CLEARANCE_DUES_ZH = {
    "هذا الدين مسدد بالفعل.": "该欠款已还清。",
    "الدين غير موجود لهذا الموظف.": "该员工没有此欠款。",
    "الملاحظة أطول من المسموح.": "备注过长。",
    "اكتب ملاحظة عند اختيار طريقة سداد أخرى.": "选择其他还款方式时请填写备注。",
    "طريقة السداد غير صالحة.": "还款方式无效。",
    "الحفظ لا يغيّر المبلغ ولا يعني أن الدين سُدّد.": "保存不会更改金额，也不表示欠款已还清。",
    "حفظ طريقة السداد": "保存还款方式",
    "ملاحظة (عند اختيار أخرى)": "备注（选择“其他”时填写）",
    "اختر": "请选择",
    "طريقة السداد": "还款方式",
    "أخرى": "其他",
    "خصم من مستحق لاحق": "从后续款项中扣除",
    "تحويل بنكي": "银行转账",
    "نقداً في المكتب": "在办公室付现金",
    "طريقة السداد المسجلة:": "已登记的还款方式：",
    "الدين المتبقي على الموظف:": "员工尚欠欠款：",
    "طريقة سداد الدين": "欠款还款方式",
    "المخالصة مفتوحة: على الموظف دين. لا تُطبع ورقة إخلاء الطرف النهائية حتى تحديد طريقة السداد.": "结算未结清：员工有欠款。确定还款方式前不打印最终离职清算表。",
    "لا يمكن طباعة ورقة إخلاء الطرف بدون موظف مرتبط: لا يمكن التحقق من المستحقات والدين. اختر الموظف أولا ثم أعد الطباعة.": "未关联员工时不能打印离职清算表：无法核对应得款项和欠款。请先选择员工，然后重新打印。",
    "لا تُطبع ورقة إخلاء الطرف من هذه الشاشة بدون موظف. افتح النموذج من ملف الموظف أولا حتى يتحقق البرنامج من المستحقات والدين.": "未选择员工时不能从本页面打印离职清算表。请先从员工档案打开表格，以便程序核对应得款项和欠款。",
    "إجمالي هذا الشهر أكبر من أقصى مبلغ يقبله البرنامج. راجع البدلات والراتب قبل الحفظ.": "本月合计超过程序可接受的最大金额。请检查补贴和工资后保存。",
    "بتاريخ": "日期",
    "بواسطة": "登记人",
    "آخر يوم عمل غير مسجل في فترة خدمة الموظف. سجله أولاً.": "员工服务期未登记最后工作日，请先登记。",
    "المخالصة مفتوحة: السلفة أكبر من المستحقات ويوجد دين على الموظف. لم يُملأ المبلغ المستلم.": "结算未结清：预支款大于应得款项，员工有欠款。未填写实收金额。",
    "الموظف غير صالح.": "员工无效。",
    "الموظف غير موجود.": "员工不存在。",
    "تعذر احتساب المستحقات تلقائياً. راجع البيانات المصدر.": "无法自动计算应得款项，请检查来源数据。",
    "تعذر التأكد من المستحقات والدين. أكمل بيانات المصدر قبل الطباعة.": "无法确认应得款项和欠款。打印前请补全来源数据。",
    "تعذر حساب الراتب.": "无法计算工资。",
    "تغيرت بيانات قرار الإجازة بعد حفظه. أعد حفظ القرار من شاشة قرار الإجازة.": "请假决定保存后数据已变化。请在请假决定页面重新保存。",
    "تغيرت ساعات العمل اليومية داخل شهر الإخلاء ولا توجد قاعدة مسجلة. أدخل المبالغ بعد المراجعة.": "离职当月每日工时发生变化且没有已登记规则。请复核后手动填写金额。",
    "رصيد السلفة غير معروف.": "预支款余额未知。",
    "سجل تغييرات الراتب غير متسق. راجع سجل الموظف قبل الحساب.": "工资变更记录不一致。计算前请复核员工档案。",
    "قرار الإجازة المحفوظ غير مقروء. أعد حفظه من شاشة قرار الإجازة.": "已保存的请假决定无法读取。请在请假决定页面重新保存。",
    "قرار الإجازة غير موجود أو غير مكتمل. احفظه من شاشة قرار الإجازة.": "请假决定缺失或不完整。请在请假决定页面保存。",
    "لم يُتحقق من قرار الإجازة بعد.": "尚未核对请假决定。",
    "يوجد قسط سلفة من شهر سابق لم يُخصم. راجع السلف قبل الحساب.": "有早期月份的预支分期尚未扣除。计算前请复核预支款。",
}
for _k, _v in _CLEARANCE_DUES_EN.items():
    EN.setdefault(_k, _v)
for _k, _v in _CLEARANCE_DUES_ZH.items():
    ZH.setdefault(_k, _v)

# Item 8ج: work-start receipt download from the employee screen.
_RECEIPT_DL_EN = {
    "إيصال استلام عمل (Word)": "Work-start receipt (Word)",
    "سجّل الرقم القومي أولًا لإصدار إيصال استلام العمل.": "Record the national ID first to issue the work-start receipt.",
    "لا يمكن إصدار إيصال استلام العمل قبل تسجيل الرقم القومي للموظف.": "The work-start receipt cannot be issued before the employee's national ID is recorded.",
    "قالب إيصال استلام العمل لم يُضف بعد.": "The work-start receipt template has not been added yet.",
    "تنزيل إيصال استلام عمل": "Work-start receipt downloaded",
}
_RECEIPT_DL_ZH = {
    "إيصال استلام عمل (Word)": "到岗确认表 (Word)",
    "سجّل الرقم القومي أولًا لإصدار إيصال استلام العمل.": "请先登记身份证号，再开具到岗确认表。",
    "لا يمكن إصدار إيصال استلام العمل قبل تسجيل الرقم القومي للموظف.": "无法在登记员工身份证号之前开具到岗确认表。",
    "قالب إيصال استلام العمل لم يُضف بعد.": "尚未添加到岗确认表模板。",
    "تنزيل إيصال استلام عمل": "下载到岗确认表",
}
for _k, _v in _RECEIPT_DL_EN.items():
    EN.setdefault(_k, _v)
for _k, _v in _RECEIPT_DL_ZH.items():
    ZH.setdefault(_k, _v)

# Insurance years screen (/leave/insurance-years): authored Arabic text nodes and messages.
_INSURANCE_YEARS_EN = {
    "سنوات التأمينات": "Insurance years",
    "أدخل عدد السنوات الكاملة وتاريخ الإدخال. النظام يزيد سنة تلقائيا كل سنة مكتملة من تاريخ الإدخال، فلا تدخل شيئا لزيادة السنة. استعمل التعديل فقط لتصحيح رقم خاطئ أو للإدخال أول مرة.": "Enter the whole years and the date entered. The system adds one year automatically for each completed year since the date entered, so do not enter anything to add a year. Use edit only to correct a wrong number or for the first entry.",
    "غير متاح على هذا الجهاز. سنوات التأمينات تعرض وتدخل على الجهاز الرئيسي فقط.": "Not available on this device. Insurance years are shown and entered on the main device only.",
    "تم الحفظ": "Saved",
    "الموظف:": "Employee:",
    "تسري القيم الجديدة من أول شهر لم يُقفل:": "The new values apply from the first month not yet closed:",
    "الشهور المقفولة تبقى كما هي.": "Closed months stay as they are.",
    "التعديل يسري من أول شهر لم يُقفل، والشهور المقفولة تبقى كما هي. آخر تاريخ إدخال هو الذي يُحسب منه.": "An edit applies from the first month not yet closed, and closed months stay as they are. The latest date entered is the one used.",
    "الموظف": "Employee", "تاريخ التعيين": "Hire date", "السنوات المدخلة": "Years entered", "تاريخ الإدخال": "Date entered",
    "تاريخ الميلاد": "Birth date", "المحسوب اليوم": "Counted today", "تبدأ فئة 30 يوما": "30-day tier starts",
    "لم تدخل": "Not entered", "بدأت": "Started", "إدخال": "Enter", "تعديل": "Edit", "لا يوجد موظفون": "No employees",
    "إدخال سنوات التأمينات": "Enter insurance years", "معاينة قبل الحفظ": "Preview before saving", "البند": "Item",
    "قبل": "Before", "بعد": "After", "يسري من أول شهر لم يُقفل:": "Applies from the first month not yet closed:",
    "السنوات المدخلة تعد من أول يوم في هذا الشهر. الشهور المقفولة لا تتغير.": "The years entered count from the first day of this month. Closed months do not change.",
    "أؤكد البيانات كما هي معروضة": "I confirm the data as shown", "احفظ": "Save", "إلغاء": "Cancel",
    "سبب التعديل (إلزامي)": "Reason for the change (required)", "معاينة الحفظ": "Preview the save",
    "أدخل أرقاما وتواريخ صحيحة.": "Enter valid numbers and dates.",
    "أدخل سنوات التأمينات على الجهاز الرئيسي فقط.": "Enter insurance years on the main device only.",
    "أدخل عدد السنوات وتاريخ الإدخال معا أو اتركهما فارغين.": "Enter the years and the date entered together, or leave both empty.",
    "أكّد البيانات كما هي معروضة قبل الحفظ.": "Confirm the data as shown before saving.",
    "الموظف غير موجود.": "Employee not found.",
    "النظام مشغول بعملية أخرى. لم يُحفظ أي تغيير. أعد المحاولة بعد لحظات.": "The system is busy with another operation. Nothing was saved. Try again in a moment.",
    "تاريخ الإدخال لا يكون في المستقبل.": "The date entered cannot be in the future.",
    "تاريخ الميلاد غير صحيح.": "The birth date is not valid.",
    "تعذر حفظ سنوات التأمينات. لم يُحفظ أي تغيير. أعد المحاولة.": "Could not save the insurance years. Nothing was saved. Try again.",
    "سبب التعديل مطلوب.": "A reason for the change is required.",
    "عدد السنوات رقم صحيح من 0 إلى 80، وتاريخ الإدخال ليس في المستقبل.": "The years must be a whole number from 0 to 80, and the date entered cannot be in the future.",
    "عدد السنوات يجب أن يكون رقما صحيحا من 0 إلى 80.": "The years must be a whole number from 0 to 80.",
    "لا يوجد تغيير في القيم.": "No value has changed.",
    "هذا الإجراء متاح لمدير الموارد البشرية ومساعد المدير فقط.": "This action is for the HR Manager and the assistant manager only.",
    "يلزم قاعدة بيانات PostgreSQL.": "A PostgreSQL database is required.",
    "يوجد شهر ناقص في سجل الاستحقاق. سجّل الشهر الناقص أولا ثم أعد المحاولة.": "A month is missing from the earning record. Post the missing month first, then try again.",
}
_INSURANCE_YEARS_ZH = {
    "سنوات التأمينات": "保险年数",
    "أدخل عدد السنوات الكاملة وتاريخ الإدخال. النظام يزيد سنة تلقائيا كل سنة مكتملة من تاريخ الإدخال، فلا تدخل شيئا لزيادة السنة. استعمل التعديل فقط لتصحيح رقم خاطئ أو للإدخال أول مرة.": "录入整年数和录入日期。自录入日期起，每满一年系统会自动加一年，无需为加一年而录入。仅在更正错误数字或首次录入时使用修改。",
    "غير متاح على هذا الجهاز. سنوات التأمينات تعرض وتدخل على الجهاز الرئيسي فقط.": "此设备不可用。保险年数只能在主设备上查看和录入。",
    "تم الحفظ": "已保存",
    "الموظف:": "员工：",
    "تسري القيم الجديدة من أول شهر لم يُقفل:": "新值从第一个未结账的月份起生效：",
    "الشهور المقفولة تبقى كما هي.": "已结账的月份保持不变。",
    "التعديل يسري من أول شهر لم يُقفل، والشهور المقفولة تبقى كما هي. آخر تاريخ إدخال هو الذي يُحسب منه.": "修改从第一个未结账的月份起生效，已结账的月份保持不变。以最新的录入日期为准。",
    "الموظف": "员工", "تاريخ التعيين": "入职日期", "السنوات المدخلة": "已录入年数", "تاريخ الإدخال": "录入日期",
    "تاريخ الميلاد": "出生日期", "المحسوب اليوم": "今日计算", "تبدأ فئة 30 يوما": "30天档次开始",
    "لم تدخل": "未录入", "بدأت": "已开始", "إدخال": "录入", "تعديل": "修改", "لا يوجد موظفون": "没有员工",
    "إدخال سنوات التأمينات": "录入保险年数", "معاينة قبل الحفظ": "保存前预览", "البند": "项目",
    "قبل": "之前", "بعد": "之后", "يسري من أول شهر لم يُقفل:": "从第一个未结账的月份起生效：",
    "السنوات المدخلة تعد من أول يوم في هذا الشهر. الشهور المقفولة لا تتغير.": "录入的年数从该月第一天起计算。已结账的月份不变。",
    "أؤكد البيانات كما هي معروضة": "我确认所示数据", "احفظ": "保存", "إلغاء": "取消",
    "سبب التعديل (إلزامي)": "修改原因（必填）", "معاينة الحفظ": "预览保存",
    "أدخل أرقاما وتواريخ صحيحة.": "请输入有效的数字和日期。",
    "أدخل سنوات التأمينات على الجهاز الرئيسي فقط.": "保险年数只能在主设备上录入。",
    "أدخل عدد السنوات وتاريخ الإدخال معا أو اتركهما فارغين.": "年数和录入日期请同时填写，或同时留空。",
    "أكّد البيانات كما هي معروضة قبل الحفظ.": "保存前请确认所示数据。",
    "الموظف غير موجود.": "未找到该员工。",
    "النظام مشغول بعملية أخرى. لم يُحفظ أي تغيير. أعد المحاولة بعد لحظات.": "系统正忙于其他操作，未保存任何更改。请稍后重试。",
    "تاريخ الإدخال لا يكون في المستقبل.": "录入日期不能在未来。",
    "تاريخ الميلاد غير صحيح.": "出生日期无效。",
    "تعذر حفظ سنوات التأمينات. لم يُحفظ أي تغيير. أعد المحاولة.": "无法保存保险年数，未保存任何更改。请重试。",
    "سبب التعديل مطلوب.": "必须填写修改原因。",
    "عدد السنوات رقم صحيح من 0 إلى 80، وتاريخ الإدخال ليس في المستقبل.": "年数必须是0到80的整数，且录入日期不能在未来。",
    "عدد السنوات يجب أن يكون رقما صحيحا من 0 إلى 80.": "年数必须是0到80的整数。",
    "لا يوجد تغيير في القيم.": "数值没有变化。",
    "هذا الإجراء متاح لمدير الموارد البشرية ومساعد المدير فقط.": "此操作仅限人力资源经理和助理经理。",
    "يلزم قاعدة بيانات PostgreSQL.": "需要 PostgreSQL 数据库。",
    "يوجد شهر ناقص في سجل الاستحقاق. سجّل الشهر الناقص أولا ثم أعد المحاولة.": "收益记录中缺少某个月份。请先登记缺少的月份，然后重试。",
}
for _k, _v in _INSURANCE_YEARS_EN.items():
    EN.setdefault(_k, _v)
for _k, _v in _INSURANCE_YEARS_ZH.items():
    ZH.setdefault(_k, _v)


from app.print_texts import catalogs as _print_catalogs

_PRINT_EN, _PRINT_ZH = _print_catalogs()
for _k, _v in _PRINT_EN.items():
    EN.setdefault(_k, _v)
for _k, _v in _PRINT_ZH.items():
    ZH.setdefault(_k, _v)

from app.help_texts import catalogs as _help_catalogs

_HELP_EN, _HELP_ZH = _help_catalogs()
for _k, _v in _HELP_EN.items():
    EN.setdefault(_k, _v)
for _k, _v in _HELP_ZH.items():
    ZH.setdefault(_k, _v)
from app.ai_labels import catalogs as _ai_label_catalogs

_AIL_EN, _AIL_ZH = _ai_label_catalogs()
for _k, _v in _AIL_EN.items():
    EN.setdefault(_k, _v)
for _k, _v in _AIL_ZH.items():
    ZH.setdefault(_k, _v)

from app.attendance_grid_texts import catalogs as _attendance_grid_catalogs

_AGR_EN, _AGR_ZH = _attendance_grid_catalogs()
for _k, _v in _AGR_EN.items():
    EN.setdefault(_k, _v)
for _k, _v in _AGR_ZH.items():
    ZH.setdefault(_k, _v)
# Monthly allowances and salary certificate.
EN.update({
    'جدول البدلات': 'Allowance table',
    'البدلات': 'Allowances',
    'تفاصيل البدلات': 'Allowance details',
    'حفظ البدلات': 'Save allowances',
    'رجوع لمسير الرواتب': 'Back to payroll run',
    'اسم وسبب البدل الآخر': 'Other allowance name and reason',
    'اكتب اسم وسبب البدل الآخر إذا سجلت له مبلغا.': 'Enter a name and reason when an other allowance amount is entered.',
    'البدلات خاصة بالموظف وهذا الشهر. منفصلة عن المكافآت، وتدخل في الإجمالي والصافي.': 'Allowances are specific to this employee and month. They are separate from bonuses and included in gross and net pay.',
    'تعذر حفظ البدلات. راجع المبالغ وحالة المسير ثم أعد المحاولة. لم يُحفظ أي تغيير.': 'Allowances could not be saved. Check the amounts and payroll status, then retry. No changes were saved.',
    'الإدخال والتعديل لمدير الموارد البشرية فقط. تُقفل التعديلات عند اعتماد المسير، ويُسجّل كل تغيير في سجل التدقيق.': 'Only the HR Manager can enter and edit allowances. Approval locks editing. Every change is audited.',
    'شهادة مفردات الراتب': 'Salary certificate',
    'مراجعة البيانات': 'Review details',
    'الراتب من آخر شهر مقفول': 'Salary from the last closed month',
    'الشهر المصدر': 'Source month',
    'الشهادة المطبوعة فيها الإجمالي فقط. التفاصيل هنا للمراجعة فقط.': 'The printed certificate shows only the total. These details are for review only.',
    'تاريخ بداية الخدمة': 'Service start date',
    'تاريخ الشهادة': 'Certificate date',
    'الاسم بالحروف اللاتينية': 'Name in Latin letters',
    'اسم البنك بالعربية': 'Bank name in Arabic',
    'اسم البنك بالصينية والإنجليزية': 'Bank name in Chinese and English',
    'إجمالي الراتب في الشهادة': 'Certificate salary total',
    'الراتب بالحروف العربية': 'Salary in Arabic words',
    'الراتب بالحروف الصينية': 'Salary in Chinese words',
    'راجع المبلغ بالحروف بعد أي تعديل في إجمالي الراتب.': 'Review the amount in words after changing the salary total.',
    'راجعت بيانات الموظف والشهر المصدر وإجمالي الراتب، وأؤكد إصدار الشهادة.': 'I reviewed the employee details, source month and salary total, and confirm certificate issue.',
    'تأكيد الإصدار والمعاينة': 'Confirm issue and preview',
    'اختر موظفا موجودا وما زال يعمل بالفندق.': 'Select an existing employee still working at the hotel.',
    "لا يمكن إصدار الشهادة: لا يوجد راتب مسجل في ملف الموظف، ولا يوجد شهر رواتب مقفول.": "The certificate can't be issued: there is no salary recorded in the employee's file and no closed payroll month.",
    "لا يمكن إصدار الشهادة: لا يوجد شهر رواتب مقفول أو معتمد لهذا الموظف. اقفل شهر الرواتب أولا.": "The certificate can't be issued: this employee has no closed or approved payroll month. Close a payroll month first.",
    "لا يمكن إصدار الشهادة: سجل تغييرات الراتب غير متسق، راجعه قبل الإصدار.": "The certificate can't be issued: the salary history does not reconcile. Review it before issuing.",
    'راجع كل بيانات الشهادة وأكمل الحقول المطلوبة.': 'Review the certificate details and complete the required fields.',
    'الرقم القومي يجب أن يتكون من 14 رقما.': 'The national ID must contain 14 digits.',
    'تاريخ بداية الخدمة بعد تاريخ الشهادة.': 'The service start date is after the certificate date.',
    'راجع البيانات وأكد إصدار الشهادة.': 'Review the details and confirm certificate issue.',
    "إصدار الشهادة متاح لمدير الموارد البشرية أو المدير المالي فقط.": "The certificate can only be issued by the HR manager or the finance manager.",
    'تغير مصدر البيانات. افتح المراجعة من جديد قبل الإصدار.': 'The source data changed. Reopen the review before issue.',
    'تنبيه: المبلغ المكتوب يختلف عن المبلغ المحسوب من الرواتب المقفلة. راجعه قبل الطباعة.': 'Warning: the typed amount differs from the amount calculated from the closed payroll. Check it before printing.',
    'تعذر إصدار الشهادة. لم يُسجّل أي إصدار. أعد فتح المراجعة.': 'The certificate could not be issued. No issue was recorded. Reopen the review.',
    'راجع بيانات كل نموذج قبل إصداره. النماذج لا تغيّر أي راتب أو إجازة أو رصيد.': 'Review each form before issue. Forms do not change salaries, leave or balances.',
    'بدل سكن': 'Housing allowance',
    'بدل انتقال': 'Transport allowance',
    'بدل وجبات': 'Meal allowance',
    'بدل اتصالات': 'Communication allowance',
    'بدل طبيعة عمل': 'Job-nature allowance',
    'بدل إشراف': 'Supervisory allowance',
    'بدل غلاء معيشة': 'Cost-of-living allowance',
    'بدل ورديات': 'Shift allowance',
    'بدل زي عمل': 'Uniform allowance',
})
ZH.update({
    'جدول البدلات': '津贴表',
    'البدلات': '津贴',
    'تفاصيل البدلات': '津贴明细',
    'حفظ البدلات': '保存津贴',
    'رجوع لمسير الرواتب': '返回工资表',
    'اسم وسبب البدل الآخر': '其他津贴名称和原因',
    'اكتب اسم وسبب البدل الآخر إذا سجلت له مبلغا.': '填写其他津贴金额时，请填写名称和原因。',
    'البدلات خاصة بالموظف وهذا الشهر. منفصلة عن المكافآت، وتدخل في الإجمالي والصافي.': '津贴按本员工及本月份录入，与奖金分开，并计入应发和实发工资。',
    'تعذر حفظ البدلات. راجع المبالغ وحالة المسير ثم أعد المحاولة. لم يُحفظ أي تغيير.': '无法保存津贴。请检查金额及工资表状态后重试。未保存任何更改。',
    'الإدخال والتعديل لمدير الموارد البشرية فقط. تُقفل التعديلات عند اعتماد المسير، ويُسجّل كل تغيير في سجل التدقيق.': '仅人力资源经理可录入和修改津贴。工资表批准后禁止修改，每次更改均有审计记录。',
    'شهادة مفردات الراتب': '工资证明',
    'مراجعة البيانات': '审核资料',
    'الراتب من آخر شهر مقفول': '最近已结账月份的工资',
    'الشهر المصدر': '来源月份',
    'الشهادة المطبوعة فيها الإجمالي فقط. التفاصيل هنا للمراجعة فقط.': '打印的证明仅显示总额，此处明细仅供审核。',
    'تاريخ بداية الخدمة': '入职日期',
    'تاريخ الشهادة': '证明日期',
    'الاسم بالحروف اللاتينية': '拉丁字母姓名',
    'اسم البنك بالعربية': '银行阿拉伯语名称',
    'اسم البنك بالصينية والإنجليزية': '银行中文及英文名称',
    'إجمالي الراتب في الشهادة': '证明工资总额',
    'الراتب بالحروف العربية': '阿拉伯语大写工资金额',
    'الراتب بالحروف الصينية': '中文大写工资金额',
    'راجع المبلغ بالحروف بعد أي تعديل في إجمالي الراتب.': '修改工资总额后，请核对大写金额。',
    'راجعت بيانات الموظف والشهر المصدر وإجمالي الراتب، وأؤكد إصدار الشهادة.': '我已审核员工资料、来源月份及工资总额，并确认开具证明。',
    'تأكيد الإصدار والمعاينة': '确认开具并预览',
    'اختر موظفا موجودا وما زال يعمل بالفندق.': '请选择仍在酒店工作的现有员工。',
    "لا يمكن إصدار الشهادة: لا يوجد راتب مسجل في ملف الموظف، ولا يوجد شهر رواتب مقفول.": "无法出具证明：员工档案中没有登记工资，也没有已关闭的工资月份。",
    "لا يمكن إصدار الشهادة: لا يوجد شهر رواتب مقفول أو معتمد لهذا الموظف. اقفل شهر الرواتب أولا.": "无法出具证明：该员工没有已关闭或已批准的工资月份。请先关闭一个工资月份。",
    "لا يمكن إصدار الشهادة: سجل تغييرات الراتب غير متسق، راجعه قبل الإصدار.": "无法出具证明：工资变更记录不一致，请先核查再出具。",
    'راجع كل بيانات الشهادة وأكمل الحقول المطلوبة.': '请审核证明资料并填写必填项。',
    'الرقم القومي يجب أن يتكون من 14 رقما.': '国民身份证号码必须为14位数字。',
    'تاريخ بداية الخدمة بعد تاريخ الشهادة.': '入职日期晚于证明日期。',
    'راجع البيانات وأكد إصدار الشهادة.': '请审核资料并确认开具证明。',
    "إصدار الشهادة متاح لمدير الموارد البشرية أو المدير المالي فقط.": "证明只能由人力资源经理或财务经理出具。",
    'تغير مصدر البيانات. افتح المراجعة من جديد قبل الإصدار.': '来源资料已更改，请重新审核后开具。',
    'تنبيه: المبلغ المكتوب يختلف عن المبلغ المحسوب من الرواتب المقفلة. راجعه قبل الطباعة.': '提醒：所填金额与已结账工资的计算金额不一致，打印前请核对。',
    'تعذر إصدار الشهادة. لم يُسجّل أي إصدار. أعد فتح المراجعة.': '无法开具证明，未记录任何开具操作。请重新审核。',
    'راجع بيانات كل نموذج قبل إصداره. النماذج لا تغيّر أي راتب أو إجازة أو رصيد.': '开具前请审核每份表格。表格不会更改工资、休假或余额。',
    'بدل سكن': '住房补贴',
    'بدل انتقال': '交通补贴',
    'بدل وجبات': '餐费补贴',
    'بدل اتصالات': '通讯补贴',
    'بدل طبيعة عمل': '岗位津贴',
    'بدل إشراف': '管理津贴',
    'بدل غلاء معيشة': '生活成本补贴',
    'بدل ورديات': '轮班津贴',
    'بدل زي عمل': '工服补贴',
})

EN.update({
    'إجمالي البدلات': 'Total allowances',
})
ZH.update({
    'إجمالي البدلات': '津贴总额',
})

EN.update({"نص الشهادة طويل على صفحة واحدة. اختصر أسماء البنك وصياغة المبلغ ثم أعد المراجعة.": "The certificate text is too long for one page. Shorten the bank names and amount wording, then review again."})
ZH.update({"نص الشهادة طويل على صفحة واحدة. اختصر أسماء البنك وصياغة المبلغ ثم أعد المراجعة.": "证明文字过长，无法放入一页。请缩短银行名称及金额大写文字后重新审核。"})

EN.update({"أدخل إجمالي راتب صحيحا، غير سالب، بمنزلتين عشريتين كحد أقصى.": "Enter a valid nonnegative salary total with at most two decimal places."})
ZH.update({"أدخل إجمالي راتب صحيحا، غير سالب، بمنزلتين عشريتين كحد أقصى.": "请输入有效的非负工资总额，最多两位小数。"})
_TIER_RECALC_EN = {
    'أثر تغيير الفئة على إجازات 2026': 'Effect of the tier change on 2026 leave',
    'مراجعة الأشهر المسجلة التي بها يوم تغيّرت فيه الفئة. الاعتماد لمدير الموارد البشرية فقط.': 'Review of recorded months that contain a day on which the tier changed. Approval is for the HR Manager only.',
    'هذه الصفحة لا تغيّر أي رصيد قبل الاعتماد. لا تُفتح الأشهر المقفولة ولا تُعدَّل الرواتب. الأيام الأسبوعية والرسمية لا تتأثر بالفئة.': 'This page changes no balance before approval. Closed months are not reopened and salaries are not changed. Weekly rest and official holiday days do not depend on the tier.',
    'عند القبول يُسجَّل الفرق بقيد عكسي وقيد بديل، وتبقى القيم الأصلية كما هي في السجل.': 'On acceptance the difference is recorded as a reversing entry and a replacement entry, and the original values stay unchanged in the ledger.',
    'أشهر بها فرق': 'Months with a difference',
    'أشهر لا تُطبَّق': 'Months that cannot be applied',
    'أشهر بلا يوم تغيّر': 'Months without a change day',
    'أشهر محسوبة بالأيام أصلا': 'Months already calculated by days',
    'دفعة المراجعة': 'Review batch',
    'أُنشئت': 'Created',
    'الدفعة مجمّدة ولا تُعدَّل. إن تغيّرت المصادر بعد إنشائها يُرفض التطبيق وتلزم معاينة جديدة.': 'The batch is frozen and cannot be edited. If the sources change after it was created, applying is refused and a new preview is needed.',
    'إجمالي الفرق': 'Total difference',
    'كان': 'Was',
    'صار': 'Now',
    'تغيّرت الفئة يوم': 'Tier changed on day',
    'مرفوض، بقي كما سُجّل': 'Rejected, kept as recorded',
    'قُبل وطُبّق': 'Accepted and applied',
    'قُبل ولم يُطبّق': 'Accepted, not applied',
    'الشهر مقفول': 'The month is closed',
    'يوجد مسير مرتبات معتمد للشهر': 'The month has an approved payroll run',
    'الرصيد مستهلك بالفعل': 'The balance is already consumed',
    'الرصيد السنوي لم يُفرج عنه': 'The annual balance has not been released',
    'تغيّرت المصادر بعد إنشاء الدفعة': 'The sources changed after the batch was created',
    'رُفض التطبيق': 'Applying was refused',
    'الشهر مقفول، لا يُطبّق': 'The month is closed, it is not applied',
    'يوجد مسير مرتبات معتمد، لا يُطبّق': 'An approved payroll run exists, it is not applied',
    'الرصيد السنوي لم يُفرج عنه، أفرجه أولا': 'The annual balance has not been released, release it first',
    'تعذرت إعادة الحساب من المصادر الحالية': 'Could not recalculate from the current sources',
    'أؤكد مراجعة الأيام المعروضة لهذا الموظف': 'I confirm I reviewed the days shown for this employee',
    'قبول وتطبيق': 'Accept and apply',
    'إنشاء دفعة مراجعة مجمّدة': 'Create a frozen review batch',
    'تم تسجيل القرار.': 'The decision was recorded.',
    'لا توجد أشهر مسجلة بها يوم تغيّر فيه الفئة وتحتاج مراجعة.': 'No recorded month with a tier change day needs review.',
    'لا يوجد شهر مسجل به فرق يحتاج مراجعة.': 'No recorded month has a difference that needs review.',
    'لا يوجد ما ينتظر القرار لهذا الموظف.': 'Nothing is waiting for a decision for this employee.',
    'دفعة المراجعة لا تطابق محتواها المحفوظ. لا تعتمدها.': 'The review batch does not match its stored content. Do not approve it.',
    'لم يتم العثور على دفعة المراجعة.': 'Review batch not found.',
    'البيانات المرسلة غير صحيحة.': 'The submitted data is not valid.',
    'تعذّر التحقق من هويتك. سجّل الدخول من جديد.': 'Your identity could not be verified. Sign in again.',
    'هذه الصفحة لمدير الموارد البشرية فقط.': 'This page is for the HR Manager only.',
    'تعذّر تنفيذ الطلب الآن. أعد المحاولة.': 'The request could not be run now. Try again.',
    'السنة غير صحيحة.': 'The year is not valid.',
    'تعذّر تنفيذ الطلب.': 'The request could not be run.',
    'تعذرت العملية. لم يتغير أي رصيد. راجع الجلسة وأعد المحاولة.': 'The operation failed. No balance changed. Check the session and try again.',
    'النظام مشغول بعملية أخرى. لم يتغير أي رصيد. أعد المحاولة بعد لحظات.': 'The system is busy with another operation. No balance changed. Try again in a moment.',
}
_TIER_RECALC_ZH = {
    'أثر تغيير الفئة على إجازات 2026': '档次调整对2026年休假的影响',
    'مراجعة الأشهر المسجلة التي بها يوم تغيّرت فيه الفئة. الاعتماد لمدير الموارد البشرية فقط.': '审核已记录且含有档次变更日的月份。仅限人力资源经理批准。',
    'هذه الصفحة لا تغيّر أي رصيد قبل الاعتماد. لا تُفتح الأشهر المقفولة ولا تُعدَّل الرواتب. الأيام الأسبوعية والرسمية لا تتأثر بالفئة.': '批准前本页不会更改任何余额。不会重新开启已关账月份，也不会修改工资。每周休息日和法定假日不受档次影响。',
    'عند القبول يُسجَّل الفرق بقيد عكسي وقيد بديل، وتبقى القيم الأصلية كما هي في السجل.': '接受后，差额以冲销分录和替代分录记录，原始数值在账簿中保持不变。',
    'أشهر بها فرق': '有差异的月份',
    'أشهر لا تُطبَّق': '无法应用的月份',
    'أشهر بلا يوم تغيّر': '无变更日的月份',
    'أشهر محسوبة بالأيام أصلا': '已按天计算的月份',
    'دفعة المراجعة': '审核批次',
    'أُنشئت': '创建于',
    'الدفعة مجمّدة ولا تُعدَّل. إن تغيّرت المصادر بعد إنشائها يُرفض التطبيق وتلزم معاينة جديدة.': '该批次已冻结，不能修改。若创建后来源发生变化，将拒绝应用，需要重新预览。',
    'إجمالي الفرق': '差额合计',
    'كان': '原为',
    'صار': '现为',
    'تغيّرت الفئة يوم': '档次变更日',
    'مرفوض، بقي كما سُجّل': '已拒绝，保持原记录',
    'قُبل وطُبّق': '已接受并应用',
    'قُبل ولم يُطبّق': '已接受，未应用',
    'الشهر مقفول': '该月已关账',
    'يوجد مسير مرتبات معتمد للشهر': '该月有已批准的工资表',
    'الرصيد مستهلك بالفعل': '余额已被使用',
    'الرصيد السنوي لم يُفرج عنه': '年假余额尚未释放',
    'تغيّرت المصادر بعد إنشاء الدفعة': '批次创建后来源已变化',
    'رُفض التطبيق': '应用被拒绝',
    'الشهر مقفول، لا يُطبّق': '该月已关账，不会应用',
    'يوجد مسير مرتبات معتمد، لا يُطبّق': '存在已批准的工资表，不会应用',
    'الرصيد السنوي لم يُفرج عنه، أفرجه أولا': '年假余额尚未释放，请先释放',
    'تعذرت إعادة الحساب من المصادر الحالية': '无法根据当前来源重新计算',
    'أؤكد مراجعة الأيام المعروضة لهذا الموظف': '我确认已审核该员工所显示的天数',
    'قبول وتطبيق': '接受并应用',
    'إنشاء دفعة مراجعة مجمّدة': '创建冻结的审核批次',
    'تم تسجيل القرار.': '决定已记录。',
    'لا توجد أشهر مسجلة بها يوم تغيّر فيه الفئة وتحتاج مراجعة.': '没有需要审核的、含档次变更日的已记录月份。',
    'لا يوجد شهر مسجل به فرق يحتاج مراجعة.': '没有存在差异且需要审核的已记录月份。',
    'لا يوجد ما ينتظر القرار لهذا الموظف.': '该员工没有待决定事项。',
    'دفعة المراجعة لا تطابق محتواها المحفوظ. لا تعتمدها.': '审核批次与其保存的内容不一致。请勿批准。',
    'لم يتم العثور على دفعة المراجعة.': '未找到审核批次。',
    'البيانات المرسلة غير صحيحة.': '提交的数据无效。',
    'تعذّر التحقق من هويتك. سجّل الدخول من جديد.': '无法验证您的身份。请重新登录。',
    'هذه الصفحة لمدير الموارد البشرية فقط.': '此页面仅限人力资源经理。',
    'تعذّر تنفيذ الطلب الآن. أعد المحاولة.': '当前无法执行该请求。请重试。',
    'السنة غير صحيحة.': '年份无效。',
    'تعذّر تنفيذ الطلب.': '无法执行该请求。',
    'تعذرت العملية. لم يتغير أي رصيد. راجع الجلسة وأعد المحاولة.': '操作失败，未更改任何余额。请检查会话后重试。',
    'النظام مشغول بعملية أخرى. لم يتغير أي رصيد. أعد المحاولة بعد لحظات.': '系统正忙于其他操作，未更改任何余额。请稍后重试。',
}
for _k, _v in _TIER_RECALC_EN.items():
    EN.setdefault(_k, _v)
for _k, _v in _TIER_RECALC_ZH.items():
    ZH.setdefault(_k, _v)
# Future-only advance percentage settings.
EN.update({
    'إعداد نسب السلف': 'Advance percentage settings',
    'نسب السلف': 'Advance percentages',
    'مدير الموارد البشرية ومدير المالية فقط. التغيير يسري على السلف الجديدة فقط.': 'HR Manager and Finance Manager only. Changes apply to new advances only.',
    'تعذر حفظ نسب السلف. راجع النسب والسبب أو افتح الصفحة من جديد. لم يُحفظ أي تغيير.': 'The percentages could not be saved. Check the percentages and reason, or reload the page. No changes were saved.',
    'تم حفظ إعداد نسب السلف.': 'Advance percentage settings saved.',
    'النسب الحالية والجديدة': 'Current and proposed percentages',
    'العادية': 'Ordinary',
    'الاستثنائية': 'Exceptional',
    'النسبة العادية (%)': 'Ordinary percentage (%)',
    'الحد الأقصى الاستثنائي (%)': 'Exceptional maximum (%)',
    'أكبر من صفر وحتى 100، بمنزلتين عشريتين كحد أقصى. الحد الاستثنائي لا يقل عن العادي. النسب من الراتب الأساسي فقط، والسلفة المقسطة خارج الحد.': 'Above zero and at most 100, with up to two decimals. The exceptional maximum cannot be lower than the ordinary percentage. Percentages use basic salary only. Installment advances are outside this cap.',
    'معاينة على أساسي 6000': 'Preview using basic salary 6000',
    'سبب التغيير (إلزامي)': 'Reason for change (required)',
    'حفظ النسب': 'Save percentages',
    'استرجاع الافتراضي 25/100': 'Restore defaults 25/100',
    'زر الاسترجاع يملأ 25/100 فقط. اكتب السبب ثم احفظ لتطبيق التغيير.': 'Reset only fills 25/100. Enter a reason and save to apply the change.',
    'السلف الموجودة تحتفظ بالنسب المسجلة وقت طلبها، حتى عند اعتمادها أو تأكيد صرفها لاحقا.': 'Existing advances keep the percentages recorded when requested, including at later approval or payment confirmation.',
    'سجل تغييرات نسب السلف': 'Advance percentage history',
    'آخر 100 تغيير، الأحدث أولا. افتح السطر لقراءة السبب.': 'Latest 100 changes, newest first. Expand an entry to read the reason.',
    'لا توجد تغييرات مسجلة. الافتراضي 25/100.': 'No changes recorded. Defaults are 25/100.',
    'راجع بيانات نسب السلف.': 'Check the advance percentage details.',
    'أدخل نسبة صحيحة بمنزلتين عشريتين كحد أقصى.': 'Enter a valid percentage with at most two decimals.',
    'النسبة يجب أن تكون أكبر من صفر ولا تزيد عن 100.': 'The percentage must be above zero and at most 100.',
    'الحد الاستثنائي لا يمكن أن يقل عن النسبة العادية.': 'The exceptional maximum cannot be lower than the ordinary percentage.',
    'اكتب سبب التغيير، بحد أقصى 500 حرف.': 'Enter a reason of at most 500 characters.',
    'غيّر نسب السلف على الجهاز الرئيسي فقط.': 'Change advance percentages on the main device only.',
    'تغيرت الإعدادات. افتح الصفحة من جديد قبل الحفظ.': 'The settings changed. Reload the page before saving.',
    'استثناء من الحد المسجل للسلفة': 'Exception to the recorded advance limit',
    'سلفة شهرية (تُخصم من راتب الشهر) — الحد المسجل للسلفة من الأساسي': 'Monthly advance (deducted from the month’s salary), recorded basic-salary limit',
    'سلفة مقسطة — تخضع للحد المسجل للسلفة': 'Installment advance, inside the recorded cap',
    'الحد الأقصى مع الاستثناء: النسبة الاستثنائية المحددة وقت الطلب من الراتب الأساسي.': 'Exceptional maximum: the percentage of basic salary recorded at request time.',
    'حد السلفة الجديدة من الأساسي': 'New advance cap on basic salary',
    'تُقبل الطلبات من يوم 15 إلى يوم 22 من الشهر فقط. السلفة العادية والسلفة المقسطة تخضعان للحد المسجل للسلفة من الراتب الأساسي، ولا تُمنح السلفة المقسطة استثناءً فوق هذا الحد، ويحدد جدولها عدد الأقساط. يبدأ الخصم من راتب الشهر الذي يؤكد فيه المسؤول صرف السلفة، ويُدفع الراتب في اليوم الخامس من الشهر التالي.': 'Requests are accepted from day 15 through day 22. Ordinary advances use the basic-salary limit recorded at request time. Installment advances are independent of that limit and may exceed monthly salary. Deductions start in the month when payment is confirmed; payroll is paid on the fifth of the next month.',
    'ملخص السلف يفصل بين الرصيد العادي والرصيد المقسط. الحد المسجل يطبق على السلفتين معًا: لا تتجاوز سلفة الشهر العادية أو المقسطة الحد المسجل من الأساسي، ولا تُمنح السلفة المقسطة استثناءً فوقه، وخصمها يتم حسب جدول الأقساط. هذه الوحدة تسجل السلفة واعتمادها وصرفها وجدول الأقساط والشهر المستحق لكل خصم. الخصم الفعلي لا يُسجل كمخصوم إلا عند إغلاق دورة الرواتب.': 'The summary separates ordinary and installment balances. The recorded limit covers both: an ordinary or installment advance in the month stays inside the recorded share of the basic salary, the installment advance gets no exception above it, and its deduction follows its schedule. Amounts count as deducted only after payroll closes.',
})
ZH.update({
    'إعداد نسب السلف': '预支比例设置',
    'نسب السلف': '预支比例',
    'مدير الموارد البشرية ومدير المالية فقط. التغيير يسري على السلف الجديدة فقط.': '仅限人力资源经理和财务经理。更改仅适用于新申请的预支。',
    'تعذر حفظ نسب السلف. راجع النسب والسبب أو افتح الصفحة من جديد. لم يُحفظ أي تغيير.': '无法保存比例。请检查比例及原因，或重新打开页面。未保存任何更改。',
    'تم حفظ إعداد نسب السلف.': '预支比例设置已保存。',
    'النسب الحالية والجديدة': '当前及拟定比例',
    'العادية': '普通',
    'الاستثنائية': '例外',
    'النسبة العادية (%)': '普通比例（%）',
    'الحد الأقصى الاستثنائي (%)': '例外上限（%）',
    'أكبر من صفر وحتى 100، بمنزلتين عشريتين كحد أقصى. الحد الاستثنائي لا يقل عن العادي. النسب من الراتب الأساسي فقط، والسلفة المقسطة خارج الحد.': '比例须大于零且不超过100，最多两位小数。例外上限不得低于普通比例。仅以基本工资为基数，分期预支不受此上限限制。',
    'معاينة على أساسي 6000': '以基本工资6000预览',
    'سبب التغيير (إلزامي)': '更改原因（必填）',
    'حفظ النسب': '保存比例',
    'استرجاع الافتراضي 25/100': '恢复默认25/100',
    'زر الاسترجاع يملأ 25/100 فقط. اكتب السبب ثم احفظ لتطبيق التغيير.': '重置仅填入25/100。请填写原因并保存以应用更改。',
    'السلف الموجودة تحتفظ بالنسب المسجلة وقت طلبها، حتى عند اعتمادها أو تأكيد صرفها لاحقا.': '现有预支保留申请时记录的比例，后续批准或确认发放时也不改变。',
    'سجل تغييرات نسب السلف': '预支比例更改记录',
    'آخر 100 تغيير، الأحدث أولا. افتح السطر لقراءة السبب.': '最近100次更改，按时间倒序。展开记录查看原因。',
    'لا توجد تغييرات مسجلة. الافتراضي 25/100.': '暂无更改记录。默认值为25/100。',
    'راجع بيانات نسب السلف.': '请检查预支比例资料。',
    'أدخل نسبة صحيحة بمنزلتين عشريتين كحد أقصى.': '请输入有效比例，最多两位小数。',
    'النسبة يجب أن تكون أكبر من صفر ولا تزيد عن 100.': '比例必须大于零且不超过100。',
    'الحد الاستثنائي لا يمكن أن يقل عن النسبة العادية.': '例外上限不得低于普通比例。',
    'اكتب سبب التغيير، بحد أقصى 500 حرف.': '请填写更改原因，最多500个字符。',
    'غيّر نسب السلف على الجهاز الرئيسي فقط.': '请仅在主设备更改预支比例。',
    'تغيرت الإعدادات. افتح الصفحة من جديد قبل الحفظ.': '设置已更改。请重新打开页面后保存。',
    'استثناء من الحد المسجل للسلفة': '突破预支记录上限的例外',
    'سلفة شهرية (تُخصم من راتب الشهر) — الحد المسجل للسلفة من الأساسي': '月度预支（从当月工资扣除），按记录的基本工资比例上限',
    'سلفة مقسطة — تخضع للحد المسجل للسلفة': '分期预支，受记录上限限制',
    'الحد الأقصى مع الاستثناء: النسبة الاستثنائية المحددة وقت الطلب من الراتب الأساسي.': '例外上限：申请时记录的基本工资比例。',
    'حد السلفة الجديدة من الأساسي': '新预支的基本工资上限',
    'تُقبل الطلبات من يوم 15 إلى يوم 22 من الشهر فقط. السلفة العادية والسلفة المقسطة تخضعان للحد المسجل للسلفة من الراتب الأساسي، ولا تُمنح السلفة المقسطة استثناءً فوق هذا الحد، ويحدد جدولها عدد الأقساط. يبدأ الخصم من راتب الشهر الذي يؤكد فيه المسؤول صرف السلفة، ويُدفع الراتب في اليوم الخامس من الشهر التالي.': '申请日期为每月15日至22日。普通预支适用申请时记录的基本工资上限。分期预支不受此限制，可超过月工资。确认发放月份开始扣款，工资于次月5日支付。',
    'ملخص السلف يفصل بين الرصيد العادي والرصيد المقسط. الحد المسجل يطبق على السلفتين معًا: لا تتجاوز سلفة الشهر العادية أو المقسطة الحد المسجل من الأساسي، ولا تُمنح السلفة المقسطة استثناءً فوقه، وخصمها يتم حسب جدول الأقساط. هذه الوحدة تسجل السلفة واعتمادها وصرفها وجدول الأقساط والشهر المستحق لكل خصم. الخصم الفعلي لا يُسجل كمخصوم إلا عند إغلاق دورة الرواتب.': '汇总区分普通和分期预支余额。每笔普通或分期预支都不得超过基本工资的已记录比例，分期预支不享有例外，其扣款按分期计划执行。工资条结账后才记为已扣减，重新打开时可冲销。',
})

EN.update({"تعذر تسجيل السلفة: أدخل المبلغ بالجنيه أكبر من صفر، بمنزلتين عشريتين على الأكثر (مثال: 100 أو 1500.50)، وبحد أقصى 9,999,999,999.99.": "Could not record the advance: enter the amount in pounds above zero, with at most two decimals (for example 100 or 1500.50), and no more than 9,999,999,999.99.", 'تعذر تسجيل السلفة. تحقق من أن تاريخ الطلب بين يوم 15 و22، وأن الموظف نشط، وأن السلفة العادية ضمن الحد المسجل للسلفة إذا كانت عادية.': 'Could not record the advance. Check that the request date is between day 15 and 22, that the employee is active, and that an ordinary advance is within the recorded limit.', 'تعذر اعتماد السلفة. تحقق من حالتها، ومن عدد الأقساط للسلفة المقسطة، ومن الحد المسجل للسلفة إذا كانت عادية.': 'Could not approve the advance. Check its status, installment count and recorded ordinary limit.', 'السلفة العادية تخضع للنسب الحالية وقت الطلب ونافذة 15–22؛ سلفة التقسيط مستقلة وتحتاج جدولًا من 1 إلى 36 قسطًا.': 'Ordinary advances use the percentages current at request time and the day 15–22 window; installment advances are independent and need 1 to 36 installments.'})

ZH.update({"تعذر تسجيل السلفة: أدخل المبلغ بالجنيه أكبر من صفر، بمنزلتين عشريتين على الأكثر (مثال: 100 أو 1500.50)، وبحد أقصى 9,999,999,999.99.": "无法登记预支：请输入以埃镑计的金额，大于零、最多两位小数（例如 100 或 1500.50），且不超过 9,999,999,999.99。", 'تعذر تسجيل السلفة. تحقق من أن تاريخ الطلب بين يوم 15 و22، وأن الموظف نشط، وأن السلفة العادية ضمن الحد المسجل للسلفة إذا كانت عادية.': '无法登记预支。请检查申请日期是否在每月15日至22日之间、员工是否在职，以及普通预支是否在记录的上限内。', 'تعذر اعتماد السلفة. تحقق من حالتها، ومن عدد الأقساط للسلفة المقسطة، ومن الحد المسجل للسلفة إذا كانت عادية.': '无法批准预支。请检查状态、分期期数及记录的普通上限。', 'السلفة العادية تخضع للنسب الحالية وقت الطلب ونافذة 15–22؛ سلفة التقسيط مستقلة وتحتاج جدولًا من 1 إلى 36 قسطًا.': '普通预支适用申请时的比例及每月15至22日的日期范围；分期预支独立，需要1至36期计划。'})

# Payslip redesign (cream/gold, one employee receipt signature).
EN.update({"توقيع الموظف بالاستلام: ........................": "Employee Receipt Signature: ........................"})
ZH.update({"توقيع الموظف بالاستلام: ........................": "员工签收签名：........................"})
# The receipt row prints the bare label in a cell of its own, so the label needs the same two translations on its own
# key. The wording is the approved one above, restored (the Arabic label was printing in the English
# and Chinese payslips, and the Chinese line was missing from the bilingual one).
EN.update({"توقيع الموظف بالاستلام": "Employee Receipt Signature"})
ZH.update({"توقيع الموظف بالاستلام": "员工签收签名"})

# Register approval flow and employee card print (cream/gold documents).
_REGISTER_FLOW = {
    "طباعة البطاقة": ("Print card", "打印信息卡"),
    "كشف الرواتب والاعتماد المالي": ("Payroll register and finance approval", "工资总表与财务批准"),
    "تم اعتماد الكشف بتاريخ": ("Register approved on", "总表已批准，日期"),
    "تم صرف الرواتب بالكامل بتاريخ": ("Salaries paid in full on", "工资已全额发放，日期"),
    "صُرف جزء من الرواتب بتاريخ": ("Part of the salaries paid on", "部分工资已发放，日期"),
    "طباعة كشف الرواتب": ("Print payroll register", "打印工资总表"),
    "أُرسل الكشف إلى المالية بتاريخ": ("Register sent to finance on", "总表已发送至财务，日期"),
    "الكشف جاهز للطباعة والتوقيع.": ("The register is ready to print and sign.", "总表可打印并签字。"),
    # Experience certificate signature block (Mo, 2 Dec 2026: signed by the HR manager with a stamp box). The
    # English and Chinese wording is the approved pair from the salary certificate, reused verbatim.
    "التوقيع: ________________": ("Signature: ________________", "签字：________________"),
    "ختم الفندق: ________________": ("Hotel stamp: ________________", "酒店盖章：________________"),
    # Payroll page: the three-source review acknowledgement (Mo, 5 Dec 2026: warn and acknowledge, never block).
    # The payroll month banner's heading. It sits above the acknowledgement sentence below, which was already
    # catalogued; the heading was not, so the i18n gate stopped the run before a single test started.
    "بنود مراجعة مصادر مفتوحة": ("Open three-source review items", "三来源核对未完成"),
    "إقرار إنشاء المسير": ("Confirm creating the payroll run", "确认创建工资单"),
    "إنشاء المسير مع الإقرار": ("Create the run with the acknowledgement", "确认后创建工资单"),
    "الشهر المطلوب:": ("Month requested:", "请求的月份："),
    "توجد بنود مراجعة مصادر مفتوحة لهذا الشهر. يمكنك إنشاء المسير، لكن يجب الإقرار بأن المراجعة الثلاثية غير مكتملة.": (
        "There are open three-source review items for this month. You can create the payroll run, but you "
        "must acknowledge that the three-source review is incomplete.",
        "本月仍有三来源核对项目未完成。可以创建工资单，但必须确认三来源核对尚未完成。",
    ),

    # Leave draft: the current-year rule (Mo, 5 Dec 2026: 2026 is the trial year, 2027 starts live operation).
    "مسودة الإجازة تُسجَّل داخل السنة الحالية فقط، ولا يمكن تسجيل تاريخ في سنة سابقة أو سنة لم تبدأ بعد.": (
        "A leave draft can only be recorded inside the current year; a date in an earlier or a not yet "
        "started year is refused.",
        "请假草稿只能记录在当前年度内；早于当前年度或尚未开始的年度日期一律拒绝。",
    ),    "تم الاعتماد / تم الصرف": ("Approved / Disbursed", "已批准 / 已发放"),
    "إرسال إلى المالية للطباعة": ("Send to finance for printing", "发送给财务打印"),
    "لم ترسل الموارد البشرية الكشف إلى المالية بعد.": ("HR has not sent the register to finance yet.", "人力资源尚未将总表发送给财务。"),
    "تعذر إرسال الكشف إلى المالية. يجب أن يكون المسير معتمدًا ولم يُعتمد كشفه بعد، وأن يكون الإرسال من مدير الموارد البشرية.": (
        "Could not send the register to finance. The run must be approved, its register not yet approved, and the sender must be the HR Manager.",
        "无法发送给财务。工资表必须已批准、总表尚未批准，且发送人须为人力资源经理。"),
    "تعذر اعتماد الكشف. يجب أن تكون الموارد البشرية قد أرسلت الكشف، وأن يكون الاعتماد من المدير المالي.": (
        "Could not approve the register. HR must have sent it first, and the approver must be the finance manager.",
        "无法批准总表。人力资源须先发送，且批准人须为财务经理。"),
    "رجوع إلى المسير": ("Back to payroll run", "返回工资表"),
    "تعذر تسجيل الاستلام. تحقق من اعتماد الكشف ومن أن المبلغ المتبقي أكبر من صفر.": (
        "Could not record the receipt. Check that the register is approved and the remaining amount is above zero.",
        "无法记录领取。请确认总表已批准且剩余金额大于零。"),
    "طباعة القسائم تبدأ بعد اعتماد كشف الرواتب من المدير المالي.": (
        "Payslip printing starts after the finance manager approves the payroll register.",
        "财务经理批准工资总表后方可打印工资条。"),
    "القسيمة مش هتتطبع: السطور المطبوعة بتجمع {gross}، والصافي المخزَّن {net}، والفرق {gap}. ده مش فرق تقريب — السجل محتاج إعادة حساب قبل الطباعة.": (
        "The payslip will not print: its printed lines add up to {gross}, the stored net is {net}, and the difference is {gap}. This is not rounding — the record needs recomputing before it is printed.",
        "工资条不会打印：各行的合计为 {gross}，存储的净额为 {net}，差额为 {gap}。这不是四舍五入，打印前需要重新计算这条记录。"),
    "قسط {number} من {count} — {amount} من {principal}": (
        "installment {number} of {count} — {amount} of {principal}",
        "第 {number} 期，共 {count} 期 — {amount}，总额 {principal}"),
    "القسيمة مش هتتطبع: أقساط السلفة المجدولة لهذا المسير بتجمع {scheduled}، والمخصوم منها {deducted}. راجع جدول الأقساط أو السلفة قبل الطباعة.": (
        "The payslip will not print: the advance installments scheduled for this run add up to {scheduled}, and the advance deducted is {deducted}. Check the installment schedule or the advance before printing.",
        "工资条不会打印：本次工资批次计划的预支分期合计为 {scheduled}，而扣款为 {deducted}。打印前请核对分期计划或预支记录。"),
    "هل استلم الموظف الراتب؟": ("Did the employee receive the salary?", "员工是否已领取工资？"),
    "المبلغ المتبقي": ("Remaining amount", "剩余金额"),
    "طريقة الاستلام": ("Receipt method", "领取方式"),
    "نقدي": ("Cash", "现金"),
    "تحويل بنكي": ("Bank transfer", "银行转账"),
    "تسجيل الاستلام وطباعة": ("Record receipt and print", "记录领取并打印"),
    "طباعة بدون تسجيل": ("Print without recording", "不记录直接打印"),
    "قسيمة الراتب": ("Payslip", "工资条"),
    "اسم الفرع بالإنجليزية": ("Branch name (English)", "分支名称（英文）"),
    "اسم الفرع بالصينية": ("Branch name (Chinese)", "分支名称（中文）"),
    "الاسم بالصينية": ("Name (Chinese)", "名称（中文）"),
    "الاسم بالحروف اللاتينية": ("Name in Latin letters", "姓名（拉丁字母）"),
    "أدخل الاسم بالعربية وبالحروف اللاتينية قبل الحفظ.": ("Enter the name in Arabic and in Latin letters before saving.", "保存前请输入阿拉伯语姓名和拉丁字母姓名。"),
    "أدخل الاسم بالعربية والإنجليزية والصينية قبل الحفظ.": ("Enter the name in Arabic, English and Chinese before saving.", "保存前请输入阿拉伯语、英语和中文名称。"),
    "المسمى الوظيفي بالإنجليزية": ("Job title (English)", "职位（英文）"),
    "المسمى الوظيفي بالصينية": ("Job title (Chinese)", "职位（中文）"),
    "اسم القسم بالإنجليزية": ("Department name (English)", "部门名称（英文）"),
    "اسم القسم بالصينية": ("Department name (Chinese)", "部门名称（中文）"),
    "قسيمة الراتب | M.Y. Business Hotel": ("Payslip | M.Y. Business Hotel", "工资条 | M.Y. Business Hotel"),
}
for _ar, (_en, _zh) in _REGISTER_FLOW.items():
    EN.setdefault(_ar, _en)
    ZH.setdefault(_ar, _zh)

from app.translate_labels import catalogs as _tr_label_catalogs

_TRL_EN, _TRL_ZH = _tr_label_catalogs()
for _k, _v in _TRL_EN.items():
    EN.setdefault(_k, _v)
for _k, _v in _TRL_ZH.items():
    ZH.setdefault(_k, _v)

EN.update({
    "سجلات تمنع إغلاق الشهر:": "Records blocking the month close:",
    "ساعة تغيير التوقيت الصيفي: المدة غير مؤكدة، راجع الوقتين ثم اعتمد اليوم": "Daylight-saving clock change: the duration is not confirmed. Review the two times, then approve the day.",
    "مراجعة السجلات": "Review records",
})

ZH.update({
    "سجلات تمنع إغلاق الشهر:": "阻止关闭月份的记录：",
    "ساعة تغيير التوقيت الصيفي: المدة غير مؤكدة، راجع الوقتين ثم اعتمد اليوم": "夏令时切换：时长无法确认。请核对两个时间后批准该日。",
    "مراجعة السجلات": "查看记录",
})

# Salary advance request form: print links on the advances screen.
EN.update({"طباعة النموذج فاضي": "Print blank form", "طباعة نموذج الطلب": "Print request form"})
ZH.update({"طباعة النموذج فاضي": "打印空白表", "طباعة نموذج الطلب": "打印申请表"})

# 3-way department comparison: system-record facts column (evidence only, no verdict)
EN.update({
    'سجل النظام': 'System record',
    'لا يوجد سجل نظام لهذا اليوم': 'No system record for this day',
    'دفتر الحركات': 'Day register',
})
ZH.update({
    'سجل النظام': '系统记录',
    'لا يوجد سجل نظام لهذا اليوم': '当天没有系统记录',
    'دفتر الحركات': '日台账',
})

# Department-file mismatch days listed for attendance review (G2)
EN.update({
    'أيام تُدرج في قائمة مراجعة الحضور': 'Days listed for attendance review',
    'سبب الإدراج': 'Reason listed',
    'حضور بلا بصمة مقروءة': 'Presence without a readable punch',
    'إجازة أو غياب مع بصمة في اليوم': 'Leave or absence with a same-day punch',
    'أيام المراجعة لا تُسجل في دفتر الحركات؛ تُدرج في قائمة مراجعة الحضور لتسويتها يدويًا.': 'Review days are not written to the day register; they are listed for attendance review to be settled manually.',
})
ZH.update({
    'أيام تُدرج في قائمة مراجعة الحضور': '列入考勤复核列表的日期',
    'سبب الإدراج': '列入原因',
    'حضور بلا بصمة مقروءة': '出勤但无可读打卡',
    'إجازة أو غياب مع بصمة في اليوم': '请假或缺勤当天有打卡',
    'أيام المراجعة لا تُسجل في دفتر الحركات؛ تُدرج في قائمة مراجعة الحضور لتسويتها يدويًا.': '复核日期不会写入日台账；将列入考勤复核列表，由人工处理。',
})

EN.update({'البصمات': 'Punches'})
ZH.update({'البصمات': '打卡记录'})

EN.update({'أذونات التأخير والانصراف': 'Late arrival and early leave permissions', 'إذن ربع الساعة للتأخير في الحضور مرة في الشهر. إذن الساعتين للحضور أو الانصراف مرة في الشهر. لا يجتمعان في يوم واحد.': 'The 15-minute permission covers a late arrival, once a month. The 2-hour permission covers a late arrival or an early leave, once a month. They cannot be used on the same day.', 'تأخير في الحضور': 'Late arrival', 'انصراف مبكر': 'Early leave', 'الإذن': 'Permission', 'ربع ساعة': '15 minutes', 'ساعتان': '2 hours', 'السبب (اختياري)': 'Reason (optional)', 'تسجيل الإذن': 'Record permission', 'إلغاء الإذن': 'Cancel permission', 'لا توجد أذونات في هذا الشهر.': 'No permissions this month.', 'لا يوجد يوم حضور معتمد لهذا الموظف في هذا التاريخ.': 'This employee has no approved attendance day on this date.', 'هذا الإجراء لمدير الموارد البشرية ومساعد المدير فقط.': 'Only the HR manager and the manager\'s assistant can do this.', 'إذن ربع الساعة للتأخير في الحضور فقط. إذن الساعتين للحضور أو الانصراف.': 'The 15-minute permission is for a late arrival only. The 2-hour permission is for arrival or departure.', 'شهر الرواتب لهذا اليوم معتمد أو مغلق. لا يمكن تغيير الأذونات.': 'The payroll month for this day is approved or closed. Permissions cannot be changed.', 'لا يوجد تأخير أو انصراف محتسب في هذا اليوم يحتاج إذنًا.': 'This day has no counted late arrival or early leave that needs a permission.', 'هذا الإذن مستخدم بالفعل في هذا الشهر.': 'This permission is already used this month.', 'لا يجمع إذن الساعتين وإذن ربع الساعة في يوم واحد.': 'The 2-hour and 15-minute permissions cannot be used on the same day.', 'الإذن غير موجود.': 'Permission not found.', 'بيانات الإذن غير مكتملة.': 'The permission details are incomplete.'})
ZH.update({'أذونات التأخير والانصراف': '迟到和早退许可', 'إذن ربع الساعة للتأخير في الحضور مرة في الشهر. إذن الساعتين للحضور أو الانصراف مرة في الشهر. لا يجتمعان في يوم واحد.': '15分钟许可用于迟到，每月一次。2小时许可用于迟到或早退，每月一次。两者不能在同一天使用。', 'تأخير في الحضور': '迟到', 'انصراف مبكر': '早退', 'الإذن': '许可', 'ربع ساعة': '15分钟', 'ساعتان': '2小时', 'السبب (اختياري)': '原因（可选）', 'تسجيل الإذن': '登记许可', 'إلغاء الإذن': '取消许可', 'لا توجد أذونات في هذا الشهر.': '本月没有许可。', 'لا يوجد يوم حضور معتمد لهذا الموظف في هذا التاريخ.': '该员工在此日期没有已确认的考勤日。', 'هذا الإجراء لمدير الموارد البشرية ومساعد المدير فقط.': '只有人事经理和经理助理可以执行此操作。', 'إذن ربع الساعة للتأخير في الحضور فقط. إذن الساعتين للحضور أو الانصراف.': '15分钟许可仅用于迟到。2小时许可用于迟到或早退。', 'شهر الرواتب لهذا اليوم معتمد أو مغلق. لا يمكن تغيير الأذونات.': '该日期的工资月份已批准或已关闭，无法更改许可。', 'لا يوجد تأخير أو انصراف محتسب في هذا اليوم يحتاج إذنًا.': '该日没有需要许可的计入迟到或早退。', 'هذا الإذن مستخدم بالفعل في هذا الشهر.': '本月已使用此许可。', 'لا يجمع إذن الساعتين وإذن ربع الساعة في يوم واحد.': '2小时许可和15分钟许可不能在同一天使用。', 'الإذن غير موجود.': '许可不存在。', 'بيانات الإذن غير مكتملة.': '许可信息不完整。'})

EN.update({'وزن أيام الغياب': 'Absence day weight', 'يخصم يوم الغياب يومًا واحدًا، ويمكن رفعه إلى يومين. أيام الغياب تأتي من ملفات البصمة والحضور فقط ولا تُضاف من هذه الشاشة.': 'An absence day deducts one day and can be raised to two. Absence days come only from the fingerprint and attendance files and are never added on this screen.', 'وزن الغياب': 'Absence weight', 'يوم واحد': 'One day', 'يومان': 'Two days', 'لا توجد أيام غياب مسجلة في هذا الشهر.': 'No absence days recorded this month.', 'هذا اليوم ليس يوم غياب مسجلًا من الحضور.': 'This day is not an absence day recorded from attendance.', 'شهر الرواتب لهذا اليوم معتمد أو مغلق. لا يمكن تغيير وزن الغياب.': 'The payroll month for this day is approved or closed. The absence weight cannot be changed.', 'وزن الغياب يوم واحد أو يومان فقط.': 'The absence weight is one or two days only.', 'بيانات وزن الغياب غير مكتملة.': 'The absence weight details are incomplete.'})
ZH.update({'وزن أيام الغياب': '缺勤日权重', 'يخصم يوم الغياب يومًا واحدًا، ويمكن رفعه إلى يومين. أيام الغياب تأتي من ملفات البصمة والحضور فقط ولا تُضاف من هذه الشاشة.': '缺勤日扣除一天，可提高到两天。缺勤日仅来自指纹和考勤文件，不能在此页面添加。', 'وزن الغياب': '缺勤权重', 'يوم واحد': '一天', 'يومان': '两天', 'لا توجد أيام غياب مسجلة في هذا الشهر.': '本月没有已登记的缺勤日。', 'هذا اليوم ليس يوم غياب مسجلًا من الحضور.': '该日不是考勤登记的缺勤日。', 'شهر الرواتب لهذا اليوم معتمد أو مغلق. لا يمكن تغيير وزن الغياب.': '该日期的工资月份已批准或已关闭，无法更改缺勤权重。', 'وزن الغياب يوم واحد أو يومان فقط.': '缺勤权重只能是一天或两天。', 'بيانات وزن الغياب غير مكتملة.': '缺勤权重信息不完整。'})

EN.update({'هذا الإذن مستخدم بالفعل في هذا الشهر أو لهذا اليوم إذن آخر.': 'This permission is already used this month, or another permission exists for this day.'})
ZH.update({'هذا الإذن مستخدم بالفعل في هذا الشهر أو لهذا اليوم إذن آخر.': '本月已使用此许可，或该日已有其他许可。'})

EN.update({'تم احتساب رصيد الإجازات لهذا الشهر. لا يمكن تغيير وزن الغياب.': 'Leave balances were already earned for this month. The absence weight cannot be changed.', 'شهر الإجازات مغلق. لا يمكن تغيير وزن الغياب.': 'The leave month is closed. The absence weight cannot be changed.'})
ZH.update({'تم احتساب رصيد الإجازات لهذا الشهر. لا يمكن تغيير وزن الغياب.': '本月休假余额已计算，无法更改缺勤权重。', 'شهر الإجازات مغلق. لا يمكن تغيير وزن الغياب.': '休假月份已关闭，无法更改缺勤权重。'})

EN.update({'بعد تسجيل الإذن أعد حساب مسير الراتب المسودة': 'After recording the permission, recalculate the draft payroll'})
ZH.update({'بعد تسجيل الإذن أعد حساب مسير الراتب المسودة': '登记许可后，请重新计算草稿工资表'})

EN.update({'إذن ربع الساعة للتأخير في الحضور فقط. استخدم إذن الساعتين للانصراف المبكر.': 'The 15-minute permission covers a late arrival only. Use the 2-hour permission for an early leave.', 'نوع الإذن غير صحيح.': 'The permission type is not valid.'})
ZH.update({'إذن ربع الساعة للتأخير في الحضور فقط. استخدم إذن الساعتين للانصراف المبكر.': '15分钟许可仅适用于迟到。早退请使用2小时许可。', 'نوع الإذن غير صحيح.': '许可类型无效。'})
EN.update({'إلغاء خصم التأخير والانصراف': 'Cancel a lateness or early-leave deduction', 'بعد إلغاء الخصم أعد حساب مسير الراتب المسودة. اليوم الملغى لا يُحتسب في عداد التسعة ولا في التنبيهات.': 'After cancelling a deduction, recalculate the draft payroll. A cancelled day counts toward nothing: not the monthly count of 9, and not the warnings.', 'السبب (مطلوب)': 'Reason (required)', 'إلغاء خصم هذا اليوم': "Cancel this day's deduction", 'إلغاء خصم الشهر كله': "Cancel the whole month's deduction", 'الشهر كله': 'The whole month', 'التراجع عن إلغاء الخصم': 'Undo the cancellation', 'لا توجد خصومات ملغاة في هذا الشهر.': 'No cancelled deductions this month.', 'سبب إلغاء الخصم مطلوب.': 'A reason for cancelling the deduction is required.', 'شهر الرواتب لهذا اليوم معتمد أو مغلق. لا يمكن إلغاء الخصم.': 'The payroll month for this day is approved or closed. The deduction cannot be cancelled.', 'شهر الرواتب معتمد أو مغلق. لا يمكن إلغاء الخصم.': 'The payroll month is approved or closed. The deduction cannot be cancelled.', 'شهر الرواتب معتمد أو مغلق. لا يمكن التراجع عن إلغاء الخصم.': 'The payroll month is approved or closed. The cancellation cannot be undone.', 'لا يوجد تأخير أو انصراف محتسب في هذا اليوم.': 'There is no counted late arrival or early leave on this day.', 'تم إلغاء الخصم لهذا اليوم أو الشهر من قبل.': 'The deduction for this day or month is already cancelled.', 'إلغاء الخصم غير موجود.': 'The cancellation was not found.'})
ZH.update({'إلغاء خصم التأخير والانصراف': '取消迟到和早退扣款', 'بعد إلغاء الخصم أعد حساب مسير الراتب المسودة. اليوم الملغى لا يُحتسب في عداد التسعة ولا في التنبيهات.': '取消扣款后请重新计算草稿工资表。已取消的日子不计入任何统计，也不计入每月9次的计数和提醒。', 'السبب (مطلوب)': '原因（必填）', 'إلغاء خصم هذا اليوم': '取消当天扣款', 'إلغاء خصم الشهر كله': '取消整月扣款', 'الشهر كله': '整月', 'التراجع عن إلغاء الخصم': '撤销取消', 'لا توجد خصومات ملغاة في هذا الشهر.': '本月没有已取消的扣款。', 'سبب إلغاء الخصم مطلوب.': '取消扣款必须填写原因。', 'شهر الرواتب لهذا اليوم معتمد أو مغلق. لا يمكن إلغاء الخصم.': '该日所在工资月已批准或关闭，无法取消扣款。', 'شهر الرواتب معتمد أو مغلق. لا يمكن إلغاء الخصم.': '工资月已批准或关闭，无法取消扣款。', 'شهر الرواتب معتمد أو مغلق. لا يمكن التراجع عن إلغاء الخصم.': '工资月已批准或关闭，无法撤销取消。', 'لا يوجد تأخير أو انصراف محتسب في هذا اليوم.': '当天没有计入的迟到或早退。', 'تم إلغاء الخصم لهذا اليوم أو الشهر من قبل.': '该日或该月的扣款已取消。', 'إلغاء الخصم غير موجود.': '未找到该取消记录。'})
EN.update({'رصيد الإجازة السنوية': 'Annual leave balance', 'يوم، مسجل ولم يرحل بعد': 'day(s), registered and not yet posted', 'أيام، الرصيد بعد هذا اليوم': 'day(s), balance after this day'})
ZH.update({'رصيد الإجازة السنوية': '年假余额', 'يوم، مسجل ولم يرحل بعد': '天，已登记尚未过账', 'أيام، الرصيد بعد هذا اليوم': '天，扣减当天后的余额'})

EN.update({'سُجِّلت بواسطة': 'recorded by'})
ZH.update({'سُجِّلت بواسطة': '登记人'})

EN.update({'الحضور من الإكسل فقط': 'Attendance from Excel only', 'الموظف المحدد هنا لا تُستخدم بصمته. حضوره وغيابه يعتمدهما مدير الموارد البشرية من ملف القسم فقط، ولا يُخصم عليه تأخير أو انصراف مبكر. اليوم الذي لا يوجد له سطر في الملف يذهب للمراجعة.': 'The fingerprint of an employee set here is not used. The HR manager approves presence and absence from the department file only, and no late arrival or early leave is deducted. A day with no line in the file goes to review.', 'بعد أي تغيير أعد حساب مسير الراتب المسودة': 'After any change, recalculate the draft payroll run', 'تحديد الموظف': 'Set employee', 'الموظفون المحددون': 'Employees set', 'حددها': 'Set by', 'إلغاء التحديد': 'Clear setting', 'لا يوجد موظفون محددون.': 'No employees are set.', 'هذا الموظف محدد بالفعل للحضور من الإكسل فقط.': 'This employee is already set to attendance from Excel only.', 'هذا الموظف غير محدد للحضور من الإكسل فقط.': 'This employee is not set to attendance from Excel only.', 'بيانات غير مكتملة.': 'The details are incomplete.'})
ZH.update({'الحضور من الإكسل فقط': '仅按Excel考勤', 'الموظف المحدد هنا لا تُستخدم بصمته. حضوره وغيابه يعتمدهما مدير الموارد البشرية من ملف القسم فقط، ولا يُخصم عليه تأخير أو انصراف مبكر. اليوم الذي لا يوجد له سطر في الملف يذهب للمراجعة.': '此处设置的员工不使用指纹。其出勤和缺勤仅由人事经理根据部门文件确认，不扣迟到或早退。文件中没有记录的日期将转入审核。', 'بعد أي تغيير أعد حساب مسير الراتب المسودة': '任何更改后，请重新计算工资表草稿', 'تحديد الموظف': '设置员工', 'الموظفون المحددون': '已设置的员工', 'حددها': '设置人', 'إلغاء التحديد': '取消设置', 'لا يوجد موظفون محددون.': '没有已设置的员工。', 'هذا الموظف محدد بالفعل للحضور من الإكسل فقط.': '该员工已设置为仅按Excel考勤。', 'هذا الموظف غير محدد للحضور من الإكسل فقط.': '该员工未设置为仅按Excel考勤。', 'بيانات غير مكتملة.': '信息不完整。'})

EN.update({'اكتب بالعربية. يظهر اقتراح للإنجليزية والصينية، راجعه أو عدّله ثم احفظ.': 'Type in Arabic. A suggestion appears for English and Chinese. Review or edit it, then save.'})
ZH.update({'اكتب بالعربية. يظهر اقتراح للإنجليزية والصينية، راجعه أو عدّله ثم احفظ.': '请用阿拉伯语输入。系统会给出英文和中文建议，请检查或修改后再保存。'})

EN.update({'تعذر حفظ الاختيار الآن، حاول مرة أخرى.': 'Could not save the selection right now. Please try again.'})
ZH.update({'تعذر حفظ الاختيار الآن، حاول مرة أخرى.': '暂时无法保存方案，请重试。'})

EN.update({'اعتماد الخصم':'Approve deduction','إلغاء الخصم':'Cancel deduction','اعتماد الخصومات وإلغاؤها':'Approve or cancel deductions','دقيقة تأخير':'min late','يوم غياب':'absence day','المصدر':'Source','سبب الإلغاء (مطلوب)':'Reason for cancelling (required)','الخصم المعتمد يُحتسب كما هو، والملغى يصبح صفرًا ويبقى ظاهرًا في الكشف مع سببه في سجل التدقيق.':'An approved deduction is counted as it stands; a cancelled one becomes zero and stays visible on the payslip with its reason in the audit log.'})
ZH.update({'اعتماد الخصم':'批准扣款','إلغاء الخصم':'取消扣款','اعتماد الخصومات وإلغاؤها':'批准或取消扣款','دقيقة تأخير':'迟到分钟','يوم غياب':'缺勤天数','المصدر':'来源','سبب الإلغاء (مطلوب)':'取消原因（必填）','الخصم المعتمد يُحتسب كما هو، والملغى يصبح صفرًا ويبقى ظاهرًا في الكشف مع سببه في سجل التدقيق.':'已批准的扣款按原数计入；已取消的扣款变为零，仍显示在工资表上，原因保存在审计日志中。'})

# Batch 1 of the language sweep: attendance-import reasons and route refusals
# that reached the English and Chinese pages in Arabic.
EN.update({
    "رقم أو اسم الموظف غير معروف": "Employee number or name not recognised",
    "تاريخ مفقود أو غير صالح": "Date missing or invalid",
    "وقت بصمة غير صالح": "Invalid punch time",
    "بصمة مكررة تم استبعادها": "Duplicate punch excluded",
    "عدد أعمدة أحد الصفوف لا يطابق عدد أعمدة العناوين. صحّح الصف أو نزّل الملف من النظام من جديد.": "One row has a different number of columns than the heading row. Correct the row, or export the file from the system again.",
    "تاريخ مكرر": "Duplicate date",
    "أعمدة الأيام لا تغطي كل أيام الفترة المطلوبة. تأكد إن الملف فيه عمود لكل يوم في الشهر، أو نزّله من الجهاز من جديد.": "The day columns do not cover every day of the required period. Check that the file has a column for each day of the month, or export it from the device again.",
    "صيغة الملف غير مدعومة. استخدم CSV أو XLS أو XLSX.": "This file type is not supported. Use CSV, XLS or XLSX.",
    "تعذر قراءة ترميز ملف CSV. احفظه بترميز UTF-8 أو UTF-8 مع BOM أو Windows-1256.": "The CSV file encoding could not be read. Save it as UTF-8, UTF-8 with BOM or Windows-1256.",
    "تعذر تحديد الفاصل بين أعمدة CSV. احفظ الملف كـCSV مفصول بفاصلة أو فاصلة منقوطة، ثم ارفعه من جديد.": "The separator between the CSV columns could not be detected. Save the file as CSV separated by a comma or a semicolon, then upload it again.",
    "ملف CSV غير سليم: فيه علامات اقتباس غير مكتملة أو صفوف غير متسقة. صحّحه في Excel أو نزّله من النظام من جديد.": "The CSV file is malformed: it has unclosed quotation marks or inconsistent rows. Fix it in Excel, or export it from the system again.",
    "لم يُقرأ من الملف أي صف حضور: إما أن صف العناوين غير مفهوم (التاريخ والكود أو الاسم وأوقات الدخول والخروج)، أو لا توجد صفوف بيانات بعده. صحّح الملف أو نزّله من الجهاز من جديد.": "No attendance row could be read from the file: either the heading row is not understood (date, code or name, and clock-in and clock-out times), or there are no data rows after it. Correct the file, or export it from the device again.",
    "لم يُقرأ من الملف أي حدث حضور بتاريخ صالح. تأكد إن عمود التاريخ موجود وتواريخه صحيحة، ثم نزّل الملف من الجهاز من جديد.": "No attendance event with a valid date could be read from the file. Check that the date column exists and its dates are valid, then export the file from the device again.",
    "مسير الرواتب غير موجود.": "Payroll run not found.",
    "الكشف يُطبع بعد إرسال إشعار الجاهزية إلى المالية.": "The register is printed after the readiness notice is sent to finance.",
    "التقارير ثنائية اللغة غير متاحة لتقارير الرواتب والتقرير الشامل. اختر لغة واحدة.": "Bilingual reports are not available for payroll reports or the comprehensive report. Choose one language.",
    "طلب السلفة غير موجود.": "Advance request not found.",
    "تعذر عرض تفسير الرصيد. راجع المصدر الحالي والفترة والجلسة.": "Could not show the balance explanation. Check the current source, the period and the session.",
    "تعذر عرض المعاينة. راجع مرجع المسودة والقسم والشهر وصلاحية الجلسة. قد تتجاوز المصادر حد المعاينة المحلية.": "Could not show the preview. Check the draft reference, department, month and session. The sources may exceed the local preview limit.",
    "تعذر عرض معاينة أساس الأجر المحفوظ.": "Could not show the stored pay basis preview.",
    "تم اعتماد جدول يوم {date} بنجاح.": "Attendance for {date} was approved.",
})
ZH.update({
    "رقم أو اسم الموظف غير معروف": "员工编号或姓名未知",
    "تاريخ مفقود أو غير صالح": "日期缺失或无效",
    "وقت بصمة غير صالح": "打卡时间无效",
    "بصمة مكررة تم استبعادها": "重复打卡已排除",
    "عدد أعمدة أحد الصفوف لا يطابق عدد أعمدة العناوين. صحّح الصف أو نزّل الملف من النظام من جديد.": "有一行的列数与表头行不一致。请修正该行，或从系统重新导出文件。",
    "تاريخ مكرر": "重复日期",
    "أعمدة الأيام لا تغطي كل أيام الفترة المطلوبة. تأكد إن الملف فيه عمود لكل يوم في الشهر، أو نزّله من الجهاز من جديد.": "日期列未覆盖所需期间的每一天。请确认文件中有该月每一天的一列，或从设备重新导出。",
    "صيغة الملف غير مدعومة. استخدم CSV أو XLS أو XLSX.": "不支持该文件格式。请使用 CSV、XLS 或 XLSX。",
    "تعذر قراءة ترميز ملف CSV. احفظه بترميز UTF-8 أو UTF-8 مع BOM أو Windows-1256.": "无法读取 CSV 文件的编码。请另存为 UTF-8、带 BOM 的 UTF-8 或 Windows-1256。",
    "تعذر تحديد الفاصل بين أعمدة CSV. احفظ الملف كـCSV مفصول بفاصلة أو فاصلة منقوطة، ثم ارفعه من جديد.": "无法识别CSV各列之间的分隔符。请将文件保存为以逗号或分号分隔的CSV，然后重新上传。",
    "ملف CSV غير سليم: فيه علامات اقتباس غير مكتملة أو صفوف غير متسقة. صحّحه في Excel أو نزّله من النظام من جديد.": "CSV文件格式不正确：存在未闭合的引号或不一致的行。请在Excel中修正，或从系统重新导出。",
    "لم يُقرأ من الملف أي صف حضور: إما أن صف العناوين غير مفهوم (التاريخ والكود أو الاسم وأوقات الدخول والخروج)، أو لا توجد صفوف بيانات بعده. صحّح الملف أو نزّله من الجهاز من جديد.": "文件中没有读到任何考勤行：要么表头行无法识别（日期、编号或姓名以及上下班时间），要么表头之后没有数据行。请修正文件，或从设备重新导出。",
    "لم يُقرأ من الملف أي حدث حضور بتاريخ صالح. تأكد إن عمود التاريخ موجود وتواريخه صحيحة، ثم نزّل الملف من الجهاز من جديد.": "文件中没有读到任何带有效日期的考勤记录。请确认日期列存在且日期正确，然后从设备重新导出文件。",
    "مسير الرواتب غير موجود.": "工资表不存在。",
    "الكشف يُطبع بعد إرسال إشعار الجاهزية إلى المالية.": "发送财务就绪通知后方可打印总表。",
    "التقارير ثنائية اللغة غير متاحة لتقارير الرواتب والتقرير الشامل. اختر لغة واحدة.": "工资报告和综合报告不支持双语。请选择一种语言。",
    "طلب السلفة غير موجود.": "预支申请不存在。",
    "تعذر عرض تفسير الرصيد. راجع المصدر الحالي والفترة والجلسة.": "无法显示余额说明。请检查当前来源、期间和会话。",
    "تعذر عرض المعاينة. راجع مرجع المسودة والقسم والشهر وصلاحية الجلسة. قد تتجاوز المصادر حد المعاينة المحلية.": "无法显示预览。请检查草稿编号、部门、月份和会话。数据来源可能超出本地预览上限。",
    "تعذر عرض معاينة أساس الأجر المحفوظ.": "无法显示已保存的工资基数预览。",
    "تم اعتماد جدول يوم {date} بنجاح.": "{date} 的考勤表已批准。",
})

# Batch 2: the refund path states that absence days are whole days.
EN.update({"الأيام كاملة فقط.": "Whole days only."})
ZH.update({"الأيام كاملة فقط.": "仅限整天。"})

# Batch 4: the approved Arabic forms — الراتب, قسيمة الراتب, ج.م.
EN.update({
    "هل استلم الموظف الراتب؟": "Did the employee receive the salary?",
    "يُصرف مع راتب الشهر الحالي، والمبلغ النهائي هو ما خصمه مسير ذلك الشهر فعلًا.": "Paid with the current month's salary; the final amount is what that month's payroll actually deducted.",
    "سيُسجَّل في الشهر الحالي بعبارة «بأثر رجعي عن» الشهر المختار، ويُصرف أو يُخصم مع راتب الشهر الحالي.": "It is recorded in the current month with the label \"retroactive for\" the chosen month, and paid or deducted with the current month's salary.",
    "المبلغ المقترح (ج.م)": "Suggested amount (EGP)",
    "المبلغ المرتجع (ج.م)": "Refunded amount (EGP)",
    "المبلغ (ج.م)": "Amount (EGP)",
    "لن تغيّر هذه الخطوة الأرصدة أو سجل الأيام أو الراتب. الترحيل المحاسبي مسار مستقل لم يُفعّل بعد.": "This step does not change balances, day registers or pay. Actual posting is a separate workflow that is not enabled.",
    "هذه الصفحة لا تغيّر أي رصيد قبل الاعتماد. لا تُفتح الأشهر المقفولة ولا تُعدَّل الرواتب. الأيام الأسبوعية والرسمية لا تتأثر بالفئة.": "This page changes no balance before approval. Closed months are not reopened and salaries are not changed. Weekly rest and official holiday days do not depend on the tier.",
    "المبلغ المُراجَع (ج.م)": "Reviewed amount (EGP)",
    "الراتب الأساسي (ج.م)": "Basic Salary (EGP)",
    "قسيمة الراتب غير موجودة.": "Payslip not found."
})
ZH.update({
    "هل استلم الموظف الراتب؟": "员工是否已领取工资？",
    "يُصرف مع راتب الشهر الحالي، والمبلغ النهائي هو ما خصمه مسير ذلك الشهر فعلًا.": "随当月工资发放；最终金额以该月工资表实际扣减的金额为准。",
    "سيُسجَّل في الشهر الحالي بعبارة «بأثر رجعي عن» الشهر المختار، ويُصرف أو يُخصم مع راتب الشهر الحالي.": "将记入当前月份，并标注“追溯”所选月份，随当月工资发放或扣除。",
    "المبلغ المقترح (ج.م)": "建议金额（埃及镑）",
    "المبلغ المرتجع (ج.م)": "退款金额（埃及镑）",
    "المبلغ (ج.م)": "金额（埃及镑）",
    "لن تغيّر هذه الخطوة الأرصدة أو سجل الأيام أو الراتب. الترحيل المحاسبي مسار مستقل لم يُفعّل بعد.": "此步骤不会更改余额、日期登记或工资。实际过账是独立流程，目前尚未启用。",
    "هذه الصفحة لا تغيّر أي رصيد قبل الاعتماد. لا تُفتح الأشهر المقفولة ولا تُعدَّل الرواتب. الأيام الأسبوعية والرسمية لا تتأثر بالفئة.": "批准前本页不会更改任何余额。不会重新开启已关账月份，也不会修改工资。每周休息日和法定假日不受档次影响。",
    "المبلغ المُراجَع (ج.م)": "已审核金额（埃及镑）",
    "الراتب الأساسي (ج.م)": "基本工资（埃及镑）",
    "قسيمة الراتب غير موجودة.": "工资条不存在。"
})
EN.update({"قسيمة الراتب | M.Y. Business Hotel": "Payslip | M.Y. Business Hotel"})
ZH.update({"قسيمة الراتب | M.Y. Business Hotel": "工资条 | M.Y. Business Hotel"})

# The export page warns before a full-year workbook.
EN.update({"الفترة المختارة تغطي سنة كاملة تقريبًا، والتصدير يستغرق وقتًا أطول بكثير. صدّر سنة كاملة فقط إذا كنت تحتاجها فعلًا.": "The selected range covers almost a full year, and the export takes much longer. Export a full year only if you really need it."})
ZH.update({"الفترة المختارة تغطي سنة كاملة تقريبًا، والتصدير يستغرق وقتًا أطول بكثير. صدّر سنة كاملة فقط إذا كنت تحتاجها فعلًا.": "所选范围接近整年，导出会慢得多。请仅在确实需要时导出整年。"})


# Third-review batch (item 12): split department-file and payroll-create reasons.
EN.update({
'تعذر تجهيز ملف القسم للتنزيل. تحقق من المصادر المختارة وتواريخ التقييم وسنوات التأمين ثم أعد المحاولة.': 'Could not prepare the department workbook for download. Check the selected sources, evaluation dates and insurance years, then try again.',
'تعذر مراجعة ملف القسم المعاد. تحقق من مرجع التصدير ومن أن الملف هو نفسه الذي نزّلته دون تعديل ثم أعد المحاولة.': 'Could not review the returned department workbook. Check the export reference and that the file is the one you downloaded, unchanged, then try again.',
'تعذرت مقارنة الملفين. تحقق من مرجع التصدير ومن ملف القسم وملف البصمة ثم أعد المحاولة.': 'Could not compare the two files. Check the export reference, the department workbook and the fingerprint file, then try again.',
'تعذر اعتماد الأيام من ملف القسم. أعد فتح المراجعة وحاول مرة أخرى.': 'Could not approve the days from the department workbook. Reopen the review and try again.',
'تعذر حفظ قرار اليوم. تحقق من الرمز والسبب ثم أعد المحاولة.': 'Could not save the decision for the day. Check the code and the reason, then try again.',
'لا يمكن إنشاء مسير الرواتب قبل اعتماد الحضور للشهر نفسه.': 'The payroll run cannot be created until attendance for the same month is approved.',
'يوجد مسير رواتب لهذا الشهر بالفعل، ولا يجوز تكرار مسير الشهر.': 'A payroll run already exists for this month, and the month cannot have duplicate runs.',
'يوجد مسير رواتب لشهر سابق لم يُغلق بعد. أغلقه قبل إنشاء مسير شهر لاحق.': "A payroll run for an earlier month is still open. Close it before creating a later month's run.",
})
ZH.update({
'تعذر تجهيز ملف القسم للتنزيل. تحقق من المصادر المختارة وتواريخ التقييم وسنوات التأمين ثم أعد المحاولة.': '无法准备可下载的部门工作簿。请检查所选来源、评估日期和保险年限后重试。',
'تعذر مراجعة ملف القسم المعاد. تحقق من مرجع التصدير ومن أن الملف هو نفسه الذي نزّلته دون تعديل ثم أعد المحاولة.': '无法审核返回的部门工作簿。请检查导出编号，并确认文件就是您下载的未修改文件，然后重试。',
'تعذرت مقارنة الملفين. تحقق من مرجع التصدير ومن ملف القسم وملف البصمة ثم أعد المحاولة.': '无法比较这两个文件。请检查导出编号、部门工作簿和指纹文件后重试。',
'تعذر اعتماد الأيام من ملف القسم. أعد فتح المراجعة وحاول مرة أخرى.': '无法根据部门工作簿批准这些日期。请重新打开审核后重试。',
'تعذر حفظ قرار اليوم. تحقق من الرمز والسبب ثم أعد المحاولة.': '无法保存当天的决定。请检查代码和原因后重试。',
'لا يمكن إنشاء مسير الرواتب قبل اعتماد الحضور للشهر نفسه.': '当月考勤批准之前，不能创建工资批次。',
'يوجد مسير رواتب لهذا الشهر بالفعل، ولا يجوز تكرار مسير الشهر.': '本月已有工资批次，同一个月不能重复创建。',
'يوجد مسير رواتب لشهر سابق لم يُغلق بعد. أغلقه قبل إنشاء مسير شهر لاحق.': '有更早月份的工资批次尚未关闭。请先关闭它，再创建之后月份的批次。',
})

# Overtime divisor rule (Mo, 5 Dec 2026): 8 hours for everyone, 9 for the departments HR names.
EN.update({'قسمة الإضافي 8 ساعات للكل و9 للأقسام المحددة في الإعدادات، للسعر فقط وليست جدول ورديات.': 'The overtime divisor is 8 hours for everyone and 9 for the departments selected in the settings. Rate only, not a shift schedule.', 'مكافأة الأداء قيمة محفوظة قد تكون صفرًا افتراضيًا؛ ليست تقييمًا معتمدًا. قسمة الإضافي 8 ساعات للكل و9 للأقسام المحددة في الإعدادات، للسعر فقط وليست جدول ورديات.': 'Performance is a saved amount that may default to zero, not an approved evaluation. The overtime divisor is 8 hours for everyone and 9 for the departments selected in the settings. Rate only, not a shift schedule.', 'الساعات تدخل يدويًا وتقارن بحضور نفس اليوم. قسمة الإضافي 8 ساعات للكل و9 للأقسام المحددة في الإعدادات، للسعر فقط وليست جدول ورديات. الأساسي المحفوظ': 'Enter hours manually and compare with the same day attendance. The overtime divisor is 8 hours for everyone and 9 for the departments selected in the settings. Rate only, not a shift schedule. Stored basic salary', 'مقسوم ساعات سعر الإضافي، من إعداد نسب السلف': 'Hourly-rate divisor, set on the advance policy screen', 'الأقسام اللي بتتحسب على ٩ ساعات': 'Departments calculated at 9 hours', 'قسمة الإضافي ٨ ساعات للكل، و٩ ساعات للأقسام المحددة هنا فقط. باقي الأقسام على ٨ ساعات.': 'The overtime divisor is 8 hours for everyone and 9 hours only for the departments selected here. Every other department stays at 8 hours.', 'لم يُحفظ اختيار بعد، فالأقسام اللي اسمها فيه «صيانة» أو Maintenance بتتحسب على ٩ ساعات تلقائيًا.': 'No selection is saved yet, so a department whose name holds "Maintenance" is counted at 9 hours automatically.', 'الاختيار محفوظ من الشاشة دي.': 'The selection is saved from this screen.', 'تم حفظ الأقسام.': 'The departments were saved.', 'تعذر حفظ الأقسام. راجع الاختيار والسبب أو افتح الصفحة من جديد. لم يُحفظ أي تغيير.': 'The departments were not saved. Check the selection and the reason, or open the page again. Nothing was saved.', 'حفظ أقسام ٩ ساعات': 'Save the 9-hour departments'})
ZH.update({'قسمة الإضافي 8 ساعات للكل و9 للأقسام المحددة في الإعدادات، للسعر فقط وليست جدول ورديات.': '加班除数对所有人按8小时，仅对设置中选定的部门按9小时。仅为费率，不是排班表。', 'مكافأة الأداء قيمة محفوظة قد تكون صفرًا افتراضيًا؛ ليست تقييمًا معتمدًا. قسمة الإضافي 8 ساعات للكل و9 للأقسام المحددة في الإعدادات، للسعر فقط وليست جدول ورديات.': '绩效为已保存金额，可能默认为零，并非已批准评估。加班除数对所有人按8小时，仅对设置中选定的部门按9小时。仅为费率，不是排班表。', 'الساعات تدخل يدويًا وتقارن بحضور نفس اليوم. قسمة الإضافي 8 ساعات للكل و9 للأقسام المحددة في الإعدادات، للسعر فقط وليست جدول ورديات. الأساسي المحفوظ': '手动输入时数并与当天考勤比较。加班除数对所有人按8小时，仅对设置中选定的部门按9小时。仅为费率，不是排班表。已保存的基本工资', 'مقسوم ساعات سعر الإضافي، من إعداد نسب السلف': '小时费率除数，在预支比例设置中指定', 'الأقسام اللي بتتحسب على ٩ ساعات': '按9小时计算的部门', 'قسمة الإضافي ٨ ساعات للكل، و٩ ساعات للأقسام المحددة هنا فقط. باقي الأقسام على ٨ ساعات.': '加班除数对所有人按8小时，仅对在此选定的部门按9小时。其他部门按8小时。', 'لم يُحفظ اختيار بعد، فالأقسام اللي اسمها فيه «صيانة» أو Maintenance بتتحسب على ٩ ساعات تلقائيًا.': '尚未保存选择，因此名称含 Maintenance 的部门自动按9小时计算。', 'الاختيار محفوظ من الشاشة دي.': '选择已从本页面保存。', 'تم حفظ الأقسام.': '已保存部门。', 'تعذر حفظ الأقسام. راجع الاختيار والسبب أو افتح الصفحة من جديد. لم يُحفظ أي تغيير.': '未能保存部门。请检查选择和原因，或重新打开页面。未保存任何更改。', 'حفظ أقسام ٩ ساعات': '保存9小时部门'})


# Batch 45 item 3: a form whose session ended goes to the login page and says what happened.
EN.update({'انتهت جلستك قبل حفظ ما كتبته، ولم تُحفظ البيانات المدخلة. سجّل الدخول من جديد وأعد إدخالها.': 'Your session ended before your work was saved, so what you typed was not kept. Sign in again and re-enter it.'})
ZH.update({'انتهت جلستك قبل حفظ ما كتبته، ولم تُحفظ البيانات المدخلة. سجّل الدخول من جديد وأعد إدخالها.': '会话在保存前已结束，您填写的内容未保存。请重新登录后再次填写。'})


# Batch 45 item 49: a restore refuses another installation's backup, or one a newer program wrote.
EN.update({'هذه النسخة الاحتياطية من تثبيت آخر للبرنامج ولا يمكن استرجاعها هنا. استرجع نسخة أنشأها هذا التثبيت.': 'This backup belongs to a different installation of the program and cannot be restored here. Restore a backup this installation created.', 'هذه النسخة الاحتياطية أُنشئت بإصدار أحدث من البرنامج. حدّث البرنامج ثم أعد المحاولة.': 'This backup was made by a newer version of the program. Update the program, then try again.'})
ZH.update({'هذه النسخة الاحتياطية من تثبيت آخر للبرنامج ولا يمكن استرجاعها هنا. استرجع نسخة أنشأها هذا التثبيت.': '此备份属于该程序的另一个安装，无法在此恢复。请恢复本安装创建的备份。', 'هذه النسخة الاحتياطية أُنشئت بإصدار أحدث من البرنامج. حدّث البرنامج ثم أعد المحاولة.': '此备份由更新版本的程序创建。请先更新程序，然后重试。'})


# Department export refusal and the staff-action field sentences (6 Dec 2026 16:36-16:42).
# Mo approved these seventeen sentences exactly as written (reply "موافق" at 6:46 PM to the numbered list
#); the wording is his, unchanged, and every sentence carries all three languages.
EN.update({
    'تعذر تجهيز ملف القسم: دليل فئة الإجازة غير محسوم لبعض الموظفين. أدخل سنوات التأمينات وتاريخ الميلاد في شاشة سنوات التأمينات ثم أعد المحاولة.': 'The department file could not be prepared: the leave-tier evidence is unresolved for some employees. Enter the insurance years and the birth date on the insurance years screen, then try again.',
    'الموظفون غير المحسومين': 'Employees whose tier is unresolved',
    'ينقصه تاريخ الميلاد (العمر).': 'the birth date (age) is missing.',
    'ينقصه سنوات التأمينات.': 'the insurance years are missing.',
    'موظفون آخرون غير محسومين.': 'more employees are unresolved.',
    'تعذر تسجيل الإجراء: النوع غير صحيح.': 'The action was not recorded: the type is not valid.',
    'تعذر تسجيل الإجراء: التصنيف لا يطابق النوع.': 'The action was not recorded: the category does not match the type.',
    'تعذر تسجيل الإجراء: العنوان والسبب مطلوبان.': 'The action was not recorded: the title and the reason are required.',
    'تعذر تسجيل الإجراء: الموظف غير نشط.': 'The action was not recorded: the employee is not active.',
    'تعذر تسجيل الإجراء: المبلغ مطلوب لهذا التصنيف ويجب أن يكون أكبر من صفر.': 'The action was not recorded: this category needs an amount, and the amount must be greater than zero.',
    'تعذر تسجيل الإجراء: شهر الرواتب مطلوب ويُدخل بأول يوم في الشهر.': 'The action was not recorded: the payroll month is required and must be the first day of the month.',
    'تعذر تسجيل الإجراء: التصنيف المالي يحتاج مبلغًا وشهر رواتب.': 'The action was not recorded: a financial category needs an amount and a payroll month.',
})
ZH.update({
    'تعذر تجهيز ملف القسم: دليل فئة الإجازة غير محسوم لبعض الموظفين. أدخل سنوات التأمينات وتاريخ الميلاد في شاشة سنوات التأمينات ثم أعد المحاولة.': '无法准备部门文件：部分员工的假期档次依据未确定。请在保险年限页面输入保险年限和出生日期，然后重试。',
    'الموظفون غير المحسومين': '档次未确定的员工',
    'ينقصه تاريخ الميلاد (العمر).': '缺少出生日期（年龄）。',
    'ينقصه سنوات التأمينات.': '缺少保险年限。',
    'موظفون آخرون غير محسومين.': '名员工仍未确定。',
    'تعذر تسجيل الإجراء: النوع غير صحيح.': '未记录该措施：类型无效。',
    'تعذر تسجيل الإجراء: التصنيف لا يطابق النوع.': '未记录该措施：分类与类型不匹配。',
    'تعذر تسجيل الإجراء: العنوان والسبب مطلوبان.': '未记录该措施：需要标题和原因。',
    'تعذر تسجيل الإجراء: الموظف غير نشط.': '未记录该措施：员工不是在职状态。',
    'تعذر تسجيل الإجراء: المبلغ مطلوب لهذا التصنيف ويجب أن يكون أكبر من صفر.': '未记录该措施：该分类需要金额，且金额必须大于零。',
    'تعذر تسجيل الإجراء: شهر الرواتب مطلوب ويُدخل بأول يوم في الشهر.': '未记录该措施：需要薪资月份，且必须是该月第一天。',
    'تعذر تسجيل الإجراء: التصنيف المالي يحتاج مبلغًا وشهر رواتب.': '未记录该措施：财务分类需要金额和薪资月份。',
})

# The other two department-export refusals (6 Dec 2026 16:50): the same shape as the tier refusal.
# Part of the seventeen sentences Mo approved at 6:46 PM, unchanged.
EN.update({
    'تعذر تجهيز ملف القسم: لا يوجد سجل خدمة لبعض الموظفين. راجع بيانات الخدمة في ملف الموظف ثم أعد المحاولة.': 'The department file could not be prepared: some employees have no service record. Check the service data on the employee file, then try again.',
    'ينقصه سجل خدمة.': 'the service record is missing.',
    'تعذر تجهيز ملف القسم: يوم عمل بلا سجل إجازة لبعض الموظفين. أكمل استيراد الحضور وملف القسم لهذا الشهر ثم أعد المحاولة.': 'The department file could not be prepared: an employed day has no leave register entry for some employees. Finish the attendance import and the department file for this month, then try again.',
    'ينقصه سجل إجازة ليوم عمل.': 'the leave register entry for an employed day is missing.',
    'استيراد الحضور': 'Attendance import',
})
ZH.update({
    'تعذر تجهيز ملف القسم: لا يوجد سجل خدمة لبعض الموظفين. راجع بيانات الخدمة في ملف الموظف ثم أعد المحاولة.': '无法准备部门文件：部分员工没有任职记录。请在员工档案中检查任职数据，然后重试。',
    'ينقصه سجل خدمة.': '缺少任职记录。',
    'تعذر تجهيز ملف القسم: يوم عمل بلا سجل إجازة لبعض الموظفين. أكمل استيراد الحضور وملف القسم لهذا الشهر ثم أعد المحاولة.': '无法准备部门文件：部分员工的工作日没有假期登记。请先完成本月的考勤导入和部门文件，然后重试。',
    'ينقصه سجل إجازة ليوم عمل.': '缺少工作日假期登记。',
    'استيراد الحضور': '考勤导入',
})

# Mo, 6 Dec 2026 (option 3 of three): payroll needs whole months; the report refuses a partial month and
# names the months that have to be whole. Mo approved both sentences exactly as written (reply "تمام" at
# 7:12 PM); the wording is his, unchanged.
EN.update({
    'تعذر إنشاء تقرير الرواتب: الشهر يجب أن يكون كاملًا. عدّل الفترة إلى شهور كاملة.': 'The payroll report was not created: a month has to be whole. Change the period to whole months.',
    'الأشهر التي يجب أن تكون كاملة:': 'Months that must be whole:',
})
ZH.update({
    'تعذر إنشاء تقرير الرواتب: الشهر يجب أن يكون كاملًا. عدّل الفترة إلى شهور كاملة.': '无法生成薪资报告：月份必须是完整月份。请将期间改为完整月份。',
    'الأشهر التي يجب أن تكون كاملة:': '必须是完整月份：',
})

# 7 Dec 2026 (batch 47): the approved generic refusal as a sentence (the catalog carried the colon form), and
# the monthly file's current attendance footnote, whose older blue/red-strip phrasing was the only one translated.
EN.update({
    'تعذر إكمال العملية.': 'The operation could not be completed.',
    'الحضور: أيام بسجلات حضور معتمدة · الغياب: أيام غياب محتسبة في مسيرات رواتب معتمدة.':
        'Attendance: days with approved attendance records · Absence: absence days charged in approved payroll runs.',
})
ZH.update({
    'تعذر إكمال العملية.': '无法完成该操作。',
    'الحضور: أيام بسجلات حضور معتمدة · الغياب: أيام غياب محتسبة في مسيرات رواتب معتمدة.':
        '出勤：有已批准考勤记录的天数 · 缺勤：在已批准工资表中计扣的缺勤天数。',
})

# The backup track on the machine's own disk: the default folder, the free-space figures and warning, the export that
# carries the key file with the archive, and a cleanup the user confirms. Nothing here deletes a backup by itself
# (Mo, 7 Dec 2026; Instinct 2:50 PM on the same day took automatic deletion out).
EN.update({
    "تعذر حفظ المسار. اختر مجلدًا موجودًا أو قابلًا للإنشاء ويكون قابلًا للكتابة.":
        "Could not save the path. Choose a folder that exists or can be created, and that is writable.",
    "تحذير:": "Warning:",
    "مجلد C:\\HotelHR\\backups غير قابل للكتابة، فالنسخ تُحفظ الآن في مجلد بيانات المستخدم. راجع صلاحيات C:\\HotelHR أو اضبط مجلد النسخ يدويًا.":
        "C:\\HotelHR\\backups cannot be written, so backups are being saved in the user's local data folder. Check the permissions on C:\\HotelHR, or set the backup folder yourself.",
    "مجلد بيانات قاعدة البيانات (PostgreSQL) ليس داخل C:\\HotelHR. البرنامج يعمل عادي، لكن صلاحيات ويندوز اللي بتحمي المجلد مش شاملة قاعدة البيانات.":
        "The PostgreSQL data directory is not inside C:\\HotelHR. The program runs normally, but the Windows permissions that protect that folder do not cover the database.",
    "فشل إنشاء النسخة الاحتياطية. راجع سجل المحاولات وتأكد من توفر مساحة كافية على الوجهة ومن أدوات PostgreSQL.":
        "The backup failed. Check the attempt log, the free space on the target and the PostgreSQL tools.",
    "عيّن كلمة سر لحماية النسخ على قرص الجهاز.":
        "Set a passphrase to protect the backups on this machine's disk.",
    "تعذر التصدير: اكتب مسار مجلد موجود وقابل للكتابة، مثل E:\\ أو D:\\نسخ.":
        "Export failed: type the path of an existing folder you can write to, such as E:\\ or D:\\Backups.",
    "تعذر التصدير: ملف مفتاح التشفير غير موجود في مجلد النسخ، والنسخة بدونه لا تُفتح. أنشئ نسخة جديدة أولًا.":
        "Export failed: the encryption key file is not in the backup folder, and the archive cannot be opened without it. Create a new backup first.",
    "تعذر التصدير: مفتاح التشفير الحالي لا يفتح هذه النسخة، فلن تُفتح من مجلد التصدير. أنشئ نسخة جديدة ثم صدّرها.":
        "Export failed: the current encryption key does not open this backup, so it cannot be opened from the export folder. Create a new backup and export that one.",
    "نسخك الأقدم تفضل في مجلد النسخ ويمكن استعادتها من هناك.":
        "Your older backups are still in the backup folder and can be restored from there.",
    "هذه النسخة اتعملت بمفتاح تشفير أقدم. ملفات المفاتيح المحفوظة اتنقلت معاها في نفس المجلد، ومسار الاستعادة بيجرّبها كلها، فقد تحتاج كلمة سر التشفير القديمة لفتحها.":
        "This backup was made with an older encryption key. The saved key files travelled with it in the same folder, and the restore path tries them all, so you may need the older encryption passphrase to open it.",
    "تعذر التصدير: سجل تشفير النسخ تالف ولا يمكن قراءته. لا يمكن التصدير قبل إصلاحه، والنسخ لا تُكتب بدون تشفير.":
        "Export failed: the backup encryption record is damaged and cannot be read. Nothing can be exported until it is repaired, and backups are never written unencrypted.",
    "تعذر نسخ النسخة إلى المجلد المطلوب. تأكد أن الفلاشة موصولة وفيها مساحة كافية.":
        "The backup could not be copied to that folder. Check that the flash drive is connected and has enough space.",
    "لا يمكن حذف أحدث نسخة ناجحة. أنشئ نسخة أحدث أولًا.":
        "The newest successful backup cannot be deleted. Create a newer backup first.",
    "لا يمكن الحذف: أحدث ملف نسخة موجود هو نسخة ما قبل الاستعادة. أنشئ نسخة جديدة أولًا.":
        "Nothing was deleted: the newest backup file still on disk is the pre-restore copy. Create a new backup first.",
    "لم يُحذف شيء: اكتب اسم ملف النسخة كما هو للتأكيد.":
        "Nothing was deleted: type the archive's file name exactly to confirm.",
    "تعذر حذف ملف النسخة. تحقق من الملف ثم حاول مرة أخرى.":
        "The backup file could not be deleted. Check the file and try again.",
    "تم التصدير إلى المجلد:": "Exported to the folder:",
    "احتفظ بهذا المجلد وتذكّر كلمة سر التشفير.": "Keep this folder and remember the encryption passphrase.",
    "الملف المضغوط وحده لا يُفتح بدون ملف المفتاح الذي نسخناه معه في نفس المجلد.":
        "The archive cannot be opened on its own without the key file copied beside it in the same folder.",
    "تم حذف ملف النسخة القديمة. سجل النسخ يبقى كما هو.":
        "The old backup file was deleted. The backup log stays as it is.",
    "النسخ تُحفظ على قرص الجهاز نفسه. القرص الخارجي أو الفلاشة اختيارية، وتُستخدم للتصدير فقط. المجلد الافتراضي جاهز ويعمل من غير أي إعداد.":
        "Backups are saved on the machine's own disk. An external drive or flash drive is optional and is used for export only. The default folder is ready and works with no setup.",
    "(المجلد الافتراضي)": "(default folder)",
    "المساحة الحرة على الوجهة:": "Free space on the target:",
    "غير معروفة": "unknown",
    "عدد النسخ:": "Backups:",
    "الحجم الكلي:": "Total size:",
    "المساحة الحرة قليلة.": "Free space is low.",
    "انقل نسخة إلى فلاشة، أو احذف نسخة قديمة بعد تأكيدك من سجل النسخ بالأسفل. لا يُحذف أي شيء تلقائيًا.":
        "Copy a backup to a flash drive, or delete an old one from the log below after you confirm it. Nothing is deleted automatically.",
    "مجلد النسخ (على قرص الجهاز أو على فلاشة موصولة)":
        "Backup folder (on the machine's disk or on a connected flash drive)",
    "تصدير نسخة إلى فلاشة أو مجلد آخر": "Export a backup to a flash drive or another folder",
    "اختر نسخة واكتب مسار مجلد موجود على الفلاشة أو على أي قرص. يُنسخ الملف المضغوط مع ملف مفتاح التشفير في مجلد واحد بتاريخ النسخة.":
        "Choose a backup and type the path of an existing folder on the flash drive or any disk. The archive is copied together with the encryption key file into one folder named for the backup's date.",
    "اسم ملف المفتاح:": "Key file name:",
    "ملف مفتاح التشفير غير موجود في مجلد النسخ؛ التصدير يتوقف حتى تُنشئ نسخة جديدة.":
        "The encryption key file is not in the backup folder; export stops until you create a new backup.",
    "النسخة": "Backup",
    "مجلد الوجهة": "Destination folder",
    "مسار مجلد موجود على الفلاشة، مثل E:\\ أو D:\\نسخ":
        "Path of an existing folder on the flash drive, such as E:\\ or D:\\Backups",
    "تصدير النسخة ومعها ملف المفتاح": "Export the backup with its key file",
    "حذف هذه النسخة: اكتب اسم الملف التالي للتأكيد": "Delete this backup: type the following file name to confirm",
    "حذف": "Delete",
    "محذوفة": "Deleted",
    "يثبت مسؤول النظام مهام Windows مرة واحدة باستخدام الملف التالي.":
        "The system administrator installs the Windows tasks once, using the following file.",
    "المجلد الافتراضي يعمل من غير أي إعداد مسبق، ولو لم تُنشأ المهمة فالتنبيه على الشاشة وعلى Telegram يظهر عند كل تشغيل بعد ثلاثة أيام بدون نسخة.":
        "The default folder works with no setup at all, and if the task was never created, the on-screen and Telegram notice appears at every start once three days pass without a backup.",
})
ZH.update({
    "تعذر حفظ المسار. اختر مجلدًا موجودًا أو قابلًا للإنشاء ويكون قابلًا للكتابة.":
        "无法保存路径。请选择一个存在或可创建且可写入的文件夹。",
    "تحذير:": "警告：",
    "مجلد C:\\HotelHR\\backups غير قابل للكتابة، فالنسخ تُحفظ الآن في مجلد بيانات المستخدم. راجع صلاحيات C:\\HotelHR أو اضبط مجلد النسخ يدويًا.":
        "C:\\HotelHR\\backups 不可写入，备份现保存在用户本地数据文件夹中。请检查 C:\\HotelHR 的权限，或自行设置备份文件夹。",
    "مجلد بيانات قاعدة البيانات (PostgreSQL) ليس داخل C:\\HotelHR. البرنامج يعمل عادي، لكن صلاحيات ويندوز اللي بتحمي المجلد مش شاملة قاعدة البيانات.":
        "PostgreSQL 的数据目录不在 C:\\HotelHR 内。程序运行正常，但保护该文件夹的 Windows 权限不包含数据库。",
    "فشل إنشاء النسخة الاحتياطية. راجع سجل المحاولات وتأكد من توفر مساحة كافية على الوجهة ومن أدوات PostgreSQL.":
        "备份失败。请查看尝试记录，并确认目标位置有足够空间且 PostgreSQL 工具可用。",
    "عيّن كلمة سر لحماية النسخ على قرص الجهاز.":
        "请设置密码以保护本机磁盘上的备份。",
    "تعذر التصدير: اكتب مسار مجلد موجود وقابل للكتابة، مثل E:\\ أو D:\\نسخ.":
        "导出失败：请输入一个存在且可写入的文件夹路径，例如 E:\\ 或 D:\\备份。",
    "تعذر التصدير: ملف مفتاح التشفير غير موجود في مجلد النسخ، والنسخة بدونه لا تُفتح. أنشئ نسخة جديدة أولًا.":
        "导出失败：备份文件夹中没有加密密钥文件，没有它无法打开备份。请先创建新的备份。",
    "تعذر التصدير: مفتاح التشفير الحالي لا يفتح هذه النسخة، فلن تُفتح من مجلد التصدير. أنشئ نسخة جديدة ثم صدّرها.":
        "导出失败：当前的加密密钥无法打开此备份，因此从导出文件夹中也无法打开。请先创建新的备份后再导出。",
    "نسخك الأقدم تفضل في مجلد النسخ ويمكن استعادتها من هناك.":
        "较早的备份仍保存在备份文件夹中，可从那里还原。",
    "هذه النسخة اتعملت بمفتاح تشفير أقدم. ملفات المفاتيح المحفوظة اتنقلت معاها في نفس المجلد، ومسار الاستعادة بيجرّبها كلها، فقد تحتاج كلمة سر التشفير القديمة لفتحها.":
        "此备份是用较早的加密密钥创建的。已保存的密钥文件已随备份放在同一文件夹中，还原时会逐一尝试它们，因此打开时可能需要旧的加密密码。",
    "تعذر التصدير: سجل تشفير النسخ تالف ولا يمكن قراءته. لا يمكن التصدير قبل إصلاحه، والنسخ لا تُكتب بدون تشفير.":
        "导出失败：备份加密记录已损坏且无法读取。在修复之前无法导出，备份也不会以未加密方式写入。",
    "تعذر نسخ النسخة إلى المجلد المطلوب. تأكد أن الفلاشة موصولة وفيها مساحة كافية.":
        "无法将备份复制到该文件夹。请确认 U 盘已连接且有足够空间。",
    "لا يمكن حذف أحدث نسخة ناجحة. أنشئ نسخة أحدث أولًا.":
        "无法删除最新的成功备份。请先创建更新的备份。",
    "لا يمكن الحذف: أحدث ملف نسخة موجود هو نسخة ما قبل الاستعادة. أنشئ نسخة جديدة أولًا.":
        "未删除任何内容：磁盘上最新的备份文件是还原前副本。请先创建新的备份。",
    "لم يُحذف شيء: اكتب اسم ملف النسخة كما هو للتأكيد.":
        "未删除任何内容：请原样输入备份文件名以确认。",
    "تعذر حذف ملف النسخة. تحقق من الملف ثم حاول مرة أخرى.":
        "无法删除备份文件。请检查文件后重试。",
    "تم التصدير إلى المجلد:": "已导出到文件夹：",
    "احتفظ بهذا المجلد وتذكّر كلمة سر التشفير.": "请保留此文件夹并记住加密密码。",
    "الملف المضغوط وحده لا يُفتح بدون ملف المفتاح الذي نسخناه معه في نفس المجلد.":
        "压缩文件无法单独打开，需要同一文件夹中一起复制的密钥文件。",
    "تم حذف ملف النسخة القديمة. سجل النسخ يبقى كما هو.": "旧备份文件已删除。备份日志保持不变。",
    "النسخ تُحفظ على قرص الجهاز نفسه. القرص الخارجي أو الفلاشة اختيارية، وتُستخدم للتصدير فقط. المجلد الافتراضي جاهز ويعمل من غير أي إعداد.":
        "备份保存在本机磁盘上。外接硬盘或 U 盘是可选的，仅用于导出。默认文件夹已就绪，无需任何设置即可使用。",
    "(المجلد الافتراضي)": "（默认文件夹）",
    "المساحة الحرة على الوجهة:": "目标位置可用空间：",
    "غير معروفة": "未知",
    "عدد النسخ:": "备份数量：",
    "الحجم الكلي:": "总大小：",
    "المساحة الحرة قليلة.": "可用空间不足。",
    "انقل نسخة إلى فلاشة، أو احذف نسخة قديمة بعد تأكيدك من سجل النسخ بالأسفل. لا يُحذف أي شيء تلقائيًا.":
        "请将备份复制到 U 盘，或在下方日志中确认后删除旧备份。不会自动删除任何内容。",
    "مجلد النسخ (على قرص الجهاز أو على فلاشة موصولة)": "备份文件夹（本机磁盘或已连接的 U 盘）",
    "تصدير نسخة إلى فلاشة أو مجلد آخر": "将备份导出到 U 盘或其他文件夹",
    "اختر نسخة واكتب مسار مجلد موجود على الفلاشة أو على أي قرص. يُنسخ الملف المضغوط مع ملف مفتاح التشفير في مجلد واحد بتاريخ النسخة.":
        "选择一个备份，并输入 U 盘或任意磁盘上已有文件夹的路径。压缩文件会与加密密钥文件一起复制到以备份日期命名的文件夹中。",
    "اسم ملف المفتاح:": "密钥文件名：",
    "ملف مفتاح التشفير غير موجود في مجلد النسخ؛ التصدير يتوقف حتى تُنشئ نسخة جديدة.":
        "备份文件夹中没有加密密钥文件；在创建新备份之前，导出将无法进行。",
    "النسخة": "备份",
    "مجلد الوجهة": "目标文件夹",
    "مسار مجلد موجود على الفلاشة، مثل E:\\ أو D:\\نسخ":
        "U 盘上已有文件夹的路径，例如 E:\\ 或 D:\\备份",
    "تصدير النسخة ومعها ملف المفتاح": "导出备份及其密钥文件",
    "حذف هذه النسخة: اكتب اسم الملف التالي للتأكيد": "删除此备份：请输入以下文件名以确认",
    "حذف": "删除",
    "محذوفة": "已删除",
    "يثبت مسؤول النظام مهام Windows مرة واحدة باستخدام الملف التالي.":
        "系统管理员使用以下文件一次性安装 Windows 任务。",
    "المجلد الافتراضي يعمل من غير أي إعداد مسبق، ولو لم تُنشأ المهمة فالتنبيه على الشاشة وعلى Telegram يظهر عند كل تشغيل بعد ثلاثة أيام بدون نسخة.":
        "默认文件夹无需任何设置即可使用；如果任务未创建，超过三天没有备份时，每次启动都会显示屏幕提醒并发送 Telegram 通知。",
})
EN.update({"لم يُحدَّد مجلد النسخ؛ ستُحفظ النسخ في المجلد الافتراضي على قرص الجهاز.":
           "No backup folder has been chosen; backups will be saved in the default folder on this machine's disk."})
ZH.update({"لم يُحدَّد مجلد النسخ؛ ستُحفظ النسخ في المجلد الافتراضي على قرص الجهاز.":
           "尚未选择备份文件夹；备份将保存到本机磁盘上的默认文件夹。"})
# The encryption line states the fact: create_backup refuses without a passphrase, so it is required, not a missing
# step. The three sentences are the, 7 Dec 2026, and are used verbatim.
EN.update({"التشفير إلزامي: لن يتم إنشاء أي نسخة احتياطية قبل تعيين كلمة سر التشفير.":
           "Encryption is required: no backup can be created until the backup passphrase is set."})
ZH.update({"التشفير إلزامي: لن يتم إنشاء أي نسخة احتياطية قبل تعيين كلمة سر التشفير.":
           "加密为必需项：在设置备份密码之前无法创建任何备份。"})

# User-facing failure messages raised in app/ modules: the AI command path, the allowances screen and two small
# modules had no English or Chinese entry, so an EN or ZH page showed them in Arabic (reviewer3, M12).
# Arabic is unchanged; only the two translations are new.
EN.update({
    'الأمر غير مسموح.': 'This command is not allowed.',
    'يجب إدخال وقت الدخول والخروج بصيغة تاريخ ووقت صحيحة.': 'Enter the clock-in and clock-out times as a valid date and time.',
    'بيانات الموظف الأساسية غير صحيحة.': 'The employee\'s basic details are not valid.',
    'القسم غير متاح.': 'The department is not available.',
    'الفرع غير تابع للقسم.': 'The branch does not belong to the department.',
    'اسم الموظف لا يمكن أن يكون فارغًا.': 'The employee name cannot be empty.',
    'المسمى الوظيفي لا يمكن أن يكون فارغًا.': 'The job title cannot be empty.',
    'الفرع المحدد غير تابع للقسم.': 'The chosen branch does not belong to the department.',
    'الموظف غير موجود أو غير نشط.': 'The employee does not exist or is not active.',
    'الفرع الجديد غير صالح.': 'The new branch is not valid.',
    'لا توجد فترة خدمة مفتوحة.': 'There is no open service period.',
    'الموظف غير مؤرشف.': 'The employee is not archived.',
    'تاريخ إعادة التعيين غير صالح.': 'The rehire date is not valid.',
    'سجل الإجازة غير موجود.': 'The leave record does not exist.',
    'الحذف مسموح لمسودة الإجازة فقط؛ استخدم الإلغاء للسجلات الأخرى.': 'Only a draft leave can be deleted; use cancel for any other record.',
    'لا يمكن حذف إجازة لها حركة رصيد مرتبطة.': 'A leave with a linked balance movement cannot be deleted.',
    'الموظف أو نوع الإجازة غير موجود.': 'The employee or the leave type does not exist.',
    'تغير رصيد الإجازة بعد عرض المعاينة. أعد تجهيز الأمر وراجع القيم الجديدة.': 'The leave balance changed after the preview. Prepare the command again and check the new values.',
    'إجراء الموظف غير موجود.': 'The staff action does not exist.',
    'سجل الحضور غير موجود.': 'The attendance record does not exist.',
    'لم يتم تنفيذ الأمر.': 'The command was not executed.',
    'الموظف المستهدف غير موجود عند تجهيز المعاينة.': 'The target employee did not exist when the preview was prepared.',
    'سجل الإجازة المستهدف غير موجود.': 'The target leave record does not exist.',
    'الموظف أو نوع الإجازة المستهدف غير موجود.': 'The target employee or leave type does not exist.',
    'نوع الإجازة المحدد لا يستخدم رصيدًا.': 'The chosen leave type does not use a balance.',
    'تم تسجيل الرصيد الافتتاحي من قبل؛ استخدم تعديلًا بدلًا منه.': 'The opening balance is already recorded; use an adjustment instead.',
    'طلب السلفة المستهدف غير موجود.': 'The target advance request does not exist.',
    'إجراء الموظف المستهدف غير موجود.': 'The target staff action does not exist.',
    'الموظف المستهدف غير موجود.': 'The target employee does not exist.',
    'سجل الحضور المستهدف غير موجود.': 'The target attendance record does not exist.',
    'شهر الحضور المستهدف غير موجود.': 'The target attendance month does not exist.',
    'مسير الرواتب المستهدف غير موجود.': 'The target payroll run does not exist.',
    'اختيار لغة التقرير غير صالح.': 'The chosen report language is not valid.',
    'بيانات إيصال استلام العمل ناقصة:': 'The work-handover receipt data is incomplete:',
    'أدخل مبلغ بدل صحيحا، غير سالب، بمنزلتين عشريتين كحد أقصى.': 'Enter a valid allowance amount, not negative, with at most two decimals.',
    'قائمة البدلات غير مكتملة.': 'The allowances list is incomplete.',
    'اسم وسبب البدل الآخر غير صحيح.': 'The name and reason of the other allowance are not valid.',
    'اكتب اسم وسبب البدل الآخر.': 'Write the name and reason of the other allowance.',
    'سجّل البدلات على الجهاز الرئيسي فقط.': 'Record allowances on the main device only.',
    'تعديل البدلات متاح لمدير الموارد البشرية فقط.': 'Editing allowances is available to the HR manager only.',
    'بند الراتب غير موجود.': 'The payroll line does not exist.',
    'لا يمكن تعديل بدلات مسير معتمد أو مقفول أو له دفعة مسجلة.': 'The allowances of an approved or closed run, or one with a recorded payment, cannot be edited.',
})
ZH.update({
    'الأمر غير مسموح.': '该命令不被允许。',
    'يجب إدخال وقت الدخول والخروج بصيغة تاريخ ووقت صحيحة.': '请以正确的日期和时间格式输入上班和下班时间。',
    'بيانات الموظف الأساسية غير صحيحة.': '员工基本信息不正确。',
    'القسم غير متاح.': '部门不可用。',
    'الفرع غير تابع للقسم.': '该分支不属于该部门。',
    'اسم الموظف لا يمكن أن يكون فارغًا.': '员工姓名不能为空。',
    'المسمى الوظيفي لا يمكن أن يكون فارغًا.': '职位不能为空。',
    'الفرع المحدد غير تابع للقسم.': '所选分支不属于该部门。',
    'الموظف غير موجود أو غير نشط.': '员工不存在或未处于在职状态。',
    'الفرع الجديد غير صالح.': '新分支无效。',
    'لا توجد فترة خدمة مفتوحة.': '没有未结束的服务期。',
    'الموظف غير مؤرشف.': '该员工未被归档。',
    'تاريخ إعادة التعيين غير صالح.': '重新入职日期无效。',
    'سجل الإجازة غير موجود.': '休假记录不存在。',
    'الحذف مسموح لمسودة الإجازة فقط؛ استخدم الإلغاء للسجلات الأخرى.': '只能删除草稿休假；其他记录请使用取消。',
    'لا يمكن حذف إجازة لها حركة رصيد مرتبطة.': '存在关联余额变动的休假不能删除。',
    'الموظف أو نوع الإجازة غير موجود.': '员工或休假类型不存在。',
    'تغير رصيد الإجازة بعد عرض المعاينة. أعد تجهيز الأمر وراجع القيم الجديدة.': '预览后休假余额发生变化。请重新准备该命令并核对新的数值。',
    'إجراء الموظف غير موجود.': '员工操作记录不存在。',
    'سجل الحضور غير موجود.': '考勤记录不存在。',
    'لم يتم تنفيذ الأمر.': '该命令未执行。',
    'الموظف المستهدف غير موجود عند تجهيز المعاينة.': '准备预览时目标员工不存在。',
    'سجل الإجازة المستهدف غير موجود.': '目标休假记录不存在。',
    'الموظف أو نوع الإجازة المستهدف غير موجود.': '目标员工或休假类型不存在。',
    'نوع الإجازة المحدد لا يستخدم رصيدًا.': '所选休假类型不使用余额。',
    'تم تسجيل الرصيد الافتتاحي من قبل؛ استخدم تعديلًا بدلًا منه.': '期初余额已登记；请改用调整。',
    'طلب السلفة المستهدف غير موجود.': '目标预支申请不存在。',
    'إجراء الموظف المستهدف غير موجود.': '目标员工操作记录不存在。',
    'الموظف المستهدف غير موجود.': '目标员工不存在。',
    'سجل الحضور المستهدف غير موجود.': '目标考勤记录不存在。',
    'شهر الحضور المستهدف غير موجود.': '目标考勤月份不存在。',
    'مسير الرواتب المستهدف غير موجود.': '目标工资单不存在。',
    'اختيار لغة التقرير غير صالح.': '所选报表语言无效。',
    'بيانات إيصال استلام العمل ناقصة:': '工作交接收据数据不完整：',
    'أدخل مبلغ بدل صحيحا، غير سالب، بمنزلتين عشريتين كحد أقصى.': '请输入正确的津贴金额，不能为负数，最多两位小数。',
    'قائمة البدلات غير مكتملة.': '津贴列表不完整。',
    'اسم وسبب البدل الآخر غير صحيح.': '其他津贴的名称和原因不正确。',
    'اكتب اسم وسبب البدل الآخر.': '请填写其他津贴的名称和原因。',
    'سجّل البدلات على الجهاز الرئيسي فقط.': '请仅在主设备上登记津贴。',
    'تعديل البدلات متاح لمدير الموارد البشرية فقط.': '仅人力资源经理可以修改津贴。',
    'بند الراتب غير موجود.': '工资项目不存在。',
    'لا يمكن تعديل بدلات مسير معتمد أو مقفول أو له دفعة مسجلة.': '已批准、已锁定或已有付款记录的工资单，其津贴不能修改。',
})

EN.update({
    "فرق سلفة مرحّل من مسير": "Carried advance difference from the payroll of",
    "فرق ناتج عن تعديل قسط السلفة بعد اعتماد مسير الشهر السابق.":
        "A difference caused by changing the advance installment after the previous month's payroll was approved.",
})
ZH.update({
    "فرق سلفة مرحّل من مسير": "预支差额结转自工资单",
    "فرق ناتج عن تعديل قسط السلفة بعد اعتماد مسير الشهر السابق.":
        "上个月工资单批准后修改预支分期所产生的差额。",
})

EN.update({
    "زيادة سداد سلفة مستنية موافقة": "Advance overpayment waiting for approval",
    "زيادة ناتجة عن تعديل قسط السلفة بعد اعتماد المسير، وأكبر من الرصيد الباقي على السلفة.":
        "An excess caused by changing the advance installment after the payroll was approved, and larger than the "
        "balance left on the advance.",
    "فرق قسط السلفة رجع على رصيد السلفة": "The advance installment difference was credited back to the advance balance.",
    "زيادة سداد سلفة اتحولت لمكافأة مسودة": "An advance overpayment was turned into a draft reward.",
})
ZH.update({
    "زيادة سداد سلفة مستنية موافقة": "预支多付款等待批准",
    "زيادة ناتجة عن تعديل قسط السلفة بعد اعتماد المسير، وأكبر من الرصيد الباقي على السلفة.":
        "工资单批准后修改预支分期所产生的多出金额，且超过预支剩余余额。",
    "فرق قسط السلفة رجع على رصيد السلفة": "预支分期差额已退回预支余额。",
    "زيادة سداد سلفة اتحولت لمكافأة مسودة": "预支多付款已转为草稿奖励。",
})

EN.update({
    "الدفعة لازم تكون جنيه صحيح.": "The payment must be a whole number of pounds.",
})
ZH.update({
    "الدفعة لازم تكون جنيه صحيح.": "付款金额必须是整数埃及镑。",
})

# The salary certificate's review line names where the figure came from (reviewer, 9 Dec 2026, CERT-B: the source was
# computed and never shown). New wording for Mo to approve.
EN['مصدر الراتب'] = 'Salary source'
ZH['مصدر الراتب'] = '工资来源'
# The certificate refuses a salary above the approved ceiling; new wording for Mo to approve (number 10).
EN['الراتب أكبر من الحد المسموح'] = 'The salary is above the permitted limit'
ZH['الراتب أكبر من الحد المسموح'] = '工资超过允许上限'

# FORMS-2 (9 Dec 2026): the leave request prints the days charged to the balance next to the calendar days, which the
# catalog already carries. New wording for Mo to approve.
EN['أيام محتسبة'] = 'Days charged to the balance'
ZH['أيام محتسبة'] = '计扣天数'


ARABIC_MONTHS = ("يناير", "فبراير", "مارس", "أبريل", "مايو", "يونيو", "يوليو", "أغسطس", "سبتمبر", "أكتوبر",
                 "نوفمبر", "ديسمبر")


def format_arabic_date(value):
    """`25 نوفمبر 2025` for a date, the way the Arabic pages print a date.

    Mo, 5 Dec 2026: Arabic wording in the right direction is accepted without going back to him, and an Arabic page that
    prints 2025-11-25 in the middle of an Arabic sentence is a language fix, not a new rule.
    Machine-facing text keeps the ISO form.
    """
    if value is None:
        return ""
    return f"{value.day} {ARABIC_MONTHS[value.month - 1]} {value.year}"

EN.update({
    'الرصيد المتاح صفر. الخصم من السنة دي محتاج موافقة HR صريحة.':
        'No days are available. Deducting from this year needs HR\'s explicit approval.',
    'سبب الموافقة': 'Approval reason',
    'أوافق على الخصم فوق الرصيد': 'I approve the deduction above the balance',
    'سيصبح الرصيد سالبًا، ولا يتم إلا بموافقة HR وسبب مكتوب.':
        'Warning: the balance will become negative; this only happens with HR approval and a written reason.',
    'مخصوم بموافقة HR —': 'Deducted with HR approval —',
    'الخصم أكبر من الرصيد المتاح. لازم موافقة HR صريحة وسبب مكتوب.':
        'The deduction is larger than the available balance. HR approval and a written reason are required.',
})
ZH.update({
    'الرصيد المتاح صفر. الخصم من السنة دي محتاج موافقة HR صريحة.': '可用余额为零。从今年扣减需要 HR 明确批准。',
    'أوافق على الخصم فوق الرصيد': '我批准超出余额的扣减',
    'سيصبح الرصيد سالبًا، ولا يتم إلا بموافقة HR وسبب مكتوب.': '余额将变为负数；仅在 HR 批准并写明原因时才会发生。',
    'مخصوم بموافقة HR —': '经 HR 批准扣减 —',
    'الخصم أكبر من الرصيد المتاح. لازم موافقة HR صريحة وسبب مكتوب.': '扣减大于可用余额。需要 HR 批准并写明原因。',
})

EN.update({
    'صراعات المزامنة': 'Sync conflicts',
    'كل صف رفضه جهاز أو اختلف مع الرئيسي بيظهر هنا، والقرار قرارك: ترفضه أو تقبله لو فيه قاعدة تطبّقه.':
        'Every row a device rejected, or that disagrees with the main device, is listed here. The decision is yours: reject it, or accept it where a rule can apply it.',
    'تعذر تسجيل القرار. راجع الصف وحاول تاني.': 'The decision could not be recorded. Check the row and try again.',
    'قيمة الجهاز': 'Device value',
    'قيمة الرئيسي': 'Main value',
    'اقبل قيمة الجهاز': 'Accept the device value',
    'توجد بيانات جديدة لم تُنزَّل على هذا الجهاز بعد.':
        'There is new data that has not reached this device yet.',
    'اضغط «تحديث بيانات الجهاز» لتنزيلها كاملة. أي عمل مسجَّل على هذا الجهاز يُرسَل إلى الجهاز الرئيسي أولًا، ولا يُفقد منه شيء.':
        'Press the refresh button to download it all. Any work recorded on this device is sent to the main device first, and nothing is lost.',
    'تحديث بيانات الجهاز':
        'Refresh device data',
    'هذا الحقل لا يُنقل بين الأجهزة، فتخطّاه هذا الجهاز.':
        'This field is not carried between devices, so this device skipped it.',
    'توجد بيانات على هذا الجهاز بنفس القيمة، فلم يُستبدل السجل تلقائيًا وهو ينتظر قرارك.':
        'This device already holds the same value, so the record was not replaced automatically and is waiting for your decision.',
    'وصل جزء من سجل جديد ولم تكتمل بياناته، فلم يُضَف.':
        'Part of a new record arrived and the data is incomplete, so it was not added.',
    'هذا السجل تابع لبيانات لم تصل إلى هذا الجهاز بعد، فلم يُضَف.':
        'This record belongs to data that has not reached this device yet, so it was not added.',
    'هذا السجل محذوف على الجهاز الرئيسي، فلم يُعَد إنشاؤه هنا.':
        'This record is deleted on the main device, so it was not recreated here.',
    'هذا السجل غير موجود على هذا الجهاز، فلم يُطبَّق التغيير.':
        'This record is not on this device, so the change was not applied.',
    'بيانات هذا السجل وصلت موزّعة على أكثر من دفعة، وسيُعاد طلبها كاملة.':
        'The data of this record arrived across more than one batch, and it will be requested again in full.',
    'لم يتمكن هذا الجهاز من ربط السجل ببياناته المرجعية، وهو ينتظر قرارك.':
        'This device could not link the record to its reference data, and it is waiting for your decision.',
    'وصل صف بصيغة غير مفهومة، فلم يُطبَّق.':
        'A row arrived in a form that could not be read, so it was not applied.',
    'نوع هذا الصف غير مدعوم على هذا الجهاز، فلم يُطبَّق.':
        'This kind of row is not supported on this device, so it was not applied.',
    'قيمة في هذا الصف غير مفهومة على هذا الجهاز، فلم تُطبَّق.':
        'A value in this row could not be read on this device, so it was not applied.',
    'لم يُطبَّق هذا الصف على هذا الجهاز.':
        'This row was not applied on this device.',
    'تعريف الصلاحيات اتغيّر، محتاج تحديث كامل.':
        'The permission definition changed and a full refresh is needed.',
    'الجهاز مكمل شغله عادي، بس ممكن يكون ناقصه عمود أو سجل كان مخفي في التعريف القديم.':
        'The device keeps working, but it may be missing a column or a record that the old definition hid.',
    'الجهاز لم يرسل نسخة من السجل، فلا يمكن إرجاعه. اطلب من الجهاز إرسال تعديله مرة أخرى.':
        'The device did not send a copy of the record, so it cannot be brought back. Ask the device to send its edit again.',
    'ارفض قيمة الجهاز': 'Reject the device value',
    'مفيش صراعات منتظرة قرار.': 'No conflicts are waiting for a decision.',
    'رجوع إلى حالة الأجهزة': 'Back to device status',
})
ZH.update({
    'صراعات المزامنة': '同步冲突',
    'كل صف رفضه جهاز أو اختلف مع الرئيسي بيظهر هنا، والقرار قرارك: ترفضه أو تقبله لو فيه قاعدة تطبّقه.':
        '每个被设备拒绝或与主设备不一致的行都会显示在这里。决定由您做出：拒绝，或在有规则可执行时接受。',
    'تعذر تسجيل القرار. راجع الصف وحاول تاني.': '无法记录决定。请检查该行后重试。',
    'قيمة الجهاز': '设备值',
    'قيمة الرئيسي': '主设备值',
    'اقبل قيمة الجهاز': '接受设备值',
    'توجد بيانات جديدة لم تُنزَّل على هذا الجهاز بعد.':
        '有新数据尚未下载到此设备。',
    'اضغط «تحديث بيانات الجهاز» لتنزيلها كاملة. أي عمل مسجَّل على هذا الجهاز يُرسَل إلى الجهاز الرئيسي أولًا، ولا يُفقد منه شيء.':
        '按刷新按钮以下载全部内容。本设备上记录的任何工作都会先发送到主设备，不会丢失。',
    'تحديث بيانات الجهاز':
        '刷新设备数据',
    'هذا الحقل لا يُنقل بين الأجهزة، فتخطّاه هذا الجهاز.':
        '此字段不会在设备之间传输，因此该设备已跳过它。',
    'توجد بيانات على هذا الجهاز بنفس القيمة، فلم يُستبدل السجل تلقائيًا وهو ينتظر قرارك.':
        '本设备已有相同的值，因此该记录未被自动替换，正在等待您的决定。',
    'وصل جزء من سجل جديد ولم تكتمل بياناته، فلم يُضَف.':
        '新记录的一部分已到达但数据不完整，因此未添加。',
    'هذا السجل تابع لبيانات لم تصل إلى هذا الجهاز بعد، فلم يُضَف.':
        '该记录所属的数据尚未到达此设备，因此未添加。',
    'هذا السجل محذوف على الجهاز الرئيسي، فلم يُعَد إنشاؤه هنا.':
        '该记录已在主设备上删除，因此未在此处重新创建。',
    'هذا السجل غير موجود على هذا الجهاز، فلم يُطبَّق التغيير.':
        '此设备上没有该记录，因此未应用该更改。',
    'بيانات هذا السجل وصلت موزّعة على أكثر من دفعة، وسيُعاد طلبها كاملة.':
        '该记录的数据分多个批次到达，将重新完整请求。',
    'لم يتمكن هذا الجهاز من ربط السجل ببياناته المرجعية، وهو ينتظر قرارك.':
        '此设备无法将该记录与其参考数据关联，正在等待您的决定。',
    'وصل صف بصيغة غير مفهومة، فلم يُطبَّق.':
        '有一行到达时格式无法识别，因此未应用。',
    'نوع هذا الصف غير مدعوم على هذا الجهاز، فلم يُطبَّق.':
        '此设备不支持此类行，因此未应用。',
    'قيمة في هذا الصف غير مفهومة على هذا الجهاز، فلم تُطبَّق.':
        '此行中的某个值在此设备上无法识别，因此未应用。',
    'لم يُطبَّق هذا الصف على هذا الجهاز.':
        '此行未在此设备上应用。',
    'تعريف الصلاحيات اتغيّر، محتاج تحديث كامل.':
        '权限定义已更改，需要完整刷新。',
    'الجهاز مكمل شغله عادي، بس ممكن يكون ناقصه عمود أو سجل كان مخفي في التعريف القديم.':
        '设备仍可正常使用，但可能缺少旧定义中隐藏的某一列或某条记录。',
    'الجهاز لم يرسل نسخة من السجل، فلا يمكن إرجاعه. اطلب من الجهاز إرسال تعديله مرة أخرى.':
        '设备未发送该记录的副本，因此无法恢复。请让设备重新发送它的修改。',
    'ارفض قيمة الجهاز': '拒绝设备值',
    'مفيش صراعات منتظرة قرار.': '没有等待决定的冲突。',
    'رجوع إلى حالة الأجهزة': '返回设备状态',
})


# The device-sync screens and the leave-departments balance explanation: the seven strings the static audit found with no
# English or Chinese entry (9 Dec 2026). Written here as one block of three so the two catalogs cannot drift apart.
for _ar,_en,_zh in [
('اعرض القيم اللي اتغيّرت','Show the values that changed','显示已更改的值'),
('الخانة','Field','字段'),
('تعذر عرض تفسير الرصيد. راجع المصدر والفترة ثم أعد المحاولة.','The balance explanation could not be shown. Check the source and the period, then try again.','无法显示余额说明。请检查来源和期间后重试。'),
('قيم اتغيّرت بنسخة الجهاز الرئيسي','Values changed by the main device copy','已由主设备副本更改的值'),
('قيمة الجهاز الرئيسي','Main device value','主设备值'),
('قيمة الجهاز القديمة','Previous device value','原设备值'),
('قيمة كانت مكتوبة على الجهاز ده، والجهاز الرئيسي هو المرجع فيها فاتكتبت نسخته، والقيمة القديمة محفوظة هنا.','A value written on this device. The main device is the reference, so its copy was written and the old value is kept here.','此设备上原先写入的值。主设备是参照，因此写入了主设备的副本，旧值保留在此处。'),
]:
    EN[_ar]=_en
    ZH[_ar]=_zh

for _ar,_en,_zh in [
('حدث خطأ غير متوقع. أعد المحاولة، وإذا تكرر كلّم مسؤول التشغيل.','Something unexpected went wrong. Try again, and if it keeps happening tell the operations administrator.','发生了意外错误。请重试；如果反复出现，请联系运行管理员。'),
]:
    EN[_ar]=_en
    ZH[_ar]=_zh

# The seven audit action labels that had Arabic only. They are written here as a block because they share one reason:
# every stored action code reaches the audit screen through ACTION_LABELS, so a label without English and Chinese leaves
# Arabic on the English and Chinese pages.
for _ar, _en, _zh in [
    ('إصدار شهادة خبرة', 'Experience certificate issued', '出具工作经验证明'),
    ('تسوية فرق تقريب في دفعة راتب', 'Rounding difference settled in a salary payment', '结清工资支付中的舍入差额'),
    ('الاحتفاظ ببيانات الاعتماد الحالية بعد الاسترجاع', 'Current sign-in details kept after the restore', '恢复后保留现有登录凭据'),
    ('إصدار شهادة راتب', 'Salary certificate issued', '出具工资证明'),
    ('إدراج يوم للمراجعة', 'Day listed for review', '将某日列入复核'),
    ('اعتماد بند من المراجعة', 'Review item accepted', '复核项通过'),
    ('تشغيل مراجعة المصادر الثلاثة', 'Three-source review run', '运行三源复核'),
]:
    EN[_ar] = _en
    ZH[_ar] = _zh

# The salary certificate's "fill this field" refusal is built at run time from the field's own Arabic name, so
# the translate layer only ever sees the finished sentence and a missing entry left Arabic on the English and
# Chinese screens (found 10 Dec 2026 while updating the name test). Every field's sentence is in the catalog.
for _field_ar, _field_en, _field_zh in [
    ('اسم الموظف', 'employee name', '员工姓名'),
    ('رقم الهوية', 'ID number', '证件号码'),
    ('تاريخ بداية الخدمة', 'service start date', '入职日期'),
    ('تاريخ الشهادة', 'certificate date', '证书日期'),
    ('إجمالي الراتب', 'total salary', '工资总额'),
    ('الراتب بالحروف (عربي)', 'salary in words (Arabic)', '大写金额（阿拉伯语）'),
    ('الراتب بالحروف (صيني)', 'salary in words (Chinese)', '大写金额（中文）'),
    ('الاسم باللاتيني', 'Latin name', '拉丁字母姓名'),
    ('البنك (عربي)', 'bank (Arabic)', '银行（阿拉伯语）'),
    ('البنك (صيني)', 'bank (Chinese)', '银行（中文）'),
    ('نوع رقم الهوية', 'ID kind', '证件类型'),
]:
    EN[f'أكمل حقل «{_field_ar}» في الشهادة.'] = f'Complete the {_field_en} field in the certificate.'
    ZH[f'أكمل حقل «{_field_ar}» في الشهادة.'] = f'请填写证书中的{_field_zh}栏。'

# The seven audit action labels the cancellation work introduced (10 Dec 2026). A label without English and
# Chinese leaves Arabic on the English and Chinese audit screens, which is the same defect the block below fixes.
for _ar, _en, _zh in [
    ('عكس سداد سلفة', 'Advance payment reversed', '冲销预支还款'),
    ('عكس سداد مديونية موظف', 'Employee debt payment reversed', '冲销员工债务还款'),
    ('إلغاء صرف رصيد إجازات نقداً', 'Cash-out of the leave balance cancelled', '取消休假余额现金兑现'),
    ('عكس صرف نقدي يحتاج مراجعة', 'Cash-out reversal needs review', '现金兑现冲销需要复核'),
    ('إفراج عن خصم مرحّل', 'Carried deduction released', '解除结转扣款'),
    ('إفراج عن خصم مرحّل بعد الاعتماد', 'Carried deduction released after approval', '审批后解除结转扣款'),
    ('إلغاء مسير رواتب', 'Payroll run cancelled', '取消工资单'),
]:
    EN[_ar] = _en
    ZH[_ar] = _zh

# The two refusals the owner can fix himself, worded instead of falling back to the generic line.
for _ar, _en, _zh in [
    ('الموظف أو نوع الإجازة غير صحيح. اختر الموظف ونوع الإجازة من القوائم، ثم أعد المحاولة.',
     'The employee or the leave type is not correct. Choose both from the lists, then try again.',
     '员工或休假类型不正确。请从列表中选择员工和休假类型，然后重试。'),
    ('يجب مراجعة اليوم قبل الحفظ. افتح المراجعة، وتأكد من الساعات، ثم احفظ.',
     'The day must be reviewed before saving. Open the review, check the hours, then save.',
     '保存前必须先复核当天。请打开复核，确认工时后保存。'),
]:
    EN[_ar] = _en
    ZH[_ar] = _zh

# English and Chinese for the action and sync conflict labels above: the audit screen prints the label, and the
# page is pure in its own language (Mo, 30 Nov 2026).
for _ar, _en, _zh in [
    ('تحديد وزن يوم غياب', 'Absence day weight set', '设置缺勤日权重'),
    ('إعادة تفعيل حساب مع إعادة تعيين بيانات الدخول', 'Account re-enabled with a sign-in reset', '重新启用账户并重置登录信息'),
    ('استثناء من حد السلفة', 'Advance cap exception', '预支上限例外'),
    ('إلغاء استثناء حد السلفة', 'Advance cap exception cleared', '取消预支上限例外'),
    ('استثناء حد السلفة لم يعد مطلوباً', 'Advance cap exception no longer needed', '预支上限例外不再需要'),
    ('تعديل مبلغ استثناء حد السلفة', 'Advance cap exception amount changed', '修改预支上限例外金额'),
    ('طبع نموذج سلفة', 'Advance form printed', '打印预支单'),
    ('نقل شهر قسط سلفة', 'Advance instalment month moved', '调整预支分期月份'),
    ('تعديل سياسة السلف', 'Advance policy changed', '修改预支政策'),
    ('استثناء من فترة السلفة', 'Advance window exception', '预支期限例外'),
    ('استثناء فترة السلفة لم يعد مطلوباً', 'Advance window exception no longer needed', '预支期限例外不再需要'),
    ('تنبيه المادة 125', 'Article 125 warning', '第 125 条提示'),
    ('يوم حضور تبع وردية معتمدة', 'Attendance day followed the approved shift', '出勤日随已批准的班次'),
    ('تسجيل إثبات حضور بانتظار المراجعة', 'Attendance evidence registered, pending review', '已登记出勤凭据，待复核'),
    ('تجهيز مراجعة إثبات الحضور', 'Attendance evidence review prepared', '已准备出勤凭据复核'),
    ('إلغاء تحديد Excel فقط', 'Excel-only flag cleared', '取消“仅 Excel”标记'),
    ('تحديد Excel فقط', 'Excel-only flag set', '设为“仅 Excel”'),
    ('طبع مخالصة مع فرق', 'Clearance printed with a difference', '打印结算单并附差额'),
    ('معالجة ملف القسم تلقائياً', 'Department file handled automatically', '自动处理部门文件'),
    ('استيراد ملف القسم', 'Department file imported', '导入部门文件'),
    ('حسم مراجعة ملف القسم', 'Department file review resolved', '部门文件复核已处理'),
    ('تجهيز مراجعة بصمة القسم', 'Department fingerprint review prepared', '已准备部门指纹复核'),
    ('إدراج اختلاف قسم للمراجعة', 'Department mismatch listed for review', '部门不一致已列入复核'),
    ('استكمال بيانات موظف أُنشئ من الجهاز', 'Employee completed after being created from a device', '补全由设备创建的员工资料'),
    ('إنشاء موظف من الجهاز', 'Employee created from a device', '由设备创建员工'),
    ('تسجيل مديونية موظف', 'Employee debt recorded', '登记员工欠款'),
    ('سداد مديونية موظف', 'Employee debt payment', '偿还员工欠款'),
    ('حذف مديونية عند إعادة الفتح', 'Employee debt removed on reopening', '重新打开时删除员工欠款'),
    ('خطة سداد مديونية موظف', 'Employee debt repayment plan', '员工欠款还款计划'),
    ('قبول طلب موظف', 'Employee submission accepted', '接受员工提交'),
    ('تسجيل مدة تأمينية', 'Insurance period recorded', '登记保险期间'),
    ('منح إذن تأخير', 'Lateness permission granted', '批准迟到许可'),
    ('إلغاء إذن تأخير', 'Lateness permission removed', '取消迟到许可'),
    ('إعفاء تأخير ليوم', 'Lateness waived for one day', '免除某日迟到'),
    ('إعفاء تأخير لشهر', 'Lateness waived for one month', '免除某月迟到'),
    ('إلغاء إعفاء تأخير', 'Lateness waiver removed', '取消迟到免除'),
    ('تحرير رصيد الإجازة السنوية', 'Annual leave released', '释放年假余额'),
    ('تسوية رصيد الإجازة السنوية', 'Annual leave settled', '结算年假余额'),
    ('تخصيص الرصيد المُرحَّل', 'Carried balance allocated', '分配结转余额'),
    ('خصم من الرصيد المُرحَّل', 'Carried balance used', '使用结转余额'),
    ('انتهاء الرصيد المُرحَّل', 'Carried balance expired', '结转余额到期'),
    ('صرف رصيد إجازات نقداً', 'Leave balance cashed out', '休假余额折现'),
    ('تعديل شهر إجازات مغلق', 'Closed leave month adjusted', '调整已关闭的休假月份'),
    ('تسوية يدوية دقيقة للرصيد', 'Exact manual balance adjustment', '精确手动调整余额'),
    ('عكس منحة إجازة', 'Leave grant reversed', '冲销休假授予'),
    ('تجهيز إثبات تاريخي للإجازات', 'Historical leave evidence prepared', '已准备历史休假凭据'),
    ('تصحيح شهر إجازات', 'Leave month corrected', '更正休假月份'),
    ('استحقاق شهري للإجازة', 'Monthly leave earned', '月度休假计提'),
    ('اعتماد الأرصدة الافتتاحية', 'Opening balances applied', '已应用期初余额'),
    ('إعادة ربط الأرصدة الافتتاحية', 'Opening balances rebound', '重新绑定期初余额'),
    ('تأكيد مصدر الأرصدة الافتتاحية', 'Opening balance source confirmed', '确认期初余额来源'),
    ('الموافقة على خصم يتجاوز الرصيد', 'Overdraft approved', '批准超额扣减'),
    ('إجازة بأثر رجعي تواريخها بعد التحريك تتعارض مع إجازة أخرى',
     'Retroactive leave whose moved dates overlap another leave',
     '追溯休假在移入当前月份后与另一条休假重叠'),
    ('الإجازة كانت بتعدّي حدود الشهر، وبعد التحريك بقت كتلة واحدة في شهر الوجهة بنفس المدة. الأيام اللي بتتخصم اتغيّرت وتحتاج مراجعة.',
     'The leave ran across a month boundary and now sits in the open month as one block of the same length. The days it charges changed and need review.',
     '该休假跨越了月份边界，移入当前月份后成为同一长度的一个整块。其扣减的天数已改变，需要复核。'),
    ('المعاينة بتعرض أول {shown} موظف من أصل {total}. اضبط السنة أو راجع الباقي على حدة.',
     'This preview shows the first {shown} employees of {total}. Narrow the year or review the rest separately.',
     '此预览显示 {total} 位员工中的前 {shown} 位。请缩小年份范围或单独复核其余员工。'),
    ('إجازة بأثر رجعي كانت بتعدّي حدود الشهر وتحتاج مراجعة',
     'Retroactive leave that crossed a month boundary and needs review',
     '跨越月份边界的追溯休假，需要复核'),
    ('حفظ نسخة سياسة الإجازات', 'Leave policy version saved', '保存休假政策版本'),
    ('اعتماد مطابقة الإجازات', 'Leave reconciliation approved', '批准休假对账'),
    ('تسجيل إقرارات مطابقة الإجازات', 'Reconciliation assertions recorded', '记录对账声明'),
    ('تجهيز سجل الإجازات', 'Leave register prepared', '已准备休假登记表'),
    ('قرار الرصيد السنوي عند إنهاء الخدمة', 'Annual balance decision at termination', '离职时的年假余额决定'),
    ('قبول إعادة حساب فئات الإجازة', 'Leave tier recalculation accepted', '接受休假档位重算'),
    ('رفض إعادة حساب فئات الإجازة', 'Leave tier recalculation rejected', '拒绝休假档位重算'),
    ('إنشاء دفعة إعادة حساب فئات الإجازة', 'Tier recalculation batch created', '创建档位重算批次'),
    ('استكمال أسماء أنواع الإجازة', 'Leave type names completed', '补全休假类型名称'),
    ('نسبة الشهر إلى سنة الإجازة', 'Month attributed to a leave year', '将月份归属到休假年度'),
    ('تسجيل انتقال سنة الإجازة', 'Leave year transition recorded', '记录休假年度切换'),
    ('قرار رصيد صفر', 'Zero balance decided', '零余额决定'),
    ('تجهيز مجموعة أرصدة افتتاحية', 'Manual opening group prepared', '已准备期初余额组'),
    ('مراجعة الإجمالي الشهري للوقت الإضافي', 'Monthly overtime total reviewed', '复核月度加班合计'),
    ('تسجيل أجر يوم وقت إضافي', 'Daily overtime awarded', '登记单日加班'),
    ('حفظ أقسام مقسوم الوقت الإضافي', 'Overtime divisor departments saved', '保存加班除数部门'),
    ('ترحيل فرق سلفة في المسير', 'Advance difference carried', '结转预支差额'),
    ('تحديث بدلات المسير', 'Payroll allowances updated', '更新工资津贴'),
    ('تحصيل جزاء مُرحَّل', 'Carried sanction collected', '收取结转的处罚'),
    ('تعديل مبلغ خصم في المسير', 'Payroll deduction amount changed', '修改工资扣款金额'),
    ('اعتماد خصم في المسير', 'Payroll deduction approved', '批准工资扣款'),
    ('إلغاء قرار خصم في المسير', 'Deduction decision cleared', '取消扣款决定'),
    ('تحديث بنود مسودة المسير', 'Draft payroll entries refreshed', '刷新草稿条目'),
    ('بند لم يُطبَّق في المسير', 'Payroll entry not applied', '工资条目未应用'),
    ('بند ينتظر تسوية مديونية', 'Payroll entry waiting for a debt', '工资条目等待欠款处理'),
    ('استرجاع أساس الوقت الإضافي الشهري', 'Monthly overtime baseline recovered', '恢复月度加班基准'),
    ('تسجيل سبب الإجمالي الشهري للوقت الإضافي', 'Monthly overtime reason recorded', '记录月度加班原因'),
    ('لقطة الإجمالي الشهري للوقت الإضافي', 'Monthly overtime snapshot', '月度加班快照'),
    ('الإجمالي الشهري للوقت الإضافي لم يتغيّر', 'Monthly overtime unchanged', '月度加班未变'),
    ('الوقت الإضافي داخل حدود الحضور', 'Monthly overtime within attendance', '加班在出勤范围内'),
    ('اعتماد كشف الرواتب', 'Payroll register approved', '批准工资表'),
    ('إرسال كشف الرواتب إلى المالية', 'Payroll register sent to finance', '工资表已送财务'),
    ('قفل حسابات عادت للظهور بعد الاسترجاع', 'Accounts that reappeared after the restore were locked', '恢复后重新出现的账户已锁定'),
    ('تسجيل عودة من إجازة', 'Return from leave registered', '登记休假返岗'),
    ('إرجاع أسبوع جدول الأمن', 'Schedule week returned', '退回安保排班周'),
    ('تسوية جزئية لبند بواسطة مديونية', 'Staff action partly settled by a debt', '以欠款部分结清员工事项'),
    ('تسوية بند بواسطة مديونية', 'Staff action settled by a debt', '以欠款结清员工事项'),
    ('قرار في تعارض مزامنة', 'Sync conflict decision', '同步冲突决定'),
    ('معرّف الجهاز مستخدم بالفعل', 'Device id already in use', '设备标识已被使用'),
    ('تعبئة معرّفات المزامنة', 'Sync ids backfilled', '回填同步标识'),
    ('قبول نموذج ربط جهاز', 'Device pairing form accepted', '接受设备配对表单'),
    ('قيمة الجهاز الرئيسي استبدلت قيمة الجهاز', 'Main value overwrote the device value', '主库值覆盖设备值'),
    ('تخطي سجل عند سحب المزامنة', 'Pull row skipped', '拉取时跳过一行'),
    ('إصلاح المزامنة مطلوب بعد الاسترجاع', 'Sync repair required after the restore', '恢复后需要修复同步'),
    ('إقفال شهر إجازات اصطناعي', 'Synthetic leave month closed', '关闭模拟休假月份'),
    ('انتقال سنة إجازة اصطناعي', 'Synthetic leave year transition', '模拟休假年度切换'),
    ('تسجيل عودة اصطناعية', 'Synthetic return registered', '登记模拟返岗'),
    ('ربط محادثة تنبيهات تيليجرام', 'Telegram alerts chat bound', '绑定 Telegram 提醒会话'),
    ('ضبط تنبيهات تيليجرام', 'Telegram alerts configured', '配置 Telegram 提醒'),
    ('إنشاء رابط ربط تيليجرام', 'Telegram bind link created', '创建 Telegram 绑定链接'),
    ('تغيّر الحقل نفسه بقيمتين مختلفتين: واحدة على هذا الجهاز وواحدة على الجهاز الرئيسي', 'The same field was changed to two different values: one on this device, one on the main device', '同一字段被改成两个不同的值：一个在本设备上，一个在主库上'),
    ('السجل حُذف على هذا الجهاز وعُدّل على الجهاز الرئيسي', 'The record was deleted on this device and edited on the main device', '该记录在本设备上被删除，却在主库上被修改'),
    ('تعديل على سجل محذوف', 'Edit on a deleted record', '修改已删除的记录'),
    ('إنشاء سجل يحمل مفتاح سجل محذوف', 'New record carrying the key of a deleted one', '新建记录使用了已删除记录的键'),
    ('قيمتان مختلفتان تحملان المعرّف الفريد نفسه', 'Two different values share the same unique identifier', '两个不同的值共用同一个唯一标识'),
]:
    EN[_ar] = _en
    ZH[_ar] = _zh

# The five action labels corrected on review: the label says what happened and what the owner
# must do next, and an action label starts with a verb.
for _ar, _en, _zh in [
    ('قفل حسابات ظهرت بعد الاسترجاع — تُفتح يدوياً', 'Accounts that reappeared after the restore were locked and must be opened by hand', '恢复后出现的账户已锁定，需手动开启'),
    ('تنبيه بشأن المادة 125 من قانون العمل', 'Warning about Article 125 of the Labour Law', '关于劳动法第 125 条的提示'),
    ('استبدال قيمة الجهاز بقيمة الجهاز الرئيسي', 'Device value replaced by the main value', '用主库值替换设备值'),
    ('حفظ أقسام مقسِّم الوقت الإضافي', 'Overtime divisor departments saved', '保存加班除数部门'),
    ('تعذّر تطبيق بند في المسير', 'A payroll entry could not be applied', '工资条目未能应用'),
    ('تغيّر نطاق المزامنة', 'Sync scope changed', '同步范围已更改'),
    ('طلب تحديث نطاق المزامنة', 'Sync scope refresh requested', '已请求刷新同步范围'),
    ('تحديث نطاق المزامنة', 'Sync scope refreshed', '同步范围已刷新'),
    ('تغيّرت تعريفات الصلاحيات', 'Permission definitions changed', '权限定义已更改'),
    ('طُلب تحديث كامل للبيانات', 'A full refresh of the data was requested', '已请求完整刷新数据'),
    ('الجهاز الرئيسي هو المرجع، فحلّت قيمته محل قيمة الجهاز', 'The main device is the reference, so its value replaced the device value', '主设备为基准，因此其值替换了设备值'),
    ('الورقة أطول من صفحة واحدة، فلم تُطبع. قصّر النصوص ثم أعد المحاولة.', 'The sheet is longer than one page, so it was not printed. Shorten the text and try again.', '表格超过一页，未能打印。请缩短文字后重试。'),
    ('راجع أقسام ٩ ساعات.', 'Check the nine-hour departments.', '请检查九小时部门。'),
    ('سجل الإجازة غير موجود أو ليس مسودة.', 'The leave record does not exist or is not a draft.', '请假记录不存在或不是草稿。'),
    ('تعذرت التسوية السنوية. راجع مصدر السنة والرصيد والجلسة؛ لا توجد تسوية جديدة محفوظة.', 'The annual settlement could not be completed. Check the year source, the balance and the session; no new settlement was saved.', '年度结算未能完成。请检查年度来源、余额和会话；未保存新的结算。'),
    ('تعذر حفظ التقرير: الصيغة المطلوبة لازم تكون Excel أو PDF، أو إن الملف طالع فاضي. أعد توليد التقرير من الشاشة وحاول تاني.', 'The report could not be saved: the format asked for must be Excel or PDF, or the file came out empty. Generate the report again from the screen and try again.', '无法保存报表：所请求的格式不是 Excel 或 PDF，或文件为空。请从页面重新生成报表后重试。'),
    ('سجل تغييرات الراتب غير متسق: القيمة اللي في ملف الموظف مش مطابقة لآخر تغيير مسجّل، فمش ممكن نحدد راتبه في أول الشهر. راجع سجل التغييرات (تاريخ السريان والقيمة القديمة والجديدة) وصحّحه، وبعدين ابني الكشف تاني.', 'The salary change history is inconsistent: the value stored in the employee record does not match the latest recorded change, so the salary at the start of the month cannot be determined. Review the change history (effective date, old and new value), correct it, then build the sheet again.', '薪资变更记录不一致：员工档案中的金额与最新记录的变更不符，因此无法确定月初薪资。请检查变更记录（生效日期、旧值与新值），修正后重新生成工资表。'),
    ('مفيش قسم نشط اسمه قسم الأمن، فمش ممكن نحدد موظفي الأمن. من شاشة الموظفين ← الأقسام، أنشئ قسمًا اسمه Security أو Security Dept أو الأمن، أو غيّر اسم قسم الأمن إلى أحد الأسماء دي، وتأكد إنه نشط، وبعدين أعد المحاولة.', 'No active department is the security department, so the security staff cannot be identified. On the employees screen under Departments, create a department named Security, Security Dept or Security Department, or rename the security department to one of those names, make sure it is active, then try again.', '没有在职的安保部门，因此无法确定安保员工。请在员工页面的「部门」中新建名为 Security、Security Dept 或 Security Department 的部门，或将安保部门改为上述名称并设为启用，然后重试。'),
    ('تطابق ثلاثي — معتمد تلقائيًا', 'Three-source match - approved automatically', '三方匹配——自动批准'),
    ('مراجعة بشرية بإيصال حضور', 'Human review with an attendance receipt', '人工审核并附考勤回执'),
    ('يوم مسجَّل من ملف القسم', 'Day recorded from the department workbook', '按部门工作簿记录的日期'),
    ('مصدر الحكم', 'Approval source', '批准来源'),
    ('مش قادر أحدد إن اليوم راحة — ناقص الجدول أو ملف القسم.', 'I cannot tell whether this day is a rest day: the shift schedule or the department file is missing.', '无法判断这一天是否为休息日：缺少排班表或部门文件。'),
    ('اعتماد يوم راحة', 'Rest day approved', '休息日批准'),
    ('اعتمد مسؤول الموارد البشرية يوم راحة مطابقًا: المصادر الثلاثة متطابقة، ولا بصمة على اليوم، ولم يُسجل وقت ولا دقائق عمل.', 'HR approved a matching rest day: the three sources agreed, the day carries no punch, and no clock time or worked minute is recorded.', '人力资源批准了匹配的休息日：三个来源一致，当日无打卡记录，也未记录时间或工作时长。'),
    ('رمز اليوم', 'Day code', '当日代码'),
    ('حفظ قرار اليوم', 'Save the day decision', '保存当日决定'),
    ('غياب بدون أجر (خصم)', 'Absence without pay (deduction)', '无薪缺勤（扣款）'),
    ('وقت الدخول (لازم مع «حاضر»)', 'Clock-in time (required with Present)', '上班时间（选择「出勤」时必填）'),
    ('وقت الخروج (لازم مع «حاضر»)', 'Clock-out time (required with Present)', '下班时间（选择「出勤」时必填）'),
    ('قرار يوم بلا اعتماد: اختر رمز اليوم واكتب السبب. «حاضر» يحتاج وقتَي الدخول والخروج هنا، والباقي لا يحتاج وقتًا.', 'A day decision without approval: choose the day code and write the reason. Present needs both the clock-in and the clock-out time here; the other codes need no time.', '未批准的当日决定：选择当日代码并填写原因。「出勤」需要在此填写上班和下班时间，其他代码不需要时间。'),
    ('تعذر حفظ قرار اليوم. «حاضر» يحتاج وقتَي دخول وخروج صحيحين، وباقي الرموز تحتاج رمزًا وسببًا. راجع القيم ثم أعد المحاولة.', 'The day decision could not be saved. Present needs a valid clock-in and clock-out time, and the other codes need a code and a reason. Check the values and try again.', '无法保存当日决定。「出勤」需要有效的上班和下班时间，其他代码需要代码和原因。请核对后重试。'),
    ('حُفظ قرار اليوم. لم يُعد اليوم من قائمة المراجعة.', 'The day decision was saved. The day is no longer on the review list.', '当日决定已保存。该日不再出现在审核列表中。'),
    ('الدخول والخروج — لازمين مع «حاضر»', 'Clock in and clock out: both required with Present', '上班和下班：选择「出勤」时两者都必填'),
    ('الخروج', 'Clock out', '下班'),
    ('الراتب الأساسي أكبر من الحد المسموح وهو مليون جنيه. راجع الراتب في ملف الموظف قبل إصدار الشهادة.', 'The basic salary is above the permitted ceiling of one million pounds. Check the salary in the employee file before issuing the certificate.', '基本工资超过允许上限一百万埃镑。请在签发证明前核对员工档案中的工资。'),
    ('أساس سنة الإجازة المعتمد دلوقتي هو السنة الميلادية، ومينفعش يتغيّر من الشاشة دي.', 'The approved leave-year basis is the calendar year at the moment, and it cannot be changed from this screen.', '当前批准的休假年度基准是公历年，无法从此页面更改。'),
    ('إيصال الفتحة المحفوظ تالف. أعد إنشاء المراجعة من المصدر.', 'The saved opening receipt is damaged. Create the review again from the source.', '已保存的期初凭证已损坏。请从来源重新创建审核。'),
    ('اختر أساس الصرف النقدي صراحةً قبل الحفظ.', 'Choose the cash payout basis explicitly before saving.', '保存前请明确选择现金支付基准。'),
    ('اختيار المصدر اتغيّر. راجع المصدر الحالي الأول وبعدين احفظ.', 'The source selection changed. Review the current source first, then save.', '来源选择已更改。请先核对当前来源，然后再保存。'),
    ('اكتب سبب التعديل، وبحد أقصى ألف حرف.', 'Write the reason for the change, up to one thousand characters.', '请填写修改原因，最多一千个字符。'),
    ('اكتب سبب التعديل، وبحد أقصى ألفين حرف.', 'Write the reason for the change, up to two thousand characters.', '请填写修改原因，最多两千个字符。'),
    ('الأيام اتغيّرت بعد ما راجعت الإجمالي. راجع الأيام الحالية من جديد قبل التحديث.', 'The days changed after you reviewed the total. Review the current days again before updating.', '在您核对合计后，天数已发生变化。请在更新前重新核对当前天数。'),
    ('الإيصال اللي بتحاول تأكيده مش تابع لبند المرتب ده. افتح الصفحة من جديد.', 'The receipt you are confirming does not belong to this payroll item. Open the page again.', '您要确认的凭证不属于此工资项目。请重新打开页面。'),
    ('الاختيار المعتمد مش محدد. افتح الصفحة من جديد.', 'The approved choice is not set. Open the page again.', '尚未确定已批准的选项。请重新打开页面。'),
    ('الاختيار ده اتعمله اعتماد قبل كده بمراجعة مختلفة. راجع الإيصال المحفوظ.', 'This choice was approved before with a different review. Check the saved receipt.', '该选项此前已用不同的审核批准过。请核对已保存的凭证。'),
    ('الاعتماد محتاج بصمة المراجعة. أعد فتح المراجعة وحاول تاني.', 'Approval needs the review fingerprint. Open the review again and try again.', '批准需要审核指纹。请重新打开审核后重试。'),
    ('الاعتماد محتاج مراجعة صريحة: افتح المسودة، راجعها، وبعدين اضغط تأكيد.', 'Approval needs an explicit review: open the draft, review it, then press confirm.', '批准需要明确的审核：打开草稿，核对后再点击确认。'),
    ('البند ده اتصرف خلاص، فمينفعش يتسجل له أجر يومي.', 'This item has already been paid, so a daily wage cannot be recorded against it.', '该项目已支付，无法再登记日工资。'),
    ('البيانات الجاية من الشاشة فيها خانة مكررة أو زيادة. أعد تحميل الصفحة وحاول تاني.', 'The data coming from the screen has a repeated or extra field. Reload the page and try again.', '页面提交的数据中有重复或多余的字段。请重新加载页面后重试。'),
    ('البيانات الجاية من الشاشة مش كاملة أو فيها خانة زيادة. أعد تحميل الصفحة وحاول تاني.', 'The data coming from the screen is incomplete or has an extra field. Reload the page and try again.', '页面提交的数据不完整或含有多余字段。请重新加载页面后重试。'),
    ('البيانات الجاية من الشاشة مش كاملة. أعد تحميل الصفحة وحاول تاني.', 'The data coming from the screen is incomplete. Reload the page and try again.', '页面提交的数据不完整。请重新加载页面后重试。'),
    ('البيانات الجاية من الشاشة مش مطابقة لخاناتها. أعد تحميل الصفحة وحاول تاني.', 'The data coming from the screen does not match its fields. Reload the page and try again.', '页面提交的数据与其字段不匹配。请重新加载页面后重试。'),
    ('البيانات الجاية من شاشة الأثر مش كاملة. أعد تحميل الصفحة وحاول تاني.', 'The data coming from the impact screen is incomplete. Reload the page and try again.', '影响页面提交的数据不完整。请重新加载页面后重试。'),
    ('البيانات الجاية من شاشة الأثر مش مطابقة لخاناتها. أعد تحميل الصفحة وحاول تاني.', 'The data coming from the impact screen does not match its fields. Reload the page and try again.', '影响页面提交的数据与其字段不匹配。请重新加载页面后重试。'),
    ('التصحيح محتاج سبب مكتوب صراحةً.', 'A correction needs a written reason, stated explicitly.', '更正需要明确填写书面原因。'),
    ('الحفظ محتاج تأكيد صريح وسبب مكتوب. راجع المجموعة وعلّم على التأكيد.', 'Saving needs an explicit confirmation and a written reason. Review the group and tick the confirmation.', '保存需要明确确认和书面原因。请核对本组并勾选确认。'),
    ('الرصيد الافتتاحي لازم يتكتب رقم عادي من غير رموز ولا حروف.', 'The opening balance must be a plain number, with no symbols or letters.', '期初余额必须填写纯数字，不能含符号或字母。'),
    ('الرصيد الافتتاحي لازم يكون رقم موجب.', 'The opening balance must be a positive number.', '期初余额必须是正数。'),
    ('الساعات أكتر من المتاح في اليوم، فلازم سبب مكتوب.', 'The hours are more than the day allows, so a written reason is required.', '工时超过当日可用工时，因此必须填写书面原因。'),
    ('الساعات المدخلة لازم تكون موجبة ومسجلة زي ما هي، من غير تقريب.', 'The hours entered must be positive and recorded exactly as entered, without rounding.', '录入的工时必须为正数，并按原样记录，不得四舍五入。'),
    ('الساعات لازم تكون بحد أقصى ست خانات عشرية، من غير تقريب.', 'The hours must carry at most six decimals, without rounding.', '工时最多六位小数，不得四舍五入。'),
    ('الساعات لازم تكون رقم بحد أقصى ست خانات عشرية، من غير تقريب.', 'The hours must be a number with at most six decimals, without rounding.', '工时必须是数字，且最多六位小数，不得四舍五入。'),
    ('السياسة الأساسية اتغيّرت بعد ما فتحت الشاشة. راجع النسخة الجديدة قبل الحفظ.', 'The base policy changed after you opened the screen. Review the new version before saving.', '在您打开页面后，基础政策已变更。请在保存前核对新版本。'),
    ('السياسة اللي بتحاول تعدّلها مش معروفة للنظام. افتح الصفحة من جديد.', 'The policy you are trying to edit is not known to the system. Open the page again.', '系统不认识您要修改的政策。请重新打开页面。'),
    ('الشاشة مشغولة بتغيير تاني. استنى لحظة وحاول تاني.', 'The screen is busy with another change. Wait a moment and try again.', '页面正在处理另一项修改。请稍候再试。'),
    ('الشهر مش مظبوط. اختر شهر صحيح وحاول تاني.', 'The month is not right. Choose a valid month and try again.', '月份不正确。请选择有效月份后重试。'),
    ('العملية المطلوبة مش معروفة للنظام. أعد تحميل الصفحة وحاول تاني.', 'The system does not recognise the requested operation. Reload the page and try again.', '系统无法识别所请求的操作。请重新加载页面后重试。'),
    ('آخر تاريخ سريان', 'Last effective date', '最后生效日期'),
    ('القسم المختار مش موجود. اختر قسم من القائمة.', 'The selected department does not exist. Choose a department from the list.', '所选部门不存在。请从列表中选择部门。'),
    ('القسم المختار مش موجود. اختار قسم من القائمة.', 'The selected department does not exist. Choose a department from the list.', '所选部门不存在。请从列表中选择部门。'),
    ('اللي اتحفظ مش مطابق للمعاينة، فما اتعتمدش حاجة. راجع النسخة المحفوظة.', 'What was saved does not match the preview, so nothing was approved. Check the saved version.', '已保存的内容与预览不一致，因此未批准任何内容。请核对已保存的版本。'),
    ('المجموعة اللي بتراجعها اتغيّرت أو مش موجودة. افتح الشاشة من جديد.', 'The group you are reviewing changed or no longer exists. Open the screen again.', '您正在核对的组已变更或不存在。请重新打开页面。'),
    ('المراجعة أكبر من حد المعاينة. قلّل الفترة أو عدد الموظفين وحاول تاني.', 'The review is larger than the preview limit. Shorten the period or reduce the number of employees and try again.', '审核范围超过预览上限。请缩短期间或减少员工人数后重试。'),
    ('المراجعة قديمة. راجع من جديد قبل الاعتماد.', 'The review is out of date. Review again before approving.', '审核已过期。请在批准前重新核对。'),
    ('المرجع اللي بتحاول تفتحه مش معروف للنظام. افتح الصفحة من جديد.', 'The system does not recognise the reference you are opening. Open the page again.', '系统无法识别您要打开的参照。请重新打开页面。'),
    ('المسودة اللي بتحاول تعتمدها مش معروفة للنظام. افتح الصفحة من جديد.', 'The system does not recognise the draft you are approving. Open the page again.', '系统无法识别您要批准的草稿。请重新打开页面。'),
    ('المسودة اللي بتراجعها مش موجودة أو اتغيّرت. افتح المسودة من جديد.', 'The draft you are reviewing does not exist or has changed. Open the draft again.', '您正在核对的草稿不存在或已变更。请重新打开草稿。'),
    ('المسودة المحفوظة تالفة ومحتاجة إعادة إنشاء.', 'The saved draft is damaged and needs to be created again.', '已保存的草稿已损坏，需要重新生成。'),
    ('المسودة المحفوظة مش متطابقة مع صيغتها المعتمدة. أعد إنشاء المسودة من جديد.', 'The saved draft does not match its approved format. Create the draft again.', '已保存的草稿与其批准格式不一致。请重新生成草稿。'),
    ('المسير اللي البند ده تابع له مش موجود. ارجع لمسير الرواتب.', 'The payroll run this item belongs to does not exist. Go back to the payroll run.', '该项目所属的工资批次不存在。请返回工资批次。'),
    ('المصدر اتبدل. راجع الاختيار الحالي صراحةً قبل الحفظ.', 'The source was replaced. Review the current choice explicitly before saving.', '来源已被替换。请在保存前明确核对当前选择。'),
    # The sentence named (annual, work, sick); the code and the department workbook both use A/W/H, which are
    # annual leave, weekly rest and an official holiday, and no leave type called "work" exists in the system.
    # The sentence was wrong, not the rule (correct the sentence, do not ask Mo).
    ('المصدر المعتمد لازم يغطي التصنيفات التلاتة (سنوية، راحة أسبوعية، عطلة رسمية) كاملة.', 'The approved source must cover all three leave types (annual, weekly rest, official holiday) in full.',
     '批准的来源必须完整涵盖三种分类（年假、每周休息、法定假日）。'),
    ('المصدر المعتمد لازم يكون لنفس الموظف ونفس تاريخ الأساس ونفس السبب.', 'The approved source must be for the same employee, the same basis date and the same reason.', '批准的来源必须属于同一员工、同一基准日期和同一原因。'),
    ('المصدر المعتمد مش مطابق لبصمته. أعد المراجعة.', 'The approved source does not match its fingerprint. Review it again.', '批准的来源与其指纹不一致。请重新审核。'),
    ('المصدر المعتمد مش من الحالة الحالية للنظام. أعد المراجعة بعد آخر استعادة.', "The approved source is not from the system's current state. Review again after the last restore.", '批准的来源并非系统当前状态。请在最近一次恢复后重新审核。'),
    ('المعاينة اللي بتوافق عليها مش النسخة الحالية. افتح المعاينة من جديد وراجعها.', 'The preview you are approving is not the current version. Open the preview again and review it.', '您要批准的预览不是当前版本。请重新打开预览并核对。'),
    ('المعاينة مش اتعملت بسبب مشكلة في البيانات المحفوظة. أعد تحميل الصفحة، ولو تكرر راجع الأدمن.', 'The preview could not be built because of a problem in the saved data. Reload the page, and if it happens again check with the system administrator.', '由于已保存数据出现问题，预览未能生成。请重新加载页面，如再次出现请联系运行管理员。'),
    ('المقارنة أكبر من الحد المسموح للمراجعة المحفوظة. راجع شهر أقصر أو قسم الملف.', 'The comparison is larger than the limit for a saved review. Use a shorter month or split the file by department.', '比对范围超过已保存审核的上限。请选择更短的月份或按部门拆分文件。'),
    ('الملف اللي رفعته مش نسخة أصلية من الملف اللي نزّلته. نزّل الملف من الشاشة تاني وارفعه زي ما هو.', 'The file you uploaded is not the original copy of the file you downloaded. Download it from the screen again and upload it unchanged.', '您上传的文件不是所下载文件的原始副本。请从页面重新下载，并按原样上传。'),
    ('الملف مش مقروء كملف Excel سليم. تأكد إنه نفس الملف اللي نزّلته من غير تعديل.', 'The file cannot be read as a valid Excel file. Make sure it is the same file you downloaded, unchanged.', '该文件无法作为有效的 Excel 文件读取。请确认它与您下载的文件完全相同，未作修改。'),
    ('الملف ناقص أجزاء. ارفع الملف الكامل اللي نزّلته من الشاشة من غير ما تقصّه.', 'The file is missing parts. Upload the complete file you downloaded from the screen, without cutting it.', '文件缺少部分内容。请上传您从页面下载的完整文件，不要裁剪。'),
    ('الموظف اللي بتحاول تفسّر رصيده مش موجود. افتح المصدر من جديد.', 'The employee whose balance you are explaining does not exist. Open the source again.', '您要解释余额的员工不存在。请重新打开来源。'),
    ('الموظف لازم يكون موجود وعلى رأس العمل. راجع اختيار الموظف.', 'The employee must exist and still be at work. Check the employee you chose.', '员工必须存在且仍在职。请核对所选员工。'),
    ('اليوم ده مش جوه فترة المسير. اختار يوم من الشهر نفسه.', "This day is not inside the payroll run's period. Choose a day from the same month.", '该日期不在工资批次期间内。请选择同一个月内的日期。'),
    ('بند المرتب ده مش موجود. ارجع لمسير الرواتب وافتح البند من هناك.', 'This payroll item does not exist. Go back to the payroll run and open the item there.', '该工资项目不存在。请返回工资批次并在那里打开该项目。'),
    ('بيانات المصدر المحفوظة مش مطابقة لبصمتها. أعد مراجعة المصدر قبل الحفظ.', 'The saved source data does not match its fingerprint. Review the source again before saving.', '已保存的来源数据与其指纹不一致。请在保存前重新核对来源。'),
    ('تاريخ ميلاد الموظف مش مسجل، وسنوات التأمين مش كافية لحسم الفئة.', "The employee's date of birth is not recorded, and the insurance years are not enough to settle the category.", '未登记员工的出生日期，且保险年限不足以确定类别。'),
    ('تحديث إجمالي الشهر محتاج مراجعة صريحة: راجع الأيام الحالية وعلّم على خانة التأكيد.', 'Updating the month total needs an explicit review: review the current days and tick the confirmation box.', '更新当月合计需要明确审核：请核对当前天数并勾选确认框。'),
    ('تصنيف أيام الحضور ناقص. أعد استيراد الحضور.', 'The attendance days are not fully classified. Import the attendance again.', '考勤天数的分类不完整。请重新导入考勤。'),
    ('تصنيف الإجازة اتغيّر بعد المراجعة. راجع المصدر من جديد.', 'The leave classification changed after the review. Review the source again.', '休假分类在审核后已变更。请重新核对来源。'),
    ('تواريخ الخدمة مش متسقة مع أيام التوظيف. راجع بيانات الخدمة.', 'The service dates are not consistent with the employment days. Check the service record.', '服务日期与在职天数不一致。请核对服务记录。'),
    ('جلستك اتغيّرت. سجّل الدخول من جديد.', 'Your session changed. Sign in again.', '您的会话已变更。请重新登录。'),
    ('حدود تنبيه المرض لازم تكون أرقام صحيحة موجبة ومختلفة عن بعضها.', 'The sick-leave alert limits must be positive whole numbers, and different from each other.', '病假提醒的界限必须是正整数，且彼此不同。'),
    ('خانة من خانات السياسة وصلت بقيمة غير مفهومة. أعد تحميل الصفحة وحاول تاني.', 'One of the policy fields arrived with a value that cannot be read. Reload the page and try again.', '政策字段中有一项的值无法识别。请重新加载页面后重试。'),
    ('سجل الحضور مش مطابق لأيام الخدمة. راجع استيراد الحضور.', 'The attendance record does not match the service days. Check the attendance import.', '考勤记录与服务天数不一致。请核对考勤导入。'),
    ('سجل خدمة الموظف ناقص، فالأيام مش محسومة. راجع بيانات الخدمة.', "The employee's service record is incomplete, so the days are not settled. Check the service record.", '员工的服务记录不完整，天数尚未确定。请核对服务记录。'),
    ('سنة السريان لازم تكون أربعة أرقام، أو تسيبها فاضية.', 'The effective year must be four digits, or left empty.', '生效年份必须是四位数字，或留空。'),
    ('سنوات التأمين مش مسجلة للموظف ده. أدخلها في شاشة سنوات التأمينات.', 'The insurance years are not recorded for this employee. Enter them on the insurance years screen.', '该员工未登记保险年限。请在保险年限页面录入。'),
    ('شهر الإجازات ده مقفول، فمينفعش يتسجل له أجر يومي.', 'This leave month is closed, so a daily wage cannot be recorded against it.', '该休假月份已关闭，无法登记日工资。'),
    ('صفر ساعات بيصحّح قرار قديم بس. لو اليوم مفيهوش أجر إضافي، متسجلوش من الأساس.', 'Zero hours only corrects an earlier decision. If the day has no overtime, do not record it at all.', '零小时只用于更正此前的决定。如果该日没有额外工资，就不要登记。'),
    ('طريقة الدفع اللي مختارة مش معروفة. اختر طريقة من القائمة.', 'The payment method selected is not recognised. Choose a method from the list.', '所选付款方式无法识别。请从列表中选择一种方式。'),
    ('فئة الإجازة السنوية المحسوبة مش من الفئات المعتمدة (١٥ أو ٢١ أو ٣٠ أو ٤٥). راجع بيانات الموظف.', "The calculated annual-leave category is not one of the approved ones (15, 21, 30 or 45). Check the employee's record.", '计算所得的年假档级不属于批准档级（15、21、30 或 45）。请核对员工资料。'),
    ('في أيام حضور غير محسومة أو متعارضة للموظف ده. احسمها الأول وبعدين ارجع للشاشة.', 'This employee has attendance days that are unsettled or in conflict. Settle them first, then come back to the screen.', '该员工有未确定或相互冲突的考勤天数。请先处理，然后再返回此页面。'),
    ('في حد تنبيه متكرر. كل حد لازم يكون مختلف عن اللي بعده.', 'There is a repeated alert limit. Each limit must differ from the next.', '提醒界限有重复。每个界限必须与下一个不同。'),
    ('فيه أيام عمل مش معروفة، فمش ممكن نحسب أثر السياسة. راجع أيام العمل الأول.', 'Some working days are unknown, so the policy impact cannot be calculated. Check the working days first.', '部分工作日未知，无法计算政策影响。请先核对工作日。'),
    ('فيه إيصال فتحة مسجّل بالفعل للموظف ده. استخدم تعديل مُراجَع بدل فتحة جديدة.', 'An opening receipt is already recorded for this employee. Use a reviewed adjustment instead of a new opening.', '该员工已有期初凭证。请使用经审核的调整，而不要新建期初。'),
    ('فيه حركات مسجّلة على الأرصدة دي بالفعل، ومش بنعتبرها مكافئة. استخدم تعديل مُراجَع.', 'Entries are already recorded against these balances, and they do not count as offsetting them. Use a reviewed adjustment.', '这些余额上已有记录，且不视为已抵销。请使用经审核的调整。'),
    ('فيه سجلات إجازات مسجّلة على الأرصدة دي، ومش بنعتبرها منعكسة. استخدم تعديل مُراجَع.', 'Leave records are already posted against these balances, and they do not count as reversed. Use a reviewed adjustment.', '这些余额上已有休假记录，且不视为已冲销。请使用经审核的调整。'),
    ('كشف الرواتب لسه ما اتعتمدش من المدير المالي. سجّل الاستلام بعد الاعتماد.', 'The payroll register has not been approved by the finance manager yet. Record the receipt after approval.', '工资表尚未经财务经理批准。请在批准后登记签收。'),
    ('اعتماد الكشف من المدير المالي بس. سجّل الدخول بحساب المدير المالي واعتمد الكشف من هناك.', 'Only the finance manager approves the register. Sign in with the finance manager account and approve it there.', '只有财务经理可以批准工资表。请使用财务经理账号登录后再批准。'),
    ('الموارد البشرية لسه ما بعتتش الكشف للمالية. ابعت الكشف للمالية من نفس المسير، وبعدها اعتمده.', 'HR has not sent the register to finance yet. Send the register to finance from this run, then approve it.', '人事尚未将工资表发送给财务。请从该工资表发送给财务后再批准。'),
    ('الكشف ده معتمد خلاص، ومفيش اعتماد تاني عليه. افتح المسير لو محتاج تشوف الدفعات المسجلة.', 'This register is already approved and cannot be approved again. Open the run to see the recorded payments.', '该工资表已获批准，不能重复批准。如需查看已记录的付款，请打开工资表。'),
    ('المسير مش في حالة تسمح باعتماد الكشف. لازم المسير يكون معتمد أو مقفول قبل اعتماد الكشف.', 'The run is not in a state that allows register approval. The run must be approved or closed before the register is approved.', '工资表状态不允许批准签收表。必须先批准或关闭工资表，才能批准签收表。'),
    ('مرجع التصدير مش معروف للنظام. افتح شاشة ملفات الأقسام من جديد واختار التصدير من القائمة، وبعدها ارفع الملف المرتجع.', 'The export reference is not known to the system. Open the department files screen again, choose the export from the list, then upload the returned file.', '系统不认识该导出标识。请重新打开部门文件页面，从列表中选择该导出，然后上传退回文件。'),
    ('الملف المرتجع فاضي أو أكبر من الحجم المسموح. ارفع ملف القسم المرتجع زي ما استلمته من غير إضافات.', 'The returned file is empty or larger than the allowed size. Upload the department file exactly as you received it, with nothing added.', '退回文件为空或超出允许大小。请按收到的原样上传部门文件，不要添加任何内容。'),
    ('التصدير ده مش مسجل في النظام أو سجله اتغير. اعمل تصدير جديد للملف، وبعدها ارفع المرتجع عليه.', 'This export is not recorded in the system, or its record changed. Create a new export for the file, then upload the return against it.', '该导出未在系统中记录，或其记录已变更。请为文件重新导出，然后针对它上传退回文件。'),
    ('ملف التصدير الأصلي مش موجود. اعمل تصدير جديد للملف قبل ما ترفع المرتجع.', 'The original export file is missing. Create a new export for the file before uploading the return.', '原始导出文件不存在。请先为文件重新导出，再上传退回文件。'),
    ('الملف المصدَّر من نسخة استعادة قديمة. اعمل تصدير جديد بعد آخر استعادة، وبعدها ارفع المرتجع.', 'This export belongs to an earlier restore. Create a new export after the last restore, then upload the return.', '该导出来自较早的恢复点。请在最近一次恢复后重新导出，再上传退回文件。'),
    ('بيانات المصدر اتغيرت بعد التصدير. اعمل تصدير جديد للملف وراجعه، وبعدها ارفع المرتجع.', 'The source data changed after the export. Create a new export for the file, review it, then upload the return.', '导出后源数据已变更。请重新导出该文件并复核，然后上传退回文件。'),
    ('سجل الملف المصدَّر مش مطابق. اعمل تصدير جديد للملف قبل ما ترفع المرتجع.', 'The export record does not match itself. Create a new export for the file before uploading the return.', '导出记录不一致。请先重新导出该文件，再上传退回文件。'),
    ('الملف المرتجع فيه مشاكل عامة أو مشاكل في أيام لسه ما اتحلتش. حل المشاكل الظاهرة على الشاشة، وبعدها ارفع الملف تاني.', 'The returned file still has unresolved issues, either general or on specific days. Resolve the issues shown on the screen, then upload the file again.', '退回文件仍有未解决的问题（整体或某几天）。请先解决页面上显示的问题，再重新上传文件。'),
    ('الملف اللي اترفع مش ملف Excel صالح. ارفع نفس الملف المرتجع اللي استلمته من القسم.', 'The uploaded file is not a valid Excel file. Upload the same returned file you received from the department.', '上传的文件不是有效的 Excel 文件。请上传从部门收到的原退回文件。'),
    ('لازم ترفع ملف القسم وملف البصمة، وكل ملف لازم يكون في حدود الحجم المكتوب جنب الخانة.', 'You must upload the department workbook and the fingerprint file, and each one must be within the size printed next to the field.', '必须上传部门工作簿和指纹文件，且每个文件必须在输入框旁标注的大小范围内。'),
    ('مرجع التصدير مش معروف للنظام. افتح الشاشة من جديد.', 'The system does not recognise the export reference. Open the screen again.', '系统无法识别导出参照。请重新打开页面。'),
    ('مرجع المصدر المحفوظ مش مطابق. أعد فتح المجموعة من جديد.', 'The saved source reference does not match. Open the group again.', '已保存的来源参照不一致。请重新打开该组。'),
    ('مصادر الأرصدة اللي مختارة مش متطابقة أو مش متاحة. راجع اختيار المصدر وحاول تاني.', 'The balance sources you chose do not match or are not available. Check the source choice and try again.', '所选的余额来源不一致或不可用。请核对来源选择后重试。'),
    ('مصدر المراجعة اتغيّر بعد ما راجعته. راجع المصدر الحالي من جديد.', 'The review source changed after you reviewed it. Review the current source again.', '审核来源在您核对后已变更。请重新核对当前来源。'),
    ('معدل القسمة (٨ أو ٩) مش محدد للبند ده. راجع إعداد البند.', "The divisor (8 or 9) is not set for this item. Check the item's settings.", '该项目未设置除数（8 或 9）。请核对该项目的设置。'),
    ('مفيش حضور معتمد ومتسق في اليوم ده، فمينفعش يتسجل أجر إضافي عليه.', 'There is no approved, consistent attendance on this day, so overtime cannot be recorded against it.', '当天没有已批准且一致的考勤，无法登记加班。'),
    ('مفيش مبلغ متبقي على القسيمة دي. راجع المدفوع قبل ما تسجّل استلام.', 'No amount remains on this instalment. Check what was paid before recording a receipt.', '该分期已无剩余金额。请在登记签收前核对已付金额。'),
    ('ملف البصمة فيه تعارض هوية محتاج مراجعة. راجع الموظفين المتعارضين قبل المقارنة.', 'The fingerprint file has an identity conflict that needs review. Check the conflicting employees before the comparison.', '指纹文件存在需要审核的身份冲突。请在比对前核对这些员工。'),
    ('نوع الإجازة السنوية مش معرّف في النظام. راجع إعدادات الإجازات.', 'The annual leave type is not defined in the system. Check the leave settings.', '系统中未定义年假类型。请核对休假设置。'),
    ('دليل تاريخي مش تابع للشهر المختار. راجع بيانات الشهر.', "Historical evidence does not belong to the chosen month. Check the month's data.", '历史依据不属于所选月份。请核对本月数据。'),
    ('المسير مش مفتوح للتعديل، فمينفعش يتسجل أجر يومي.', 'The payroll run is not open for editing, so a daily wage cannot be recorded.', '工资批次未开放编辑，无法登记日工资。'),
    ('التاريخ مش مظبوط. اختر تاريخ صحيح وحاول تاني.', 'The date is not right. Choose a valid date and try again.', '日期不正确。请选择有效日期后重试。'),
    ('النظام مشغول مؤقتًا، فلم يُحفظ أي تغيير. أعد المحاولة بعد لحظات.', 'The system is busy for a moment, so no change was saved. Try again in a moment.', '系统暂时繁忙，未保存任何更改。请稍后重试。'),
    ('قسم الأمن لازم يكون فيه موظفين نشطين، واثنين على الأقل. أكمل بيانات الموظفين أو راجع قسم الأمن.', 'The security department needs at least two active employees in it. Complete the employees’ data or check the security department.', '安保部门至少需要两名在职员工。请补全员工资料或检查安保部门。'),
    ('فيه رقم أو كود موظف متكرر لأكثر من موظف في قسم الأمن، فمش ممكن نعرف اليوم بتاع مين. راجع أرقام الموظفين.', 'An employee number or code is repeated for more than one employee in the security department, so the day cannot be attributed. Check the employee numbers.', '安保部门中有员工编号重复，无法确定该日属于哪位员工。请核对员工编号。'),
    ('أرقام موظفين قسم الأمن كلها بتوصل لنفس الموظف. راجع أرقام الموظفين في ملف الموظف.', 'The security department’s numbers all point to the same employee. Check the employee numbers in the employee file.', '安保部门的编号都指向同一名员工。请核对员工档案中的编号。'),
    ('مفيش أرقام موظفين مسجلة، فمش ممكن نربط ملف البصمة بالموظفين. سجّل كود الموظف أو رقم البصمة في ملف الموظف الأول.', 'No employee numbers are recorded, so the fingerprint file cannot be matched to employees. Record the employee code or fingerprint number in the employee file first.', '未登记任何员工编号，指纹文件无法与员工对应。请先在员工档案中登记员工代码或指纹编号。'),
    ('نوع ملف الحضور مش معروف. اختار تقرير البرنامج أو ملف البصمة.', 'The attendance file type is not recognised. Choose the program report or the fingerprint file.', '无法识别考勤文件类型。请选择程序报表或指纹文件。'),
    ('المشكلة اللي بتحاول تحلها مش موجودة في دفعة الاستيراد دي. افتح دفعة الاستيراد تاني.', 'The issue you are trying to resolve is not in this import batch. Open the import batch again.', '您要处理的问题不在该导入批次中。请重新打开导入批次。'),
    ('اليوم ده مش جاهز للاعتماد: فيه تعارض أو بيانات ناقصة. راجع اليوم قبل ما تعتمده.', 'This day is not ready for approval: it has a conflict or missing data. Review the day before approving it.', '该日尚不具备批准条件：存在冲突或数据缺失。请在批准前核对该日。'),
]:
    EN[_ar] = _en
    ZH[_ar] = _zh

# The sync status tables headed a column of table names as "الجدول", which the catalog already
# translates for the shift schedule; and a count of one read "1 Rows waiting" / "1 Values changed".
for _ar, _en, _zh in [
    ('اسم الجدول', 'Table name', '表名'),
    ('صف واحد مستني', 'Row waiting', '待处理行'),
    ('قيمة اتغيّرت بنسخة الجهاز الرئيسي', 'Value changed by the main device copy', '已由主设备副本更改的值'),
]:
    EN[_ar] = _en
    ZH[_ar] = _zh

# The refused-changes screen showed a device with an empty table and nothing said so.
for _ar, _en, _zh in [
    ('مفيش تعديلات مرفوضة على هذا الجهاز.', 'No refused changes on this device.', '此设备没有被拒绝的修改。'),
]:
    EN[_ar] = _en
    ZH[_ar] = _zh

# Wording the backend holds as data, not as a template string. A value with no entry here
# reaches the English and Chinese pages in Arabic: nothing raises it as a refusal and nothing lists it as a
# code, so no other group in the i18n gate can see it. A feature module that merges its own TEXT (schedules,
# three-way review) already covers its labels there and needs nothing here.
for _ar, _en, _zh in [
    ('رقم الهوية', 'ID number', '证件号码'),
    ('إجمالي الراتب', 'Total salary', '工资总额'),
    ('الراتب بالحروف (عربي)', 'Salary in words (Arabic)', '工资大写（阿拉伯语）'),
    ('الراتب بالحروف (صيني)', 'Salary in words (Chinese)', '工资大写（中文）'),
    ('الاسم باللاتيني', 'Name in Latin letters', '拉丁字母姓名'),
    ('البنك (عربي)', 'Bank (Arabic)', '银行（阿拉伯语）'),
    ('البنك (صيني)', 'Bank (Chinese)', '银行（中文）'),
    ('نوع رقم الهوية', 'ID type', '证件类型'),
    ('تعذّر التعرف على مجلد البرنامج. لم يبدأ التشغيل. اتصل بمسؤول التشغيل.', 'The program folder could not be identified. Startup was stopped. Contact the operations administrator.', '无法识别程序文件夹。已停止启动。请联系运行管理员。'),
    ('البرنامج اتفتح من فولدر غلط. لم يبدأ التشغيل حتى لا يقرأ إعدادات أو قاعدة بيانات غير مقصودة. افتحه من أيقونة البرنامج أو من فولدر البرنامج نفسه.', 'The program was started from the wrong folder. Startup was stopped so it cannot read settings or a database it was not meant to. Open it from the program icon or from the program folder itself.', '程序从错误的文件夹启动。已停止启动，以免读取非预期的设置或数据库。请从程序图标或程序文件夹启动。'),
    ('ملف الإعدادات غير موجود في فولدر البرنامج. لم يبدأ التشغيل. اتصل بمسؤول التشغيل.', 'The settings file is missing from the program folder. Startup was stopped. Contact the operations administrator.', '程序文件夹中缺少设置文件。已停止启动。请联系运行管理员。'),
    ('مكان ملف الإعدادات في فولدر البرنامج ليس ملفًا. لم يبدأ التشغيل. اتصل بمسؤول التشغيل.', 'The settings location in the program folder is not a file. Startup was stopped. Contact the operations administrator.', '程序文件夹中的设置位置不是文件。已停止启动。请联系运行管理员。'),
    ('المنحة دي مالها تاريخ نهاية مسجّل، فمش ممكن نحسب انتهاءها. سجّل تاريخ النهاية الأول وارجع للاستبعاد.', 'This grant has no recorded end date, so its expiry cannot be calculated. Record the end date first, then come back to the exclusion.', '该额度没有记录结束日期，无法计算到期。请先记录结束日期，再返回排除。'),
    ('فيه استعمال في سجل الحضور لسه مش متخصّص لمنحة. خصّصه من شاشة التخصيص الأول، وبعدين ارجع للاستبعاد.', 'Some attendance usage is not yet allocated to a grant. Allocate it from the allocation screen first, then come back to the exclusion.', '出勤记录中仍有使用未分配到额度。请先在分配页面完成分配，再返回排除。'),
    ('شهور الخدمة والاستعمال لحد تاريخ انتهاء المنحة مش كاملة. كمّلها الأول وبعدين ارجع للاستبعاد.', "The service and usage months up to the grant's end date are not complete. Complete them first, then come back to the exclusion.", '截至额度结束日期的服务与使用月份尚不完整。请先补全，再返回排除。'),
    ('المنحة دي اتستبعدت قبل كده، ومش بيتسجل الاستبعاد مرتين.', 'This grant was already excluded, and an exclusion is not recorded twice.', '该额度已被排除，排除不会重复记录。'),
    ('المنحة لسه سارية، فمفيش انتهاء يستوجب استبعادها.', 'The grant is still valid, so there is no expiry that requires excluding it.', '该额度仍然有效，没有到期需要排除。'),
    ('مفيش أيام متبقية من المنحة دي تستحق الاستبعاد.', 'No days remain on this grant to exclude.', '该额度没有剩余天数可排除。'),
    ('فيه حركة في الدفتر بعد المنحة دي ممكن تكون استهلكتها. محتاجة مطابقة مراجَعة الأول.', 'There is ledger movement after this grant that may have used it. It needs a reviewed reconciliation first.', '该额度之后有账目变动可能已使用它。需先完成经审核的核对。'),
    ('المنحة السنوية محتاجة إثبات الصرف النقدي قبل الاستبعاد.', 'An annual grant needs proof of cash payout before exclusion.', '年度额度在排除前需要现金发放凭证。'),
    ('مصدر الرصيد الافتتاحي المؤكَّد مش موجود. أكّد المصدر الأول وارجع للاستبعاد.', 'The confirmed opening balance source is missing. Confirm the source first, then come back to the exclusion.', '缺少已确认的期初余额来源。请先确认来源，再返回排除。'),
    ('إثبات الاستعمال اتغيّر بعد المراجعة. راجع الشهور تاني قبل ما تستبعد.', 'The usage evidence changed after the review. Review the months again before excluding.', '使用凭证在审核后发生变化。排除前请重新审核各月。'),
    ('تخصيص الاستعمال اتغيّر بعد المراجعة. راجع التخصيص تاني قبل ما تستبعد.', 'The usage allocation changed after the review. Review the allocation again before excluding.', '使用分配在审核后发生变化。排除前请重新审核分配。'),
    ('مصدر استعمال الشهور اتغيّر بعد المراجعة. راجع المصدر تاني قبل ما تستبعد.', "The months' usage source changed after the review. Review the source again before excluding.", '各月使用来源在审核后发生变化。排除前请重新审核来源。'),
    ('مصدر المنحة المسجّل نسخة مش مدعومة. راجع المصدر مع HR.', 'The recorded grant source is an unsupported version. Review the source with HR.', '记录的额度来源是不受支持的版本。请与人力资源一起检查来源。'),
    ('اختار منحة الموظف نفسه ونوع الإجازة الصح.', "Choose the employee's own grant and the correct leave type.", '请选择该员工本人的额度和正确的休假类型。'),
    ('اختار المنحة وتاريخ المراجعة واكتب سبب مراجَع.', 'Choose the grant and the review date, and write a reviewed reason.', '请选择额度和审核日期，并填写经审核的原因。'),
    ('المراجعة لازم تبدأ من غير تعديلات معلّقة. أعد تحميل الصفحة وابدأ من جديد.', 'The review must start with no pending edits. Reload the page and start again.', '审核开始时不能有未保存的修改。请重新加载页面后重试。'),
    ('إثبات الاستعمال أكبر من الحد المسموح. راجع الشهور على دفعات.', 'The usage evidence is larger than the allowed limit. Review the months in batches.', '使用凭证超过允许的上限。请分批审核各月。'),
    ('نطاق مراجعة التخصيص أكبر من الحد المسموح. راجع الشهور على دفعات.', 'The allocation review range is larger than the allowed limit. Review the months in batches.', '分配审核范围超过允许的上限。请分批审核各月。'),
    ('استعمال المنحة أكبر من الحد المسموح للمراجعة. راجع الشهور على دفعات.', 'The grant usage is larger than the review limit. Review the months in batches.', '额度使用量超过审核上限。请分批审核各月。'),
    ('الموظف أو نوع الإجازة غير صالح.', 'The employee or leave type is not valid.', '员工或休假类型无效。'),
    ('يوجد تداخل مع إجازة أخرى.', 'This overlaps another leave.', '与其他休假重叠。'),
    ('بيانات الإجازة غير صحيحة.', 'The leave data is not valid.', '休假数据无效。'),
    ('قرار قديم بقيمة يوم قبل قرار الأساسي فقط: أعد حفظ قرار الإجازة من شاشة القرار.', 'An old decision with one day before the base decision: save the leave decision again from the decision screen.', '旧决定只有基准决定前的一天：请从决定页面重新保存休假决定。'),
    ('قرار قديم لا يحمل حالة الستة أشهر: أعد حفظ قرار الإجازة من شاشة القرار.', 'An old decision without the six-month state: save the leave decision again from the decision screen.', '旧决定没有六个月状态：请从决定页面重新保存休假决定。'),
    ('جزاء لم يخصم من الأجر', 'A sanction not deducted from pay', '未从工资扣除的处罚'),
    ('مكافأة لم تدفع', 'A reward not paid', '未发放的奖励'),
]:
    EN[_ar] = _en
    ZH[_ar] = _zh

EN['من ملف الموظف']='From the employee record'
ZH['من ملف الموظف']='来自员工档案'
EN['من سجل الرواتب']='From the salary history'
ZH['من سجل الرواتب']='来自工资历史'
EN['من آخر شهر مقفول']='From the last closed month'
ZH['من آخر شهر مقفول']='来自最近关闭的月份'


# Sync refused list: the next step for a push refused for a reason other than a restore (10 Dec 2026).
EN.update({
"رُفض الإرسال": "The push was refused",
"الخطوة التالية:": "Next step:",
"الجهاز أرسل تعديلات والسجل المرتبط بها ناقص في الرئيسي. أكمل السجل الناقص في الرئيسي ثم أعد الإرسال من الجهاز.": "The device sent changes whose record is incomplete on the main device. Complete the missing record on the main device, then send again from the device.",
"الرئيسي في وضع إصلاح ولا يقبل تعديلات الأجهزة حتى ينتهي. أنهِ الإصلاح ثم أعد الإرسال من الجهاز.": "The main device is in repair mode and accepts no device changes until it finishes. Finish the repair, then send again from the device.",
"حزمة تعديلات الجهاز غير مقبولة (سلسلة الأرقام أو تعريف الجلسة غير مطابق). أعد المزامنة من الجهاز، وإن تكرر اربط الجهاز من جديد.": "The device's change set was not accepted (its counter chain or session identity does not match). Sync again from the device, and if it repeats, pair the device again.",
"الحقل الذي عدّله الجهاز يُعدَّل من الرئيسي فقط. أدخل التعديل على الرئيسي ثم أعد المزامنة.": "The field the device changed is edited on the main device only. Enter the change on the main device, then sync again.",
"الجهاز أرسل حزمة بصيغة غير مقبولة. حدّث برنامج الجهاز ثم أعد الإرسال.": "The device sent a change set in a format that is not accepted. Update the device's program, then send again.",
"رفض الرئيسي تعديلات هذا الجهاز، ولم تُطبَّق. أدخلها يدويا من الشاشة، أو أصلح السبب وأعد الإرسال من الجهاز.": "The main device refused this device's changes and they were not applied. Enter them by hand on this screen, or fix the cause and send again from the device."
})
ZH.update({
"رُفض الإرسال": "推送被拒绝",
"الخطوة التالية:": "下一步：",
"الجهاز أرسل تعديلات والسجل المرتبط بها ناقص في الرئيسي. أكمل السجل الناقص في الرئيسي ثم أعد الإرسال من الجهاز.": "设备发送的修改在主设备上缺少对应记录。请先在主设备补全该记录，再从设备重新发送。",
"الرئيسي في وضع إصلاح ولا يقبل تعديلات الأجهزة حتى ينتهي. أنهِ الإصلاح ثم أعد الإرسال من الجهاز.": "主设备处于修复模式，修复完成前不接受设备修改。请完成修复，再从设备重新发送。",
"حزمة تعديلات الجهاز غير مقبولة (سلسلة الأرقام أو تعريف الجلسة غير مطابق). أعد المزامنة من الجهاز، وإن تكرر اربط الجهاز من جديد.": "设备修改包未被接受（编号序列或会话标识不匹配）。请从设备重新同步，若反复出现请重新配对设备。",
"الحقل الذي عدّله الجهاز يُعدَّل من الرئيسي فقط. أدخل التعديل على الرئيسي ثم أعد المزامنة.": "设备修改的字段只能在主设备上修改。请在主设备录入修改后重新同步。",
"الجهاز أرسل حزمة بصيغة غير مقبولة. حدّث برنامج الجهاز ثم أعد الإرسال.": "设备发送的数据包格式不被接受。请更新设备程序后重新发送。",
"رفض الرئيسي تعديلات هذا الجهاز، ولم تُطبَّق. أدخلها يدويا من الشاشة، أو أصلح السبب وأعد الإرسال من الجهاز.": "主设备拒绝了该设备的修改，修改未生效。请在此屏幕手动录入，或修复原因后从设备重新发送。"
})

# The attendance issue-resolution screen refuses with its own sentence: the register has no such employee.
EN.update({'الموظف المختار غير موجود في سجل الموظفين. أعد تحميل الصفحة واختر موظفًا من القائمة.': 'The chosen employee is not in the employee register. Reload the page and choose an employee from the list.'})
ZH.update({'الموظف المختار غير موجود في سجل الموظفين. أعد تحميل الصفحة واختر موظفًا من القائمة.': '所选员工不在员工名册中。请刷新页面，然后从列表中选择一位员工。'})

# The upload line's fixed parts, and the file-limits refusal whose four numbers come from the parser's constants. Both
# are written from the same source the screens read, so the key cannot drift from the sentence.
from app.upload_limits import LIMIT_LABEL as _upload_limit_label, LIMIT_UNIT as _upload_limit_unit
from app.attendance_reasons import REASONS as _reason_texts
EN.update({_upload_limit_label: 'Maximum file size:', _upload_limit_unit: 'MB.'})
ZH.update({_upload_limit_label: '文件大小上限：', _upload_limit_unit: 'MB。'})
EN.update({_reason_texts['attendance_file_limits'][0]: _reason_texts['attendance_file_limits'][1]})
ZH.update({_reason_texts['attendance_file_limits'][0]: _reason_texts['attendance_file_limits'][2]})

# Sentences whose number now comes from the constant, printed next to the field as three parts (11 Dec 2026).
EN.update({'لا يتم تخمين هوية موظف غير معروف.': 'An unknown employee identity is never guessed.',
           'الصورة الشخصية (اختياري JPG/PNG/WEBP)': 'Profile photo (optional JPG/PNG/WEBP)'})
ZH.update({'لا يتم تخمين هوية موظف غير معروف.': '不会猜测未知的员工身份。',
           'الصورة الشخصية (اختياري JPG/PNG/WEBP)': '个人照片（可选 JPG/PNG/WEBP）'})
EN.update({'حجم الصورة أكبر من الحد المسموح. اختر صورة أصغر ثم أعد المحاولة.':
               'The image is larger than the allowed limit. Choose a smaller image and try again.',
           'حجم ملف جدول الأمن أكبر من الحد المسموح. أعد تصديره أصغر ثم ارفعه من جديد.':
               'The security roster file is larger than the allowed limit. Export it smaller, then upload it again.'})
ZH.update({'حجم الصورة أكبر من الحد المسموح. اختر صورة أصغر ثم أعد المحاولة.':
               '图片超过允许的大小上限。请选择更小的图片后重试。',
           'حجم ملف جدول الأمن أكبر من الحد المسموح. أعد تصديره أصغر ثم ارفعه من جديد.':
               '安保排班文件超过允许的大小上限。请导出更小的文件后重新上传。'})

EN.update({'الأدلة المحفوظة لهذا الملف مش سليمة، فمش هنستخدمها في المراجعة. ارفع الملف من جديد، ولو الرسالة اتكررت بلّغ مسؤول النظام.':
               'The evidence stored for this file is not intact, so it is not used in the review. Upload the file again, and if the message repeats tell the system administrator.',
           'الملف اللي رجعته مش مطابق للأدلة الأصلية المحفوظة له، فمش هيتسجل. ارفع نفس الملف اللي نزّلته من غير تعديل، أو نزّل نسخة جديدة من الشاشة.':
               'The file you returned does not match the original evidence stored for it, so nothing was recorded. Upload the same file you downloaded without changing it, or download a fresh copy from the screen.'})
ZH.update({'الأدلة المحفوظة لهذا الملف مش سليمة، فمش هنستخدمها في المراجعة. ارفع الملف من جديد، ولو الرسالة اتكررت بلّغ مسؤول النظام.':
               '该文件保存的证据已损坏，因此不用于审核。请重新上传文件；若再次出现此提示，请通知系统管理员。',
           'الملف اللي رجعته مش مطابق للأدلة الأصلية المحفوظة له، فمش هيتسجل. ارفع نفس الملف اللي نزّلته من غير تعديل، أو نزّل نسخة جديدة من الشاشة.':
               '你退回的文件与该文件保存的原始证据不一致，因此未记录任何内容。请上传你下载的同一文件且不要修改，或从页面重新下载一份。'})

# Payroll run and debts refusals (11 Dec 2026): each code carries its own sentence, so the owner reads what
# refused instead of one line for every reason.
EN.update({
"الموافقة على الأوفرتايم بتتم والمسير مسودة أو معاد فتحه بس. المسير ده مش في الحالة دي.": "Overtime can be approved only while the run is a draft or reopened. This run is not in that state.",
"الأوفرتايم اليومي بيتعتمد من مراجعة الأيام يوم بيوم، مش من موافقة شهرية. افتح شاشة مراجعة الأيام.": "Daily overtime is approved through the day-by-day review, not a monthly approval. Open the days review screen.",
"مفيش ساعات أوفرتايم موجبة على البند ده، فمفيش حاجة تتعتمد. سجّل الساعات الأول.": "This item has no positive overtime hours, so there is nothing to approve. Record the hours first.",
"البند ده عليه دفعات مسجّلة، فمينفعش يتعدّل. سجّل التسوية من لوحة الدفعات بدل التعديل.": "This item already has recorded payments, so it cannot be edited. Record the adjustment from the payments panel instead.",
"إلغاء الخصم محتاج سبب مكتوب. اكتب سبب الإلغاء وبعدين جرّب تاني.": "Cancelling a deduction needs a written reason. Write why, then try again.",
"مراجعة تعارض الغياب بتتم والمسير مسودة أو معاد فتحه بس. المسير ده مش في الحالة دي.": "The absence conflict can be reviewed only while the run is a draft or reopened. This run is not in that state.",
"مفيش تعارض غياب مع إجازة مدفوعة على البند ده دلوقتي، فمفيش حاجة تتراجع. أعد تحميل الصفحة.": "There is no absence conflict with paid leave on this item now, so there is nothing to review. Reload the page.",
"إلغاء دفعة سداد محتاج سبب مكتوب. اكتب السبب وبعدين جرّب تاني.": "Reversing a debt payment needs a written reason. Write why, then try again.",
"الدفعة اللي بتحاول تلغيها مش موجودة. أعد تحميل الصفحة.": "The payment you are trying to reverse is not there. Reload the page.",
"الدفعة دي ملغاة بالفعل، فمينفعش تتلغي تاني.": "This payment is already reversed, so it cannot be reversed again.",
"المديونية المرتبطة بالدفعة دي مش موجودة. أعد تحميل الصفحة.": "The debt behind this payment is not there. Reload the page.",
})

ZH.update({
"الموافقة على الأوفرتايم بتتم والمسير مسودة أو معاد فتحه بس. المسير ده مش في الحالة دي.": "只有在工资批次为草稿或重新打开时才能批准加班。该批次目前不是此状态。",
"الأوفرتايم اليومي بيتعتمد من مراجعة الأيام يوم بيوم، مش من موافقة شهرية. افتح شاشة مراجعة الأيام.": "每日加班需通过逐日审核批准，不能用月度批准。请打开逐日审核页面。",
"مفيش ساعات أوفرتايم موجبة على البند ده، فمفيش حاجة تتعتمد. سجّل الساعات الأول.": "该项目没有正数加班工时，因此没有可批准的内容。请先登记工时。",
"البند ده عليه دفعات مسجّلة، فمينفعش يتعدّل. سجّل التسوية من لوحة الدفعات بدل التعديل.": "该项目已有登记付款，无法修改。请从付款面板登记调整，而不要直接修改。",
"إلغاء الخصم محتاج سبب مكتوب. اكتب سبب الإلغاء وبعدين جرّب تاني.": "取消扣款需要填写书面原因。请填写原因后重试。",
"مراجعة تعارض الغياب بتتم والمسير مسودة أو معاد فتحه بس. المسير ده مش في الحالة دي.": "只有在工资批次为草稿或重新打开时才能审核缺勤冲突。该批次目前不是此状态。",
"مفيش تعارض غياب مع إجازة مدفوعة على البند ده دلوقتي، فمفيش حاجة تتراجع. أعد تحميل الصفحة.": "该项目当前没有缺勤与带薪休假的冲突，无需审核。请重新加载页面。",
"إلغاء دفعة سداد محتاج سبب مكتوب. اكتب السبب وبعدين جرّب تاني.": "撤销债务付款需要填写书面原因。请填写原因后重试。",
"الدفعة اللي بتحاول تلغيها مش موجودة. أعد تحميل الصفحة.": "您要撤销的付款不存在。请重新加载页面。",
"الدفعة دي ملغاة بالفعل، فمينفعش تتلغي تاني.": "该付款已被撤销，不能再次撤销。",
"المديونية المرتبطة بالدفعة دي مش موجودة. أعد تحميل الصفحة.": "该付款对应的债务不存在。请重新加载页面。",
})

# The payroll list screen refused with the run sentence for every unknown code, so a missing item read as a
# missing run (reviewer, 11 Dec 2026). Each code that reaches it has its own sentence, and the fallback is
# neutral, so a code nobody wrote a sentence for does not borrow one that means something else.
EN.update({
"المسير المطلوب غير موجود. افتح قائمة المسيرات واختار المسير من جديد.":
    "The run you asked for is not there. Open the runs list and pick it again.",
"بند الراتب المطلوب مش موجود في المسير. أعد تحميل صفحة المسير، ولو البند لسه مش ظاهر كلّم مسؤول التشغيل.":
    "The payroll item you asked for is not in the run. Reload the run page; if the item is still missing, tell whoever runs the system.",
"تعذر تصحيح الدفعة: بند الراتب اللي الدفعة بتاعته مش موجود. أعد تحميل صفحة المسير واختار الموظف من جديد.":
    "The payment could not be corrected: the payroll item it belongs to is not there. Reload the run page and pick the employee again.",
})

ZH.update({
"المسير المطلوب غير موجود. افتح قائمة المسيرات واختار المسير من جديد.":
    "该工资批次不存在。请打开批次列表重新选择。",
"بند الراتب المطلوب مش موجود في المسير. أعد تحميل صفحة المسير، ولو البند لسه مش ظاهر كلّم مسؤول التشغيل.":
    "您要的工资项目不在本批次中。请重新加载批次页面；若仍看不到，请联系系统管理员。",
"تعذر تصحيح الدفعة: بند الراتب اللي الدفعة بتاعته مش موجود. أعد تحميل صفحة المسير واختار الموظف من جديد.":
    "无法更正该付款：其对应的工资项目不存在。请重新加载批次页面并重新选择员工。",
})

# The debts screen refusals, one sentence per code (reviewer, 11 Dec 2026).
EN.update({
"المديونية دي مسددة بالفعل، فمينفعش يتسجل عليها سداد جديد.":
    "This debt is already paid, so a new payment cannot be recorded against it.",
"طريقة السداد مش من الطرق المتاحة. اختار نقدي أو تحويل بنكي أو محفظة أو WeChat.":
    "That is not one of the payment methods. Choose cash, bank transfer, wallet or WeChat.",
"المبلغ لازم يكون أكبر من صفر. اكتب المبلغ اللي اتسدد فعلاً.":
    "The amount must be greater than zero. Enter what was actually paid.",
"المبلغ أكبر من المتبقي على المديونية. راجع المتبقي واكتب مبلغًا لا يتجاوز المتبقي.":
    "The amount is more than what is left on this debt. Check the remaining figure and enter an amount up to it.",
})

ZH.update({
"المديونية دي مسددة بالفعل، فمينفعش يتسجل عليها سداد جديد.":
    "该债务已结清，无法再登记新的付款。",
"طريقة السداد مش من الطرق المتاحة. اختار نقدي أو تحويل بنكي أو محفظة أو WeChat.":
    "该付款方式不可用。请选择现金、银行转账、钱包或微信。",
"المبلغ لازم يكون أكبر من صفر. اكتب المبلغ اللي اتسدد فعلاً.":
    "金额必须大于零。请填写实际支付的金额。",
"المبلغ أكبر من المتبقي على المديونية. راجع المتبقي واكتب مبلغًا لا يتجاوز المتبقي.":
    "金额超过该债务的未付余额。请核对余额并填写不超过该数的金额。",
})

# "Debt not found." is raised both when recording a payment and when reversing one, so its sentence names the
# debt rather than the payment (reviewer, 11 Dec 2026).
EN.update({
"المديونية المطلوبة مش موجودة. أعد تحميل الصفحة واختار المديونية من القائمة.":
    "The debt you asked for is not there. Reload the page and pick it from the list.",
})

ZH.update({
"المديونية المطلوبة مش موجودة. أعد تحميل الصفحة واختار المديونية من القائمة.":
    "该债务不存在。请重新加载页面并从列表中选择。",
})
EN['الإيصال وصل وفيه أيام مش مفهومة: راجع الأيام دي قبل ما تستخدم الملخص.']='The receipt came in and some days are still unclear: review those days before you use the summary.'
ZH['الإيصال وصل وفيه أيام مش مفهومة: راجع الأيام دي قبل ما تستخدم الملخص.']='收据已到，但仍有不清楚的日期：使用摘要前请先复核这些日期。'
EN['مفيش أي يوم مسجل للشهر: الإيصال هو المصدر الناقص، ارفع إيصال الشهر أو سجّل أيامه.']='No day is recorded for the month: the receipt is the missing source, so upload the month receipt or record its days.'
ZH['مفيش أي يوم مسجل للشهر: الإيصال هو المصدر الناقص، ارفع إيصال الشهر أو سجّل أيامه.']='本月没有任何日期记录：收据就是缺失的来源，请上传本月收据或录入其日期。'
EN['الإفراج عن الخصم المرحَّل متاح قبل اعتماد الشهر بس؛ الشهر ده معتمد أو مقفول، فالمبلغ اللي اتخصم بيفضل زي ما هو.']='Releasing the carried deduction is possible only before the month is approved; this month is approved or closed, so the amount already deducted stays as it is.'
ZH['الإفراج عن الخصم المرحَّل متاح قبل اعتماد الشهر بس؛ الشهر ده معتمد أو مقفول، فالمبلغ اللي اتخصم بيفضل زي ما هو.']='只有在月份获批之前才能解除结转扣款；本月已获批或已关闭，因此已扣的金额保持不变。'
EN['الجدول قال راحة في اليوم ده']='The schedule called this day a rest day'
ZH['الجدول قال راحة في اليوم ده']='排班表把这一天定为休息日'
EN['الجدول قال راحة أسبوعية في اليوم ده']='The schedule called this day the weekly rest day'
ZH['الجدول قال راحة أسبوعية في اليوم ده']='排班表把这一天定为每周休息日'
EN['الجدول قال إجازة في اليوم ده']='The schedule called this day a leave day'
ZH['الجدول قال إجازة في اليوم ده']='排班表把这一天定为休假'
EN['مفيش وردية معروفة لليوم ده وفيه بصمة؛ راجع الجدول والبصمة']='No known shift for this day and it has a punch; review the schedule and the punch'
ZH['مفيش وردية معروفة لليوم ده وفيه بصمة؛ راجع الجدول والبصمة']='这一天没有已知班次但有打卡记录；请复核排班表和打卡'
EN['البصمة مش مطابقة لوردية معروفة أو مطابقة لأكتر من وردية؛ راجع اليوم']='The punch matches no known shift, or more than one; review the day'
ZH['البصمة مش مطابقة لوردية معروفة أو مطابقة لأكتر من وردية؛ راجع اليوم']='打卡记录不匹配任何已知班次，或匹配多个班次；请复核该日'
EN['جدول الأمن مش حاطط وردية لليوم ده وفيه بصمة؛ راجع الجدول']='The security roster has no shift for this day and it has a punch; review the roster'
ZH['جدول الأمن مش حاطط وردية لليوم ده وفيه بصمة؛ راجع الجدول']='安保排班表这一天没有班次但有打卡记录；请复核排班表'
EN['تعذر حفظ قرار اليوم: اختر رمز اليوم من القائمة.']='Could not save the day decision: choose the day code from the list.'
ZH['تعذر حفظ قرار اليوم: اختر رمز اليوم من القائمة.']='无法保存当日决定：请从列表中选择当日代码。'
EN['تعذر حفظ قرار اليوم: السبب المكتوب مطلوب.']='Could not save the day decision: a written reason is required.'
ZH['تعذر حفظ قرار اليوم: السبب المكتوب مطلوب.']='无法保存当日决定：必须填写书面原因。'
EN['تعذر حفظ قرار اليوم: اليوم مش مفتوح للمراجعة، أو الشهر مقفول أو معتمد.']='Could not save the day decision: the day is not open for review, or the month is closed or approved.'
ZH['تعذر حفظ قرار اليوم: اليوم مش مفتوح للمراجعة، أو الشهر مقفول أو معتمد.']='无法保存当日决定：该日未开放复核，或该月已关闭或已批准。'
EN['تعذر حفظ قرار اليوم: قرارات يوم الراحة تخص يوم راحة بس، والجدول مش مقفوله راحة.']='Could not save the day decision: the rest-day decisions apply to a rest day only, and the schedule does not make this day one.'
ZH['تعذر حفظ قرار اليوم: قرارات يوم الراحة تخص يوم راحة بس، والجدول مش مقفوله راحة.']='无法保存当日决定：休息日决定仅适用于休息日，而排班表并未把该日定为休息日。'
EN['تعذر حفظ قرار اليوم: يوم الحضور محتاج وقت دخول ووقت خروج.']='Could not save the day decision: a present day needs a clock-in and a clock-out.'
ZH['تعذر حفظ قرار اليوم: يوم الحضور محتاج وقت دخول ووقت خروج.']='无法保存当日决定：出勤日需要上班时间和下班时间。'
EN['تعذر حفظ قرار اليوم: السجل مرفوض، وراجع أسباب الرفض في ملاحظات اليوم.']='Could not save the day decision: the register refuses this day; read the reasons in the day notes.'
ZH['تعذر حفظ قرار اليوم: السجل مرفوض، وراجع أسباب الرفض في ملاحظات اليوم.']='无法保存当日决定：登记簿拒绝了该日；请在当日备注中查看原因。'

EN['النسخة المحددة تالفة ومش بتفتح. اختار نسخة تانية من القائمة وأعد الاستعادة.']='The selected backup is damaged and cannot be opened. Choose another backup from the list and restore again.'
ZH['النسخة المحددة تالفة ومش بتفتح. اختار نسخة تانية من القائمة وأعد الاستعادة.']='所选备份已损坏且无法打开。请从列表中选择其他备份并重新恢复。'
EN['بصمة النسخة المحددة مش مطابقة للمسجّل عندنا، يعني الملف اتغيّر بعد ما اتعمل. اختار نسخة تانية من القائمة.']='The selected backup no longer matches the fingerprint we recorded, so the file changed after it was made. Choose another backup from the list.'
ZH['بصمة النسخة المحددة مش مطابقة للمسجّل عندنا، يعني الملف اتغيّر بعد ما اتعمل. اختار نسخة تانية من القائمة.']='所选备份与我们记录的指纹不再匹配，说明文件在生成后被改动。请从列表中选择其他备份。'
EN['ملف النسخة المحددة مش موجود على الجهاز. اختار نسخة موجودة، أو اعمل نسخة جديدة الأول.']='The file for the selected backup is not on this machine. Choose a backup that exists, or make a new backup first.'
ZH['ملف النسخة المحددة مش موجود على الجهاز. اختار نسخة موجودة، أو اعمل نسخة جديدة الأول.']='所选备份的文件不在此设备上。请选择存在的备份，或先创建新备份。'
EN['النسخة المحددة بصيغة مش من صيغ النسخة الحالية. حدّث البرنامج أو اختار نسخة من نفس الإصدار.']='The selected backup is in a format this version does not read. Update the program, or choose a backup from the same version.'
ZH['النسخة المحددة بصيغة مش من صيغ النسخة الحالية. حدّث البرنامج أو اختار نسخة من نفس الإصدار.']='所选备份的格式不为本版本所读取。请更新程序，或选择同版本的备份。'

EN['مراجعة الأيام غير المعتمدة']='Review the days that are not approved'
ZH['مراجعة الأيام غير المعتمدة']='复核未批准的日期'
EN['مراجعة مشاكل الاستيراد']='Review the import problems'
ZH['مراجعة مشاكل الاستيراد']='复核导入问题'
EN['استيراد ملفَي الشهر']='Import the month\'s two files'
ZH['استيراد ملفَي الشهر']='导入该月的两个文件'
EN['إتمام استيراد ملفَي الشهر']='Finish importing the month\'s two files'
ZH['إتمام استيراد ملفَي الشهر']='完成该月两个文件的导入'

EN['قبل حفظ المخالصة لازم تأكيد إنك راجعت التنبيهات الظاهرة فوق.']='Before saving the settlement, confirm that you reviewed the alerts shown above.'
ZH['قبل حفظ المخالصة لازم تأكيد إنك راجعت التنبيهات الظاهرة فوق.']='保存结算前，请确认你已复核上方显示的提醒。'
EN['أقرّ إني راجعت التنبيهات الظاهرة فوق قبل الحساب']='I confirm I reviewed the alerts shown above before the calculation'
ZH['أقرّ إني راجعت التنبيهات الظاهرة فوق قبل الحساب']='我确认在计算前已复核上方显示的提醒'

# A single tab whose own name states another month or year is refused, not read silently (12 Dec 2026).
EN.update({
    'اسم الشيت:': 'Sheet name:',
    'اسم الشيت بيقول شهر أو سنة غير اللي اخترته، والأرقام اللي جوّه بتاعة الشهر اللي اسمه. اختر الشهر اللي اسم الشيت بيقوله، أو ارفع شيت الشهر اللي انت عايزه.': "The sheet's name states a month or a year other than the one you chose, and the numbers in it are that month's. Choose the month the sheet's name states, or upload the sheet for the month you want.",
})
ZH.update({
    'اسم الشيت:': '表格名称：',
    'اسم الشيت بيقول شهر أو سنة غير اللي اخترته، والأرقام اللي جوّه بتاعة الشهر اللي اسمه. اختر الشهر اللي اسم الشيت بيقوله، أو ارفع شيت الشهر اللي انت عايزه.': '表格名称所写的月份或年份与你选择的不一致，其中的数字属于该月份。请选择表格名称所示的月份，或上传你想要月份的表格。',
})

# Two tabs naming the month asked for are their own refusal, not the "no tab matched" sentence (13 Dec 2026).
EN.update({
    'أكتر من تاب اسمه الشهر اللي اخترته، ومش هينفع أختار واحد منهم. ارفع تاب الشهر المطلوب لوحده.': 'More than one tab names the month you chose, and one of them cannot be picked. Upload the tab for that month on its own.',
})
ZH.update({
    'أكتر من تاب اسمه الشهر اللي اخترته، ومش هينفع أختار واحد منهم. ارفع تاب الشهر المطلوب لوحده.': '有多个表格都以你所选的月份命名，无法从中选择一个。请只上传该月份的那个表格。',
})

EN.update({
    'المبلغ فيه كسر بأكثر من منزلتين عشريتين. اكتبه بمنزلتين على الأكثر (مثال: 1500.50).': 'The amount has more than two decimals. Write it with at most two (for example 1500.50).',
    'المبلغ لازم يكون أرقامًا فقط.': 'The amount must be numbers only.',
    'المبلغ لازم يكون رقمًا عاديًا، مش قيمة خاصة.': 'The amount must be an ordinary number, not a special value.',
    'المبلغ لازم يكون أكبر من صفر.': 'The amount must be above zero.',
    'المبلغ أكبر من أقصى مبلغ يقبله البرنامج (9,999,999,999.99).': 'The amount is above the largest amount the program accepts (9,999,999,999.99).',
})
ZH.update({
    'المبلغ فيه كسر بأكثر من منزلتين عشريتين. اكتبه بمنزلتين على الأكثر (مثال: 1500.50).': '金额的小数超过两位。请最多写两位（例如 1500.50）。',
    'المبلغ لازم يكون أرقامًا فقط.': '金额只能包含数字。',
    'المبلغ لازم يكون رقمًا عاديًا، مش قيمة خاصة.': '金额必须是普通数字，不能是特殊值。',
    'المبلغ لازم يكون أكبر من صفر.': '金额必须大于零。',
    'المبلغ أكبر من أقصى مبلغ يقبله البرنامج (9,999,999,999.99).': '金额超过程序接受的最大金额（9,999,999,999.99）。',
})

EN.update({
    'تقريب مستحق': 'Earnings rounding',
    'تقريب خصم': 'Deductions rounding',
})
ZH.update({
    'تقريب مستحق': '应发舍入差额',
    'تقريب خصم': '扣款舍入差额',
})
