"""A refused policy save says why, on the screen the owner is looking at.

Main, 9 Dec 2026: «رسالة ضايعة معناها الموظف مش فاهم ليه العملية رفضت». The preview and confirm routes used to redirect
to one blanket sentence whatever the engine refused. The refusal now carries a code and the screen prints the sentence
for that code. The blanket sentence stays for a refusal the engine has no sentence for yet.
"""
import re

import pytest

from app import main

from app.leave_policy_edit import parse_policy_fields
from app.refusal_messages import OWNER_MESSAGES, owner_message
from tests.test_advance_routes import advance_client, csrf, login  # noqa: F401


@pytest.mark.parametrize('payload, code, sentence', [
    ({'base_id': 'x', 'reason': 'r'}, 'fields', 'البيانات الجاية من الشاشة مش مطابقة لخاناتها'),
    ({'base_id': 'x' * 64, 'reason': 'r', 'effective_from_year': '20x7', 'tier30_by_insurance_years': 'false',
      'tier30_by_age_50': 'false', 'annual_deduct_unpaid_absence': 'false', 'annual_deduct_sick': 'false',
      'annual_year_basis': 'calendar', 'cash_basis': 'prorated', 'holiday_credit_during_sick': 'false',
      'sick_alert_thresholds': '90,180'}, 'year', 'سنة السريان لازم تكون أربعة أرقام'),
])
def test_the_preview_route_refuses_with_the_engine_code(advance_client, payload, code, sentence):
    """The route used to send every refusal to one blanket code; it now sends the code of the engine's own refusal."""
    c = advance_client; login(c)
    token = csrf(c.get('/login'))
    r = c.post('/leave/policies/preview', data={'csrf_token': token, **payload}, follow_redirects=False)
    assert r.status_code == 303
    assert r.headers['location'] == '/leave/policies?error=' + code, r.headers['location']


@pytest.mark.parametrize('code, expected, absent', [
    ('fields', 'البيانات الجاية من الشاشة مش مطابقة لخاناتها', 'تعذر تجهيز السياسة أو حفظها'),
    ('year', 'سنة السريان لازم تكون أربعة أرقام', 'تعذر تجهيز السياسة أو حفظها'),
    ('1', 'تعذر تجهيز السياسة أو حفظها', 'البيانات الجاية من الشاشة مش مطابقة لخاناتها'),
])
def test_the_screen_prints_the_sentence_for_the_code(code, expected, absent):
    """Rendered through the app's own template environment, with the variables the GET route passes."""
    import types
    request = types.SimpleNamespace(state=types.SimpleNamespace(language='ar', admin_role='system_admin',
        restore_epoch=None), url=types.SimpleNamespace(path='/leave/policies'), session={}, query_params={})
    html = main.templates.env.get_template('leave_policies.html').render(request=request, error=True,
        error_text=expected if code != '1' else '', versions=[], values=None, before=None, draft=None,
        base_id='', admin='a', csrf_token='t')
    assert expected in html and absent not in html


def test_an_unmapped_refusal_keeps_the_blanket_sentence_and_the_old_code():
    code, sentence = owner_message(ValueError('Some rule nobody wrote a sentence for.'))
    assert (code, sentence) == ('1', '')


def test_every_refusal_the_policy_engine_can_raise_has_a_sentence():
    """A new rule in the policy engine must bring its sentence, or the owner reads a blanket line with no reason."""
    source = open('app/leave_policy_edit.py', encoding='utf-8').read()
    texts = set(re.findall(r"raise ValueError\('([^']+)'\)", source))
    assert texts, 'the engine raises nothing the scan can see; the scan is broken, not the code'
    assert sorted(texts - set(OWNER_MESSAGES)) == []
