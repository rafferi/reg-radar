FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

# Системные зависимости для сборки колёс и HTTPS-сертификатов
RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates \
    && rm -rf /var/lib/apt/lists/*

COPY pyproject.toml README.md ./
COPY src ./src
COPY examples/company-profile.json ./examples/company-profile.json

# Устанавливаем проект с поддержкой PostgreSQL (psycopg)
RUN python -m pip install --upgrade pip \
    && python -m pip install ".[postgres]"

RUN mkdir -p /app/data/local/raw /app/data/local/locks /app/data/local/models /app/data/local/chroma

EXPOSE 8000

CMD ["uvicorn", "radar.monitoring.app:app", "--host", "0.0.0.0", "--port", "8000"]
