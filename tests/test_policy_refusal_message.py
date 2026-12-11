"""A refused policy save says why, on the screen the owner is looking at.

9 Dec 2026: «رسالة ضايعة معناها الموظف مش فاهم ليه العملية رفضت». The preview and confirm routes used to redirect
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


# --- the overtime day screen: the blanket line named three reasons at once ------------------------------------------

@pytest.mark.parametrize('path, payload, code', [
    ('/payroll/items/999999/overtime-days/review', {}, 'item'),
    ('/payroll/items/999999/overtime-days/monthly', {}, 'confirm'),
])
def test_the_overtime_routes_send_the_engine_code(advance_client, path, payload, code):
    c = advance_client; login(c)
    token = csrf(c.get('/login'))
    r = c.post(path, data={'csrf_token': token, 'work_date': '2026-01-05', 'manual_hours': '1', 'reason': '',
        'predecessor_id': '', **payload}, follow_redirects=False)
    assert r.status_code == 303
    assert r.headers['location'].endswith('?error=' + code), r.headers['location']


@pytest.mark.parametrize('code, expected, absent', [
    ('item', 'بند المرتب ده مش موجود', 'لم يتم التأكيد. تغير المصدر'),
    ('changed', 'الأيام اتغيّرت بعد ما راجعت الإجمالي', 'لم يتم التأكيد. تغير المصدر'),
    ('review', 'لم يتم التأكيد. تغير المصدر', 'الأيام اتغيّرت بعد ما راجعت الإجمالي'),
])
def test_the_overtime_screen_prints_the_sentence_for_the_code(code, expected, absent):
    import types

    from app.refusal_messages import OVERTIME_SENTENCES, sentence_for_code
    request = types.SimpleNamespace(state=types.SimpleNamespace(language='ar', admin_role='system_admin',
        restore_epoch=None), url=types.SimpleNamespace(path='/payroll/items/1/overtime-days'), session={},
        query_params={})
    html = main.templates.env.get_template('overtime_day_review.html').render(request=request, admin='a',
        csrf_token='t', item=types.SimpleNamespace(id=1), run=types.SimpleNamespace(status='draft'), awards=[],
        review=None, error=True, error_text=sentence_for_code(code, OVERTIME_SENTENCES) if code != 'review' else '',
        monthly=None, divisor=8)
    assert expected in html and absent not in html


def test_every_overtime_sentence_names_a_refusal_the_engine_really_raises():
    """The overtime engine has 50+ refusal texts, most of them internal invariants a screen cannot reach. Only the ones a
    person can hit are mapped, on purpose, and the rest keep the screen's own line. This pins that every mapped text is
    really the engine's, so a rename cannot leave a sentence attached to nothing."""
    source = open('app/overtime_day_award.py', encoding='utf-8').read()
    texts = set(re.findall(r"raise ValueError\('([^']+)'\)", source))
    mapped = {text for text in OWNER_MESSAGES if text in texts}
    assert len(mapped) == 15, sorted(mapped)


# --- the manual opening screen: the blanket line named no rule ------------------------------------------------

@pytest.mark.parametrize('path, payload, code', [
    # The route takes group_id, policy_id and reason as form fields; a reference that is not a stored hash is refused.
    ('/leave/opening/confirm-source', {'group_id': 'x', 'policy_id': 'y', 'reason': 'r'}, 'reference'),
])
def test_the_opening_routes_send_the_engine_code(advance_client, path, payload, code):
    c = advance_client; login(c)
    token = csrf(c.get('/login'))
    r = c.post(path, data={'csrf_token': token, **payload}, follow_redirects=False)
    assert r.status_code == 303
    assert r.headers['location'] == '/leave/opening?error=' + code, r.headers['location']


@pytest.mark.parametrize('code, expected, absent', [
    ('changed', 'المصدر اتبدل', 'راجع القيم والموظف والصلاحية'),
    ('1', 'راجع القيم والموظف والصلاحية', 'المصدر اتبدل'),
])
def test_the_opening_screen_prints_the_sentence_for_the_code(code, expected, absent):
    import types

    from app.refusal_messages import OPENING_SENTENCES, sentence_for_code
    request = types.SimpleNamespace(state=types.SimpleNamespace(language='ar', admin_role='system_admin',
        restore_epoch=None), url=types.SimpleNamespace(path='/leave/opening'), session={}, query_params={})
    html = main.templates.env.get_template('leave_manual_opening.html').render(request=request, admin='a',
        csrf_token='t', error=True, error_text=sentence_for_code(code, OPENING_SENTENCES) if code != '1' else '',
        reviews=[], selected_employee=None, recent_groups=[], policies=[], group_id=None, source_review=None,
        apply_review=None, apply_receipt=None, selection_id=None)
    assert expected in html and absent not in html


# --- the department-file comparison: the line named three checks at once --------------------------------------

def test_the_compare_route_sends_the_reason_code(advance_client):
    """A reference that is not a stored hash is refused before anything is read, and the refusal carries its code.

    The unreadable-file branch (BadZipFile/OSError -> 'file') is not reached from this harness: two junk uploads stop at
    the engine's own export check first, so that branch is covered by the screen test and the mapping, not by the route.
    """
    c = advance_client; login(c)
    token = csrf(c.get('/login'))
    r = c.post('/leave/departments/compare', data={'csrf_token': token, 'export_id': 'x'},
        files={'department_workbook': ('a.xlsx', b'x'), 'fingerprint_workbook': ('b.xlsx', b'y')},
        follow_redirects=False)
    assert r.status_code == 303
    assert r.headers['location'] == '/leave/departments?error=compare&reason=reference', r.headers['location']


@pytest.mark.parametrize('code, expected, absent', [
    ('files', 'لازم ترفع ملف القسم وملف البصمة', 'تعذرت مقارنة الملفين'),
    ('identity', 'ملف البصمة فيه تعارض هوية', 'تعذرت مقارنة الملفين'),
    ('file', 'الملف مش مقروء كملف Excel سليم', 'تعذرت مقارنة الملفين'),
])
def test_the_department_screen_prints_the_compare_sentence(code, expected, absent):
    import types

    from app.refusal_messages import COMPARE_SENTENCES, sentence_for_code
    request = types.SimpleNamespace(state=types.SimpleNamespace(language='ar', admin_role='system_admin',
        restore_epoch=None), url=types.SimpleNamespace(path='/leave/departments'), session={}, query_params={})
    from app.department_workflow_routes import MAX_COMPARE_BYTES
    from app.upload_limits import upload_limit_parts

    html = main.templates.env.get_template('leave_departments.html').render(request=request, admin='a',
        csrf_token='t', error='compare', upload_limit=upload_limit_parts(MAX_COMPARE_BYTES),
        compare_text=sentence_for_code(code, COMPARE_SENTENCES),
        export_reason=None, export_employees=[], export_more=None, export_basis_text='', months=[], choices=[],
        receipt=None, comparison=None, receipt_history=[], receipt_history_next=None, history=[], history_next=None,
        selected_export=None, department_id=None, month=None)
    assert expected in html and absent not in html


def test_an_unmapped_refusal_leaves_the_sentence_to_the_screen_and_the_generic_line_is_the_screen_s_own():
    """the decision (9 Dec 2026), corrected the same day: it used to pin that the unmapped code `1` always gets the
    generic line. That made the screen's own sentence dead code - every refusal read "unexpected error" even where the
    screen knew what to tell the manager. It pins the other way round now: an unmapped code returns no sentence, so the
    screen prints its own, and the generic line is what a screen prints when it has nothing better.

    What it does not prove: which sentence a given route prints, which is each screen's own test.
    """
    from app import i18n
    from app.refusal_messages import GENERIC_SENTENCE, OPENING_SENTENCES, sentence_for_code
    # The code `owner_message` returns for a refusal it cannot map leaves the sentence to the screen.
    assert sentence_for_code('1') == ''
    assert sentence_for_code('1', OPENING_SENTENCES) == ''
    assert sentence_for_code(None, OPENING_SENTENCES) == ''
    # A screen's own sentence is untouched.
    assert sentence_for_code('fields', OPENING_SENTENCES) and sentence_for_code('fields', OPENING_SENTENCES) != GENERIC_SENTENCE
    # And the owner reads it in the language of the page: the catalog carries both other languages.
    assert i18n.EN[GENERIC_SENTENCE].strip() and i18n.ZH[GENERIC_SENTENCE].strip()
    assert i18n.EN[GENERIC_SENTENCE] != GENERIC_SENTENCE and i18n.ZH[GENERIC_SENTENCE] != GENERIC_SENTENCE


def test_the_draft_review_shows_the_sick_thresholds_not_the_cash_tier():
    """Review, 10 Dec 2026: the before/after line fell through to "الفئة الكاملة" for every key it did not name, so the
    sick-alert thresholds were printed as the cash tier on both sides and the numbers the owner was changing were
    nowhere on the screen."""
    import types
    request = types.SimpleNamespace(state=types.SimpleNamespace(language='ar', admin_role='system_admin',
        restore_epoch=None), url=types.SimpleNamespace(path='/leave/policies'), session={}, query_params={})
    values = {'tier30_by_insurance_years': True, 'tier30_by_age_50': False,
              'annual_deduct_unpaid_absence': False, 'annual_deduct_sick': False,
              'annual_year_basis': 'calendar', 'cash_basis': 'prorated',
              'holiday_credit_during_sick': True, 'sick_alert_thresholds': (3, 7, 15)}
    before = {**values, 'sick_alert_thresholds': (5, 10)}
    draft = types.SimpleNamespace(reason='سبب تجريبي', effective_from_year=None, id=1,
                                  matching_policy_id=None, saved_policy_id=None)
    html = main.templates.env.get_template('leave_policies.html').render(request=request, error=False,
        error_text='', versions=[], values=values, before=before, draft=draft, base_id='', admin='a', csrf_token='t')
    assert 'الفئة الكاملة' not in html, "the cash tier is not what the sick thresholds say"
    assert '5,10' in html and '3,7,15' in html, "the thresholds are printed as they were and as they will be"


def _sentences_the_store_can_print() -> set[tuple[str, str]]:
    """Every (code, sentence) pair the refusal store can hand a screen.

    Two tables, and they are not the same table. SENTENCES holds one canonical sentence per code; OWNER_MESSAGES maps
    the engine's own refusal text to a code and a sentence, and 48 of those sentences are not in SENTENCES at all. The
    first version of this check looped SENTENCES only, so the reviewer could delete one of the other sentences and the
    suite stayed green (11 Dec 2026).
    """
    from app.refusal_messages import SENTENCES

    return set(SENTENCES.items()) | set(OWNER_MESSAGES.values())


def _codes_without_a_sentence(catalog: dict) -> list[str]:
    """Pairs whose sentence is empty or missing from a catalogue keyed by the Arabic sentence.

    The catalogues in app/i18n.py are keyed by the sentence the owner reads, not by the code, so a sentence that is
    edited, or that only ever lived in OWNER_MESSAGES, silently loses its English and Chinese (11 Dec 2026).
    """
    return sorted(f"{code} | {sentence}" for code, sentence in _sentences_the_store_can_print()
                  if not (catalog.get(sentence) or '').strip())


def test_every_refusal_code_has_a_sentence_in_all_three_languages():
    """A code with no sentence in one language prints that language's page in Arabic, or prints nothing."""
    from app.attendance_reasons import reason_text
    from app.i18n import EN, ZH
    from app.refusal_messages import SENTENCES

    assert len(SENTENCES) >= 70, "the refusal table shrank? the read is wrong"
    assert not [code for code, sentence in SENTENCES.items() if not (sentence or '').strip()]
    # The page reads a code through reason_text(code, language), so that is what is asked, not the catalogue shape.
    for language in ('ar', 'en', 'zh'):
        missing = sorted(code for code in SENTENCES if not (reason_text(code, language) or '').strip())
        assert not missing, (language, missing[:10])
    assert not _codes_without_a_sentence(EN), _codes_without_a_sentence(EN)
    assert not _codes_without_a_sentence(ZH), _codes_without_a_sentence(ZH)

    # The code sets of the two tables have to be the same set, both ways, named.
    codes_in_sentences = set(SENTENCES)
    codes_in_owner = {code for code, _ in OWNER_MESSAGES.values()}
    assert codes_in_sentences == codes_in_owner, sorted(codes_in_sentences ^ codes_in_owner)

    # The catalogues are keyed by the Arabic sentence, so editing one letter of a sentence drops its English and
    # Chinese in silence and the English page falls back to Arabic while every test stays green. Compare both tables,
    # both ways, and name what is missing, not just "some code has no sentence".
    sentences = {sentence for _, sentence in _sentences_the_store_can_print()}
    missing_en = sorted(sentences - set(EN))
    missing_zh = sorted(sentences - set(ZH))
    assert not missing_en, missing_en[:5]
    assert not missing_zh, missing_zh[:5]
    assert (sentences & set(EN)) == (sentences & set(ZH)), sorted((sentences & set(EN)) ^ (sentences & set(ZH)))[:5]
    assert not _codes_without_a_sentence(EN), _codes_without_a_sentence(EN)[:5]
    assert not _codes_without_a_sentence(ZH), _codes_without_a_sentence(ZH)[:5]

    # A catalogue nobody has seen fail is a catalogue nobody has tested. Drop one canonical sentence and one that only
    # OWNER_MESSAGES carries, and the check must name each pair. The second one is the case the first version missed.
    canonical_code, canonical_sentence = min(SENTENCES.items())
    mutated = {key: value for key, value in EN.items() if key != canonical_sentence}
    assert f"{canonical_code} | {canonical_sentence}" in _codes_without_a_sentence(mutated)

    owner_only = sorted({sentence for _, sentence in OWNER_MESSAGES.values()} - set(SENTENCES.values()))
    assert owner_only, ("every sentence is in both tables, so the mutation below would not prove the OWNER_MESSAGES "
                        "pass covers anything")
    victim = owner_only[0]
    expected = sorted(f"{code} | {sentence}" for code, sentence in _sentences_the_store_can_print()
                      if sentence == victim)
    mutated = {key: value for key, value in EN.items() if key != victim}
    assert _codes_without_a_sentence(mutated) == expected


def test_owner_message_never_returns_a_code_outside_the_table():
    """The route puts the returned code in the URL and the screen prints that code's sentence."""
    from app.refusal_messages import SENTENCES

    assert set(SENTENCES) == {code for code, _ in OWNER_MESSAGES.values()}
    for raw, (code, sentence) in OWNER_MESSAGES.items():
        assert owner_message(ValueError(raw)) == (code, sentence)
    # An unmapped refusal keeps the generic code and leaves the sentence to the screen; it never invents a code.
    assert owner_message(ValueError('a refusal nobody has mapped yet')) == ('1', '')


# --- the payroll run screen and the debts screen: each refusal carries its own code -------------------------------

from tests.test_payroll_guards import (  # noqa: E402,F401
    create_run as guard_create_run,
    csrf as guard_csrf,
    guard_client,
    login as guard_login,
)
from app.models import PayrollItem  # noqa: E402


def _sentence(code, language):
    from app.i18n import EN, ZH
    from app.refusal_messages import SENTENCES
    arabic = SENTENCES[code]
    return {'ar': arabic, 'en': EN[arabic], 'zh': ZH[arabic]}[language]


def _run_page_prints(client, run_id, code):
    """Walk the page the owner lands on, in all three languages, and read the sentence out of the HTML."""
    for language in ('ar', 'en', 'zh'):
        client.cookies.set('my_hr_language', language)
        page = client.get(f'/payroll/runs/{run_id}?error={code}')
        assert page.status_code == 200, language
        assert _sentence(code, language) in page.text, (language, code)


def test_cancelling_a_deduction_without_a_reason_names_the_reason_on_the_run_page(guard_client):
    """?error=deduction was one dead word for three different refusals, and the page said "the operation could not be
    done". The route now sends the engine's own code and the page prints that code's sentence (review, 11 Dec 2026)."""
    from app.payroll_workflow import DEDUCTION_LINES

    client = guard_client
    guard_login(client)
    run_id, item_id = guard_create_run(client)
    page = client.get(f'/payroll/runs/{run_id}')
    token = guard_csrf(page)
    kind = sorted(DEDUCTION_LINES)[0]
    response = client.post(f'/payroll/items/{item_id}/deductions/{kind}/cancel',
                           data={'csrf_token': token, 'reason': ''}, follow_redirects=False)
    assert response.status_code == 303
    assert response.headers['location'] == f'/payroll/runs/{run_id}?error=deduction_reason', response.headers['location']
    _run_page_prints(client, run_id, 'deduction_reason')


def test_approving_overtime_that_needs_daily_review_names_that_rule_on_the_run_page(guard_client):
    """The same dead code put every overtime refusal behind one word. This run carries a daily overtime digest, so the
    engine's own refusal is the daily-review rule, and the page prints that rule's sentence, not "the operation could
    not be done". The hours refusal has its own code and its own sentence in the same table."""
    client = guard_client
    guard_login(client)
    run_id, item_id = guard_create_run(client)
    with client.test_session_factory() as db:
        item = db.get(PayrollItem, item_id)
        item.overtime_hours = 0
        db.commit()
    token = guard_csrf(client.get(f'/payroll/runs/{run_id}'))
    response = client.post(f'/payroll/items/{item_id}/overtime-approve', data={'csrf_token': token},
                           follow_redirects=False)
    assert response.status_code == 303
    assert response.headers['location'] == f'/payroll/runs/{run_id}?error=overtime_daily', response.headers['location']
    _run_page_prints(client, run_id, 'overtime_daily')


def test_reviewing_an_absence_conflict_that_is_not_there_says_so_instead_of_naming_deductions(guard_client):
    """"item" printed the sentence for editing an item: the owner pressed review and read a line about deductions."""
    client = guard_client
    guard_login(client)
    run_id, item_id = guard_create_run(client)
    token = guard_csrf(client.get(f'/payroll/runs/{run_id}'))
    response = client.post(f'/payroll/items/{item_id}/absence-leave-review', data={'csrf_token': token},
                           follow_redirects=False)
    assert response.status_code == 303
    assert response.headers['location'] == f'/payroll/runs/{run_id}?error=no_conflict', response.headers['location']
    _run_page_prints(client, run_id, 'no_conflict')


def test_reversing_a_payment_without_a_reason_does_not_print_the_recording_sentence(guard_client):
    """The debts page had no branch for "reverse", so it told the owner to check the amount and the method: the
    sentence for recording a payment, not for cancelling one (review, 11 Dec 2026)."""
    client = guard_client
    guard_login(client)
    token = guard_csrf(client.get('/employee-debts'))
    response = client.post('/employee-debts/payments/999/reverse', data={'csrf_token': token, 'reason': ''},
                           follow_redirects=False)
    assert response.status_code == 303
    assert response.headers['location'] == '/employee-debts?error=reverse_reason', response.headers['location']
    recording = 'تعذر تسجيل السداد'
    for language in ('ar', 'en', 'zh'):
        client.cookies.set('my_hr_language', language)
        page = client.get('/employee-debts?error=reverse_reason')
        assert page.status_code == 200, language
        assert _sentence('reverse_reason', language) in page.text, language
        assert recording not in page.text, language


def test_every_error_code_the_run_page_handles_is_a_code_a_route_really_sends():
    """Two independent sources have to agree: the codes the run page has a branch for, and the codes the app really
    sends. register_approve was a branch no route ever sent - a sentence nobody could read, and a place the next reader
    would believe was wired (review, 11 Dec 2026). A test that pins that one name would stop it coming back and leave
    the next dead branch free to appear; this names the class."""
    import pathlib

    template = pathlib.Path('app/templates/payroll_run.html').read_text(encoding='utf-8')
    handled = set(re.findall(r'error == "([a-z_]+)"', template))
    assert len(handled) >= 15, sorted(handled)

    sent = set()
    for path in pathlib.Path('app').rglob('*.py'):
        source = path.read_text(encoding='utf-8')
        sent |= set(re.findall(r'[?&]error=([a-z_]+)', source))
        sent |= set(re.findall(r'["\']error["\']\s*:\s*["\']([a-z_]+)["\']', source))
        sent |= set(re.findall(r'^\s*code = "([a-z_]+)"', source, re.M))
    assert sent, 'the scan found no code any route sends; the scan is broken, not the page'

    orphans = sorted(handled - sent)
    assert not orphans, ('these codes have a branch on the run page but no route sends them, so the branch is dead: '
                         + ', '.join(orphans))
