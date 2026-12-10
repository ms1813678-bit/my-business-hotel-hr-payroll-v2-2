"""Every dashboard task card is behind the role condition that decides who may open it.

`test_the_payroll_task_card_follows_the_role` says nobody else opens the page, but it only asserts that the assistant
is redirected away from `/` - it never asks whether the card is in the HTML. Removing the `{% if %}` around the payroll
card left five tests green (Main, 10 Dec 2026). A description is not a test.
"""
import re
from pathlib import Path

DASHBOARD = Path(__file__).resolve().parent.parent / "app" / "templates" / "dashboard.html"

# The card's destination -> the roles allowed to see it. The payroll bundle is require_payroll_access
# (require_staff_write: system_admin and finance), so the assistant manager gets no card that opens a screen they
# cannot save on (Mo 25 Nov, the role split).
ALLOWED = {
    "/payroll": {"system_admin", "finance"},
    "/settings/backup": {"system_admin"},
}


def _cards():
    """(href, the condition guarding this card or None) for every action card on the dashboard."""
    text = DASHBOARD.read_text(encoding="utf-8")
    cards = []
    for match in re.finditer(r'<a class="action-card" href="([^"]+)"', text):
        line_start = text.rfind("\n", 0, match.start()) + 1
        line_end = text.find("\n", match.end())
        line = text[line_start:line_end]
        guard = re.search(r"\{%\s*if\s+(request\.state\.admin_role[^%]*?)%\}", line)
        cards.append((match.group(1), guard.group(1).strip() if guard else None))
    return cards


def test_every_card_that_opens_a_restricted_screen_is_guarded():
    cards = dict(_cards())
    for href, allowed in ALLOWED.items():
        assert href in cards, f"the dashboard no longer prints a card for {href}; update this table with it"
        guard = cards[href]
        assert guard, f"the card for {href} is printed to every role"
        if allowed == {"system_admin"}:
            assert "== 'system_admin'" in guard, f"{href} must be system_admin only, guard reads: {guard}"
        else:
            assert "!= 'assistant_manager'" in guard, f"{href} must exclude the assistant, guard reads: {guard}"


def test_a_card_without_any_role_condition_is_reported():
    """The table above cannot cover a card nobody listed, so an unguarded restricted card fails here by name."""
    unguarded = [href for href, guard in _cards() if guard is None]
    # The two attendance cards are open to every role that can open the dashboard at all.
    assert set(unguarded) <= {"/attendance/import", "/attendance/reconcile"}, \
        f"these cards print to every role: {unguarded}"
