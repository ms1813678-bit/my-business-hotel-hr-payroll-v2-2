"""The experience certificate paragraph, in the three languages.

The wording is final, relayed by Main on 5 Dec 2026 ("Mo delegated the choice, this is the final text").
It is kept apart from app/experience_certificate.py, which carries mechanics only. The hotel name stays
English in every language. Variables: name, job title, start date, end date. The certificate gives no
reason for the end of service and the text takes no such variable. Dates follow the salary certificate
(app/salary_certificate_text.py): ``dd/mm/yyyy`` in Arabic and English, ``yyyy年m月d日``
in Chinese. A job title is printed as stored (job titles stay English).
"""
from datetime import date

HOTEL_NAME = "M.Y. Business Hotel"

TEXT = {
    "ar": "تشهد إدارة فندق {hotel} بأن السيد/السيدة {name} قد عمل لدينا بوظيفة {title} خلال الفترة من {start} إلى {end}، "
          "وقد اتسم خلالها بالكفاءة والالتزام في أداء عمله. وقد صدرت هذه الشهادة بناءً على طلبه، دون أدنى مسئولية على الفندق.",
    "en": "This is to certify that Mr./Ms. {name} was employed by {hotel} as {title} from {start} to {end}. "
          "During this period, their performance and conduct were satisfactory. This certificate is issued at their request "
          "and without any liability on the part of the hotel.",
    "zh": "兹证明 {name} 于 {start} 至 {end} 期间在 {hotel} 担任 {title}，任职期间工作表现良好。本证明应本人要求出具，酒店不承担任何责任。",
}


def format_date(value: date, language: str) -> str:
    if language == "zh":
        return f"{value.year}年{value.month}月{value.day}日"
    if language == "en":
        return f"{value.day:02d}/{value.month:02d}/{value.year}"
    # One date shape in every sheet (Main, 9 Dec 2026): a formal paper that goes out must not write "31 / 12 / 2024"
    # in one certificate and "31/12/2024" in the next.
    return f"{value.day:02d}/{value.month:02d}/{value.year}"


def paragraph(language: str, *, name: str, job_title: str, start_date: date, end_date: date) -> str:
    """The paragraph for one language; an unknown language gets Arabic, the primary one."""
    language = language if language in TEXT else "ar"
    if start_date > end_date:
        raise ValueError("start date is after end date")
    for label, value in (("name", name), ("job title", job_title)):
        if not isinstance(value, str) or not value.strip() or any(ord(c) < 32 for c in value):
            raise ValueError(f"{label} is required")
    return TEXT[language].format(hotel=HOTEL_NAME, name=name.strip(), title=job_title.strip(),
                                 start=format_date(start_date, language), end=format_date(end_date, language))
