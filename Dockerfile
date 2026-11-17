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

# Expose the port uvicorn will listen on
EXPOSE 8000

# GOOGLE_API_KEY must be provided at runtime via -e flag or docker-compose env.
# We do NOT bake secrets into the image.
# Example: docker run -e GOOGLE_API_KEY=your_key_here ...
ENV PYTHONUNBUFFERED=1

# ---------------------------------------------------------------------------
# Start command
# ---------------------------------------------------------------------------
# --host 0.0.0.0  : listen on all interfaces (required inside a container)
# --port 8000     : match the EXPOSE above
# No --reload     : reload is for development only
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
