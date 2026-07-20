# syntax=docker/dockerfile:1
FROM python:3.12-slim AS builder

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    libpq-dev \
    && rm -rf /var/lib/apt/lists/*

COPY services/worker/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir --user -r requirements.txt

# --- Runtime stage ---
FROM python:3.12-slim AS runtime

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    libpq5 \
    && rm -rf /var/lib/apt/lists/*

RUN groupadd -r transly && useradd -r -g transly transly

COPY --from=builder /root/.local /home/transly/.local
ENV PATH=/home/transly/.local/bin:$PATH

COPY --chown=transly:transly services/ ./services/

RUN mkdir -p /app/storage && chown -R transly:transly /app/storage

USER transly

CMD ["celery", "-A", "services.worker.celery_app", "worker", "-l", "info", "-c", "4"]
