"""The dashboard speaks to the role that is reading it.

The subtitle told every role that the page lists «المهام التي تحتاج قرار مسؤول الموارد البشرية»: the finance manager
was handed the HR manager's queue and their own went unnamed (reviewer's user journey on the paid head, 10 Dec 2026,
through Instinct). The task cards follow the same rule: a card opens a screen, and the role that cannot save on that screen
is not given the card.
"""

import re

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from app.db import Base, get_db
from app.main import app
from app.models import AdminAccount
from app.security import hash_password
from tests.shared_test_db import file_backed_engine

PASSWORD = "Dashboard-Role-Copy-123!"
HR_LINE = "نظرة سريعة على حالة العمل والمهام التي تحتاج قرار مسؤول الموارد البشرية."
FINANCE_LINE = "نظرة سريعة على حالة العمل والمهام التي تحتاج قرار مدير المالية."
FALLBACK_LINE = "نظرة سريعة على حالة العمل والمهام التي تحتاج قرارك."
PAYROLL_CARD = 'href="/payroll"'


def _csrf(response):
    match = re.search(r'name="csrf_token" value="([^"]+)"', response.text)
    assert match, response.text[:400]
    return match.group(1)


@pytest.fixture()
def client(monkeypatch, tmp_path):
    # A file per test, not one shared in-memory connection: the application's own threads share this
    # factory and their rollback used to wipe the rows a fixture was still writing (tests/shared_test_db.py).
    engine = file_backed_engine(tmp_path, "test_dashboard_role_copy.db")
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    Base.metadata.create_all(bind=engine)
    with factory() as db:
        for role in ("system_admin", "finance", "assistant_manager"):
            db.add(AdminAccount(username=f"dash-{role}", password_hash=hash_password(PASSWORD), active=True,
                                role=role))
        db.commit()

    def override_get_db():
        with factory() as db:
            yield db

    app.dependency_overrides[get_db] = override_get_db
    monkeypatch.setattr("app.main.SessionLocal", factory)
    try:
        with TestClient(app) as test_client:
            test_client.test_session_factory = factory
            yield test_client
    finally:
        app.dependency_overrides.clear()
        Base.metadata.drop_all(bind=engine)
        engine.dispose()


def _dashboard_as(client, role):
    client.cookies.clear()
    page = client.get("/login")
    response = client.post("/login", data={"username": f"dash-{role}", "password": PASSWORD,
                                           "csrf_token": _csrf(page)}, follow_redirects=False)
    assert response.status_code == 303, response.text[:400]
    dashboard = client.get("/")
    assert dashboard.status_code == 200, dashboard.text[:400]
    return dashboard.text


@pytest.mark.parametrize("role,line", [
    ("system_admin", HR_LINE),
    ("finance", FINANCE_LINE),
])
def test_the_subtitle_names_the_role_reading_it(client, role, line):
    text = _dashboard_as(client, role)
    assert line in text, f"the {role} dashboard does not carry its own line"
    for other in {HR_LINE, FINANCE_LINE, FALLBACK_LINE} - {line}:
        assert other not in text, f"the {role} dashboard carries another role's line: {other}"


def test_the_hr_line_never_reaches_the_finance_manager(client):
    """The exact sentence the reviewer saw on the finance dashboard."""
    assert HR_LINE not in _dashboard_as(client, "finance")


def test_the_payroll_task_card_follows_the_role(client):
    """The payroll bundle is the HR manager and the finance manager: both see the card, nobody else opens the page."""
    assert PAYROLL_CARD in _dashboard_as(client, "finance")
    assert PAYROLL_CARD in _dashboard_as(client, "system_admin")
    # The assistant manager never reaches the dashboard: the route sends them to the attendance screen.
    client.cookies.clear()
    page = client.get("/login")
    client.post("/login", data={"username": "dash-assistant_manager", "password": PASSWORD,
                                "csrf_token": _csrf(page)}, follow_redirects=False)
    response = client.get("/", follow_redirects=False)
    assert response.status_code == 303 and response.headers["location"] == "/attendance/import"


def test_a_count_on_the_dashboard_is_never_printed_as_money(client):
    """The advances card counted right and printed wrong.

    It showed «1.00» for one pending request, because the count went through fmt_money (always two decimals). The number
    was correct in the database and unreadable on the owner's morning screen (10 Dec 2026). Counts go through
    fmtcount, and this pins it: no card on the dashboard prints a count with a decimal part.
    """
    import re as _re

    text = _dashboard_as(client, "finance")
    card = _re.search(r"سلف قيد الإجراء</span>\s*<strong>([^<]*)</strong>", text)
    assert card is not None, "the advances card is missing"
    assert "." not in card.group(1), f"a count is printed as an amount: {card.group(1)!r}"
    assert card.group(1).isdigit(), card.group(1)
