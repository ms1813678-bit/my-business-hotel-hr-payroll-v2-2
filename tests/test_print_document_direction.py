"""A print sheet keeps the document's own direction; the interface language only picks the toolbar words.

The middleware rewrites ``<html lang dir>`` from the interface language (app/i18n.py). The salary certificate
carries Arabic and Chinese on one sheet in the Arabic and Chinese interfaces, so it is an Arabic document there
and must stay right to left in both; only the English interface prints a left-to-right English sheet
(Main, 5 Dec 2026 19:10).
"""
from pathlib import Path

from jinja2 import Environment, FileSystemLoader

from app.experience_certificate_routes import LOGO_URL, SIGNATURES as EXPERIENCE_SIGNATURES
from app.experience_certificate_routes import TITLE as EXPERIENCE_TITLE
from app.experience_certificate_routes import sheets as experience_sheets
from app.i18n import translate_html, translate_text
from app.salary_certificate_text import HOTEL_NAME, SIGNATURES, TITLES, language_of, sheets

TEMPLATES = Path(__file__).resolve().parents[1] / 'app' / 'templates'
VALUES = dict(employee_name='موظف تجريبي', national_id='29001010101010', start_date='2024-01-01', date='2026-12-05',
              salary='6000.00', salary_words_ar='ستة آلاف', salary_words_zh='六千', latin_name='Test Employee',
              bank_ar='البنك التجريبي', bank_zh='测试银行')


def certificate(interface, values=VALUES):
    """The page the issue route returns for this interface: the template, then the middleware's own translation."""
    environment = Environment(loader=FileSystemLoader(str(TEMPLATES)), autoescape=True)
    language = language_of(interface)
    html = environment.get_template('salary_certificate_print.html').render(
        sections=sheets(values, interface), title=TITLES[language], signatures=SIGNATURES[language],
        hotel_name=HOTEL_NAME, logo_url='/static/hotel-logo-transparent.png',
        print_label=translate_text('طباعة', interface))
    return translate_html(html, interface)


def sheet_body(page):
    return page[page.index('<main>'):page.index('</main>')]


def html_tag(name):
    source = (TEMPLATES / name).read_text(encoding='utf-8')
    start = source.index('<html')
    return source[start:source.index('>', start)]


def test_page_direction_follows_the_sheet_not_the_interface():
    assert '<html lang="ar" dir="rtl"' in certificate('ar')
    assert '<html lang="ar" dir="rtl"' in certificate('zh')
    assert '<html lang="en" dir="ltr"' in certificate('en')


def test_arabic_and_chinese_interface_print_the_same_sheet():
    arabic, chinese = certificate('ar'), certificate('zh')
    assert sheet_body(arabic) == sheet_body(chinese)
    assert 'مفردات الراتب' in sheet_body(chinese) and '工资证明' in sheet_body(chinese)


def test_english_interface_prints_the_english_sheet_only():
    english = certificate('en')
    assert 'This is to certify' in english and 'Test Employee' in english
    assert '工资证明' not in english and 'مفردات الراتب' not in english


def test_the_print_button_is_in_the_interface_language():
    assert '>طباعة</button>' in certificate('ar')
    assert '>Print</button>' in certificate('en')
    assert '>打印</button>' in certificate('zh')


def experience_certificate(interface):
    """The experience certificate is Arabic and Chinese in every interface, so every interface prints it RTL."""
    from datetime import date
    from types import SimpleNamespace
    employee = SimpleNamespace(full_name='Test Employee', position_en='Receptionist', position='موظف استقبال')
    record = dict(employee=employee, start_date=date(2024, 1, 1), end_date=date(2026, 11, 30), leaver=False)
    environment = Environment(loader=FileSystemLoader(str(TEMPLATES)), autoescape=True)
    html = environment.get_template('experience_certificate_print.html').render(
        sections=experience_sheets(record), title=EXPERIENCE_TITLE, signatures=EXPERIENCE_SIGNATURES,
        hotel_name=HOTEL_NAME, logo_url=LOGO_URL, print_label=translate_text('طباعة', interface))
    return translate_html(html, interface)


def test_the_experience_certificate_keeps_arabic_and_chinese_right_to_left_in_every_interface():
    arabic = experience_certificate('ar')
    for interface in ('ar', 'en', 'zh'):
        page = experience_certificate(interface)
        assert '<html lang="ar" dir="rtl" data-no-translate data-fixed-direction>' in page
        assert sheet_body(page) == sheet_body(arabic)
    assert '>طباعة</button>' in arabic
    assert '>Print</button>' in experience_certificate('en')
    assert '>打印</button>' in experience_certificate('zh')


def test_a_fixed_direction_page_keeps_its_own_lang_and_dir():
    page = translate_html('<html lang="ar" dir="rtl" data-fixed-direction data-no-translate>'
                          '<body><p>مرحبا</p></body></html>', 'zh')
    assert '<html lang="ar" dir="rtl" data-fixed-direction data-no-translate>' in page
    assert 'مرحبا' in page


def test_the_other_language_fixed_sheets_carry_the_same_marker():
    clearance = html_tag('forms_single_print.html')
    assert 'data-fixed-direction' in clearance and 'dir="rtl"' in clearance
    request_form = html_tag('forms_request_print.html')
    assert 'data-fixed-direction' in request_form and "'ltr' if english else 'rtl'" in request_form
