"""Group 8ب: the command-plan context is narrowed to the employees the question names."""
from app import ai_agent as ag


def _ctx(n=200):
    emps = [{"id": i, "code": f"MY-{i:04d}", "name": f"Name{i:03d} Family{i:03d}"} for i in range(1, n + 1)]
    return {
        "employees": emps,
        "departments": [{"id": 1, "name": "D"}],
        "advances": [{"id": i, "employee_id": i} for i in range(1, n + 1)],
        "leave_records": [{"id": 1, "employee_id": 5}],
        "staff_actions": [], "attendance_records": [{"id": 1, "employee_id": 7}],
    }


def test_code_in_question_selects_only_that_employee_and_its_records():
    out = ag.narrow_plan_context(_ctx(), "اعتمد سلفة للموظف MY-0005")
    assert [e["id"] for e in out["employees"]] == [5]
    assert [a["employee_id"] for a in out["advances"]] == [5]
    assert [r["employee_id"] for r in out["leave_records"]] == [5]
    assert out["attendance_records"] == []
    assert out["employees_truncated"] is True
    assert out["departments"] == [{"id": 1, "name": "D"}]


def test_name_word_selects_employee_case_insensitive():
    out = ag.narrow_plan_context(_ctx(), "advance for name042 please")
    assert [e["id"] for e in out["employees"]] == [42]


def test_arabic_name_word_matches():
    c = _ctx(3)
    c["employees"][1]["name"] = "أحمد علي حسن"
    # An Arabic prefix glued to the name ("لأحمد") still matches (substring match).
    assert [e["id"] for e in ag.narrow_plan_context(c, "سلفة لأحمد")["employees"]] == [2]
    out = ag.narrow_plan_context(c, "سلفة ل أحمد")
    assert [e["id"] for e in out["employees"]] == [2]


def test_no_match_sends_capped_list_and_keeps_all_records():
    c = _ctx()
    out = ag.narrow_plan_context(c, "أضف موظف جديد")
    assert len(out["employees"]) == ag.PLAN_EMPLOYEE_CAP == 12
    assert out["employees_truncated"] is True
    assert len(out["advances"]) == ag.PLAN_RECORD_CAP == 6 and out["advances"][0]["id"] == 1  # newest-first lists are cut to PLAN_RECORD_CAP


def test_match_cap():
    c = _ctx()
    for e in c["employees"]:
        e["name"] += " Shared"
    out = ag.narrow_plan_context(c, "Shared")
    assert len(out["employees"]) == ag.PLAN_MATCH_CAP


def test_small_staff_not_truncated_and_odd_input_safe():
    out = ag.narrow_plan_context(_ctx(5), "شيء")
    assert len(out["employees"]) == 5 and out["employees_truncated"] is False
    assert ag.narrow_plan_context({}, "x") == {}
    assert ag.narrow_plan_context(_ctx(3), "")["employees"]


def test_input_not_mutated():
    c = _ctx(50)
    ag.narrow_plan_context(c, "MY-0003")
    assert len(c["employees"]) == 50


def test_short_name_words_do_not_match():
    c = _ctx(40)
    c["employees"][3]["name"] = "Al Bo"
    out = ag.narrow_plan_context(c, "al bo is a short thing")
    assert len(out["employees"]) == ag.PLAN_EMPLOYEE_CAP  # no real match: capped list, not employee 4 alone


def test_build_plan_sends_the_narrowed_context_to_the_model(monkeypatch):
    """Call-site check: build_plan must pass the context through narrow_plan_context."""
    seen = {}

    class _DB:
        def __enter__(self): return self
        def __exit__(self, *a): return False

    monkeypatch.setattr(ag, "SessionLocal", lambda: _DB())
    monkeypatch.setattr(ag, "_plan_context", lambda db: _ctx(200))
    monkeypatch.setattr(ag, "_json_plan", lambda q, ctx, language="ar": seen.setdefault("ctx", ctx) and {"ok": 1})
    ag.build_plan("اعتمد سلفة للموظف MY-0005")
    assert [e["id"] for e in seen["ctx"]["employees"]] == [5]
    assert all(a["employee_id"] == 5 for a in seen["ctx"]["advances"])
    seen.clear()
    ag.build_plan("أضف موظف جديد")
    assert len(seen["ctx"]["employees"]) == ag.PLAN_EMPLOYEE_CAP
