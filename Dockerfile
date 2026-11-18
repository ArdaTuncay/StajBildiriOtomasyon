# syntax=docker/dockerfile:1
# Hem x86 (Oracle E2.1.Micro) hem ARM (Oracle Ampere A1) üzerinde çalışır.

# ---- 1. aşama: bağımlılıkları wheel olarak hazırla -------------------------
FROM python:3.12-slim AS builder
ENV PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
# Hazır wheel'i olmayan bir paket çıkarsa derleyebilmek için
RUN apt-get update \
    && apt-get install -y --no-install-recommends build-essential \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /build
COPY pyproject.toml ./
COPY src ./src
RUN pip wheel --wheel-dir /wheels .

# ---- 2. aşama: çalışma imajı -----------------------------------------------
FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    TZ=Europe/Istanbul \
    PYTHONPATH=/app/src \
    DATABASE_URL=sqlite+aiosqlite:////app/var/stajbot.db
RUN apt-get update \
    && apt-get install -y --no-install-recommends tzdata \
    && rm -rf /var/lib/apt/lists/*

# Proje paketi kurulmaz, /app/src'den çalışır: config.DATA_DIR proje kökündeki data/ klasörünü
# kaynak dosyanın konumuna göre bulur (site-packages içinde bulamazdı).
COPY --from=builder /wheels /wheels
RUN pip install --no-index --find-links=/wheels $(ls /wheels/*.whl | grep -v '/stajbot-') \
    && rm -rf /wheels

RUN useradd --create-home --uid 1000 stajbot
WORKDIR /app
COPY config.yaml ./
COPY data ./data
COPY src ./src
# Veritabanı bu klasörde, docker-compose'da kalıcı volume olarak bağlanır
RUN mkdir -p /app/var && chown stajbot:stajbot /app/var
USER stajbot

CMD ["python", "-m", "stajbot"]
