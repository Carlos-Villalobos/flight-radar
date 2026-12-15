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
    assert say("/viaje", chat="99") is None and not trip.exists()
    press("rt:y:origen:CUN", chat="99")
    assert not trip.exists()
    monkeypatch.setenv("TELEGRAM_THREAD_ID", "6")
    assert say("/viaje") is None and say("/viaje", message_thread_id=6)


def test_trip_changes_are_saved_and_bad_ones_are_not(trip):
    out, back = dt.date.today() + dt.timedelta(days=90), dt.date.today() + dt.timedelta(days=100)
    text, _ = say(f"/viaje fechas {out} {back}")
    assert "Guardado" in text and "google.com/travel/flights" in text            # where to turn on the tracking
    say("/viaje pasajeros 3")
    say("/viaje margen no")
    cfg = config.load_config()
    assert (cfg["dates"], cfg["passengers"], cfg["flex_days"]) == ({"outbound": out, "return": back}, 3, None)
    before = trip.read_text()
    for bad in (f"fechas {back} {out}", "fechas 2020-01-01", "fechas 14/05/2027", "pasajeros 0", "pasajeros x", "margen nan", "otra 3"):
        assert "⚠️" in say(f"/viaje {bad}")[0], bad
    assert trip.read_text() == before
    say(f"/viaje fechas {out}")
    assert config.load_config()["dates"] == {"outbound": out}                     # one way


def test_routes_add_and_delete_with_confirmation(trip):
    text, keyboard = say("/rutas origen mty Monterrey")
    assert "Añadido MTY" in text and "MTY → LIS" in text and "CUN → LIS" not in text
    assert {"text": "🗑 MTY", "callback_data": "rt:d:origen:MTY"} in [b for row in keyboard for b in row]
    assert source._code("Monterrey", config.load_config()) == "MTY"                # the email parser knows it
    assert "ya está" in say("/rutas destino MTY Monterrey")[0]
    assert "⚠️" in say("/rutas origen MTY")[0]
    assert "¿Borro" in press("rt:d:origen:MTY")["editMessageText"]["text"]
    assert "MTY" in config.load_config()["origins"]                                # asks first
    assert press("rt:y:origen:MTY")["answerCallbackQuery"]["text"] == "🗑 Borrado MTY"
    assert "MTY" not in trip.read_text()
    assert "único destino" in press("rt:y:destino:LIS")["answerCallbackQuery"]["text"]
    assert config.load_config()["destinations"] == ["LIS"]


def test_alert_settings(trip, monkeypatch):
    monkeypatch.setattr(agent, "rate", lambda to: 1.1 if to == "USD" else None)
    for change in ("maximo 900", "bajada 5%", "debajo 600", "moneda usd"):
        assert "Guardado" in say(f"/avisos {change}")[0]
    cfg = config.load_config()
    assert [cfg[k] for k in ("max_price_per_person", "min_drop_pct", "notify_below", "convert_to")] == [900, 5, 600, "USD"]
    assert "⚠️" in say("/avisos moneda XXX")[0] and config.load_config()["convert_to"] == "USD"
    say("/avisos maximo no")
    assert config.load_config()["max_price_per_person"] is None


def test_prices_and_unknown_commands(trip):
    con = store.connect(config.db_path())
    store.save(con, [Offer("CUN", "LIS", dt.date(2027, 5, 15), dt.date(2027, 5, 29), 640, "", None, "l", "m")], "EUR")
    con.close()
    text, _ = say("precios")                                                       # bare word
    assert "<b>CUN → LIS</b>: 640 €" in text and "<b>MEX → LIS</b>: aún sin datos" in text
    assert "/ayuda" in say("hola")[0] and "/rutas" in say("/ayuda@mi_bot")[0]


def test_check_now_reports_mail_errors_and_does_not_overlap(trip, monkeypatch):
    def broken(cfg):
        raise source.SourceError("IMAP failed")
    monkeypatch.setattr(source, "read", broken)
    assert "No pude leer el correo" in say("/revisar")[0]
    nested = []
    monkeypatch.setattr(source, "read", lambda cfg: nested.append(agent.run(cfg)) or [])
    assert "nada nuevo" in say("/revisar")[0] and nested == [None]
