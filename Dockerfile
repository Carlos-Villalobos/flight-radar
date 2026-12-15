# One image for the Telegram bot, the scheduled checks (cron) and the API for n8n. data/, config/ and .env are
# mounted from outside, so rebuilding the image never touches them.
FROM python:3.12-slim

ARG TZ=Europe/Madrid
ENV TZ=${TZ} PYTHONUNBUFFERED=1
RUN apt-get update && apt-get install -y --no-install-recommends cron tzdata \
    && ln -sf /usr/share/zoneinfo/${TZ} /etc/localtime && echo ${TZ} > /etc/timezone \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY pyproject.toml ./
COPY src ./src
RUN pip install --no-cache-dir -e .
COPY config ./config
COPY deploy/docker/crontab /etc/cron.d/flight-radar
RUN chmod 0644 /etc/cron.d/flight-radar

CMD ["python", "-m", "flight_radar", "bot"]
