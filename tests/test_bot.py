import datetime as dt

import pytest

from flight_radar import agent, bot, config, source, store
from flight_radar.source import Offer

CHAT = "42"


@pytest.fixture
def trip(tmp_path, monkeypatch):
    """A trip file of its own: the tests never touch config/trip.yaml nor data/."""
    monkeypatch.setattr(config, "CONFIG_FILE", tmp_path / "trip.yaml")
    monkeypatch.setenv("FLIGHT_RADAR_DATA", str(tmp_path / "data"))
    monkeypatch.setenv("TELEGRAM_CHAT_ID", CHAT)
    monkeypatch.delenv("TELEGRAM_THREAD_ID", raising=False)
    return tmp_path / "trip.yaml"


def say(text, chat=CHAT, **extra):
    sent = []
    bot.handle_update({"message": {"chat": {"id": int(chat)}, "text": text, **extra}},
                      send=lambda t, keyboard=None: sent.append((t, keyboard)))
    return sent[0] if sent else None


def press(data, chat=CHAT):
    calls = []
    bot.handle_update({"callback_query": {"id": "q", "data": data, "message": {"chat": {"id": int(chat)}, "message_id": 7}}},
                      call=lambda method, payload: calls.append((method, payload)))
    return dict(calls)


def test_only_answers_its_chat_and_topic(trip, monkeypatch):
    assert say("/trip", chat="99") is None and not trip.exists()
    press("rt:y:from:CUN", chat="99")
    assert not trip.exists()
    monkeypatch.setenv("TELEGRAM_THREAD_ID", "6")
    assert say("/trip") is None and say("/trip", message_thread_id=6)


def test_trip_changes_are_saved_and_bad_ones_are_not(trip):
    out, back = dt.date.today() + dt.timedelta(days=90), dt.date.today() + dt.timedelta(days=100)
    text, _ = say(f"/trip dates {out} {back}")
    assert "Saved" in text and "google.com/travel/flights" in text            # where to turn on the tracking
    say("/trip passengers 3")
    say("/trip flex no")
    cfg = config.load_config()
    assert (cfg["dates"], cfg["passengers"], cfg["flex_days"]) == ({"outbound": out, "return": back}, 3, None)
    before = trip.read_text()
    for bad in (f"dates {back} {out}", "dates 2020-01-01", "dates 14/05/2027", "passengers 0", "passengers x", "flex nan", "other 3"):
        assert "⚠️" in say(f"/trip {bad}")[0], bad
    assert trip.read_text() == before
    say(f"/trip dates {out}")
    assert config.load_config()["dates"] == {"outbound": out}                     # one way


def test_routes_add_and_delete_with_confirmation(trip):
    text, keyboard = say("/routes from mty Monterrey")
    assert "Added MTY" in text and "MTY → LIS" in text and "CUN → LIS" not in text
    assert {"text": "🗑 MTY", "callback_data": "rt:d:from:MTY"} in [b for row in keyboard for b in row]
    assert source._code("Monterrey", config.load_config()) == "MTY"                # the email parser knows it
    assert "is already" in say("/routes to MTY Monterrey")[0]
    assert "⚠️" in say("/routes from MTY")[0]
    assert "Delete <b>" in press("rt:d:from:MTY")["editMessageText"]["text"]
    assert "MTY" in config.load_config()["origins"]                                # asks first
    assert press("rt:y:from:MTY")["answerCallbackQuery"]["text"] == "🗑 Deleted MTY"
    assert "MTY" not in trip.read_text()
    assert "only “to”" in press("rt:y:to:LIS")["answerCallbackQuery"]["text"]
    assert config.load_config()["destinations"] == ["LIS"]


def test_alert_settings(trip, monkeypatch):
    monkeypatch.setattr(agent, "rate", lambda to: 1.1 if to == "USD" else None)
    for change in ("max 900", "drop 5%", "below 600", "currency usd"):
        assert "Saved" in say(f"/alerts {change}")[0]
    cfg = config.load_config()
    assert [cfg[k] for k in ("max_price_per_person", "min_drop_pct", "notify_below", "convert_to")] == [900, 5, 600, "USD"]
    assert "⚠️" in say("/alerts currency XXX")[0] and config.load_config()["convert_to"] == "USD"
    say("/alerts max no")
    assert config.load_config()["max_price_per_person"] is None


def test_prices_and_unknown_commands(trip):
    con = store.connect(config.db_path())
    store.save(con, [Offer("CUN", "LIS", dt.date(2027, 5, 15), dt.date(2027, 5, 29), 640, "", None, "l", "m")], "EUR")
    con.close()
    text, _ = say("prices")                                                       # bare word
    assert "<b>CUN → LIS</b>: 640 €" in text and "<b>MEX → LIS</b>: no data yet" in text
    assert "/help" in say("hello")[0] and "/routes" in say("/help@my_bot")[0]


def test_check_now_reports_mail_errors_and_does_not_overlap(trip, monkeypatch):
    def broken(cfg):
        raise source.SourceError("IMAP failed")
    monkeypatch.setattr(source, "read", broken)
    assert "could not read the mail" in say("/check")[0]
    nested = []
    monkeypatch.setattr(source, "read", lambda cfg: nested.append(agent.run(cfg)) or [])
    assert "nothing new" in say("/check")[0] and nested == [None]


def test_original_spanish_commands_still_work(trip):
    say("/viaje pasajeros 4")
    say("/viaje margen no")
    say("/avisos máximo 700")
    say("/rutas origen mty Monterrey")
    cfg = config.load_config()
    assert (cfg["passengers"], cfg["flex_days"], cfg["max_price_per_person"]) == (4, None, 700) and "MTY" in cfg["origins"]
    press("rt:y:origen:MTY")                                                       # a button of an old message
    assert "MTY" not in config.load_config()["origins"]
    assert "Best price" in say("precios")[0] and "/trip" in say("/ayuda")[0]


def test_in_a_group_it_leaves_other_bots_commands_and_chat_alone(trip, monkeypatch):
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "-100")
    assert "Your trip" in say("/trip", "-100")[0] and "/trip" in say("/help", "-100")[0]
    assert say("/pending", "-100") is None and say("prices", "-100") is None and say("hello", "-100") is None
