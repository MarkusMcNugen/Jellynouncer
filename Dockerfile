# Multi-stage Dockerfile for Jellynouncer with Web Interface
# Optimized for security, size, and build caching

# ============================================
# Stage 1: Frontend Builder
# ============================================
FROM node:20-alpine AS frontend-builder

WORKDIR /build

# Copy package files for dependency caching
COPY web/package*.json ./

# Copy frontend source code
COPY web/ ./

# Install dependencies and build the production bundle
RUN npm install && npm run build

# ============================================
# Stage 2: Python Base 
# ============================================
FROM python:3.13-slim AS python-base

# Install system dependencies and security updates
RUN apt-get update && apt-get install -y \
    curl \
    sqlite3 \
    jq \
    gosu \
    gcc \
    g++ \
    make \
    libffi-dev \
    libssl-dev \
    && apt-get clean \
    && rm -rf /var/lib/apt/lists/* \
    && rm -rf /tmp/*

# Create non-root user for security
RUN groupadd -r jellynouncer -g 1000 && \
    useradd -r -g jellynouncer -u 1000 -m -s /bin/bash jellynouncer

# Set working directory
WORKDIR /app

# Copy and install Python requirements (cached layer)
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt && \
    pip cache purge

# ============================================
# Stage 3: Production Image
# ============================================
FROM python-base AS production

# Copy application code with proper ownership
COPY --chown=jellynouncer:jellynouncer main.py ./
COPY --chown=jellynouncer:jellynouncer jellynouncer/ ./jellynouncer/
COPY --chown=jellynouncer:jellynouncer docker-entrypoint.sh /usr/local/bin/

# Copy default templates and config
COPY --chown=jellynouncer:jellynouncer templates/ /app/defaults/templates/
COPY --chown=jellynouncer:jellynouncer config/ /app/defaults/config/

# Copy built frontend from builder stage
COPY --from=frontend-builder --chown=jellynouncer:jellynouncer /build/dist /app/web/dist

# Create necessary directories with proper permissions
RUN mkdir -p \
    /app/data \
    /app/data/certificates \
    /app/logs \
    /app/config \
    /app/templates \
    /app/web/dist \
    && chown -R jellynouncer:jellynouncer /app \
    && chmod -R 755 /app \
    && chmod 700 /app/data/certificates \
    && chmod +x /usr/local/bin/docker-entrypoint.sh \
    && chmod +x /app/main.py

# Set environment variables. PORT, LOG_LEVEL and JELLYNOUNCER_RUN_MODE are not set here: as environment variables
# they override config.json's server settings, which a container should only do when it is given them.
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    TERM=xterm-256color \
    PATH="/app:${PATH}"

# Expose ports
# 1984: Webhook service
# 1985: Web interface (HTTP)
# 9000: Web interface (HTTPS when SSL is configured)
EXPOSE 1984 1985 9000

# Volume mounts for persistent data
VOLUME ["/app/config", "/app/data", "/app/logs", "/app/templates"]

# Health check for the services JELLYNOUNCER_RUN_MODE runs; the web interface answers over HTTP, or over HTTPS
# once HTTPS is configured
HEALTHCHECK --interval=30s --timeout=10s --start-period=20s --retries=3 \
    CMD mode="${JELLYNOUNCER_RUN_MODE:-all}"; \
        { [ "$mode" = web ] || curl -fs "http://localhost:${PORT:-1984}/health" > /dev/null; } && \
        { [ "$mode" = webhook ] || curl -fs "http://localhost:${WEB_PORT:-1985}/api/health" > /dev/null || \
          curl -fsk "https://localhost:${SSL_PORT:-9000}/api/health" > /dev/null; } || exit 1

# Set the entrypoint
ENTRYPOINT ["docker-entrypoint.sh"]

# Default command runs both services
CMD ["python", "/app/main.py"]