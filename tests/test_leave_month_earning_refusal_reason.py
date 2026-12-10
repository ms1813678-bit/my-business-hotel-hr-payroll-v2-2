"""The earning review names the reason it refused (Main, 10 Dec 2026)."""
from sqlalchemy.exc import OperationalError

from app.leave_month_earning_routes import refusal_message


def test_a_bad_source_names_the_source():
    status, message = refusal_message(ValueError('Resolved source required.'))
    assert status == 400
    assert message.startswith('المصدر المختار مش صالح.')
    assert 'Resolved source required.' in message


def test_an_employee_outside_the_source_says_so():
    status, message = refusal_message(ValueError('Exact selected employee source required.'))
    assert status == 400 and 'الموظف ده مش موجود في المصدر المختار' in message


def test_an_expired_review_names_itself():
    status, message = refusal_message(ValueError('Review identity changed.'))
    assert status == 400 and 'انتهت صلاحيتها' in message


def test_a_lock_answers_503_and_keeps_the_retry_sentence():
    locked = OperationalError('select 1', {}, Exception('lock timeout'))
    locked.orig = type('Orig', (), {'sqlstate': '55P03'})()
    status, message = refusal_message(locked)
    assert status == 503 and 'استنى ثانيتين' in message


def test_an_unknown_database_error_does_not_claim_nothing_was_saved():
    broken = OperationalError('select 1', {}, Exception('connection reset'))
    status, message = refusal_message(broken)
    assert status == 400
    assert 'مفيش حاجة اتسجلت' in message
