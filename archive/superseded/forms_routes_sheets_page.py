# Archived from app/forms_routes.py, as it stood on a0c3e1f, before the last two callers of the two-sheet print page
# moved to the one-sheet page (clearance and work-start receipt). Not imported by the app.

def sheets_page(request, ar, zh, back, warning=None, one_page=False):
    response = templates.TemplateResponse(request=request, name="forms_print.html",
                                          context=dict(sheets=(ar, zh), back=back, warning=warning,
                                                       one_page=one_page))
    response.headers["Cache-Control"] = "no-store"
    return response
