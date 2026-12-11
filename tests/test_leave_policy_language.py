"""The policy screen's refusal sentence reads in the page's own language.

/leave/policies answered 404 on an empty database (policy_read_guard), so nothing ever rendered that screen with an
error code and its sentences were never read in any language. This mounts the real router the way the application
does - the product's language middleware, a signed session, a seeded policy - and reads the refusal in ar, en and zh.

Mutation: change a word in app.refusal_messages._POLICY['Current confirmed annual basis is calendar.'] and the English
and Chinese cases fail, because the catalogue is keyed by the Arabic sentence.
"""
import base64
import json

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from itsdangerous import TimestampSigner
from sqlalchemy.orm import sessionmaker
from starlette.middleware.sessions import SessionMiddleware

from app.dependencies import require_leave_policy_read
from app.leave_policy_store import OWNER_DEFAULT_POLICY, persist_policy_version
from tests.test_department_workbook_store import context  # noqa: F401

SECRET = "synthetic-policy-router-session-only"
CODE = "basis"


@pytest.fixture
def policy_client(context, monkeypatch):  # noqa: F811
    from app import leave_policy_routes
    from app.main import language_middleware, templates

    db, account, session, auth, _row, _payload = context
    persist_policy_version(db, policy=OWNER_DEFAULT_POLICY, reason="Synthetic base policy", **auth)
    db.commit()
    monkeypatch.setattr(leave_policy_routes, "SessionLocal",
                        sessionmaker(bind=db.get_bind(), expire_on_commit=False))
    application = FastAPI()
    application.add_middleware(SessionMiddleware, secret_key=SECRET)

    @application.middleware("http")
    async def restore_epoch(request, call_next):
        request.state.restore_epoch = auth["expected_epoch"]
        return await language_middleware(request, call_next)

    application.include_router(leave_policy_routes.policy_editor_router(templates))
    application.dependency_overrides[require_leave_policy_read] = lambda: account
    body = {"admin_session_id": session.id, "admin_session_version": account.session_version}
    signed = TimestampSigner(SECRET).sign(base64.b64encode(json.dumps(body).encode())).decode()
    with TestClient(application) as client:
        client.cookies.set("session", signed)
        yield client


def test_the_policy_refusal_reads_in_the_three_languages(policy_client):
    from app.i18n import translate_text
    from app.refusal_messages import POLICY_SENTENCES

    arabic = POLICY_SENTENCES[CODE]
    for language, expected in (("ar", arabic),
                               ("en", translate_text(arabic, "en")),
                               ("zh", translate_text(arabic, "zh"))):
        policy_client.cookies.set("my_hr_language", language)
        page = policy_client.get("/leave/policies", params={"error": CODE})
        assert page.status_code == 200, page.status_code
        assert expected in page.text, f"{language}: the policy refusal is not on the page"
        if language != "ar":
            assert arabic not in page.text, f"{language}: the Arabic sentence leaked into the {language} page"
