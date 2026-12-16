import datetime as dt
import sqlite3
from email.message import EmailMessage

import pytest

from flight_radar import agent, source, store
from flight_radar.source import Offer

CFG = {"origins": ["GDL", "QRO"], "destinations": ["MAD"], "passengers": 4,
       "dates": {"outbound": dt.date(2027, 6, 11), "return": dt.date(2027, 6, 27)},
       "cities": {"GDL": ["Guadalajara"], "QRO": ["Querétaro", "Queretaro"], "MAD": ["Madrid"]},
       "max_price_per_person": None, "min_drop_pct": 3}


def mail(body, msg_id="<1@google.com>", date="Thu, 12 Nov 2026 20:55:00 +0000"):
    m = EmailMessage()
    m["Subject"], m["From"], m["Message-ID"], m["Date"] = "Google Flights", "noreply-travel@google.com", msg_id, date
    m.set_content(body)
    return m


# Trimmed from real alerts (Nov 2026)
FLIGHT = """Hello,
There's been a price change on the following destinations and dates:
Guadalajara to Madrid
Fri, Jun 11 – Mon, Jun 21
Round trip · 1 adult
€1,137 (increased from €884)
https://www.google.com/travel/flights?tfs=AAA&curr=EUR
Santiago de Querétaro to Madrid
Fri, Jul 9 – Mon, Jul 26
Round trip · 2 adults
€2,008 (increased from €1,774)
https://www.google.com/travel/flights?tfs=BBB&curr=EUR
Prices updated November 12, 2026 at 20:55 GMT
"""
ROUTE = """Hello,
We've found the best prices available for 1-week trips in January, from
Guadalajara to Madrid.
Mon, Jan 18 - Sun, Jan 24
 From €816
Aeromexico · Nonstop · GDL–MAD · 11 hr
View
(https://www.google.com/travel/flights?tfs=CCC)
Mon, Jan 25 - Wed, Feb 3
 From €744
United · 2 stops · GDL–MAD · 21 hr
View
(https://www.google.com/travel/flights?tfs=DDD)
Prices are currently typical for January
€744 is typical
"""


@pytest.fixture
def con(tmp_path):
    return store.connect(tmp_path / "p.sqlite")


def test_is_drop():
    assert agent.is_drop(20000, None, CFG)              # first time
    assert agent.is_drop(19000, 20000, CFG)             # -5 %
    assert not agent.is_drop(19800, 20000, CFG)         # -1 %: noise
    assert not agent.is_drop(21000, 20000, CFG)
    assert not agent.is_drop(20000, None, {**CFG, "max_price_per_person": 15000})


def test_parse_tracked_flight_email():
    gdl, qro = source.parse_message(mail(FLIGHT), CFG)
    assert (gdl.origin, gdl.price, gdl.outbound, gdl.inbound) == ("GDL", 1137, dt.date(2027, 6, 11), dt.date(2027, 6, 21))
    assert gdl.link == "https://www.google.com/travel/flights?tfs=AAA&curr=EUR" and gdl.msg_id == "<1@google.com>"
    assert (qro.origin, qro.price, qro.outbound) == ("QRO", 1004, dt.date(2027, 7, 9))   # 2 adults → per person


def test_parse_tracked_route_email():
    a, b = source.parse_message(mail(ROUTE), CFG)
    assert [(o.origin, o.destination, o.price) for o in (a, b)] == [("GDL", "MAD", 816), ("GDL", "MAD", 744)]
    assert b.outbound == dt.date(2027, 1, 25) and b.inbound == dt.date(2027, 2, 3)
    assert b.link.endswith("tfs=DDD")


def test_parse_ignores_other_routes():
    assert source.parse_message(mail(FLIGHT.replace("Madrid", "Lima")), CFG) == []


def offer_on(price, origin="GDL", day=11, msg="a"):
    return Offer(origin, "MAD", dt.date(2027, 6, day), dt.date(2027, 6, 21), price, "", None, "link", f"<{msg}>")


def test_check_compares_same_dates_and_only_cheaper_new_dates(con):
    send = lambda t: True
    first = [offer_on(1000, day=11, msg="1"), offer_on(1100, day=12, msg="1"), offer_on(900, "QRO", msg="1")]
    notes = agent.check(CFG, con, lambda cfg: first, send)
    assert len(notes) == 2                                       # cheapest date per route, not every date
    later = first + [offer_on(950, day=11, msg="2"),             # same dates, -5 % → drop
                     offer_on(990, day=13, msg="2"),             # new date but not below route low (950)
                     offer_on(890, "QRO", msg="2")]              # -1 %: noise
    notes = agent.check(CFG, con, lambda cfg: later, send)
    assert len(notes) == 1 and "1,000 € → 950 €" in notes[0] and "3,800 € for 4" in notes[0]
    assert con.execute("SELECT COUNT(*) FROM prices").fetchone()[0] == 6         # old emails not re-saved


def test_imap_error_does_not_crash(con):
    def read(cfg):
        raise source.SourceError("IMAP failed")
    assert agent.check(CFG, con, read, lambda t: True) == []


def test_read_without_credentials(monkeypatch):
    monkeypatch.delenv("IMAP_USER", raising=False)
    with pytest.raises(source.SourceError):
        source.read(CFG)


def test_example_config_loads():
    from flight_radar.config import EXAMPLE_FILE, load_config
    cfg = load_config(EXAMPLE_FILE)
    assert cfg["origins"] and cfg["destinations"] and cfg["passengers"] >= 1
    assert isinstance(cfg["dates"]["outbound"], dt.date)
    assert all(code in cfg["cities"] for code in cfg["origins"] + cfg["destinations"])


def test_message_converts_to_local_currency():
    o = Offer("GDL", "MAD", dt.date(2027, 4, 24), dt.date(2027, 5, 1), 672, "", None, "link", "<x>")
    text = agent.message(o, None, {**CFG, "convert_to": "MXN"}, fx=20.95)
    assert "672 € (≈ 14,078 MXN) per person · 2,688 € (≈ 56,314 MXN) for 4" in text
    assert "1 EUR = 20.95 MXN" in text
    assert "MXN" not in agent.message(o, None, CFG)              # no rate → EUR only
    assert agent.rate(None) is None


def test_message_hides_the_link():
    o = Offer("GDL", "MAD", dt.date(2027, 4, 24), dt.date(2027, 5, 1), 672, "", None,
              "https://www.google.com/travel/flights?tfs=A&curr=EUR", "<x>")
    text = agent.message(o, None, CFG)
    assert text.endswith('<a href="https://www.google.com/travel/flights?tfs=A&amp;curr=EUR">Open in Google Flights</a>')


def test_telegram_sends_to_topic(monkeypatch):
    from flight_radar import notify
    sent = []
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "t")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "-100")
    monkeypatch.setenv("TELEGRAM_THREAD_ID", "6")
    monkeypatch.setattr(notify, "_send", lambda payload, token: sent.append({**payload, "token": token}) or True)
    assert notify.telegram("hola")
    assert sent[0]["message_thread_id"] == "6"
    monkeypatch.delenv("ALERTS_BOT_TOKEN", raising=False)
    monkeypatch.delenv("ALERTS_THREAD_ID", raising=False)
    assert notify.alert("same chat") and (sent[1]["token"], sent[1]["message_thread_id"]) == ("t", "6")
    monkeypatch.setenv("ALERTS_THREAD_ID", "9")
    assert notify.alert("other topic") and (sent[2]["token"], sent[2]["message_thread_id"]) == ("t", "9")
    monkeypatch.delenv("ALERTS_THREAD_ID")
    monkeypatch.setenv("ALERTS_BOT_TOKEN", "other")                                # private chat of another bot
    assert notify.alert("other bot") and sent[3]["token"] == "other" and "message_thread_id" not in sent[3]
    assert notify.telegram("a reply") and (sent[4]["token"], sent[4]["message_thread_id"]) == ("t", "6")


def test_api_reads_history_and_summary(tmp_path, monkeypatch):
    from flight_radar import api
    path = tmp_path / "prices.sqlite"
    con = store.connect(path)
    offer = lambda p: Offer("GDL", "MAD", dt.date(2027, 6, 11), dt.date(2027, 6, 27), p, "Iberia", 0, "https://x", "")
    store.save(con, [offer(900)], "EUR", dt.datetime(2026, 11, 1, tzinfo=dt.timezone.utc))
    store.save(con, [offer(850), offer(870)], "EUR", dt.datetime(2026, 11, 2, tzinfo=dt.timezone.utc))
    monkeypatch.setattr(api, "db_path", lambda: path)
    monkeypatch.setattr(api, "load_config", lambda: CFG)
    code, data = api.route("/resumen", {})
    gdl = data[0]
    assert code == 200 and (gdl["minimo_historico"], gdl["ultimo"]["price"], gdl["cambio"]) == (850, 850, -50)
    assert gdl["minimo"] == gdl["minimo_para_tu_viaje"] and gdl["minimo"]["outbound"] == gdl["ultimo"]["outbound"] == "2027-06-11"
    far = Offer("GDL", "MAD", dt.date(2027, 2, 7), dt.date(2027, 2, 16), 623, "", None, "https://x", "")
    store.save(con, [far], "EUR", dt.datetime(2026, 11, 3, tzinfo=dt.timezone.utc))      # cheaper, but for February
    gdl = api.route("/resumen", {})[1][0]
    assert (gdl["minimo"]["price"], gdl["minimo"]["outbound"]) == (623, "2027-02-07")
    assert (gdl["minimo_para_tu_viaje"]["price"], gdl["minimo_para_tu_viaje"]["seen_at"][:10]) == (850, "2026-11-02")
    con.execute("DELETE FROM prices WHERE price = 623")
    con.commit()
    assert data[1]["ultimo"] is None                                   # QRO: nothing seen yet
    assert [h["price"] for h in api.route("/historial", {"origen": ["gdl"], "destino": ["mad"]})[1]] == [850, 900]
    assert api.route("/nope", {})[0] == 404
    with pytest.raises(sqlite3.OperationalError):                      # read-only: cannot write
        api._db().execute("DELETE FROM prices")


def test_api_google_flights_links():
    from flight_radar import api
    code, data = api.route("/enlace", {"origen": ["mad"], "destino": ["lis"], "ida": ["2027-03-15"],
                                       "vuelta": ["2027-03-22"], "flex": ["9"]})
    links = data["enlaces"]
    assert code == 200 and len(links) == 7                              # flex capped at ±3
    assert (links[0]["ida"], links[0]["vuelta"]) == ("2027-03-12", "2027-03-19")
    assert "from+MAD+on+2027-03-12+through+2027-03-19" in links[0]["url"] and "curr=EUR" in links[0]["url"]
    assert "error" in api.enlace("MAD", "LIS", "15/03/2027")


def test_notify_below_announces_new_dates_once(con):
    cfg = {**CFG, "notify_below": 1000}
    first = [offer_on(800, day=11, msg="1"), offer_on(950, day=12, msg="1"), offer_on(1200, day=13, msg="1")]
    notes = agent.check(cfg, con, lambda c: first, lambda t: True)
    assert len(notes) == 2 and not any("1,200" in n for n in notes)   # 800 (record) and 950 (< 1000), not 1200
    again = first + [offer_on(950, day=12, msg="2")]                    # same dates, same price: not repeated
    assert agent.check(cfg, con, lambda c: again, lambda t: True) == []


def test_message_compares_with_the_best_seen():
    o = Offer("CUN", "MAD", dt.date(2027, 6, 11), dt.date(2027, 6, 27), 800, "", None, "link", "<x>")
    text = agent.message(o, 850, CFG, best=(760, "2026-12-02T10:00:00+00:00", "2027-06-10", "2027-06-26"))
    assert "🗓 Fri 11 Jun 2027 → Sun 27 Jun 2027" in text
    assert "🏆 Best seen for similar dates: 760 € on 02/12 (Thu 10 Jun → Sat 26 Jun) · now 5 % more expensive" in text
    assert "🏆 Best seen for these dates" in agent.message(o, None, CFG, best=(900, "2026-12-02", "2027-06-10", None))


def test_best_seen_only_for_similar_dates_and_alerts_near_the_trip(con):
    feb = Offer("GDL", "MAD", dt.date(2027, 2, 7), dt.date(2027, 2, 16), 623, "", None, "link", "<a>")
    jun = Offer("GDL", "MAD", dt.date(2027, 6, 5), dt.date(2027, 6, 21), 980, "", None, "link", "<b>")
    store.save(con, [feb, jun], "EUR")
    assert store.best(con, "GDL", "MAD", dt.date(2027, 6, 11))[0] == 980          # February does not count
    assert store.best(con, "GDL", "MAD")[0] == 623
    cfg = {**CFG, "flex_days": 7}
    near = Offer("GDL", "MAD", dt.date(2027, 6, 14), dt.date(2027, 6, 28), 900, "", None, "link", "<c>")
    far = Offer("GDL", "MAD", dt.date(2027, 7, 9), dt.date(2027, 7, 26), 500, "", None, "link", "<d>")
    assert agent.near_trip(near, cfg) and not agent.near_trip(far, cfg)
    notes = agent.check(cfg, con, lambda c: [far, near], lambda t: True)
    assert len(notes) == 1 and "Mon 14 Jun 2027" in notes[0] and "Best seen for these dates" in notes[0]
