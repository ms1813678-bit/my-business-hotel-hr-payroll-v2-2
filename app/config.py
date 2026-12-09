import re
import sys

from pydantic import model_validator
from sqlalchemy.engine import make_url
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "M.Y. Business Hotel HR"
    app_env: str = "development"
    # In production the session and language cookies are marked Secure. If a browser refuses to keep
    # the login on plain http://127.0.0.1, set ALLOW_INSECURE_LOCAL_COOKIES=true in .env (local use only).
    allow_insecure_local_cookies: bool = False
    # Interactive API docs (/docs, /openapi.json) stay off unless the
    # administrator explicitly enables them for troubleshooting.
    app_expose_docs: bool = False
    attendance_synthetic_review_enabled: bool = False
    # SEC-2 (source: none - inherited from 2c88bf3a): when a guard's shift ends at or shortly before the next one starts
    # (a double shift or a handover), the punches in the minutes after that end belong to the shift that ended. This is
    # how many minutes that handover window lasts; a punch inside it is the previous shift's exit, never the next
    # shift's clock-in.
    security_handover_minutes: int = 30
    leave_synthetic_transition_enabled: bool = False
    leave_synthetic_month_close_enabled: bool = False
    leave_synthetic_register_enabled: bool = False
    # Device sync is off by default. When off, no sync route is registered and no sync hook is active.
    # SYNC_DEVICE_ROLE says whether this install is the main device or a secondary one (used only when enabled).
    sync_enabled: bool = False
    sync_device_role: str = "main"
    app_host: str = "127.0.0.1"
    app_port: int = 8000
    database_url: str
    session_secret: str
    # Optional HTTP endpoint that receives login alert events (lockout and
    # successful sign-in) as JSON POSTs, e.g. a WhatsApp forwarding gateway.
    login_alert_webhook_url: str = ""
    # Name of this device in the change log (writer default). The main device is "main"; a secondary
    # device must set its own unique name. Used only by the stage 2 journal hook, when SYNC_ENABLED=true.
    sync_device_id: str = "main"
    # Network listener for secondary devices (B4, writer default). OFF by default; the program itself stays on APP_HOST.
    # It needs a literal private IP address, serves the sync routes only and always over TLS (python -m app.sync_lan_server).
    sync_lan_enabled: bool = False
    sync_lan_host: str = ""
    sync_lan_port: int = 8443
    sync_tls_dir: str = "sync_tls"
    # Direct printing to a Windows printer (app/direct_print.py). OFF by default; browser print always works.
    direct_print_enabled: bool = False

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    @model_validator(mode="after")
    def validate_listen_address(self):
        # Security review L6, 4 Dec 2026: the program answers on this computer only. A non-loopback
        # APP_HOST is refused at start-up unless the separate LAN listener is explicitly enabled.
        host = (self.app_host or "").strip().casefold()
        if host not in {"127.0.0.1", "localhost", "::1"} and not self.sync_lan_enabled:
            raise ValueError(
                "APP_HOST must be this computer (127.0.0.1, localhost or ::1); "
                "a LAN address is refused unless SYNC_LAN_ENABLED is on."
            )
        return self

    @model_validator(mode="after")
    def validate_security_settings(self):
        url = self.database_url.strip()
        if not url or "change_me" in url.lower():
            raise ValueError("DATABASE_URL must be explicitly configured; CHANGE_ME placeholders are forbidden.")
        if not url.startswith("postgresql+psycopg://"):
            raise ValueError("DATABASE_URL must use the installed PostgreSQL psycopg driver.")
        try:
            database_host = make_url(url).host
        except Exception as exc:
            raise ValueError("DATABASE_URL is not a valid PostgreSQL connection URL.") from exc
        if (database_host or "").casefold() not in {"localhost", "127.0.0.1", "::1"}:
            raise ValueError(
                "DATABASE_URL must connect to PostgreSQL on this computer only "
                "(localhost, 127.0.0.1, or ::1)."
            )
        self.database_url = url
        secret = self.session_secret.strip()
        if len(secret) < 32 or secret == "CHANGE_THIS_TO_A_LONG_RANDOM_SECRET" or secret.lower().startswith("change_me"):
            raise ValueError("SESSION_SECRET must be a unique random value of at least 32 characters.")
        self.session_secret = secret
        # A value typed into .env by hand arrives quoted often enough ("main"), and a quoted value is the same
        # choice as the bare one. The refusal then names what it actually read: an installer run that failed here
        # could not say which value it had, and every later message pointed at the wrong cause (source: none - inherited from b3278622).
        self.sync_device_role = self.sync_device_role.strip().strip('"').strip("'").strip().lower()
        if self.sync_device_role not in {"main", "secondary"}:
            raise ValueError(
                f"SYNC_DEVICE_ROLE must be main or secondary (got {self.sync_device_role!r}).")
        # Device id (writer default): 1 to 64 letters, digits, dot, dash or underscore, starting with a letter or digit.
        self.sync_device_id = self.sync_device_id.strip()
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}", self.sync_device_id):
            raise ValueError("SYNC_DEVICE_ID must be 1 to 64 letters, digits, dot, dash or underscore.")
        # With sync on, the id names this device in every journal row. The main device may carry any name the owner
        # chose (the installer writes "main", but "hotel-main" or "reception" must not stop the program from
        # starting: the installer used to write a name this check refused, and the laptop would not open at all).
        # Only the other devices are held back from taking the name "main", which belongs to the main device.
        # (Not checked while sync is off, so an unused default never blocks startup.)
        if self.sync_enabled:
            if self.sync_device_role == "secondary" and self.sync_device_id == "main":
                raise ValueError("SYNC_DEVICE_ID of a secondary device must not be main.")
        if self.sync_lan_enabled:
            from app.sync_lan_server import lan_settings_problem
            problem = lan_settings_problem(self)
            if problem:
                raise ValueError("SYNC_LAN_ENABLED is on but the settings are not valid: " + problem)
        return self


def _load_settings():
    """Load the settings, and refuse to start with a plain message instead of a traceback.

    source: none - inherited from 6e9a169f: a wrong DATABASE_URL, including any attempt to run on
    SQLite, must fail loudly and readably. The program runs on PostgreSQL on this computer only; SQLite is for the
    tests, and sync needs PostgreSQL. This is the one place that turns the validation failure into a readable line.
    """
    from pydantic import ValidationError

    try:
        loaded = Settings()
        # The settings loaded; now name any key in the file that they never read, before the program serves a page.
        warn_unknown_env_keys()
        return loaded
    except ValidationError as exc:
        reasons = []
        for error in exc.errors():
            field = ".".join(str(part) for part in error.get("loc", ()))
            message = str(error.get("msg", "")).removeprefix("Value error, ")
            reasons.append(f"- {field}: {message}" if field else f"- {message}")
        print(
            "لا يمكن تشغيل البرنامج: إعدادات التشغيل غير صحيحة.\n"
            "The program cannot start: its settings are not valid.\n"
            "程序无法启动：运行设置无效。\n"
            "البرنامج يعمل على PostgreSQL على هذا الجهاز فقط؛ SQLite للاختبارات فقط، والمزامنة تحتاج PostgreSQL.\n"
            "The program runs on PostgreSQL on this computer only; SQLite is for the tests, and sync needs PostgreSQL.\n"
            "程序仅在本机的 PostgreSQL 上运行；SQLite 仅供测试，设备同步需要 PostgreSQL。\n"
            + "\n".join(reasons),
            file=sys.stderr,
        )
        raise SystemExit(2) from None


def env_file_keys(path: str = ".env") -> list[str]:
    """The setting names written in an env file, comments and blank lines skipped."""
    try:
        with open(path, encoding="utf-8-sig") as handle:
            lines = handle.read().splitlines()
    except OSError:
        return []
    keys = []
    for line in lines:
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key = line.split("=", 1)[0].strip()
        if key:
            keys.append(key)
    return keys


def unknown_env_keys(path: str = ".env") -> list[str]:
    """Names in the env file the program never reads.

    The settings model ignores unknown keys (extra="ignore"), which is right for a file people also keep notes and
    other tools' settings in. The cost is that a mistyped name (SYNC_DEVICE_ROLE with a dash, an old name, a typo)
    changes nothing and the program still starts, so the feature stays off and nobody finds out until someone
    complains weeks later (source: none - inherited from 0c3cf311). This lists those names so startup can warn about them.
    """
    known = {name.upper() for name in Settings.model_fields}
    return sorted({key for key in env_file_keys(path) if key.upper() not in known})


def warn_unknown_env_keys(path: str = ".env") -> None:
    """Say the unknown names out loud. A warning, never a refusal: an env file may carry notes and other tools' keys."""
    for key in unknown_env_keys(path):
        print(
            f"تحذير: المفتاح {key} في ملف .env غير معروف للنظام ومش بيأثر على أي إعداد — راجع اسمه.\n"
            f"Warning: {key} in .env is not a known setting and changes nothing; check its spelling.",
            file=sys.stderr,
        )


settings = _load_settings()
