"""The advance card's limit is the request's own recorded ordinary percent, not a hardcoded 25%."""
from decimal import Decimal

from app.models import AdvanceRequest
from tests.test_advance_routes import advance_client, login  # noqa: F401


def test_card_cap_equals_salary_basis_times_recorded_percent(advance_client):
    from datetime import date
    with advance_client.test_session_factory() as db:
        db.add(AdvanceRequest(employee_id=advance_client.test_employee_id, request_date=date(2026, 11, 17),
            payroll_month=date(2026, 11, 1), amount=Decimal("1000.00"), advance_type="regular",
            salary_basis=Decimal("5000.00"), reason="synthetic", status="pending", created_by="advance-admin",
            ordinary_percent_snapshot=Decimal("40.00"), exceptional_percent_snapshot=Decimal("60.00")))
        db.commit()
    login(advance_client)
    html = advance_client.get("/advances").text
    import re
    card = re.search(r'<p class="adv-card-amounts">(.*?)</p>', html, re.S).group(1)
    assert "2,000.00" in card and "1,250.00" not in card     # 5000 x 40%, not 5000 x 25%
