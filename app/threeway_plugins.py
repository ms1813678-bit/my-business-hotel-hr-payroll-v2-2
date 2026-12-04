"""One registration seam for the three-source units (U0), so no unit edits app/main.py or app/i18n.py.

A unit adds its module name to PLUGIN_MODULES (the integrator does this at merge time, one line each). A plugin module may define:
  router(templates) -> fastapi.APIRouter       its routes
  TEXT = {"en": {arabic: english}, "zh": {arabic: chinese}}   its wording, keyed by the Arabic sentence like the main catalog
"""
from importlib import import_module

PLUGIN_MODULES: tuple[str, ...] = (
    "app.threeway_text",
    "app.threeway_review_routes",
    "app.schedule_routes",
)


def register_plugins(app, templates, modules=None) -> list[str]:
    from app import i18n
    loaded = []
    for name in (PLUGIN_MODULES if modules is None else modules):
        module = import_module(name)
        factory = getattr(module, "router", None)
        if factory is not None:
            app.include_router(factory(templates))
        text = getattr(module, "TEXT", None)
        if text:
            i18n.EN.update(text.get("en", {}))
            i18n.ZH.update(text.get("zh", {}))
        loaded.append(name)
    return loaded
