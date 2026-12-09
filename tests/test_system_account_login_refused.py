"""The reserved system account is not a way in (Main, 9 Dec 2026).

It exists so an automatic ledger write has an actor the audit can name, and it must never be a login.
"""
import os
from datetime import date
from decimal import Decimal as D
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.auth import authenticate
from app.system_account import SYSTEM_ACCOUNT_USERNAME, is_system_account_name


@pytest.fixture()
def db():
    url = os.environ.get("DATABASE_URL")
    if not url or not url.startswith("postgresql"):
        pytest.skip("this test needs the migrated Postgres database")
    engine = create_engine(url)
    with Session(engine) as session:
        yield session
        session.rollback()


def test_a_system_name_is_recognised_whatever_follows_the_prefix():
    assert is_system_account_name(SYSTEM_ACCOUNT_USERNAME)
    assert is_system_account_name('  system:anything  ')
    assert not is_system_account_name('system')
    assert not is_system_account_name('hr.manager')


def test_the_system_account_cannot_sign_in_even_with_a_correct_password(db):
    from app.auth import hash_password
    from app.models import AdminAccount, AdminSession

    name = f'{SYSTEM_ACCOUNT_USERNAME}-{uuid4().hex[:6]}'
    account = AdminAccount(username=name, password_hash=hash_password('Synthetic-Pass-1'),
                           role='system_admin', active=True, must_change_password=False)
    db.add(account)
    db.flush()
    sessions_before = db.scalar(select(AdminSession.id).where(AdminSession.admin_account_id == account.id))
    assert sessions_before is None
    # The stored password is correct, and the account is active: the refusal is the reserved name itself.
    assert authenticate(db, name, 'Synthetic-Pass-1') is None
    assert db.scalar(select(AdminSession.id).where(AdminSession.admin_account_id == account.id)) is None


def test_the_login_page_refuses_the_system_name_with_the_ordinary_wrong_password_answer(db):
    from fastapi.testclient import TestClient
    from tests.test_shift_day_http import token
    import app.main as main

    with TestClient(main.app) as client:
        assert client.get('/login').status_code == 200
        response = client.post('/login', data=dict(csrf_token=token(client.get('/login')),
            username=SYSTEM_ACCOUNT_USERNAME, password='anything'), follow_redirects=False)
        assert response.status_code == 401
        assert 'غير صحيحة' in response.text
