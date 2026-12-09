"""The one reserved account a scheduled system action writes as.

Days that have expired are not balance from the moment their window closes (Main, 9 Dec 2026), so the
exclusion is posted by the system itself rather than by whoever happens to open a screen. A ledger row
needs an actor, and the audit must never confuse that actor with a human HR action, so the system acts as
its own reserved account.

This account is not a person and not a way in: it can never sign in, it is refused by name before any
password is compared, it is not linked to an employee, and every row it writes names it plainly.
"""
SYSTEM_ACCOUNT_PREFIX = 'system:'
SYSTEM_ACCOUNT_USERNAME = 'system:expiry'
SYSTEM_ACCOUNT_DISPLAY = 'إجراء نظام تلقائي'


def is_system_account_name(username):
    """True for any reserved system name, so a new one cannot slip through as a person."""
    return isinstance(username, str) and username.strip().startswith(SYSTEM_ACCOUNT_PREFIX)
