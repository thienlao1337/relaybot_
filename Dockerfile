FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Run as an unprivileged user. /app stays writable for it because the default
# SQLite database (DB_PATH=/app/bot.db) lives there.
RUN useradd --create-home --uid 10001 bot
COPY --chown=bot:bot . .
RUN chown bot:bot /app
USER bot

ENV RUN_MODE=webhook
ENV PORT=8080
EXPOSE 8080

CMD ["python", "main.py"]
