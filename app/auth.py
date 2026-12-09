"""Database-backed authentication for the single system administrator."""

from sqlalchemy.orm import Session

from app.models import AdminAccount
from app.security import hash_password, verify_password

# Verified when no account matches, so a missing account and a wrong password cost the same work
# and the reply time cannot say whether the name exists (security review L1, 4 Dec 2026).
_NO_SUCH_ACCOUNT_HASH = (
    "$argon2id$v=19$m=65536,t=3,p=4$5PNuCqFpInox4IfABzCE7A$qTEqFVThbSdFZtTPi7nJ7rUiLTjGqF5C3SoqNUB3ViY"
)


def authenticate(db: Session, username: str, password: str) -> AdminAccount | None:
    """Return an active administrator only when the supplied credentials match."""
    if not isinstance(username, str) or not isinstance(password, str):
        return None

    normalized_username = username.strip()
    if not normalized_username or not password:
        return None

    # A reserved system account is refused by name before its stored password is ever compared, so no
    # password can be tried against it at all. The dummy comparison keeps the answer's timing uniform.
    from app.system_account import is_system_account_name
    if is_system_account_name(normalized_username):
        verify_password(password, _NO_SUCH_ACCOUNT_HASH)
        return None

    admin = (
        db.query(AdminAccount)
        .filter(AdminAccount.username == normalized_username)
        .one_or_none()
    )
    if admin is None or not admin.active:
        verify_password(password, _NO_SUCH_ACCOUNT_HASH)
        return None

    # Stored hashes are database data and may be malformed; never let them
    # turn an ordinary failed login into an unhandled server error.
    if not verify_password(password, admin.password_hash):
        return None

    return admin



def change_admin_password(db: Session, admin: AdminAccount, new_password: str) -> None:
    """Rotate credentials and invalidate every previously issued admin session."""
    admin.password_hash = hash_password(new_password)
    admin.session_version += 1
    db.flush()
