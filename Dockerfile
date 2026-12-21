# One image for the chat: the API (FastAPI) serving the built web app at /.
#
#   docker build -t seimoteka .
#
# The record lives in Postgres, not in the image; see deploy/README.md.

FROM node:24-bookworm-slim AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web/ ./
RUN npm run build

FROM ghcr.io/astral-sh/uv:python3.14-bookworm-slim AS app
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never \
    PYTHONUNBUFFERED=1
WORKDIR /app
# Dependencies first, so a code change does not reinstall them.
COPY pyproject.toml uv.lock README.md LICENSE ./
RUN uv sync --locked --no-dev --no-install-project --group rag --group api
COPY api/ api/
COPY rag/ rag/
COPY ingest/ ingest/
RUN uv sync --locked --no-dev --group rag --group api
# The injection classifier (rag/injection.py), so that a container starts with it and
# downloads nothing. Hugging Face sometimes refuses for some minutes (429), so the
# download is tried five times before the build fails.
ENV INJECTION_CACHE=/app/models HF_HUB_DISABLE_TELEMETRY=1
RUN for wait in 30 60 120 240 0; do \
        uv run --no-sync python -c "from rag.injection import Classifier; Classifier().score('x')" && exit 0; \
        echo "The classifier did not load; waiting $wait s"; sleep "$wait"; \
    done; exit 1
COPY --from=web /web/dist web/dist
COPY web/export_brief.py web/export_parties.py web/
# ingest/config.py creates its data folders on import; the chat writes nothing there.
# ingest/daily.py keeps its downloads in data and the homepage's files in site.
RUN useradd --system --no-create-home seimoteka \
    && mkdir -p data site && chown seimoteka data site
USER seimoteka
ENV PATH="/app/.venv/bin:$PATH"
EXPOSE 8000
# One worker: the limits count in this process (api/limits.py). The proxy in
# front sets X-Forwarded-For, which --proxy-headers trusts from FORWARDED_ALLOW_IPS.
CMD ["sh", "-c", "exec uvicorn api.app:app --host 0.0.0.0 --port 8000 --workers 1 --proxy-headers --forwarded-allow-ips \"${FORWARDED_ALLOW_IPS:-127.0.0.1}\""]
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=4)"
