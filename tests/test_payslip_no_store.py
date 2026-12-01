"""The payslip PDF is never cached."""
from tests.test_payslip import approve_register_marks, client, factory, login  # noqa: F401


def test_payslip_pdf_is_no_store(client):
    approve_register_marks(client.test_session_factory)
    login(client)
    response = client.get("/payroll/runs/1/items/1/payslip.pdf")
    assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
