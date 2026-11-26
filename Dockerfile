# ── Base image: slim Python 3.11 (smaller than the full image) ────────────────
FROM python:3.11-slim

# Set working directory inside the container
WORKDIR /app

# ---------------------------------------------------------------------------
# Install dependencies first (before copying source code).
# Docker caches each layer.  By copying requirements.txt first and installing,
# the pip install layer is only re-run when requirements.txt changes —
# not on every code change.  This makes rebuilds much faster.
# ---------------------------------------------------------------------------
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# ---------------------------------------------------------------------------
# Copy source code
# ---------------------------------------------------------------------------
COPY app/ ./app/
COPY data/ ./data/

# ---------------------------------------------------------------------------
# Runtime configuration
# ---------------------------------------------------------------------------

# Cloud Run defaults to port 8080
ENV PORT=8080
EXPOSE 8080

# Ensure logs flush immediately to the console
ENV PYTHONUNBUFFERED=1

# ---------------------------------------------------------------------------
# Start command
# ---------------------------------------------------------------------------
# Cloud Run injects the $PORT environment variable at runtime.
# We use 'exec' so uvicorn receives OS signals (SIGTERM) directly for graceful shutdown.
CMD exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT}
