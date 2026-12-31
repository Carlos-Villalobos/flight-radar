# Changelog

Versions follow [SemVer](https://semver.org): fix = patch, feature = minor, breaking change (config or database) = major.

## 1.0.0 - 2026-12-31

First numbered version. What it does:

- Reads Google Flights price-tracking emails (read-only) and keeps the price history in SQLite.
- Telegram alerts on price drops, new best prices and prices below a limit you choose.
- Bot to change the trip, routes and alerts without editing YAML.
- Alerts can go to another bot's chat or to a group topic.
- Read-only API for the optional n8n agent.
