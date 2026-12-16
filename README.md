# flight-radar

Watches round-trip flight prices from **Google Flights price-tracking emails**. It reads the alerts from Gmail,
keeps the price history in SQLite and sends a Telegram message when the price of a route **drops**.

No APIs and no scraping: Google Flights does the tracking, and this agent reads your inbox over IMAP in
**read-only** mode (`readonly=True` + `BODY.PEEK`), so it never marks, moves or deletes emails.

It runs on **any cloud or on your own computer**: a Linux with systemd, or Docker.

**Contents:** [How it works](#how-it-works) · [Telegram bot](#telegram-bot) · [Setup](#setup) ·
[First steps in the bot](#first-steps-in-the-bot) · [n8n agent](#n8n-agent-optional) ·
[Troubleshooting](#troubleshooting) · [Responsible use](#responsible-use) · [Development](#development)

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

## Telegram bot

Everything about the trip is changed from the bot, without editing YAML. Changes are validated and
saved in `config/trip.yaml`, which is not in git.

| Command | What it does |
|---|---|
| `/trip` | Dates, flexibility and passengers |
| `/routes` | Airports: list, add and delete (asks before deleting) |
| `/alerts` | Maximum price, minimum drop, "below this price" alerts and extra currency |
| `/prices` | Best price seen per route |
| `/check` | Read the alerts now |

You still turn on price tracking yourself in Google Flights: the bot gives you the links.

The original Spanish commands still work (`/viaje fechas …`, `/rutas origen …`, `/precios`…).

## Setup

1. Do [Before you start](#before-you-start).
2. Open **only your option** in [Choose where to run it](#choose-where-to-run-it).
3. Continue with the [first steps in the bot](#first-steps-in-the-bot).

### Before you start

#### Create the Telegram bot

1. In Telegram, open **@BotFather** → `/newbot`. It gives you a **token**: treat it like a password and put it only
   in `.env`.
2. Use this bot **only for flight-radar**. Telegram lets a single program read each bot, so it cannot be shared
   with another project or with an n8n *Telegram Trigger*.
3. Send `/start` to your bot, open `https://api.telegram.org/bot<TOKEN>/getUpdates` in the browser and look for
   `"chat":{"id":123456789`: that number is your **chat id**. The bot ignores every other chat.

In a group, everyone in it can use the bot. With topics, the chat id starts with `-100` and `TELEGRAM_THREAD_ID` is
the topic number.

To get the price alerts in the chat of another bot of yours (for example job-radar's), put that bot's token in `.env` as
`ALERTS_BOT_TOKEN`. In a group with topics, set `ALERTS_THREAD_ID` instead. Commands still go to this bot.

Several bots can also share one group or topic: set the same `TELEGRAM_THREAD_ID` in all of them. In a group this bot
answers only its own `/commands` and stays silent with the rest.

#### Gmail

Create an **app password** at myaccount.google.com/apppasswords (it needs 2-step verification). Mail is read in
read-only mode. Google sometimes archives the alerts or sends them to spam, so:

- set `IMAP_FOLDER=[Gmail]/All Mail` (`[Gmail]/Todos` if your Gmail is in Spanish), and
- add a Gmail filter for `noreply-travel@google.com` with "Never send it to Spam".

#### Google Flights

Prices come **only** from Google Flights emails. For each route, search it with your dates and passengers, signed in
with that Gmail account, and turn on **Track prices**. The bot gives you the links when you change routes or dates,
but you have to turn the tracking on yourself.

### Choose where to run it

Click one to open it. A, B, C and E then continue with the [Linux steps](#linux-steps-ubuntu); D does not need them.

<details>
<summary><b>A. Oracle Cloud (Always Free)</b> — free if your region has machines available · runs 24/7</summary>

1. Create the account. **The home region cannot be changed later** and free machines only exist there.
2. *Compute → Instances → Create instance*: Canonical Ubuntu 24.04, and one of the shapes marked *Always
   Free-eligible*. flight-radar is small: 1 GB of RAM is enough. Save the SSH private key.
3. "Out of capacity" means there are no free ARM machines right now: try later or use another availability domain.
4. Connect with `ssh -i key-file ubuntu@PUBLIC_IP` and continue with the [Linux steps](#linux-steps-ubuntu).

Do not open any port besides SSH (22): the bot only makes outgoing connections.

</details>

<details>
<summary><b>B. AWS EC2</b> — check the current free tier and prices · runs 24/7</summary>

1. *EC2 → Launch instance*: Ubuntu Server 24.04 LTS, a 1 GB instance (`t3.micro` or `t4g.micro`), and a security
   group with **SSH only**, ideally from *My IP*.
2. Connect with `ssh -i your-key.pem ubuntu@PUBLIC_IP` and continue with the [Linux steps](#linux-steps-ubuntu).

</details>

<details>
<summary><b>C. Mac with OrbStack</b> — no server to pay for · only while the Mac is awake</summary>

1. Install it from orbstack.dev and open it once.
2. Create an Ubuntu machine and enter it, then continue with the [Linux steps](#linux-steps-ubuntu) inside:

   ```bash
   orb create ubuntu:24.04 flight-radar
   orb -m flight-radar
   ```

Nothing runs while the Mac sleeps.

</details>

<details>
<summary><b>D. Docker (anywhere)</b> — Mac, Windows, Linux or NAS</summary>

```bash
git clone https://github.com/Carlos-Villalobos/flight-radar.git && cd flight-radar
cp .env.example .env && nano .env        # create it BEFORE starting: otherwise Docker makes a folder named .env
mkdir -p data
docker compose up -d --build
```

| Task | Command |
|---|---|
| Logs | `docker compose logs -f bot` (or `cron`) |
| Check now | `/check` in the bot |
| Update | `git pull && docker compose up -d --build` |
| Apply changes in `.env` | `docker compose up -d --force-recreate` |
| Other time zone | `docker compose build --build-arg TZ=America/Mexico_City && docker compose up -d` |

Your data stays outside the containers: `data/`, `config/trip.yaml` and `.env`.

</details>

<details>
<summary><b>E. Another cloud or a Linux computer</b> — Google Cloud, Azure, Hetzner, mini PC, Raspberry Pi…</summary>

Google Cloud, Azure, Hetzner, a mini PC, a Raspberry Pi… Any machine with **Ubuntu 24.04** (or another 64-bit Linux
with systemd), 1 GB of RAM and outgoing internet access. Do not open any port besides SSH (22) if it is remote.

Log in and continue with the [Linux steps](#linux-steps-ubuntu). The commands are for Ubuntu: on other distributions
replace `apt` with its package manager, or use option D.

</details>

### Linux steps (Ubuntu)

<details>
<summary><b>Show the steps</b> — only for options A, B, C and E</summary>

```bash
sudo apt update && sudo apt install -y git curl
curl -LsSf https://astral.sh/uv/install.sh | sh && source ~/.local/bin/env
git clone https://github.com/Carlos-Villalobos/flight-radar.git ~/flight-radar && cd ~/flight-radar
uv venv -p 3.12 .venv && uv pip install -p .venv -e '.[dev]'
install -m 600 .env.example .env && nano .env        # IMAP_USER, IMAP_PASSWORD, TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID
.venv/bin/python -m flight_radar test-telegram       # you should get a message
./scripts/install_systemd.sh                         # the bot, and a price check 3 times a day
```

Then go to [First steps in the bot](#first-steps-in-the-bot).

| Task | Command |
|---|---|
| Bot logs | `journalctl -u flight-radar-bot -n 50 --no-pager` (or `flight-radar-check`) |
| Next checks | `systemctl list-timers 'flight-radar-*'` |
| Update | `git pull && uv pip install -p .venv -e '.[dev]' && ./scripts/install_systemd.sh` |
| Remove the services | `./scripts/install_systemd.sh uninstall` |
| Move to another machine | copy `.env`, `data/` and `config/trip.yaml` |

Checks run at 09:20, 15:20 and 20:40, Madrid time. To change it, edit `deploy/systemd/flight-radar-check.timer`
and run the installer again.

</details>

## First steps in the bot

You start with the example trip. Change it to yours:

| Command | Example |
|---|---|
| `/trip` | `/trip dates 2027-05-14 2027-05-30` · `/trip flex 7` · `/trip passengers 2` |
| `/routes` | `/routes from CUN Cancun` · `/routes to MAD Madrid` · 🗑 to delete |
| `/alerts` | `/alerts max 900` · `/alerts drop 3` · `/alerts below 600` · `/alerts currency MXN` |
| `/prices` | best price seen per route |
| `/check` | read the alerts now |

- **The alert emails must be in English**, the only language the parser reads. If yours arrive in another
  language, check the language of your Google account.
- **City names** must match the email ("Mexico City to Lisbon"), because that is how each alert is matched to a
  route. Give several separated by commas if needed: `/routes to LIS Lisbon, Lisboa`.
- To delete the only origin or destination, add the new one first.
- Open the links the bot sends you and turn on the tracking in Google Flights.

## n8n agent (optional)

<details>
<summary><b>Show how to set it up</b> — ask about prices in plain language</summary>

It lets an AI agent answer questions such as "what is the cheapest flight I have seen?" using a read-only API.

1. Generate a token with `openssl rand -hex 24` and put it in `.env` as `FLIGHT_API_TOKEN`.
2. Start the API and n8n:
   - **Docker:** `docker compose --profile n8n up -d --build`. Base URL from n8n: `http://api:8766`.
   - **Linux:** run `./scripts/install_systemd.sh` again, and start n8n in Docker (below). Base URL from n8n:
     `http://host.docker.internal:8766`. Keep port 8766 closed in the firewall.

   ```bash
   sudo docker run -d --name n8n --restart unless-stopped -p 127.0.0.1:5678:5678 \
     --add-host host.docker.internal:host-gateway -v n8n_data:/home/node/.n8n docker.n8n.io/n8nio/n8n
   ```

   One n8n is enough for several projects: if you already have one, do not start another on the same port.
3. Open `http://localhost:5678`. On a server, first run `ssh -L 5678:localhost:5678 ubuntu@PUBLIC_IP` on your computer.
4. Build the workflow:

| Node | Settings |
|---|---|
| **Chat Trigger** | The chat window inside n8n. For Telegram, use a *different* bot |
| **AI Agent** | Connect a chat model (Gemini, for example) and the system message below |
| **HTTP Request Tools** (connected to the agent) | All GET, with a Header Auth credential: name `X-Flight-Radar-Token`, value your token |

| Tool | Path | Query parameters |
|---|---|---|
| `resumen` | `/resumen` | — |
| `historial` | `/historial` | `origen`, `destino`, `n` |
| `ofertas` | `/ofertas` | `destino`, `n` |
| `enlace` | `/enlace` | `origen`, `destino`, `ida`, `vuelta`, `flex` |

System message to start from:

> You answer questions about flight prices using only your tools. Never invent prices or dates. Prices are per
> person, in EUR, and come from past Google Flights alerts: always say when they were seen. For current prices, give
> the link from `enlace`. Airports are 3-letter IATA codes and dates are YYYY-MM-DD.

</details>

## Troubleshooting

| Symptom | Fix |
|---|---|
| The bot does not answer | Check its logs. "another program or a webhook is reading this bot": use a bot only for flight-radar |
| `/check` says it could not read the mail | Check `IMAP_USER`, the app password and `IMAP_FOLDER` |
| No prices arrive | Is tracking on in Google Flights? Do the city names match the email? Are the alert emails in English and in EUR, the only language and currency the parser reads? |
| The "/" menu does not change | Telegram caches it: restart the app |

## Responsible use

- It only reads the alerts **you** asked Google Flights to send you. It does not scrape Google Flights or airlines,
  and it never books anything.
- Use a Gmail app password, which you can revoke, and never commit `.env`.
- Prices come from past emails: check the current one before buying.

## Development

```bash
uv venv -p 3.12 .venv && uv pip install -p .venv -e '.[dev]'
.venv/bin/pytest -q
```

The tests never read real email or call Telegram: both are simulated with sample messages.

On macOS, if you get `No module named flight_radar` inside a synced `~/Documents` folder, remove the hidden flag:
`chflags nohidden .venv/lib/python3.12/site-packages/*.pth`.

## License

MIT: see [LICENSE](LICENSE).
