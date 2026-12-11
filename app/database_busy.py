"""The database is busy with another operation: one readable answer instead of the generic "call the operator" page.

A lock timeout means seconds, not a defect. The employee is told the system is busy and that nothing was saved, and is
sent back to try again; the technician line is for a fault, and sending someone to the operator for a three-second wait
is worse than a bare error page. 503 with Retry-After so a program reads it as "try again", not as a failure.
"""
from fastapi.responses import JSONResponse

# The same sentence the routes that already answer a lock timeout print (app/i18n.py carries its English and Chinese).
MESSAGE = "النظام مشغول بعملية أخرى. لم يُحفظ أي تغيير. أعد المحاولة بعد لحظات."
HEADING = "النظام مشغول الآن"
_INDEX = {"ar": 0, "en": 1, "zh": 2}


def busy_response(request):
    language = getattr(getattr(request, "state", None), "language", "ar")
    from app.i18n import translate_text
    sentence = translate_text(MESSAGE, language)
    accept = request.headers.get("accept", "").lower()
    if "text/html" in accept and "application/json" not in accept:
        from app.main import _friendly_error_page
        return _friendly_error_page(request, 503, HEADING, MESSAGE)
    return JSONResponse(status_code=503, content={"detail": sentence}, headers={"retry-after": "3"})
