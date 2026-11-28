"""One-off probe: send ONE real login alert through the app's own Telegram code.

Runs only from .github/workflows/windows-telegram-probe.yml on a temporary GitHub Windows
machine. It reads the bot token (and optionally the chat id) from the environment, never prints
either one, never puts them in a URL that is printed, and prints only OK or FAIL.

Chat id: if TELEGRAM_CHAT_ID is empty, the probe looks at the bot's pending updates and uses the
chat only when exactly ONE private chat appears. Anything else is a FAIL (never a guess). This is
a writer default for this one-off test, not the app's binding rule (the app binds by nonce).
"""
from __future__ import annotations

import os
import platform
import sys
from pathlib import Path

FAKE_USER = "github_windows_probe"
APP_NAME = "M.Y. Business Hotel (GitHub Windows probe)"


def discover_private_chat(telegram_alerts, token: str) -> str | None:
    """Return the chat id when the bot's pending updates hold exactly one private chat."""
    body = telegram_alerts._api_call(token, "getUpdates", {"timeout": 0})
    if not body:
        return None
    chats = set()
    for update in body.get("result") or []:
        message = update.get("message") if isinstance(update, dict) else None
        chat = (message or {}).get("chat") or {}
        if chat.get("type") == "private" and chat.get("id") is not None:
            chats.add(str(chat["id"]))
    return next(iter(chats)) if len(chats) == 1 else None


def run(environ=None) -> int:
    environ = os.environ if environ is None else environ
    token = (environ.get("TELEGRAM_BOT_TOKEN") or "").strip()
    chat_id = (environ.get("TELEGRAM_CHAT_ID") or "").strip()
    if not token:
        print("FAIL: the TELEGRAM_BOT_TOKEN secret is empty or not set")
        return 1
    root = str(Path(__file__).resolve().parents[2])
    if root not in sys.path:
        sys.path.insert(0, root)
    from app import telegram_alerts

    if not chat_id:
        chat_id = discover_private_chat(telegram_alerts, token) or ""
        if not chat_id:
            print("FAIL: no chat id: send one message to the bot first (exactly one private chat)")
            return 1
    text = telegram_alerts.build_alert(
        "login_lockout", FAKE_USER, "ar", failed_attempts=3, locked_minutes=60, app_name=APP_NAME
    )
    if telegram_alerts.send_message(token, chat_id, text):
        print(f"OK: one alert sent from {platform.system()} {platform.release()}")
        return 0
    print("FAIL: Telegram did not accept the alert")
    return 1


if __name__ == "__main__":
    sys.exit(run())
