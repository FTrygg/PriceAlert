FROM python:3.12-slim

WORKDIR /app

ENV PYTHONUNBUFFERED=1
ENV CONFIG_FILE=/app/config/config.toml
ENV STATE_FILE=/app/data/seen.json

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app/ ./app/
COPY config/config_example.toml /app/config/config_example.toml
RUN mkdir -p /app/config /app/data

VOLUME ["/app/config", "/app/data"]

CMD ["python", "app/price_checker.py"]