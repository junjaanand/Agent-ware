# Stage 1: Build Night-Ops Control Tower UI (React + Vite + Tailwind) into src/static/
FROM node:20-alpine AS ui-builder

WORKDIR /build/src/ui
COPY src/ui/package.json ./
RUN npm install --no-audit --no-fund

COPY src/ui/ ./
RUN npm run build

# Stage 2: CanaryGate Python 3.11 Control Plane + Agent Runtime
FROM python:3.11-slim

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    git \
    curl \
    ca-certificates \
    && rm -rf /var/lib/apt/lists/*

COPY pyproject.toml .agentware.toml LICENSE ./
COPY src/ ./src/
COPY target-app/ ./target-app/
COPY tests/trap-pack/traps/ ./tests/trap-pack/traps/
COPY --from=ui-builder /build/src/static ./src/static

RUN pip install --no-cache-dir --upgrade pip \
    && pip install --no-cache-dir . \
    && pip install --no-cache-dir -r target-app/requirements.txt

RUN mkdir -p /app/traces \
    && git config --global --add safe.directory /app \
    && git config --global --add safe.directory /app/target-app

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    CANARYGATE_TRACES_DIR=/app/traces \
    CANARYGATE_DB_PATH=/app/canarygate.db

EXPOSE 8000

HEALTHCHECK --interval=15s --timeout=5s --start-period=10s --retries=3 \
    CMD sh -c 'curl -fsS "http://localhost:${PORT:-8000}/api/health" || exit 1'

CMD ["sh", "-c", "uvicorn src.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
