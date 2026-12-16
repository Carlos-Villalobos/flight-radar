"""Telegram bot (long polling): see and change the trip without editing YAML (python -m flight_radar bot).

Needs a bot of its own: Telegram lets a single program read each bot. Only answers TELEGRAM_CHAT_ID (and, in a
group with topics, TELEGRAM_THREAD_ID). Changes are validated and saved in config/trip.yaml.
"""
import datetime as dt
import html
import logging
import re
import time

import requests

from flight_radar import agent, notify, source, store
from flight_radar.api import google_flights
from flight_radar.config import db_path, env, load_config, update_config

log = logging.getLogger("flight_radar")

COMMANDS = [
    ("trip", "Dates, flexibility and passengers"),
    ("routes", "Airports: list, add and delete"),
    ("alerts", "When to tell you: maximum price, drop, currency"),
    ("prices", "Best price seen per route"),
    ("check", "Read the Google Flights alerts now"),
    ("help", "What I can do"),
]
HELP = ("✈️ <b>flight-radar</b>\nI tell you when the price of your flights drops.\n\n"
        + "\n".join(f"/{c} — {d}" for c, d in COMMANDS)
        + "\n\nPrices come from the Google Flights emails: you turn on the tracking of each route there. "
          "When you change routes or dates I give you the links.")
TRIP_USAGE = ("To change it:\n· /trip dates 2027-05-14 2027-05-30  (a single date = one way)\n"
              "· /trip flex 7  (departures within ±7 days; “no” = any date)\n· /trip passengers 2")
ROUTES_USAGE = ("To add one (with the city name as it appears in the email; several, separated by commas):\n"
                "· /routes from CUN Cancun\n· /routes to LIS Lisbon, Lisboa")
ALERTS_USAGE = ("To change them (“no” turns it off):\n· /alerts max 900  (per person; nothing above it is notified)\n"
                "· /alerts drop 3  (minimum drop in %)\n"
                "· /alerts below 600  (also notifies new dates below that price)\n· /alerts currency MXN")
SIDES = {"from": "origins", "to": "destinations"}
OFF = ("no", "off", "none", "ninguno", "ninguna")
# the original Spanish commands, words and buttons keep working
ALIASES = {"/start": "/help", "/ayuda": "/help", "/viaje": "/trip", "/rutas": "/routes", "/avisos": "/alerts",
           "/precios": "/prices", "/revisar": "/check"}
SPANISH = {"fechas": "dates", "margen": "flex", "pasajeros": "passengers", "origen": "from", "destino": "to",
           "maximo": "max", "máximo": "max", "bajada": "drop", "debajo": "below", "moneda": "currency"}


def _word(text: str) -> str:
    return SPANISH.get(text.lower(), text.lower())


def _money(v) -> str:
    return agent._money(v, source.CURRENCY)


def _dates(cfg: dict) -> str:
    out, back = cfg["dates"].get("outbound"), cfg["dates"].get("return")
    return (agent._day(out) if out else "no dates") + (f" → {agent._day(back)}" if back else " (one way)" if out else "")


def _tracking_links(cfg: dict, pairs: list[tuple[str, str]]) -> str:
    """Google Flights links so the user can turn on price tracking: without it no alert emails arrive."""
    out = cfg["dates"].get("outbound")
    if not out or not pairs:
        return ""
    links = [f'· <a href="{html.escape(google_flights(o, d, out, cfg["dates"].get("return")))}">{o} → {d}</a>'
             for o, d in pairs[:20]]
    return "\n\n👉 Turn on <b>price tracking</b> in Google Flights (without it no alerts arrive):\n" + "\n".join(links)


def _pairs(cfg: dict) -> list[tuple[str, str]]:
    return [(o, d) for o in cfg["origins"] for d in cfg["destinations"]]


def _number(text: str, low: float, high: float) -> float:
    try:
        value = float(text.replace(",", ".").rstrip("%€"))
    except ValueError:
        raise ValueError(f"“{text}” is not a number") from None
    if not low <= value <= high:
        raise ValueError(f"it must be between {low:g} and {high:g}")
    return int(value) if value == int(value) else value


def _date(text: str) -> dt.date:
    try:
        return dt.date.fromisoformat(text)
    except ValueError:
        raise ValueError(f"“{text}” is not a valid date: write it like 2027-05-14") from None


# ---------------------------------------------------------------- commands: return (text, keyboard)

def trip(args: list[str]) -> tuple[str, list]:
    tail = ""
    if args:
        field, values = _word(args[0]), args[1:]
        if field == "dates" and len(values) in (1, 2):
            out, back = _date(values[0]), _date(values[1]) if len(values) == 2 else None
            if out < dt.date.today():
                raise ValueError("the departure date has already passed")
            if back and back < out:
                raise ValueError("the return is before the departure")
            update_config(lambda c: c.update(dates={"outbound": out, "return": back}))
            cfg = load_config()
            tail = _tracking_links(cfg, _pairs(cfg))
        elif field == "flex" and len(values) == 1:
            days = None if values[0].lower() in OFF else int(_number(values[0], 0, 365))
            update_config(lambda c: c.update(flex_days=days))
        elif field == "passengers" and len(values) == 1:
            people = int(_number(values[0], 1, 9))
            update_config(lambda c: c.update(passengers=people))
        else:
            raise ValueError("I don't understand the change")
    cfg = load_config()
    flex = "any date" if cfg["flex_days"] is None else f"departures within ±{cfg['flex_days']} days"
    return (f"{'✅ Saved' if args else '🧳 <b>Your trip</b>'}\n🗓 {_dates(cfg)}\n↔️ Alerts for {flex}\n"
            f"👥 Passengers: {cfg['passengers']}{tail or chr(10) * 2 + TRIP_USAGE}"), []


def routes(args: list[str]) -> tuple[str, list]:
    tail = ""
    if args:
        side, code = SIDES.get(_word(args[0])), args[1].upper() if len(args) > 1 else ""
        names = [n.strip() for n in " ".join(args[2:]).split(",") if n.strip()]
        if not side or not re.fullmatch(r"[A-Z]{3}", code) or not names:
            raise ValueError("something is missing: from or to, the 3-letter code and the city name")
        if any(len(n) < 3 for n in names):
            raise ValueError("the city name is too short")

        def add(c):
            if code in c["origins"] + c["destinations"]:
                raise ValueError(f"{code} is already in your routes")
            c[side].append(code)
            c.setdefault("cities", {})[code] = names
        update_config(add)
        cfg = load_config()
        tail = _tracking_links(cfg, [p for p in _pairs(cfg) if code in p])
    cfg = load_config()
    lines, keyboard = [f"✅ Added {code}" if args else "🗺 <b>Your routes</b>"], []
    for label, side in SIDES.items():
        lines.append(f"<b>{label.capitalize()}</b>: " + ", ".join(
            f"{c} ({html.escape(cfg['cities'][c][0])})" for c in cfg[side]))
        keyboard += [{"text": f"🗑 {c}", "callback_data": f"rt:d:{label}:{c}"} for c in cfg[side]]
    return "\n".join(lines) + (tail or f"\n\n{ROUTES_USAGE}"), [keyboard[i:i + 4] for i in range(0, len(keyboard), 4)]


def remove_airport(label: str, code: str) -> str:
    def drop(c):
        if code not in c[SIDES[label]]:
            raise ValueError("it was already gone")
        if len(c[SIDES[label]]) == 1:
            raise ValueError(f"it is your only “{label}” airport: add another one before deleting it")
        c[SIDES[label]].remove(code)
        c.get("cities", {}).pop(code, None)
    update_config(drop)
    return f"🗑 Deleted {code}"


def alerts(args: list[str]) -> tuple[str, list]:
    if args:
        if len(args) != 2:
            raise ValueError("I don't understand the change")
        field, value = _word(args[0]), args[1]
        off = value.lower() in OFF
        if field in ("max", "below"):
            key = "notify_below" if field == "below" else "max_price_per_person"
            price = None if off else _number(value, 1, 100000)
            update_config(lambda c: c.update({key: price}))
        elif field == "drop":
            pct = _number(value, 0, 90)
            update_config(lambda c: c.update(min_drop_pct=pct))
        elif field == "currency":
            currency = None if off or value.upper() == source.CURRENCY else value.upper()
            if currency and (not re.fullmatch(r"[A-Z]{3}", currency) or agent.rate(currency) is None):
                raise ValueError(f"I cannot find the exchange rate for “{value}” (examples: MXN, USD, GBP)")
            update_config(lambda c: c.update(convert_to=currency))
        else:
            raise ValueError("I don't understand the change")
    cfg = load_config()
    price = lambda v: _money(v) if v is not None else "no"
    return (f"{'✅ Saved' if args else '🔔 <b>Your alerts</b>'}\n"
            f"· Maximum price per person: {price(cfg['max_price_per_person'])}\n"
            f"· Minimum drop: {cfg['min_drop_pct']:g} %\n"
            f"· New dates below: {price(cfg['notify_below'])}\n"
            f"· Extra currency: {cfg.get('convert_to') or 'no'}\n\n{ALERTS_USAGE}"), []


def prices(args: list[str]) -> tuple[str, list]:
    cfg, con = load_config(), store.connect(db_path())
    try:
        lines = [f"💶 <b>Best price seen</b> per person, leaving near your dates\n🗓 {_dates(cfg)}"]
        for o, d in _pairs(cfg):
            best = store.best(con, o, d, cfg["dates"].get("outbound"))
            if not best:
                lines.append(f"\n<b>{o} → {d}</b>: no data yet")
                continue
            price, seen_at, out, back = best
            out, back = dt.date.fromisoformat(out), dt.date.fromisoformat(back) if back else None
            lines.append(f"\n<b>{o} → {d}</b>: {_money(price)} · seen on {dt.date.fromisoformat(seen_at[:10]):%d/%m}\n"
                         f'<a href="{html.escape(google_flights(o, d, out, back))}">{agent._day(out, False)}'
                         + (f" → {agent._day(back, False)}" if back else "") + "</a>")
    finally:
        con.close()
    return "\n".join(lines), []


def check_now(args: list[str]) -> tuple[str, list]:
    try:
        sent = agent.run(load_config())
    except source.SourceError as e:
        return f"⚠️ I could not read the mail: {html.escape(str(e))}", []
    if sent is None:
        return "A check is already running.", []
    return (f"🔎 Checked: {len(sent)} alert{'s' if len(sent) != 1 else ''}." if sent
            else "🔎 Checked: nothing new to report. /prices to see the best ones."), []


HANDLERS = {"/trip": (trip, TRIP_USAGE), "/routes": (routes, ROUTES_USAGE), "/alerts": (alerts, ALERTS_USAGE),
            "/prices": (prices, ""), "/check": (check_now, "")}


# ---------------------------------------------------------------- Telegram

def _call(method: str, payload: dict, timeout: int = 30):
    """The API `result`, or None with the reason in notify.last_error (never the URL: it carries the token)."""
    try:
        r = requests.post(f"https://api.telegram.org/bot{env('TELEGRAM_BOT_TOKEN')}/{method}", json=payload, timeout=timeout)
        if r.ok:
            return r.json().get("result")
        notify.last_error = ("another program or a webhook is reading this bot: use a bot only for flight-radar"
                             if r.status_code == 409 else notify._reason(r=r))
    except (requests.RequestException, ValueError) as e:
        notify.last_error = notify._reason(e)
    return None


def _ours(message: dict) -> bool:
    thread = env("TELEGRAM_THREAD_ID")
    return (str(message.get("chat", {}).get("id")) == env("TELEGRAM_CHAT_ID")
            and (not thread or str(message.get("message_thread_id")) == thread))


def handle_update(update: dict, send=notify.telegram, call=_call) -> None:
    if "callback_query" in update:
        return _on_button(update["callback_query"], call)
    message = update.get("message") or {}
    if not _ours(message):
        return
    words = (message.get("text") or "").split()
    group = env("TELEGRAM_CHAT_ID", "").startswith("-")     # other bots may share it: only its own /commands
    if not words or (group and not words[0].startswith("/")):
        return
    command = "/" + words[0].split("@")[0].lower().lstrip("/")
    command = ALIASES.get(command, command)
    if command == "/help":
        send(HELP)
    elif command in HANDLERS and (words[0].startswith("/") or len(words) == 1):      # "prices" = /prices
        handler, usage = HANDLERS[command]
        try:
            text, keyboard = handler(words[1:])
        except ValueError as e:
            text, keyboard = f"⚠️ {html.escape(str(e))}" + (f"\n\n{usage}" if usage else ""), []
        send(text, keyboard=keyboard)
    elif not group:
        send("I don't know that command. /help")


def _on_button(query: dict, call) -> None:
    """rt:d = ask, rt:y = delete, rt:n = back to the list."""
    message, toast = query.get("message") or {}, ""
    parts = (query.get("data") or "").split(":")
    if not _ours(message) or parts[0] != "rt":
        call("answerCallbackQuery", {"callback_query_id": query["id"]})
        return
    action, label, code = (parts[1:] + ["", "", ""])[:3]
    label = _word(label)
    if action == "d" and label in SIDES:
        text, keyboard = (f"Delete <b>{html.escape(code)}</b> from your routes? The price history stays.",
                          [[{"text": "🗑 Yes, delete", "callback_data": f"rt:y:{label}:{code}"},
                            {"text": "↩️ No", "callback_data": "rt:n"}]])
    else:
        if action == "y" and label in SIDES:
            try:
                toast = remove_airport(label, code)
            except ValueError as e:
                toast = f"⚠️ {e}"
        text, keyboard = routes([])
    call("answerCallbackQuery", {"callback_query_id": query["id"], "text": toast[:190]})
    call("editMessageText", {"chat_id": message["chat"]["id"], "message_id": message["message_id"], "text": text,
                             "parse_mode": "HTML", "disable_web_page_preview": True,
                             "reply_markup": {"inline_keyboard": keyboard}})


def run() -> None:
    if not env("TELEGRAM_BOT_TOKEN") or not env("TELEGRAM_CHAT_ID"):
        raise SystemExit("TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID missing in .env")
    _call("setMyCommands", {"commands": [{"command": c, "description": d} for c, d in COMMANDS]})
    log.info("Bot started")
    offset = 0
    while True:
        updates = _call("getUpdates", {"offset": offset, "timeout": 50,
                                       "allowed_updates": ["message", "callback_query"]}, timeout=65)
        if updates is None:
            log.warning("Telegram: %s", notify.last_error)
            time.sleep(15)
            continue
        for update in updates:
            offset = update["update_id"] + 1
            try:
                handle_update(update)
            except Exception as e:          # one bad message must not stop the bot
                log.error("Update failed: %s", type(e).__name__)
                notify.telegram("⚠️ Something failed with that message. Check the bot's logs.")
