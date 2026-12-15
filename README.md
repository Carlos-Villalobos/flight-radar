# flight-radar

Watches round-trip flight prices from **Google Flights price-tracking emails**. It reads the alerts from Gmail,
keeps the price history in SQLite and sends a Telegram message when the price of a route **drops**.

No APIs and no scraping: Google Flights does the tracking, and this agent reads your inbox over IMAP in
**read-only** mode (`readonly=True` + `BODY.PEEK`), so it never marks, moves or deletes emails.

## How it works

1. In Google Flights, turn on **price tracking** for each route (same dates and passengers as in
   your trip) using the Gmail account in `IMAP_USER`. Google emails you when the price changes.
2. `python -m flight_radar check` reads the alerts from the last 7 days, matches each route by city name
   (`cities` in the config) and extracts each trip option: dates, price per adult (EUR) and the Google Flights
   link. Both "tracked flight" and "tracked route" (any dates) emails are supported.
3. Each email is processed once (by its `Message-ID`) and stored in `data/prices.sqlite`.
4. Same route and dates seen before → it notifies a drop of at least `min_drop_pct` (3 %). New dates → it
   notifies only when they beat the lowest price seen on the route, so a route email with many dates does not
   flood the chat.

Gmail archives some alerts or sends them to spam: point `IMAP_FOLDER` to All Mail (`[Gmail]/All Mail`, or
`[Gmail]/Todos` in a Spanish-language Gmail) and add a Gmail filter for `noreply-travel@google.com` with
"Never send it to Spam".

## Telegram bot

Everything about the trip is changed from the bot (in Spanish), without editing YAML. Changes are validated and
saved in `config/trip.yaml`, which is not in git.

| Command | What it does |
|---|---|
| `/viaje` | Dates, flexibility and passengers |
| `/rutas` | Airports: list, add and delete (asks before deleting) |
| `/avisos` | Maximum price, minimum drop, "below this price" alerts and extra currency |
| `/precios` | Best price seen per route |
| `/revisar` | Read the alerts now |

You still turn on price tracking yourself in Google Flights: the bot gives you the links.

## Setup

**Step by step: [docs/SETUP.md](docs/SETUP.md)** (Oracle Cloud, AWS EC2, Mac with OrbStack, or Docker; n8n is
optional). In short:

1. Create a Telegram bot used only by flight-radar, and a Gmail app password.
2. Clone the repo and fill in `.env`.
3. Run `./scripts/install_systemd.sh` or `docker compose up -d --build`.
4. Set your trip from the bot and turn on tracking in Google Flights.

Checks run at 09:20, 15:20 and 20:40, Madrid time.

On macOS, if you get `No module named flight_radar` inside a synced `~/Documents` folder, remove the hidden flag:
`chflags nohidden .venv/lib/python3.12/site-packages/*.pth`.

## Responsible use

- It only reads the alerts **you** asked Google Flights to send you. It does not scrape Google Flights or airlines,
  and it never books anything.
- Use a Gmail app password, which you can revoke, and never commit `.env`.
- Prices come from past emails: check the current one before buying.

## Tests

```bash
.venv/bin/pytest -q
```

They never read real email or call Telegram: both are simulated with sample messages.

## License

MIT: see [LICENSE](LICENSE).
