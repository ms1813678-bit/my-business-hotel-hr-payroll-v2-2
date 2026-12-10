"""Language of the launcher's own messages (shown before the program, and so before any login, exists).

Rule (writer proposal, Mo's standing rule applied: each language pure, Arabic primary):
the language is ``MYHOTEL_LANG`` (ar, en or zh, the same variable ``restore_cli`` already uses);
anything else, or nothing, gives Arabic. Windows' own display language is NOT used, so an English
Windows on the hotel laptop never turns the staff's messages English by accident. The browser's
language choice (a cookie) is not readable here, because the launcher runs before the server.
Each message is written in one language only.
"""
from __future__ import annotations

import os

LANGUAGES = ("ar", "en", "zh")
DEFAULT = "ar"

TEXT = {
    "port_busy": {
        "ar": "المنفذ 8000 مشغول ببرنامج آخر. لم يبدأ التشغيل. اتصل بمسؤول التشغيل.",
        "en": "Port 8000 is used by another program. The program did not start. Contact the operations administrator.",
        "zh": "8000 端口被其他程序占用，程序未启动。请联系运行管理员。",
    },
    "no_app_window": {
        "ar": "تعذّر فتح نافذة البرنامج، فسيُفتح في المتصفح العادي. إغلاق الصفحة لا يوقف البرنامج، استخدم أيقونة إيقاف البرنامج.",
        "en": "The program window could not be opened, so it will open in the normal browser. Closing the page does not stop the program. Use the stop icon.",
        "zh": "无法打开程序窗口，将改用普通浏览器打开。关闭网页不会停止程序，请使用停止图标。",
    },
    "start_failed": {
        "ar": "تعذّر تشغيل البرنامج. اتصل بمسؤول التشغيل.",
        "en": "The program could not start. Contact the operations administrator.",
        "zh": "程序无法启动。请联系运行管理员。",
    },
    "not_ready": {
        "ar": "البرنامج لم يجهز بعد. تأكد أن قاعدة البيانات تعمل ثم افتح البرنامج مرة أخرى، أو اتصل بمسؤول التشغيل.",
        "en": "The program is not ready yet. Make sure the database is running, then open the program again, or contact the operations administrator.",
        "zh": "程序尚未就绪。请确认数据库正在运行，然后重新打开程序，或联系系统管理员。",
    },
    "install_root_invalid": {
        "en": "The program folder could not be recognised. The program did not start. Contact the operations administrator.",
        "zh": "无法识别程序文件夹，程序未启动。请联系运行管理员。",
    },
    "wrong_working_folder": {
        "en": "The program was opened from the wrong folder. It did not start, so it does not read unintended settings or a wrong database. Open it from the program icon or from the program folder itself.",
        "zh": "程序是从错误的文件夹打开的，未启动，以免读取错误的设置或数据库。请从程序图标或程序所在文件夹打开。",
    },
    "env_missing": {
        "en": "The settings file is missing from the program folder. The program did not start. Contact the operations administrator.",
        "zh": "程序文件夹中缺少设置文件，程序未启动。请联系运行管理员。",
    },
    "env_not_a_file": {
        "en": "The place of the settings file in the program folder is not a file. The program did not start. Contact the operations administrator.",
        "zh": "程序文件夹中设置文件的位置不是文件，程序未启动。请联系运行管理员。",
    },
}


def language(environ=None) -> str:
    env = os.environ if environ is None else environ
    value = str(env.get("MYHOTEL_LANG") or "").strip().lower()
    return value if value in LANGUAGES else DEFAULT


def text(key: str, lang: str, arabic: str = "") -> str:
    """The message in ``lang``; Arabic falls back to ``arabic`` (the guard's own text) when the key has none."""
    entry = TEXT.get(key, {})
    if lang == "ar":
        return entry.get("ar") or arabic
    return entry.get(lang) or entry.get("en") or arabic
