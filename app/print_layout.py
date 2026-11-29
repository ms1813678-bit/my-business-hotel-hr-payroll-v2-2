"""Print layout skeleton: the logo slot for printed pages.

The real hotel logo for printing is held (owner decision pending with Mido), so
this slot ships EMPTY on purpose: ``PRINT_LOGO_URL`` stays ``None`` and the
templates draw an empty placeholder box. Nothing here reads or serves any logo
file. When the real logo is approved, setting ``PRINT_LOGO_URL`` to a /static
path is the only change needed for the slot to render an image.
"""
from __future__ import annotations

PRINT_LOGO_URL: str | None = None


def print_logo_url() -> str | None:
    """URL of the approved print logo, or None while the slot is a placeholder."""
    return PRINT_LOGO_URL
