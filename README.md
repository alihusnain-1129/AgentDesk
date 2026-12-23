# AgentDesk

The front desk for AI agents: an MCP-based platform that makes business websites readable and bookable by
AI agents such as Claude and ChatGPT, with a dashboard for the business owner.

**Status:** runs locally and in a local Docker rehearsal. It has not been deployed publicly; production is
not approved yet (see `docs/STAGING_VALIDATION.md`).

## What it does

- **Bookings for two kinds of business:** stays (hotel: check-in and check-out) and appointments (clinic,
  salon: a time slot). When nothing is free, the search returns the nearest alternatives.
- **MCP endpoint per business** at `/mcp/{slug}` with the tools `get_business_information`,
  `search_availability`, `create_booking`, `get_booking` and the optional `cancel_booking`.
- **Agent-readable files** for each business: `llms.txt`, Markdown (English and Arabic), `agent.json` and
  JSON-LD on the hosted website.
- **Hosted website** at `/sites/{slug}` with a booking page at `/sites/{slug}/book`.
- **Owner dashboard:** websites, offerings, availability, policies, bookings, analytics and the readiness
  audit, which scores how well a page can be read by AI agents.
- **Demo data:** a fictional hotel and a fictional dental clinic. No real customer data is used.

The REST API and the MCP tools call the same services in `backend/app/services/`; neither contains
booking or pricing logic of its own.

## Technical stack

Python 3.11, FastAPI, SQLAlchemy 2, Alembic, PostgreSQL 16, MCP Python SDK, Playwright (Chromium, for the
audit), Jinja2 with Alpine.js and Tailwind, pytest. The optional fallback chat uses OpenAI.

## Structure

```text
docs/            L0_SPEC.md, L1SPEC.md, TRACE.md, TDD.md, CODE_REVIEW.md,
                 DEPLOYMENT_GUIDE.md, DEPLOYMENT_CHECKLIST.md, STAGING_VALIDATION.md
backend/
  app/           FastAPI application: REST API, pages, services, domain logic, models
  mcp/           MCP server (package agentdesk_mcp): tools and the /mcp/{slug} gateway
  alembic/       Database migrations
  scripts/       seed.py
  tests/         pytest suite (real PostgreSQL, Playwright browser tests)
  postman/       Postman collection for the backend
frontend/
  templates/     Jinja2 templates: dashboard, hosted website, booking page, sign-in
  static/        app.js, site.css
deploy/          Caddyfile (HTTPS reverse proxy)
Dockerfile, docker-compose.yml
```

## Run locally

Requirements: Python 3.11+, PostgreSQL 16+.

```bash
cd backend
python -m venv .venv
.venv\Scripts\activate            # Windows   (source .venv/bin/activate on macOS/Linux)
pip install -r requirements.txt
python -m playwright install chromium   # used by the readiness audit
copy ..\.env.example ..\.env      # then edit .env
alembic upgrade head              # create the schema
python scripts/seed.py            # load the demo data (needs DEMO_MODE=true)
uvicorn app.main:asgi --port 8000
```

Open http://localhost:8000. Sign in with `owner@sandstone-hotel.example` or `admin@agentdesk.example`
and the passwords you set in `SEED_OWNER_PASSWORD` and `SEED_ADMIN_PASSWORD`.

For local audits of the demo site set `AUDIT_ALLOW_PRIVATE_HOSTS=localhost:8000`.

## Run with Docker

The compose file starts PostgreSQL, the app and a Caddy proxy with a local HTTPS certificate.

1. Create `.env.docker` in the project root. It is git-ignored; never commit it. It needs `ENVIRONMENT`,
   `APP_URL`, `POSTGRES_PASSWORD`, `SESSION_SECRET`, `DEMO_MODE`, `SEED_OWNER_PASSWORD`,
   `SEED_ADMIN_PASSWORD`, `AUDIT_ALLOW_PRIVATE_HOSTS`, `MCP_ALLOWED_ORIGINS` and
   `ENABLE_CANCEL_BOOKING_TOOL`. `.env.example` explains each value.
2. Build and start:

   ```bash
   docker build -t agentdesk-app .
   docker compose --env-file .env.docker up -d --no-build
   ```

3. Open https://localhost:8443. The browser warns about the certificate because it is issued locally by
   Caddy; choose to proceed.

Stop with `docker compose --env-file .env.docker stop`. Details and Windows notes are in
`docs/DEPLOYMENT_GUIDE.md`.

## Configuration

All settings are environment variables, documented in `.env.example`. With `ENVIRONMENT=production` the app
refuses to start with unsafe values such as the default passwords or a short session secret.

## Tests

```bash
cd backend
pytest                 # needs TEST_DATABASE_URL pointing at a disposable database
```

The test cases are specified in `docs/TDD.md`. Run one pytest session at a time: the suite uses one test
database and a live server on port 8765.

## Try the API with Postman

Import `backend/postman/AgentDesk.postman_collection.json`. It has 60 requests in 12 folders: public
booking API, error examples, owner API, published files, MCP calls and demo administration.

1. Start the app with Docker (the collection points at `https://localhost:8443`; change `base_url` for
   another address).
2. In Postman turn off Settings > General > SSL certificate verification.
3. In the collection variables set `owner_password` and `admin_password`.
4. Run the folders from top to bottom. Later requests use values saved by earlier ones.

"Reset demo data" in the last folder removes everything the other folders added.

## Connecting an AI assistant

1. Deploy to a public HTTPS URL and set `APP_URL`.
2. In the dashboard open Agent-ready and click "Enable AgentDesk".
3. In Claude: Settings → Connectors → Add custom connector → paste
   `https://<host>/mcp/sandstone-boutique-hotel` → choose "No sign-in".

This step has not been tested yet, because it needs a public deployment. The fallback chat (`/demo/chat`)
uses the same MCP tools and needs `OPENAI_API_KEY`.

## Deployment

See `docs/DEPLOYMENT_GUIDE.md` and `docs/DEPLOYMENT_CHECKLIST.md`. Behind a reverse proxy the server must
be started with `--proxy-headers --forwarded-allow-ips=<proxy>`, otherwise rate limits treat all callers
as one.
