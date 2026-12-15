# flight-radar setup guide

flight-radar reads the price alerts Google Flights sends to your Gmail and messages you on Telegram when a price
drops. Do [step 0](#0-before-you-start), then pick **one** place to run it:

| Option | Runs 24/7 | For whom |
|---|---|---|
| [A. Oracle Cloud (Always Free)](#a-oracle-cloud-always-free) | Yes | Free server, if you can get one |
| [B. AWS EC2](#b-aws-ec2) | Yes | You already use AWS (check the current free-tier terms and prices) |
| [C. Mac with OrbStack](#c-mac-with-orbstack) | Only while the Mac is awake | Trying it out |
| [D. Docker](#d-docker-anywhere) | Depends on the machine | You already use Docker |

A, B and C end in the same [Linux steps](#linux-steps-ubuntu). The bot speaks Spanish.

## 0. Before you start

### Telegram bot

1. In Telegram, open **@BotFather** → `/newbot`. It gives you a **token**: treat it like a password and put it only
   in `.env`.
2. Use this bot **only for flight-radar**. Telegram lets a single program read each bot, so it cannot be shared
   with another project or with an n8n *Telegram Trigger*.
3. Send `/start` to your bot, open `https://api.telegram.org/bot<TOKEN>/getUpdates` in the browser and look for
   `"chat":{"id":123456789`: that number is your **chat id**. The bot ignores every other chat.

In a group, everyone in it can use the bot. With topics, the chat id starts with `-100` and `TELEGRAM_THREAD_ID` is
the topic number.

### Gmail

Create an **app password** at myaccount.google.com/apppasswords (it needs 2-step verification). Mail is read in
read-only mode. Google sometimes archives the alerts or sends them to spam, so:

- set `IMAP_FOLDER=[Gmail]/All Mail` (`[Gmail]/Todos` if your Gmail is in Spanish), and
- add a Gmail filter for `noreply-travel@google.com` with "Never send it to Spam".

### Google Flights

Prices come **only** from Google Flights emails. For each route, search it with your dates and passengers, signed in
with that Gmail account, and turn on **Track prices**. The bot gives you the links when you change routes or dates,
but you have to turn the tracking on yourself.

## A. Oracle Cloud (Always Free)

1. Create the account. **The home region cannot be changed later** and free machines only exist there.
2. *Compute → Instances → Create instance*: Canonical Ubuntu 24.04, and one of the shapes marked *Always
   Free-eligible*. flight-radar is small: 1 GB of RAM is enough. Save the SSH private key.
3. "Out of capacity" means there are no free ARM machines right now: try later or use another availability domain.
4. Connect with `ssh -i key-file ubuntu@PUBLIC_IP` and continue with the [Linux steps](#linux-steps-ubuntu).

Do not open any port besides SSH (22): the bot only makes outgoing connections.

## B. AWS EC2

1. *EC2 → Launch instance*: Ubuntu Server 24.04 LTS, a 1 GB instance (`t3.micro` or `t4g.micro`), and a security
   group with **SSH only**, ideally from *My IP*.
2. Connect with `ssh -i your-key.pem ubuntu@PUBLIC_IP` and continue with the [Linux steps](#linux-steps-ubuntu).

## C. Mac with OrbStack

1. Install it from orbstack.dev and open it once.
2. Create an Ubuntu machine and enter it, then continue with the [Linux steps](#linux-steps-ubuntu) inside:

   ```bash
   orb create ubuntu:24.04 flight-radar
   orb -m flight-radar
   ```

Nothing runs while the Mac sleeps.

## Linux steps (Ubuntu)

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

## D. Docker (anywhere)

```bash
git clone https://github.com/Carlos-Villalobos/flight-radar.git && cd flight-radar
cp .env.example .env && nano .env        # create it BEFORE starting: otherwise Docker makes a folder named .env
mkdir -p data
docker compose up -d --build
```

| Task | Command |
|---|---|
| Logs | `docker compose logs -f bot` (or `cron`) |
| Check now | `/revisar` in the bot |
| Update | `git pull && docker compose up -d --build` |
| Apply changes in `.env` | `docker compose up -d --force-recreate` |
| Other time zone | `docker compose build --build-arg TZ=America/Mexico_City && docker compose up -d` |

Your data stays outside the containers: `data/`, `config/trip.yaml` and `.env`.

## First steps in the bot

You start with the example trip. Change it to yours:

| Command | Example |
|---|---|
| `/viaje` | `/viaje fechas 2027-05-14 2027-05-30` · `/viaje margen 7` · `/viaje pasajeros 2` |
| `/rutas` | `/rutas origen CUN Cancun` · `/rutas destino MAD Madrid` · 🗑 to delete |
| `/avisos` | `/avisos maximo 900` · `/avisos bajada 3` · `/avisos debajo 600` · `/avisos moneda MXN` |
| `/precios` | best price seen per route |
| `/revisar` | read the alerts now |

- **City names** must match the email ("Mexico City to Lisbon"), because that is how each alert is matched to a
  route. Give several separated by commas if needed: `/rutas destino LIS Lisbon, Lisboa`.
- To delete the only origin or destination, add the new one first.
- Open the links the bot sends you and turn on the tracking in Google Flights.

## n8n agent (optional)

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

## Troubleshooting

| Symptom | Fix |
|---|---|
| The bot does not answer | Check its logs. "another program or a webhook is reading this bot": use a bot only for flight-radar |
| `/revisar` says it could not read the mail | Check `IMAP_USER`, the app password and `IMAP_FOLDER` |
| No prices arrive | Is tracking on in Google Flights? Do the city names match the email? Are the alert emails in EUR, the only currency the parser reads? |
| The "/" menu does not change | Telegram caches it: restart the app |
