"""One check: read the Google Flights alerts, store the history and decide what to notify. Runs and exits (systemd)."""
import datetime as dt
import fcntl
import html
import logging

import requests

from flight_radar import notify, source, store
from flight_radar.config import db_path
from flight_radar.source import Offer

log = logging.getLogger("flight_radar")


DAYS = ["lun", "mar", "mié", "jue", "vie", "sáb", "dom"]
MONTHS = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"]
SYMBOL = {"EUR": "€"}


def _money(v: float, currency: str) -> str:
    return f"{v:,.0f}".replace(",", ".") + f" {SYMBOL.get(currency.upper(), currency.upper())}"


def _day(d: dt.date, year: bool = True) -> str:
    return f"{DAYS[d.weekday()]} {d.day} {MONTHS[d.month - 1]}" + (f" {d.year}" if year else "")


def rate(to: str | None) -> float | None:
    """Today's EUR → `to` rate (ECB, via frankfurter.dev, free and keyless). None when off or unreachable."""
    if not to:
        return None
    try:
        r = requests.get("https://api.frankfurter.dev/v1/latest", params={"base": source.CURRENCY, "symbols": to},
                         timeout=15)
        return float(r.json()["rates"][to.upper()])
    except (requests.RequestException, ValueError, KeyError) as e:
        log.warning("No exchange rate for %s (%s): prices only in %s", to, type(e).__name__, source.CURRENCY)
        return None


def is_drop(new: float, previous: float | None, cfg: dict) -> bool:
    """First time (no history) or a drop of at least min_drop_pct below the lowest price seen."""
    cap = cfg.get("max_price_per_person")
    if cap is not None and new > cap:
        return False
    if previous is None:
        return True
    return new <= previous * (1 - cfg["min_drop_pct"] / 100)


def message(o: Offer, previous: float | None, cfg: dict, fx: float | None = None, best: tuple | None = None) -> str:
    """Telegram HTML. `best`: the best price seen on the route BEFORE this one (store.best), to compare."""
    c, n, to = source.CURRENCY, cfg["passengers"], cfg.get("convert_to")
    also = lambda v: f" (≈ {_money(v * fx, to)})" if fx else ""
    head = (f"✈️ Nuevo precio {o.origin} → {o.destination}" if previous is None else
            f"📉 Bajó {o.origin} → {o.destination}: {_money(previous, c)} → {_money(o.price, c)} "
            f"(-{(1 - o.price / previous) * 100:.0f} %)")
    dates = _day(o.outbound) + (f" → {_day(o.inbound)}" if o.inbound else "")
    lines = [head, f"🗓 {dates}",
             f"💶 {_money(o.price, c)}{also(o.price)} por persona · {_money(o.price * n, c)}{also(o.price * n)} los {n}"]
    if best is None or o.price < best[0]:
        lines.append("🏆 El mejor visto para estas fechas")
    else:
        price, seen_at, out, back = best
        when = dt.date.fromisoformat(seen_at[:10]).strftime("%d/%m")
        trip = _day(dt.date.fromisoformat(out), False) + (f" → {_day(dt.date.fromisoformat(back), False)}" if back else "")
        diff = (o.price / price - 1) * 100
        lines.append(f"🏆 Mejor visto en fechas parecidas: {_money(price, c)} el {when} ({trip})"
                     + (f" · ahora un {diff:.0f} % más caro" if diff >= 0.5 else " · igual que ahora"))
    if fx:
        lines.append(f"1 {c} = {fx:.2f} {to.upper()} (BCE, hoy)")
    lines.append(f'<a href="{html.escape(o.link)}">Abrir en Google Flights</a>')
    return "\n".join(lines)


def near_trip(o: Offer, cfg: dict) -> bool:
    """Leaves within `flex_days` of the trip's outbound date (no dates or flex_days null: always)."""
    trip, flex = cfg["dates"].get("outbound"), cfg.get("flex_days")
    return trip is None or flex is None or abs((o.outbound - trip).days) <= flex


def check(cfg: dict, con, read=source.read, send=notify.telegram) -> list[str]:
    """Read new alerts, store them and notify drops. Returns the notifications.

    Same route and dates seen before → notify a drop of min_drop_pct. New dates → notify only if cheaper than
    anything seen on the route for nearby dates (±15 days) (or below notify_below, once per dates), so a "tracked route" email with many dates
    does not flood the chat.
    """
    try:
        offers = [o for o in read(cfg) if not store.seen(con, o.msg_id)]
    except source.SourceError as e:
        log.error("%s", e)
        return []
    best: dict[tuple, Offer] = {}
    for o in offers:
        key = (o.origin, o.destination, o.outbound, o.inbound)
        if key not in best or o.price < best[key].price:
            best[key] = o
    log.info("%d new alert offer(s), %d route/date option(s)", len(offers), len(best))
    sent, fx = [], ...
    for o in sorted(best.values(), key=lambda o: o.price):
        same_dates = store.lowest_before(con, o.origin, o.destination, o.outbound, o.inbound)
        route_best = store.best(con, o.origin, o.destination, o.outbound)   # fechas parecidas, antes de guardar esta
        route_low = route_best[0] if route_best else None
        if same_dates is not None:
            notify_it, previous = is_drop(o.price, same_dates, cfg), same_dates
        else:
            below = cfg.get("notify_below") is not None and o.price <= cfg["notify_below"]
            notify_it = is_drop(o.price, None, cfg) and (route_low is None or o.price < route_low or below)
            previous = None
        store.save(con, [o], source.CURRENCY)
        if notify_it and not near_trip(o, cfg):
            log.info("Not notified, far from the trip dates: %s → %s %s", o.origin, o.destination, o.outbound)
            notify_it = False
        if notify_it:
            if fx is ...:
                fx = rate(cfg.get("convert_to"))      # fetched once, and only when there is something to send
            text = message(o, previous, cfg, fx, route_best)
            if not send(text):
                log.error("Telegram notification failed: %s", notify.last_error)
            sent.append(text)
    store.save(con, [o for o in offers if o not in best.values()], source.CURRENCY)  # keep every email as seen
    return sent


def run(cfg: dict) -> list[str] | None:
    """One check with its own connection. None if another one is running (the timer and /revisar may coincide, and
    both would notify the same email). Raises SourceError when the mailbox cannot be read."""
    con = store.connect(db_path())
    try:
        with open(db_path().with_name("check.lock"), "w") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return None
            offers = source.read(cfg)
            return check(cfg, con, read=lambda _: offers)
    finally:
        con.close()
