"""CLI: python -m flight_radar check | history | test-telegram | serve | bot"""
import argparse
import logging

from flight_radar import agent, notify, source, store
from flight_radar.config import db_path, env, load_config


def main(argv=None) -> None:
    p = argparse.ArgumentParser(prog="flight_radar")
    p.add_argument("command", choices=["check", "history", "test-telegram", "serve", "bot"])
    args = p.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    cfg = load_config()
    if args.command == "test-telegram":
        ok = notify.telegram("✅ flight-radar: Telegram connection OK", silent=True)
        if ok and (env("ALERTS_BOT_TOKEN") or env("ALERTS_THREAD_ID")):
            ok = notify.alert("✅ flight-radar: price alerts will arrive here")
        raise SystemExit(0 if ok else f"Telegram failed: {notify.last_error}")
    if args.command == "serve":
        from flight_radar import api
        return api.serve()
    if args.command == "bot":
        from flight_radar import bot
        return bot.run()
    if args.command == "check":
        try:
            sent = agent.run(cfg)
        except source.SourceError as e:
            logging.error("%s", e)
            sent = []
        print("Another check is running" if sent is None else f"Check finished: {len(sent)} notification(s)")
    else:
        con = store.connect(db_path())
        for o in cfg["origins"]:
            for d in cfg["destinations"]:
                print(f"{o} → {d}")
                for ts, price in store.history(con, o, d):
                    print(f"  {ts}  {price:,.0f} {source.CURRENCY}")


if __name__ == "__main__":
    main()
