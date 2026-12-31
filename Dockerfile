FROM python:3.12-slim

WORKDIR /app

COPY pyproject.toml README.md ./
COPY app ./app

RUN pip install --no-cache-dir . && mkdir -p /app/data/briefings

ENV APP_HOST=0.0.0.0 \
    APP_PORT=8000 \
    DB_PATH=/app/data/assistant.db \
    BRIEFINGS_DIR=/app/data/briefings \
    ASSISTANT_NAME=Preet \
    BRIEFING_VOICE=hi-IN-SwaraNeural \
    BRIEFING_RATE=-4% \
    BRIEFING_PITCH=+2Hz

EXPOSE 8000

CMD ["preet-server"]
