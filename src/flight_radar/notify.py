"""Telegram notifications: one retry and a plain-language reason on failure, never logging the URL with the token.

Only SENDS (sendMessage). Reading the bot (commands and buttons) is bot.py's job.
"""
import time

import requests

from flight_radar.config import env

LIMIT = 4000
last_error = ""


def _reason(e: Exception | None = None, r=None) -> str:
    if r is not None:
        if r.status_code == 429:
            return "Telegram rate-limited the bot"
        return f"Telegram {'server error' if r.status_code >= 500 else 'rejected the request'} (HTTP {r.status_code})"
    if isinstance(e, requests.Timeout):
        return "Telegram took too long to respond"
    if isinstance(e, requests.ConnectionError):
        return "could not connect to Telegram"
    return type(e).__name__ if e else "unknown reason"


def _send(payload: dict, token: str) -> bool:
    global last_error
    for attempt in range(2):
        try:
            r = requests.post(f"https://api.telegram.org/bot{token}/sendMessage", json=payload, timeout=60)
            if r.ok:
                return True
            last_error = _reason(r=r)
            if r.status_code < 500 and r.status_code != 429:
                return False
        except requests.RequestException as e:
            last_error = _reason(e)
        if not attempt:
            time.sleep(3)
    return False


def alert(text: str) -> bool:
    """A price alert. It can go to another chat: through another bot (ALERTS_BOT_TOKEN) or to another topic
    (ALERTS_THREAD_ID). Empty = the bot's own chat. Sending never clashes with the program that reads that bot."""
    token = env("ALERTS_BOT_TOKEN")
    return telegram(text, token=token, thread=env("ALERTS_THREAD_ID") or (None if token else env("TELEGRAM_THREAD_ID")))


def telegram(text: str, silent: bool = False, keyboard: list | None = None, token: str | None = None,
             thread: str | None = "") -> bool:
    """Sends `text` as Telegram HTML: callers escape anything that is not markup."""
    global last_error
    token = token or env("TELEGRAM_BOT_TOKEN")
    thread = env("TELEGRAM_THREAD_ID") if thread == "" else thread
    if not token or not env("TELEGRAM_CHAT_ID"):
        last_error = "TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID missing in .env"
        return False
    return all(_send({"chat_id": env("TELEGRAM_CHAT_ID"), "text": text[i:i + LIMIT],
                      "parse_mode": "HTML", "disable_web_page_preview": True,
                      "disable_notification": silent,
                      **({"reply_markup": {"inline_keyboard": keyboard}} if keyboard else {}),
                      # Group with topics: the topic number (empty = private chat or plain group)
                      **({"message_thread_id": thread} if thread else {})}, token)
               for i in range(0, len(text), LIMIT))
