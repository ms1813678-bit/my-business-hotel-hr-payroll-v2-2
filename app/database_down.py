"""The database service is not running: one readable answer instead of a bare 500.

HR is told, in the page language, that the database service is stopped and what to do. A browser gets the friendly page;
a program asking for JSON gets {"detail": ...} with the same sentence. 503 so it reads as "try again later", not a defect.
"""
from fastapi.responses import JSONResponse

MESSAGE = (
    "خدمة قاعدة البيانات متوقفة، فلا يستطيع النظام فتح البيانات الآن. اطلب من مسؤول الجهاز تشغيل خدمة قاعدة البيانات (PostgreSQL) ثم أعد تحميل الصفحة.",
    "The database service is stopped, so the system cannot open the data now. Ask whoever looks after this computer to start the database service (PostgreSQL), then reload the page.",
    "数据库服务已停止，系统暂时无法打开数据。请让负责这台电脑的人启动数据库服务（PostgreSQL），然后刷新页面。",
)
HEADING = ("قاعدة البيانات لا تعمل", "The database is not running", "数据库未运行")
_INDEX = {"ar": 0, "en": 1, "zh": 2}


def database_down_response(request):
    language = getattr(getattr(request, "state", None), "language", "ar")
    index = _INDEX.get(language, 0)
    accept = request.headers.get("accept", "").lower()
    if "text/html" in accept and "application/json" not in accept:
        from app.main import _friendly_error_page
        return _friendly_error_page(request, 503, HEADING[index], MESSAGE[index])
    return JSONResponse(status_code=503, content={"detail": MESSAGE[index]}, headers={"retry-after": "5"})
