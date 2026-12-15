FROM python:3.12-slim

WORKDIR /app

ENV PYTHONUNBUFFERED=1
ENV CONFIG_FILE=/config/config.toml
ENV STATE_FILE=/data/seen.json

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app/ ./app/
COPY config/config_example.toml ./config/config_example.toml
RUN mkdir -p /data

VOLUME ["/data"]

CMD ["python", "app/price_checker.py"]
