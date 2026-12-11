"""Which rule refused an HR day decision, as a page code.

The route that resolves an open day used to catch everything and answer `?error=resolve`, so the page said "could not
save the decision" and the log said nothing: a missing reason read the same as a closed month, and nobody could tell
which rule to fix (Claude/ChatGPT review, 11 Dec 2026). The rules live here, apart from the routes, so the mapping is
readable and testable without the application.
"""

# A day whose register is blocked names its own code: the refusal carries the rule's words after a fixed prefix.
BLOCKED_REFUSAL_CODE = 'resolve_blocked'

RESOLVE_REFUSAL_CODES = {
    'A register code is required.': 'resolve_code',
    'A reason is required.': 'resolve_reason',
    'The day is not open.': 'resolve_closed',
    'The month is closed or approved.': 'resolve_closed',
    'The rest-day decisions apply to a rest day only.': 'resolve_rest',
    'A present day needs a clock in and a clock out.': 'resolve_times',
}


def resolve_refusal_code(exc) -> str:
    """The page code for a refused day decision: the rule that refused it, or `resolve` for anything else."""
    message = str(exc).strip()
    if message in RESOLVE_REFUSAL_CODES:
        return RESOLVE_REFUSAL_CODES[message]
    if message.startswith('Register blocked: '):
        return BLOCKED_REFUSAL_CODE
    return 'resolve'
