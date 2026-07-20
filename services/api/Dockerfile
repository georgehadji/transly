# syntax=docker/dockerfile:1
# Pin the digest in production CI to avoid supply-chain surprises.
FROM python:3.12-slim AS builder

WORKDIR /app

# Install build-only system dependencies.
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    libpq-dev \
    libmagic-dev \
    && rm -rf /var/lib/apt/lists/*

COPY services/api/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir --user -r requirements.txt

# --- Runtime stage ---
FROM python:3.12-slim AS runtime

WORKDIR /app

# Install runtime libraries only.
RUN apt-get update && apt-get install -y --no-install-recommends \
    libpq5 \
    libmagic1 \
    && rm -rf /var/lib/apt/lists/*

# Create a non-root user.
RUN groupadd -r transly && useradd -r -g transly transly

# Copy installed Python packages from builder.
COPY --from=builder /root/.local /home/transly/.local
ENV PATH=/home/transly/.local/bin:$PATH

# Copy application code.
COPY --chown=transly:transly services/ ./services/

# Storage for uploaded files.
RUN mkdir -p /app/storage && chown -R transly:transly /app/storage

USER transly

EXPOSE 8000

# Run migrations then start the API server.
CMD ["sh", "-c", "cd services/api && alembic upgrade head && cd /app && uvicorn services.api.main:app --host 0.0.0.0 --port 8000"]
