# AgentDesk: one image serving the API, the dashboard, the demo website and the MCP endpoint.
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PLAYWRIGHT_BROWSERS_PATH=/ms-playwright
WORKDIR /srv

COPY backend/requirements.txt backend/requirements.txt
RUN pip install --no-cache-dir -r backend/requirements.txt

# Chromium for the readiness audit. libatomic1 is needed by Playwright's bundled driver and is
# missing from the slim image.
RUN apt-get update && apt-get install -y --no-install-recommends libatomic1 \
    && python -m playwright install --with-deps chromium \
    && rm -rf /var/lib/apt/lists/*

COPY backend backend
COPY frontend frontend

RUN useradd --create-home app && chown -R app /srv /ms-playwright
USER app
WORKDIR /srv/backend
EXPOSE 8000

# --proxy-headers makes the client address come from the platform's proxy (needed for rate limiting).
# '*' is safe only because the container is reachable solely through that proxy.
CMD ["sh", "-c", "alembic upgrade head && exec uvicorn app.main:asgi --host 0.0.0.0 --port ${PORT:-8000} --proxy-headers --forwarded-allow-ips='*'"]
