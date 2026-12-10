"""Give a hand-built Jinja environment the app's own filters and globals.

A test that renders one template alone has to build an environment, and a hand-built one starts empty: the page then
cannot render there while it renders in the app (test_leave_month_preview could not render iso_input, Instinct,
10 Dec 2026). Copying the app's registered filters is one source of truth; listing them again in the test is a second
copy that goes stale.
"""
from __future__ import annotations


def configured(env):
    """The same filters and globals the application's templates carry."""
    from app.main import templates as app_templates

    env.filters.update(app_templates.env.filters)
    env.globals.update(app_templates.env.globals)
    return env
