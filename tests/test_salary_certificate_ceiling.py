"""The certificate refuses a stored basic salary above Mo's ceiling, and says so in the page's language.

The ceiling lives in employee_limits.MAX_BASIC_SALARY and the form and the import enforce it, but a record that came
in through sync or restore could hold more and the certificate would print it (Main, 10 Dec 2026). The check is its own
function called from both certificate routes.
"""
from decimal import Decimal

import pytest

from app.employee_limits import MAX_BASIC_SALARY
from app.i18n import EN, ZH
from app.salary_certificate import CertificateRefused, basic_salary_within_ceiling, certificate_basic_ceiling

ARABIC = 'الراتب الأساسي أكبر من الحد المسموح وهو مليون جنيه. راجع الراتب في ملف الموظف قبل إصدار الشهادة.'


def test_the_ceiling_itself_is_allowed_and_a_piastre_above_it_is_not():
    basic_salary_within_ceiling(MAX_BASIC_SALARY)
    basic_salary_within_ceiling(str(MAX_BASIC_SALARY))
    with pytest.raises(CertificateRefused):
        basic_salary_within_ceiling(Decimal(MAX_BASIC_SALARY) + Decimal('0.01'))


def test_a_two_million_record_is_refused():
    source = dict(basic='2000000.00')
    with pytest.raises(CertificateRefused) as refusal:
        certificate_basic_ceiling(source)
    assert ARABIC in str(refusal.value)


def test_the_refusal_is_said_in_the_language_of_the_page():
    """The expected text is the catalog's own sentence for each language, compared exactly.

    "Carries no Arabic letters" was the first version of this test and it passed on an empty string, on a raw code and
    on "OK" (Main, 10 Dec 2026). A translation test proves the sentence, never the absence of one.
    """
    source = dict(basic='2000000.00')
    for language, expected in (('ar', ARABIC), ('en', EN[ARABIC]), ('zh', ZH[ARABIC])):
        assert expected, f"the catalog has no {language} entry for the ceiling sentence"
        with pytest.raises(CertificateRefused) as refusal:
            certificate_basic_ceiling(source, language)
        assert str(refusal.value) == expected


def test_a_record_at_the_ceiling_still_issues():
    certificate_basic_ceiling(dict(basic=str(MAX_BASIC_SALARY)))
