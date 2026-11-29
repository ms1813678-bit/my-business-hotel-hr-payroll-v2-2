"""Live 3-language HTTP check: termination decision screen, short-service branch.

The six-month patch renders a distinct branch for a leaver under six months
(entitlement cancelled, taken days deducted for information). Its Arabic UI
strings were added to the EN/ZH catalogs; this proves over real HTTP that the
branch actually renders pure English and pure Chinese. Synthetic data only.
"""
from datetime import date

from fastapi.testclient import TestClient
from sqlalchemy import select

from app import main
from app.models import AdminAccount, EmployeeServicePeriod
from app.security import hash_password
from tests.test_department_workbook_store import context  # noqa
from tests.test_leave_historical_evidence import history_context  # noqa
from tests.test_leave_completed_year_source import prior_year  # noqa
from tests.test_shift_day_http import token

PASSWORD = 'Synthetic-Short-Language-1700!'
END = '2025-12-31'

AR_BADGE = 'أقل من ستة أشهر (يُحسب يوم التعيين وآخر يوم عمل)'
AR_TEXT = 'استحقاق الإجازة ملغى، والإجازة السنوية المأخوذة تُخصم من مستحقات التصفية. لا تُسجل أيام موجبة.'
EN_BADGE = 'Under six months (hire day and last work day both counted)'
EN_TEXT = ('The leave entitlement is cancelled and the annual leave already taken '
           'is deducted from the clearance dues. No positive days can be recorded.')
ZH_BADGE = '少于六个月（入职日和最后工作日都计入）'
ZH_TEXT = '休假权益取消，已休年假从结算款项中扣除。不能记录正数天数。'


def test_short_service_branch_renders_pure_ar_en_zh(prior_year, monkeypatch):
    db, employee, kinds, args = prior_year
    period = db.scalar(select(EmployeeServicePeriod).where(
        EmployeeServicePeriod.employee_id == employee.id))
    period.end_date = date(2025, 12, 31)
    actor = db.get(AdminAccount, args['actor_id'])
    actor.password_hash = hash_password(PASSWORD)
    username, selection_id = actor.username, args['selection_id']
    db.commit()
    monkeypatch.setattr(main, 'send_login_alert', lambda *a, **k: None)
    monkeypatch.setattr(main, 'send_telegram_login_event', lambda *a, **k: None)
    url = f'/leave/termination-decision/{selection_id}'
    with TestClient(main.app) as client:
        assert client.post('/login', data=dict(csrf_token=token(client.get('/login')), username=username,
                           password=PASSWORD), follow_redirects=False).status_code == 303
        pages = {}
        for lang, header in {'ar': 'ar', 'en': 'en', 'zh': 'zh-CN'}.items():
            client.cookies.set('my_hr_language', lang)
            page = client.get(url, params={'end_work_date': END})
            assert page.status_code == 200, (lang, page.status_code, page.text[:200])
            assert page.headers['content-language'] == header, lang
            pages[lang] = page.text
        assert AR_BADGE in pages['ar'] and AR_TEXT in pages['ar']
        assert EN_BADGE in pages['en'] and EN_TEXT in pages['en']
        assert AR_BADGE not in pages['en'] and AR_TEXT not in pages['en']
        assert ZH_BADGE in pages['zh'] and ZH_TEXT in pages['zh']
        assert AR_BADGE not in pages['zh'] and AR_TEXT not in pages['zh']
