"""The Chinese box on the department form was accepted and dropped; the row kept an empty name_zh.

Review, 10 Dec 2026: a typed Chinese department name must be stored, and an Arabic value in that box is refused
because the Chinese sheet prints it. Real PostgreSQL, synthetic data.
"""
from sqlalchemy import text

from tests.test_g4_payroll_real_pg_flow import _csrf, _login, pgapp  # noqa: F401


def _row(pgapp, name):
    with pgapp.factory() as db:
        return db.execute(text("select name, name_en, name_zh from departments where name=:n"), {"n": name}).mappings().first()


def test_a_typed_chinese_department_name_is_stored(pgapp):
    _login(pgapp)
    response = pgapp.post("/departments", data={"csrf_token": _csrf(pgapp.get("/employees")),
                                                "name": "Front Office", "name_zh": "前厅部"},
                          follow_redirects=False)
    assert response.status_code == 303
    row = _row(pgapp, "Front Office")
    assert row["name_zh"] == "前厅部"
    assert row["name_en"] == "Front Office"


def test_an_arabic_name_in_the_chinese_box_is_refused(pgapp):
    _login(pgapp)
    response = pgapp.post("/departments", data={"csrf_token": _csrf(pgapp.get("/employees")),
                                                "name": "Housekeeping", "name_zh": "التدبير"},
                          follow_redirects=False)
    assert response.status_code == 400
    assert _row(pgapp, "Housekeeping") is None
