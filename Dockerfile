FROM python:3.12-slim

WORKDIR /app

ENV PYTHONUNBUFFERED=1
ENV CONFIG_FILE=/app/config/config.toml
ENV STATE_FILE=/app/data/seen.json

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app/ ./app/
COPY config/ ./config/
RUN mkdir -p /app/data

VOLUME ["/app/data"]

CMD ["python", "app/price_checker.py"]
