# syntax=docker/dockerfile:1
FROM python:3.12-slim@sha256:df5f432ededef71dda688441d1e57f631b2427541ac6cce5cf65da41745d3f76 AS builder

WORKDIR /app

# Install build-only system dependencies.
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    libpq-dev \
    libmagic-dev \
    && rm -rf /var/lib/apt/lists/*

COPY services/requirements.txt services/
COPY services/api/requirements.txt services/api/
RUN pip install --no-cache-dir --user -r services/api/requirements.txt

# --- Runtime stage ---
FROM python:3.12-slim@sha256:df5f432ededef71dda688441d1e57f631b2427541ac6cce5cf65da41745d3f76 AS runtime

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

# Does not migrate, or several replicas would race. Run `alembic upgrade head`
# from services/api first, as the compose `migrate` service does.
CMD ["uvicorn", "services.api.main:app", "--host", "0.0.0.0", "--port", "8000"]
