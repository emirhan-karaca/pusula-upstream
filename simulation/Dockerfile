FROM python:3.11-slim

WORKDIR /app
COPY simulation /app/simulation

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

EXPOSE 8765

CMD ["python", "-m", "simulation.web_server", "--host", "0.0.0.0", "--port", "8765", "--days", "365", "--neural-model", "simulation/models/supplier_net_muse_weights.json", "--no-browser"]
