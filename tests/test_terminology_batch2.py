"""Terminology batch (Mo, 28 Nov 2026 16:29, WhatsApp \"توصيتك\"): 31 reviewed rows, the 9 arrow rows and the 404 wording.

The five meaning-changing rows stay as they were."""
import pytest

from app.i18n import translate_text

APPLIED = [
    ('لوحة التحكم', 'zh', '仪表盘'),
    ('مساعد الذكاء الاصطناعي', 'zh', '智能助手'),
    ('السلف', 'zh', '预支'),
    ('الرواتب والمالية', 'zh', '薪酬与财务'),
    ('حسابات الدخول', 'en', 'User accounts'),
    ('حسابات الدخول', 'zh', '用户账户'),
    ('تفسير الرصيد والإفراج والمطابقة', 'en', 'Balance, Release and Reconciliation'),
    ('تفسير الرصيد والإفراج والمطابقة', 'zh', '余额、释放与核对说明'),
    ('مراجعة أيام الوقت الإضافي', 'en', 'Overtime Days Review'),
    ('مراجعة الوقت الإضافي اليوم', 'en', 'Daily Overtime Review'),
    ('مراجعة الوقت الإضافي اليوم', 'zh', '每日加班审核'),
    ('المخالصة السنوية', 'en', 'Annual Leave Settlement'),
    ('المخالصة السنوية', 'zh', '年假结算'),
    ('تخصيص استعمال الترحيل', 'en', 'Carry-Over Usage Allocation'),
    ('تخصيص استعمال الترحيل', 'zh', '结转使用分配'),
    ('استبعاد الترحيل المنتهي', 'en', 'Expired Carry-Over Exclusion'),
    ('استبعاد الترحيل المنتهي', 'zh', '已到期结转排除'),
    ('ملفات الأقسام', 'en', 'Department Workbooks'),
    ('ملفات الأقسام', 'zh', '部门工作簿'),
    ('تسليم الأيام للرواتب، قراءة فقط', 'en', 'Leave Days Handoff to Payroll (read only)'),
    ('تسليم الأيام للرواتب، قراءة فقط', 'zh', '休假天数移交工资（只读）'),
    ('تصفير رصيد الراحة والعطلة', 'en', 'Zero Weekly-Rest and Holiday Balance'),
    ('تصفير رصيد الراحة والعطلة', 'zh', '每周休息与法定假日余额清零'),
    ('مراجعة تجهيز بيانات اليوم', 'en', 'Day Evidence Preparation Review'),
    ('مراجعة تجهيز بيانات اليوم', 'zh', '当日资料准备审核'),
    ('مقارنة الوقت الإضافي اليوم دون اعتماد', 'en', 'Same-Day Overtime Comparison (no approval)'),
    ('مقارنة الوقت الإضافي اليوم دون اعتماد', 'zh', '同日加班比较（未批准）'),
    ('اعتماد شهور الحضور', 'zh', '考勤月份批准'),
    ('مراجعة الشهر', 'en', 'Monthly Review'),
    ('مراجعة الشهر', 'zh', '月度审核'),
    ('معاينة سياسة أساس الأجر', 'en', 'Pay-Basis Policy Preview'),
    ('الاستحقاق الشهري والإفراج', 'en', 'Monthly Earning and Release'),
    ('حفظ كلمة سر التشفير', 'en', 'Save passphrase'),
    ('حفظ كلمة سر التشفير', 'zh', '保存加密口令'),
    ('استعادة الدخول', 'en', 'Recover access'),
    ('استعادة الدخول', 'zh', '恢复访问'),
    ('تسجيل الحركة', 'en', 'Record ledger entry'),
    ('تسجيل الحركة', 'zh', '记录台账分录'),
    ('تصدير Excel مباشر', 'en', 'Export to Excel'),
    ('تصدير Excel مباشر', 'zh', '导出到 Excel'),
    ('عرض المراجعة', 'en', 'Review'),
    ('عرض المراجعة', 'zh', '查看审核'),
    ('عرض الأيام', 'en', 'View days'),
    ('عرض الأيام', 'zh', '查看天数'),
    ('اعتماد اليوم', 'zh', '批准当日'),
    ('اعتماد هذا اليوم', 'zh', '批准当日'),
    ('اعتماد الشهر نهائيًا', 'en', 'Approve Month (Final)'),
    ('الاستحقاق', 'en', 'Entitlement'),
    ('الاستحقاق', 'zh', '应计'),
    ('أيام الترحيل', 'en', 'Carried days'),
    ('إدارة الموظفين ←', 'en', 'Manage Employees →'),
    ('إدارة الموظفين ←', 'zh', '管理员工 →'),
    ('السجل الوظيفي ←', 'en', 'Employment Records →'),
    ('السجل الوظيفي ←', 'zh', '员工档案 →'),
    ('فتح الإجازات ←', 'en', 'Open Leave →'),
    ('فتح الإجازات ←', 'zh', '查看休假 →'),
    ('فتح الإجراءات ←', 'en', 'Open Actions →'),
    ('فتح الإجراءات ←', 'zh', '查看操作 →'),
    ('فتح الرواتب ←', 'en', 'Open Payroll →'),
    ('فتح الرواتب ←', 'zh', '查看工资 →'),  # language batch 4b (2e9ff93): the salary word is 工资 everywhere, 薪资 is gone
    ('فتح السلف ←', 'en', 'Open Advances →'),
    ('فتح السلف ←', 'zh', '查看预支 →'),
    ('فتح الموظفين ←', 'en', 'Open Employees →'),
    ('فتح الموظفين ←', 'zh', '打开员工 →'),
    ('فتح النسخ الاحتياطي ←', 'en', 'Open Backup →'),
    ('فتح النسخ الاحتياطي ←', 'zh', '打开备份 →'),
    ('مراجعة الحضور ←', 'en', 'Review Attendance →'),
    ('مراجعة الحضور ←', 'zh', '审核考勤 →'),
]

UNCHANGED = [
    ('الجزاءات والمكافآت', 'en', 'Sanctions & Rewards'),
    ('الجزاءات والمكافآت', 'zh', '奖惩管理'),
    ('الجلسة', 'en', 'Session'),
    ('الجلسة', 'zh', '会话'),
    ('إنهاء', 'en', 'End'),
    ('إنهاء', 'zh', '终止'),
    ('الفرع', 'zh', '分支机构'),
    ('اعتماد', 'en', 'Approve'),
]


@pytest.mark.parametrize(("arabic", "language", "expected"), APPLIED)
def test_applied_terms(arabic, language, expected):
    assert translate_text(arabic, language) == expected


@pytest.mark.parametrize(("arabic", "language", "kept"), UNCHANGED)
def test_meaning_changing_rows_stay_unchanged(arabic, language, kept):
    assert translate_text(arabic, language) == kept


def test_404_wording_is_formal_arabic_and_english_chinese_unchanged():
    arabic = "الرابط غير صحيح أو الصفحة انتقلت. ارجع إلى الرئيسية وأكمل من هناك."
    assert translate_text(arabic, "en") == "The link is wrong or the page has moved. Go back home and continue from there."
    assert translate_text(arabic, "zh") == "链接错误或页面已移动。请返回首页继续。"
    assert "اتنقلت" not in arabic


def test_english_and_chinese_arrows_point_forward():
    for arabic in ("إدارة الموظفين ←", "فتح الرواتب ←", "مراجعة الحضور ←"):
        assert translate_text(arabic, "en").endswith("→")
        assert translate_text(arabic, "zh").endswith("→")
        assert arabic.endswith("←")
