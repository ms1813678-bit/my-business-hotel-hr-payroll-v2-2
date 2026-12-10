"""The sync screen shows sentences, never refusal codes - in Arabic, English and Chinese, with rows on the page.

Main, 9 Dec 2026. The gate rendered the page empty, so the skipped-rows table never showed a code and the gate passed
while the manager was reading `record_deleted_on_main` in all three languages. This renders the page with data and
fails on any code.
"""
import re
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.i18n import translate_html
from app.main import app, templates
from app.models import AuditLog, SyncConflict
from app.sync_skip_labels import SKIP_REASON_SENTENCES, UNKNOWN_SKIP_REASON, skip_reason_sentence
from app.sync_status_routes import OVERWRITE_ACTION, register_sync_routes
from tests.test_sync_stage4_push import env  # noqa: F401
from tests.test_sync_step3_refused_list import _login, lst  # noqa: F401

CODES = sorted(SKIP_REASON_SENTENCES) + ["a_code_nobody_mapped"]


def test_every_refusal_code_has_a_sentence_and_an_unknown_one_says_so_without_the_code():
    assert all(sentence.strip() for sentence in SKIP_REASON_SENTENCES.values())
    assert skip_reason_sentence("a_code_nobody_mapped") == UNKNOWN_SKIP_REASON
    assert "a_code_nobody_mapped" not in UNKNOWN_SKIP_REASON


@pytest.fixture()
def page_with_rows(lst):  # noqa: F811
    """A skipped row for every code, plus a pending conflict, so the page is rendered the way a manager sees it."""
    env = lst
    before = len(app.router.routes)
    assert register_sync_routes(app, templates, enabled=True, role="main")
    now = datetime.now(timezone.utc)
    with env.factory() as db:
        for index, code in enumerate(CODES):
            db.add(AuditLog(actor="sync", action="sync_pull_row_skipped", entity_type="employees",
                            entity_id=env.emp_uid, new_value='{"field": "full_name"}', reason=code,
                            created_at=now))
        db.add(SyncConflict(device_id=env.asst, origin_counter=900, entity="employees", uid=env.emp_uid,
                            field="full_name", reason="edit_on_deleted", status="pending",
                            device_new_value="Edited", received_at=now, record_snapshot=None))
        db.commit()
    try:
        yield env
    finally:
        del app.router.routes[before:]


def test_the_sync_screen_shows_no_refusal_code_in_any_language(page_with_rows):
    with TestClient(app) as c:
        _login(c, page_with_rows.admin)
        arabic = c.get("/sync/status").text
    assert any(sentence in arabic for sentence in SKIP_REASON_SENTENCES.values())
    for language in ("ar", "en", "zh"):
        rendered = arabic if language == "ar" else translate_html(arabic, language)
        for code in CODES:
            assert code not in rendered, f"{code} reached the {language} page as a code"
        for sentence in SKIP_REASON_SENTENCES.values():
            expected = sentence if language == "ar" else translate_html(sentence, language)
            assert expected.split("<")[0][:20] in rendered, f"missing the {language} sentence for one code"


@pytest.fixture()
def one_changed_value(lst):  # noqa: F811
    """Seed the overwrite rows this test counts, and report which branch they put the label in.

    The shared database may already carry overwritten values from other tests, and the screen counts every row it can
    see, so the fixture tops the count up to one (singular branch) or to three (plural branch) instead of assuming the
    database holds exactly one (Main, 10 Dec 2026). The screen is not changed: its count is the database's count.
    """
    before = len(app.router.routes)
    assert register_sync_routes(app, templates, enabled=True, role="main")
    with lst.factory() as db:
        existing = db.scalar(select(func.count()).select_from(AuditLog).where(AuditLog.action == OVERWRITE_ACTION))
        target = 1 if not existing else 3
        for index in range(target - existing):
            db.add(AuditLog(actor="sync", action=OVERWRITE_ACTION, entity_type="employees",
                            entity_id=f"{lst.emp_uid}-ow-{index}", new_value='{"field": "full_name", "value": "Edited"}',
                            reason="main_reference", created_at=datetime.now(timezone.utc)))
        db.commit()
    try:
        yield lst, target
    finally:
        del app.router.routes[before:]


def test_a_count_of_one_reads_as_one_value(one_changed_value):
    """Main, 10 Dec 2026: the screen said "1 Values changed by the main device copy". The label follows the count, and a
    count of three still reads as the plural, so the branch is wired to the number and not to the wording."""
    env, count = one_changed_value
    with TestClient(app) as c:
        _login(c, env.admin)
        arabic = c.get("/sync/status").text
    assert f"<strong>{count}</strong>" in arabic
    if count == 1:
        assert "<span>قيمة اتغيّرت بنسخة الجهاز الرئيسي</span>" in arabic
        assert "قيم اتغيّرت بنسخة الجهاز الرئيسي" not in arabic
    else:
        assert "<span>قيم اتغيّرت بنسخة الجهاز الرئيسي</span>" in arabic
        assert "<span>قيمة اتغيّرت بنسخة الجهاز الرئيسي</span>" not in arabic
    english = translate_html(arabic, "en")
    expected = "Value changed by the main device copy" if count == 1 else "Values changed by the main device copy"
    other = "Values changed by the main device copy" if count == 1 else "Value changed by the main device copy"
    assert f"<span>{expected}</span>" in english
    assert f"<span>{other}</span>" not in english
