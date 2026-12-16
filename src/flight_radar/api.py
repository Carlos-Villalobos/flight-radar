"""Read-only JSON API over prices.sqlite for the n8n agent (python -m flight_radar serve).

Requires the X-Flight-Radar-Token header = FLIGHT_API_TOKEN. Port 8766: keep it closed in the firewall;
only n8n (Docker, via host.docker.internal) needs to reach it. The database is opened read-only.

  GET /resumen                               every route: lowest ever, lowest for trips leaving near your dates,
                                             latest best price and change (each with its travel dates)
  GET /historial?origen=GDL&destino=MAD&n=10 best price per check, newest first
  GET /ofertas?destino=MAD&n=10              latest offers seen (dates, airline, stops, link)
  GET /enlace?origen=MAD&destino=LIS&ida=2027-03-15&vuelta=2027-03-22&flex=3
                                             Google Flights links for those dates (no live prices: no public API)
"""
import datetime as dt
import hmac
import json
import sqlite3
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlencode, urlsplit

from flight_radar import store
from flight_radar.config import db_path, env, load_config

PORT = 8766


def _db() -> sqlite3.Connection:
    con = sqlite3.connect(f"file:{db_path()}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    return con


def historial(con, origen: str, destino: str, n: int = 10) -> list[dict]:
    # SQLite: with a single MIN(), the other columns come from the row of that minimum
    rows = con.execute("SELECT seen_at, MIN(price) AS price, currency, outbound, inbound FROM prices WHERE origin=? AND destination=? "
                       "GROUP BY seen_at ORDER BY seen_at DESC LIMIT ?", (origen, destino, n)).fetchall()
    return [dict(r) for r in rows]


def _best(row) -> dict | None:
    return dict(zip(("price", "seen_at", "outbound", "inbound"), row)) if row else None


def resumen(con, cfg: dict) -> list[dict]:
    out = []
    for o in cfg["origins"]:
        for d in cfg["destinations"]:
            last = historial(con, o, d, 2)
            low, trip = store.best(con, o, d), cfg["dates"].get("outbound")
            out.append({"origen": o, "destino": d, "minimo_historico": low[0] if low else None, "minimo": _best(low),
                        "minimo_para_tu_viaje": _best(store.best(con, o, d, trip)) if trip else None,
                        "ultimo": last[0] if last else None,
                        "cambio": round(last[0]["price"] - last[1]["price"], 2) if len(last) == 2 else None})
    return out


def ofertas(con, destino: str = "", n: int = 10) -> list[dict]:
    rows = con.execute("SELECT seen_at, origin, destination, outbound, inbound, price, currency, airline, stops, link "
                       "FROM prices WHERE ?='' OR destination=? ORDER BY seen_at DESC, price LIMIT ?",
                       (destino, destino, n)).fetchall()
    return [dict(r) for r in rows]


def google_flights(origen: str, destino: str, ida: dt.date, vuelta: dt.date | None) -> str:
    q = f"Flights to {destino} from {origen} on {ida}" + (f" through {vuelta}" if vuelta else " one way")
    return "https://www.google.com/travel/flights?" + urlencode({"q": q, "curr": "EUR", "hl": "en"})


def enlace(origen: str, destino: str, ida: str, vuelta: str = "", flex: int = 0) -> dict:
    """One link per departure day in ida±flex (max ±3), keeping the trip length."""
    try:
        start = dt.date.fromisoformat(ida)
        back = dt.date.fromisoformat(vuelta) if vuelta else None
    except ValueError:
        return {"error": "ida/vuelta must be YYYY-MM-DD"}
    if not origen or not destino or (back and back < start):
        return {"error": "need origen, destino and vuelta >= ida"}
    flex = max(0, min(flex, 3))
    links = []
    for shift in range(-flex, flex + 1):
        d = dt.timedelta(days=shift)
        links.append({"ida": str(start + d), "vuelta": str(back + d) if back else None,
                      "url": google_flights(origen, destino, start + d, back + d if back else None)})
    return {"enlaces": links, "nota": "Real prices show when you open the link; turn on price tracking there to get the alert by email."}


def route(path: str, query: dict) -> tuple[int, object]:
    one = lambda k, d="": (query.get(k) or [d])[0].strip().upper()
    n = int(one("n", "10")) if one("n", "10").isdigit() else 10
    if path == "/enlace":                        # no database needed
        flex = one("flex", "0")
        return 200, enlace(one("origen"), one("destino"), one("ida"), one("vuelta"), int(flex) if flex.isdigit() else 0)
    con = _db()
    try:
        if path == "/resumen":
            return 200, resumen(con, load_config())
        if path == "/historial":
            return 200, historial(con, one("origen"), one("destino"), min(n, 50))
        if path == "/ofertas":
            return 200, ofertas(con, one("destino"), min(n, 50))
        return 404, {"error": "unknown route", "routes": __doc__}
    finally:
        con.close()


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        token = env("FLIGHT_API_TOKEN", "")
        if not token or not hmac.compare_digest(self.headers.get("X-Flight-Radar-Token", ""), token):
            return self._reply(401, {"error": "token"})
        url = urlsplit(self.path)
        try:
            code, data = route(url.path.rstrip("/"), parse_qs(url.query))
        except sqlite3.Error as e:
            code, data = 500, {"error": f"{type(e).__name__}: {e}"}
        self._reply(code, data)

    def _reply(self, code: int, data) -> None:
        raw = json.dumps(data, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def log_message(self, fmt, *args):     # no headers in the log (they carry the token)
        print(f"API GET {self.path.split('?')[0]} → {args[1] if len(args) > 1 else ''}", flush=True)


def serve(port: int = PORT) -> None:
    if not env("FLIGHT_API_TOKEN"):
        raise SystemExit("FLIGHT_API_TOKEN missing in .env")
    print(f"flight-radar API on port {port}", flush=True)
    ThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()
