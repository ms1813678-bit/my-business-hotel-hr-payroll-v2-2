"""Phrase sets for the question router (Item 8, understanding phase 1).

DEV   : the 37 phrasings used to choose the thresholds (written before the router existed).
TEST  : a second set written BEFORE the training examples and the thresholds were final, and never
        used to tune them. All phrases are synthetic and written by the developer, not by the owner:
        they show the router works on these wordings, not on the owner's real wording.
Each item is (question, intent). ``none`` means "not a report question" (open task, chat, nonsense):
the router must not run a report for it.
"""

DEV = [
    ("عندنا كام واحد شغال دلوقتي", "count"), ("هو احنا كام نفر في الشركة", "count"),
    ("اديني عدد العاملين", "count"), ("كام موظف في المبيعات", "count"),
    ("مين مجاش شغل النهارده", "attendance"), ("مين اتأخر الصبح", "attendance"),
    ("حد غايب بكره؟", "attendance"), ("هاتلي حركة البصمة بتاعة امبارح", "attendance"),
    ("محمود فاضله كام يوم اجازة", "leave"), ("اجازات سارة باقي منها كام", "leave"),
    ("رصيد الاجازه بتاع هبة", "leave"), ("هل علي حسن لسه عنده اجازات", "leave"),
    ("مين واخد سلفه الشهر ده", "advance"), ("علي حسن عليه كام سلفة", "advance"),
    ("القسط الباقي على احمد", "advance"), ("هات السلف اللي لسه ماتسددتش", "advance"),
    ("حد اتجازى الشهر ده", "sanction"), ("نور خالد اتخصم منها ايه", "sanction"),
    ("مين خد مكافأة", "sanction"), ("فيه عقوبات على حد؟", "sanction"),
    ("مرتب سارة الشهر ده كام", "payroll"), ("اديني كشف المرتبات", "payroll"),
    ("صافي راتب محمود", "payroll"), ("اجمالي اللي هندفعه مرتبات", "payroll"),
    ("شوفلي المرتبات قبل ما اوافق عليها", "prepay"), ("في حاجة غلط قبل اعتماد الرواتب؟", "prepay"),
    ("افحص المرتبات قبل الاعتماد", "prepay"),
    ("لخصلي الاسبوع اللي فات", "weekly"), ("عايز تقرير الاسبوع", "weekly"), ("ايه الجديد الاسبوع ده", "weekly"),
    ("ازاي اسجل اجازة لموظف", "howto"), ("فين ازرار النسخه الاحتياطيه", "howto"),
    ("اعمل ايه عشان اضيف موظف جديد", "howto"), ("ازاي اغير الباسورد", "howto"),
    ("عايز اعرف اخبار الكورة", "none"), ("ايه رايك في الطقس", "none"), ("مين رئيس امريكا", "none"),
]

TEST = [
    # count
    ("كام موظف عندنا دلوقتي", "count"), ("عدد الناس اللي شغالة في الفندق", "count"),
    ("فيه كام واحد مسجل في السيستم", "count"), ("قولي عدد الموظفين اللي استقالوا", "count"),
    ("كام موظف في قسم المطبخ", "count"), ("اجمالي العاملين كام", "count"),
    ("هو الفريق كام فرد", "count"), ("كم عدد العاملين لدينا", "count"),
    # employee details
    ("اديني بيانات محمود فتحي", "employee"), ("تفاصيل الموظف MY-0003", "employee"),
    ("رقم تليفون سارة منى كام", "employee"), ("قسم هبة جمال ايه", "employee"),
    ("اعرضلي ملف علي حسن", "employee"), ("تاريخ تعيين نور خالد امتى", "employee"),
    # attendance
    ("مين غاب النهارده", "attendance"), ("حد اتأخر انهارده؟", "attendance"),
    ("عايز اعرف مين مجاش امبارح", "attendance"), ("حضور الشهر ده عامل ازاي", "attendance"),
    ("في مشاكل في الحضور؟", "attendance"), ("مين نسي يبصم النهارده", "attendance"),
    ("اتأخر كام مرة الشهر ده", "attendance"), ("تقرير الغياب", "attendance"),
    ("هاتلي الغايبين بكره", "attendance"), ("مين انصرف بدري", "attendance"),
    # leave balance
    ("كام يوم اجازة فاضل لسارة", "leave"), ("رصيد اجازات الفندق كله", "leave"),
    ("هبة خدت كام يوم اجازة السنة دي", "leave"), ("علي حسن باقيله كام اجازه", "leave"),
    ("رصيد الاجازات للموظف MY-0002", "leave"), ("نور عندها اجازة اعتيادية كام يوم", "leave"),
    ("اعرف رصيد الاجازات العارضة لمحمود", "leave"), ("الرصيد المتاح من الاجازه ل احمد", "leave"),
    # advances
    ("السلف الجديدة", "advance"), ("احمد واخد سلفه قد ايه", "advance"),
    ("مين عليه اقساط", "advance"), ("اقساط السلفة اللي لسه ماتخصمتش", "advance"),
    ("كام سلفة مستنية الموافقة", "advance"), ("هبة سددت سلفتها؟", "advance"),
    ("اجمالي السلف الشهر ده", "advance"), ("مين طلب سلفه الاسبوع ده", "advance"),
    # sanctions / rewards
    ("الجزاءات بتاعة الشهر", "sanction"), ("حد اتعاقب انهارده؟", "sanction"),
    ("علي حسن خد جزاء قبل كده؟", "sanction"), ("اعرض المكافئات", "sanction"),
    ("ايه العقوبات اللي اتسجلت", "sanction"), ("هل نور اتجازت الشهر ده", "sanction"),
    ("جزاءات المطبخ", "sanction"),
    # payroll
    ("مرتبات الشهر ده كام", "payroll"), ("كام صافي مرتب هبة", "payroll"),
    ("اديني كشف المرتبات بتاع نوفمبر", "payroll"), ("هنصرف كام رواتب", "payroll"),
    ("مرتب احمد السيد ايه", "payroll"), ("الاستقطاعات من مرتب محمود", "payroll"),
    ("اجمالي الرواتب المستحقة", "payroll"), ("ورقه المرتبات للشهر اللي فات", "payroll"),
    # pre-payroll review
    ("مراجعة المرتبات قبل الصرف", "prepay"), ("قبل ما اعتمد الرواتب شوف في ايه غلط", "prepay"),
    ("فحص ما قبل اعتماد المرتبات", "prepay"), ("في مشكلة في المرتبات قبل الاعتماد؟", "prepay"),
    ("راجع كل حاجه قبل مرتبات الشهر", "prepay"),
    # weekly summary
    ("ملخص الاسبوع الماضي", "weekly"), ("اخبار الاسبوع ده", "weekly"),
    ("ايه اللي حصل الاسبوع ده في الفندق", "weekly"), ("تقرير الاسبوع", "weekly"),
    # how-to
    ("ازاي اضيف موظف", "howto"), ("فين ازرار تسجيل الاجازه", "howto"),
    ("ازاي اعمل نسخة احتياطية", "howto"), ("طريقه طباعة المرتبات", "howto"),
    ("عايز اغير كلمة السر", "howto"), ("ازاي اضيف سلفه", "howto"),
    ("ايه الخطوات عشان استورد الحضور", "howto"),
    # not a report question
    ("ايه رايك في الجو", "none"), ("اكتبلي رسالة شكر لموظف", "none"), ("احكيلي نكتة", "none"),
    ("مين اكبر دوله في العالم", "none"), ("ترجملي الجملة دي للانجليزي", "none"),
    ("انت مين", "none"), ("صباح الخير", "none"), ("شكرا", "none"),
    ("اقترح اسم لمطعم الفندق", "none"), ("ايه معني كلمة بوفيه", "none"),
    ("اعمللي جدول رحلات", "none"), ("اكتبلي اعلان وظيفه", "none"), ("كام الساعه", "none"),
    ("ايه احسن لون للافتة", "none"),
    # English / Chinese
    ("how many employees do we have", "count"),
    ("leave balance for Sara Mona", "leave"),
    ("payroll for this month", "payroll"), ("tell me a joke", "none"),
    ("现在有多少员工", "count"), ("今天谁缺勤", "attendance"), ("查询预支", "advance"), ("给我讲个笑话", "none"),
    # Franco-Arabic (Arabic written in Latin letters)
    ("kam mowazaf 3andna", "count"),
    ("ressed agaza mahmoud", "leave"), ("salfa ahmed kam", "advance"),
    ("mortab hoba kam", "payroll"),
    ("ezay adaf mowazaf", "howto"),
]
