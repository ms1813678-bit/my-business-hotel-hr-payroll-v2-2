"""A refusal raised before the evidence read still reaches the page that shows a reason (Main, 10 Dec 2026)."""
from pathlib import Path
from types import SimpleNamespace

from app.leave_termination_routes import refusal_text


def test_a_missing_monthly_earning_names_itself_on_the_page():
    """The real reason was 'no saved monthly earning', while the page answered 'check the source and date'."""
    sentence, detail = refusal_text(ValueError('Recorded monthly earning evidence required.'),
                                    SimpleNamespace(code='E-17'))
    assert 'مفيش استحقاق شهري محفوظ للموظف E-17' in sentence
    assert 'احسب الاستحقاق الشهري' in sentence
    assert detail == 'Recorded monthly earning evidence required.'


def test_every_other_refusal_keeps_the_sentence_that_was_there():
    sentence, _detail = refusal_text(ValueError('something else went wrong'), SimpleNamespace(code='E-17'))
    assert 'بيانات الإثبات ناقصة أو غير مقروءة' in sentence


def test_the_monthly_reading_sits_inside_the_handler_that_shows_a_reason():
    """Source wiring: the lookup must be raised inside the try whose except renders the reason."""
    routes = (Path('app') / 'leave_termination_routes.py').read_text(encoding='utf-8')
    handled = routes.split('if not submitted:')[1].split('except ValueError as exc:')[0]
    assert 'monthly = db.scalars(' in handled.split('try:')[-1]
    assert 'Recorded monthly earning evidence required.' in handled
