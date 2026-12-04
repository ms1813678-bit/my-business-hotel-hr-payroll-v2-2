"""Leave-type translation: the assistant manager sees the suggested English/Chinese names and approves or edits them,
same as the HR manager (Mo's decision relayed 1 Dec 2026 19:49). Branches stay HR-only; item 25 (3 Dec 2026) gives finance the HR write set."""
import re

from sqlalchemy import select

from app.models import LeaveType
from tests.test_roles import csrf, role_client, three_clients  # noqa: F401


def _type(client, code):
    with client.test_session_factory() as db:
        return db.scalar(select(LeaveType).where(LeaveType.code == code))


def test_create_form_carries_the_suggestion_preview_for_hr_and_assistant(three_clients):
    admin, finance, assistant = three_clients
    for client in (admin, assistant):
        html = client.get("/leave").text
        form = re.search(r'<form method="post" action="/leave/types".*?</form>', html, flags=re.S).group(0)
        for lang in ("ar", "en", "zh"):
            assert re.search(r'<input[^>]*data-tr-kind="leave_type"[^>]*data-tr-lang="%s"' % lang, form), lang
        assert "تُملأ تلقائيًا عند الحفظ" not in form  # nothing is filled at save any more
    # item 25: finance writes leave like HR, so the form renders for finance too
    assert 'action="/leave/types"' in finance.get("/leave").text


def test_saving_does_not_fill_the_other_languages_and_assistant_can_complete_them(three_clients):
    admin, finance, assistant = three_clients
    r = assistant.post("/leave/types", data={"csrf_token": csrf(assistant.get("/leave")), "code": "study", "name_ar": "دراسة"},
                       follow_redirects=False)
    assert r.status_code == 303
    item = _type(assistant, "study")
    assert not item.name_en and not item.name_zh  # no save-time fill without review
    page = assistant.get("/leave").text
    form = re.search(r'<form method="post" action="/leave/types/%d/names".*?</form>' % item.id, page, flags=re.S)
    assert form is not None, "the assistant sees the completion form for the type they created"
    assert re.search(r'data-tr-kind="leave_type"[^>]*data-tr-lang="ar"', form.group(0))
    done = assistant.post(f"/leave/types/{item.id}/names", data={"csrf_token": csrf(assistant.get("/leave")), "name_en": "Study", "name_zh": "学习假"},
                          follow_redirects=False)
    assert done.status_code == 303
    item = _type(assistant, "study")
    assert (item.name_en, item.name_zh) == ("Study", "学习假")


def test_finance_completes_leave_type_names_like_hr(three_clients):
    """Finance writes leave like HR (Mo, 3 Dec 2026 22:58:13). The old version of this test posted without a CSRF
    token, so it saw a 403 from csrf_protect and read it as a role rule the route never had."""
    admin, finance, assistant = three_clients
    admin.post("/leave/types", data={"csrf_token": csrf(admin.get("/leave")), "code": "study", "name_ar": "دراسة"}, follow_redirects=False)
    item = _type(admin, "study")
    done = finance.post(f"/leave/types/{item.id}/names",
                        data={"csrf_token": csrf(finance.get("/leave")), "name_en": "Study", "name_zh": "学习假"},
                        follow_redirects=False)
    assert done.status_code == 303
    item = _type(finance, "study")
    assert (item.name_en, item.name_zh) == ("Study", "学习假")
