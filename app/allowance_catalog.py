"""Owner-approved optional monthly allowance catalog, independent of bonuses."""
from decimal import Decimal

CATALOG = (
    ('housing', 'بدل سكن', 'Housing allowance', '住房补贴'),
    ('transport', 'بدل انتقال', 'Transport allowance', '交通补贴'),
    ('meal', 'بدل وجبات', 'Meal allowance', '餐费补贴'),
    ('communication', 'بدل اتصالات', 'Communication allowance', '通讯补贴'),
    ('job_nature', 'بدل طبيعة عمل', 'Job-nature allowance', '岗位津贴'),
    ('supervisory', 'بدل إشراف', 'Supervisory allowance', '管理津贴'),
    ('cost_of_living', 'بدل غلاء معيشة', 'Cost-of-living allowance', '生活成本补贴'),
    ('shift', 'بدل ورديات', 'Shift allowance', '轮班津贴'),
    ('uniform', 'بدل زي عمل', 'Uniform allowance', '工服补贴'),
    ('other', 'بدلات أخرى', 'Other allowances', '其他津贴'),
)
KINDS = tuple(row[0] for row in CATALOG)


def total(item):
    """Derived from separate rows. Explicit snapshot supports read-only simulation."""
    snapshot = getattr(item, '_allowance_snapshot', None)
    if snapshot is not None:
        return Decimal(snapshot)
    return sum((Decimal(row.amount) for row in getattr(item, 'allowances', ())), Decimal('0.00'))


def label(kind, language='ar'):
    index = {'ar': 1, 'en': 2, 'zh': 3}.get(language, 1)
    return next(row[index] for row in CATALOG if row[0] == kind)
