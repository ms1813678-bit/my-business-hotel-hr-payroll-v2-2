"""The system principal is a narrow, named identity, not a second administrator (Main, 9 Dec 2026)."""
import os
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.models import AdminAccount, SystemPrincipal
from app.system_guard import (SYSTEM_EXPIRY_PRINCIPAL, SYSTEM_EXPIRY_PURPOSE, leave_write_actor,
                              system_write_guard)


@pytest.fixture()
def db():
    url = os.environ.get("DATABASE_URL")
    if not url or not url.startswith("postgresql"):
        pytest.skip("this test needs the migrated Postgres database")
    engine = create_engine(url)
    with Session(engine) as session:
        yield session
        session.rollback()


def test_the_migration_creates_the_expiry_principal_and_it_is_not_an_administrator(db):
    principal = db.scalar(select(SystemPrincipal).where(SystemPrincipal.name == SYSTEM_EXPIRY_PRINCIPAL))
    assert principal is not None and principal.active and principal.purpose == SYSTEM_EXPIRY_PURPOSE
    # It is a different table on purpose: no administrator was added.
    assert db.scalar(select(AdminAccount.id).where(AdminAccount.username == SYSTEM_EXPIRY_PRINCIPAL)) is None


def test_an_unknown_principal_is_refused(db):
    with pytest.raises(ValueError, match='Active system principal required'):
        system_write_guard(db, principal_name=f'system:none-{uuid4().hex[:6]}', purpose=SYSTEM_EXPIRY_PURPOSE)


def test_an_inactive_principal_is_refused(db):
    name = f'system:inactive-{uuid4().hex[:6]}'
    db.add(SystemPrincipal(name=name, purpose=SYSTEM_EXPIRY_PURPOSE, active=False))
    db.flush()
    with pytest.raises(ValueError, match='Active system principal required'):
        system_write_guard(db, principal_name=name, purpose=SYSTEM_EXPIRY_PURPOSE)


def test_a_principal_cannot_act_outside_its_own_purpose(db):
    with pytest.raises(ValueError, match='Active system principal required'):
        system_write_guard(db, principal_name=SYSTEM_EXPIRY_PRINCIPAL, purpose='leave_month_earning')


def test_the_active_principal_passes_its_own_gate(db):
    principal = system_write_guard(db, principal_name=SYSTEM_EXPIRY_PRINCIPAL, purpose=SYSTEM_EXPIRY_PURPOSE)
    assert principal.name == SYSTEM_EXPIRY_PRINCIPAL


def test_a_human_identity_never_reaches_the_system_gate(db):
    """A dict without the explicit marker is a human write and is refused by the human guard, not widened."""
    with pytest.raises(ValueError, match='Current authorized session required'):
        leave_write_actor(db, actor_id=0, session_id='none', session_version=0, expected_epoch=None)
