# ── ThermaNexus Backend Dockerfile ────────────────────────────────
# Based on Python 3.14 slim, installs uv, runs FastAPI via uvicorn
# Target: orchestration service (唯一后端 :8002)

FROM python:3.14-slim AS base

# ── System dependencies ──────────────────────────────────────────
# libglib2.0-0 + libgl1: required by matplotlib (visualization/ fallback)
# git: required for uv to resolve git dependencies if any
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    libgomp1 \
    && rm -rf /var/lib/apt/lists/*

# ── Install uv (Astral's Python package manager) ────────────────
# Pin to a known-good version for reproducibility
ENV UV_VERSION=0.9.7
ADD https://astral.sh/uv/${UV_VERSION}/install.sh /tmp/install-uv.sh
RUN sh /tmp/install-uv.sh && rm /tmp/install-uv.sh
ENV PATH="/root/.local/bin:${PATH}"

# ── Working directory ────────────────────────────────────────────
WORKDIR /app

# ── Dependency layer (cached unless pyproject.toml / uv.lock change)
# ──────────────────────────────────────────────────────────────
COPY pyproject.toml uv.lock ./

# Install all dependencies including dev (for tests in CI)
# --no-dev for production builds (see multi-stage below)
RUN uv sync --frozen

# ── Copy source code ────────────────────────────────────────────
COPY orchestration/ ./orchestration/
COPY thermanexus/ ./thermanexus/
COPY thermasim/ ./thermasim/
COPY contracts/ ./contracts/

# ── Environment ─────────────────────────────────────────────────
ENV THERMANEXUS_CONFIG_DIR=/app/data/derived \
    THERMANEXUS_MODEL_DIR=/app/models/ \
    PYTHONPATH=/app \
    UV_NO_SYNC=1

# ── Persist data + models ───────────────────────────────────────
VOLUME ["/app/data", "/app/models"]

# ── Expose API port ─────────────────────────────────────────────
EXPOSE 8002

# ── Health check ────────────────────────────────────────────────
HEALTHCHECK --interval=30s --timeout=10s --start-period=60s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8002/health')"

# ── Start command ───────────────────────────────────────────────
# Use uv run to ensure the virtual env is activated
CMD ["uv", "run", "uvicorn", "orchestration.api.main:app", "--host", "0.0.0.0", "--port", "8002"]
