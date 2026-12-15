#!/usr/bin/env bash
# Installs (or removes) the flight-radar services on a Linux server with systemd.
#   ./scripts/install_systemd.sh             → price check 3 times a day and the Telegram bot
#   (+ the read-only API for n8n when FLIGHT_API_TOKEN is set in .env)
#   ./scripts/install_systemd.sh uninstall   → disable and remove
set -euo pipefail
DIR="$(cd "$(dirname "$0")/.." && pwd)"
USER_NAME="$(id -un)"
UNITS=(flight-radar-check.service flight-radar-check.timer flight-radar-bot.service flight-radar-api.service)

if [[ "${1:-}" == "uninstall" ]]; then
  sudo systemctl disable --now flight-radar-check.timer flight-radar-bot.service flight-radar-api.service 2>/dev/null || true
  for unit in "${UNITS[@]}"; do sudo rm -f "/etc/systemd/system/$unit"; done
  sudo systemctl daemon-reload
  echo "Uninstalled."
  exit 0
fi

[[ -x "$DIR/.venv/bin/python" ]] || { echo "Missing $DIR/.venv: install the project first"; exit 1; }
[[ -f "$DIR/.env" ]] || { echo "Missing $DIR/.env"; exit 1; }
[[ -f "$DIR/config/trip.yaml" ]] || { cp "$DIR/config/trip.example.yaml" "$DIR/config/trip.yaml"; echo "Created config/trip.yaml from the example: change it from the bot (/viaje, /rutas)"; }
# Only checks that the variables have a value; never prints them
for var in IMAP_USER IMAP_PASSWORD TELEGRAM_BOT_TOKEN TELEGRAM_CHAT_ID; do
  grep -qE "^$var=.+" "$DIR/.env" || { echo "Missing $var in .env"; exit 1; }
done

for unit in "${UNITS[@]}"; do
  sed "s|__DIR__|$DIR|g; s|__USER__|$USER_NAME|g" "$DIR/deploy/systemd/$unit" | sudo tee "/etc/systemd/system/$unit" >/dev/null
done
sudo systemd-analyze verify "${UNITS[@]/#//etc/systemd/system/}"
sudo systemctl daemon-reload
sudo systemctl enable --now flight-radar-check.timer
sudo systemctl enable flight-radar-bot.service && sudo systemctl restart flight-radar-bot.service   # restart: picks up new code
if grep -qE "^FLIGHT_API_TOKEN=.+" "$DIR/.env"; then
  sudo systemctl enable flight-radar-api.service && sudo systemctl restart flight-radar-api.service
  echo "API for n8n: port 8766 (journalctl -u flight-radar-api -f)"
fi
systemctl list-timers 'flight-radar-*' --no-pager
echo
echo "Logs: journalctl -u flight-radar-bot.service -n 50 --no-pager  (or flight-radar-check)"
