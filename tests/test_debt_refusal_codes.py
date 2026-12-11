"""The debt refusal carries a code, so its sentence is not the decision.

The route found the over-remaining refusal by `text.startswith("The payment is more than the remaining debt")`: one
word changed in that sentence and the employee went to a different branch, and the refusal itself prints the remaining
figure inside the sentence, so the text was never a stable key. app.employee_debts.DebtError carries the code now.

Two cases prove the direction of the fix, through the real route:
  - an engine refusal whose words are completely different still reports its own code,
  - a plain ValueError that happens to carry the old prefix reports something else, because the words no longer decide.

Mutation: put the startswith branch back in app.main.employee_debt_payment_route and the second case fails.
"""
from app.employee_debts import DebtError
from tests.test_advance_routes import advance_client, csrf, login  # noqa: F401


def _post(c, token):
    return c.post("/employee-debts/payments",
                  data={"csrf_token": token, "debt_id": 1, "amount": "100", "method": "wechat", "reference": ""},
                  follow_redirects=False)


def test_a_differently_worded_over_remaining_refusal_still_reports_its_code(advance_client, monkeypatch):  # noqa: F811
    c = advance_client
    login(c)

    def _raise(db, debt_id, amount, method, actor, reference=None):
        raise DebtError("debt_over", "words that are nothing like the old sentence (12)")

    monkeypatch.setattr("app.employee_debts.record_debt_payment", _raise)
    response = _post(c, csrf(c.get("/employee-debts")))
    assert response.status_code == 303
    assert response.headers["location"] == "/employee-debts?error=debt_over"


def test_the_old_prefix_in_a_plain_value_error_no_longer_decides(advance_client, monkeypatch):  # noqa: F811
    c = advance_client
    login(c)

    def _raise(db, debt_id, amount, method, actor, reference=None):
        raise ValueError("The payment is more than the remaining debt (12).")

    monkeypatch.setattr("app.employee_debts.record_debt_payment", _raise)
    response = _post(c, csrf(c.get("/employee-debts")))
    assert response.status_code == 303
    assert response.headers["location"] != "/employee-debts?error=debt_over", (
        "the wording still decides the code, so a sentence change would move the employee to another branch")
