# ============================================================================
# Stage 1: Build React + Vite + Tailwind CSS Frontend
# ============================================================================
FROM node:20-alpine AS frontend-builder

WORKDIR /build/frontend
COPY frontend/package.json ./
RUN npm install
COPY frontend/ ./
RUN npm run build

# ============================================================================
# Stage 2: Python + Hydrogram + aiohttp + ffmpeg Runtime
# ============================================================================
FROM python:3.11-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    HOST=0.0.0.0 \
    PORT=8080 \
    DATABASE_PATH=/app/data/teleupload.db \
    TEMP_UPLOAD_DIR=/app/data/tmp_uploads \
    STATIC_DIR=/app/frontend/dist

WORKDIR /app

# Install C build toolchain for tgcrypto/uvloop and ffmpeg for multi-audio-track video streaming
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    python3-dev \
    ffmpeg \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt ./
RUN pip install --no-cache-dir --upgrade pip && \
    pip install --no-cache-dir -r requirements.txt

# Copy backend code and compiled frontend assets
COPY backend/ ./backend/
COPY --from=frontend-builder /build/frontend/dist ./frontend/dist

# Create non-root user and persistent data directories
RUN useradd --create-home --shell /bin/bash appuser && \
    mkdir -p /app/data/tmp_uploads /app/data/thumbs && \
    chown -R appuser:appuser /app

USER appuser
VOLUME ["/app/data"]
EXPOSE 8080

CMD ["python", "-m", "backend"]
