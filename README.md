# AgentDesk

The front desk for AI agents: an MCP-based platform that makes business websites readable and bookable by
AI agents such as Claude and ChatGPT, with a dashboard for the business owner.

**Status:** runs locally and in a local Docker rehearsal. It has not been deployed publicly; production is
not approved yet (see `docs/STAGING_VALIDATION.md`).

## What it does

- **Bookings for two kinds of business:** stays (hotel: check-in and check-out) and appointments (clinic,
  salon: a time slot). When nothing is free, the search returns the nearest alternatives.
- **MCP endpoint per business** at `/mcp/{slug}` with the tools `get_business_information`,
  `search_availability`, `create_booking`, `get_booking` and the optional `cancel_booking`
  (see "MCP server" below).
- **Agent-readable files** for each business: `llms.txt`, Markdown (English and Arabic), `agent.json` and
  JSON-LD on the hosted website.
- **Hosted website** at `/sites/{slug}` with a booking page at `/sites/{slug}/book`.
- **Owner dashboard:** websites, offerings, availability, policies, bookings, analytics and the readiness
  audit, which scores how well a page can be read by AI agents.
- **Demo data:** a fictional hotel and a fictional dental clinic. No real customer data is used.

The REST API and the MCP tools call the same services in `backend/app/services/`; neither contains
booking or pricing logic of its own.

## MCP server

```text
External AI assistant (Claude, ChatGPT) = MCP client
  -> POST /mcp/{slug}        gateway: finds the published business, 404 otherwise
  -> MCP tools               backend/mcp/agentdesk_mcp/tools.py
  -> application services    backend/app/services/
  -> PostgreSQL
```

AgentDesk exposes tools to external assistants. It contains no agents of its own and no agent-to-agent
communication. One stateless Streamable HTTP server serves every business; `{slug}` selects the business.
The endpoint has no sign-in and is live only while "Enable AgentDesk" is on. It advertises the `tools`
capability only, with `listChanged: false` (the tool list is fixed while the server runs).

| Tool | Does | Writes |
|---|---|---|
| `get_business_information` | Description, contact, offerings with prices and capacity, policies | No |
| `search_availability` | Live availability and total price; nearest alternatives when sold out | No |
| `create_booking` | Confirmed pay-at-property booking, channel `ai_agent` | Yes |
| `get_booking` | Booking by confirmation code plus the email or phone used to book | No |
| `cancel_booking` | Cancel within the free period. Only with `ENABLE_CANCEL_BOOKING_TOOL=true` | Yes |

Owner and admin operations (prices, settings, demo reset) are not tools and cannot be reached through MCP.

**Booking confirmation.** `create_booking` needs `customer_confirmed` as the JSON boolean `true` and the
`expected_total` the customer agreed to. `false` is answered with `CONFIRMATION_REQUIRED`. A string or number
(`"yes"`, `"true"`, `1`) is refused. If the price or availability changed, the booking is refused with
`PRICE_CHANGED` or `NO_AVAILABILITY`. Repeating the same request returns the same booking.

**Errors.** A tool error has `isError: true` and a text that is an instruction for the assistant, followed by

```json
{"error": {"code": "VALIDATION_ERROR", "message": "...", "retryable": false, "details": {"issues": [{"path": "party_size", "message": "Field required."}]}}}
```

Unknown arguments, wrong types, missing fields and unknown tools all give `VALIDATION_ERROR`. Every call,
refused ones included, is recorded once in `agent_events` without guest data. An unknown or unpublished
business gets HTTP 404 (never 401).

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
database and a live server on port 8765. The MCP input, error, event and fallback-chat rules are in
`tests/test_mcp_hardening.py` (`pytest tests/test_mcp_hardening.py`); the fallback chat as an MCP client and
the advertised capabilities are in `tests/test_chat_mcp_client.py`. No test calls a real LLM or a real
Claude or ChatGPT connector.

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

Neither connection below has been tested: both need a public deployment. Results and the test scenarios
are kept in `docs/STAGING_VALIDATION.md`, sections 10 to 12.

**Endpoint.** `{APP_URL}/mcp/{business-slug}`, for example `https://<host>/mcp/sandstone-boutique-hotel`.
Streamable HTTP, stateless, no sign-in. Requirements: a public HTTPS address (assistants connect from
their own servers and cannot reach `localhost`), `APP_URL` set to that address, `ENVIRONMENT=production`,
and "Enable AgentDesk" switched on for the business (Agent-ready page).

**Claude.** Settings → Connectors → Add custom connector → paste the endpoint → "No sign-in". Claude
should list four tools.

**ChatGPT.** Turn on developer mode in the connector settings (a workspace admin must allow it first),
add an MCP server with the endpoint and "No authentication". Whether `create_booking`, a write tool, is
available depends on the plan; OpenAI's own pages disagree, so check on the account you will use.

**Troubleshooting**

| Symptom | Cause |
|---|---|
| HTTP 404 from the endpoint | Wrong slug, or AgentDesk is not enabled for the business |
| The assistant cannot connect | The address is not public HTTPS, or a firewall blocks the assistant's servers |
| The assistant starts a sign-in | The connector was not added as "No sign-in" (the endpoint never answers 401) |
| HTTP 403 "Origin not allowed" | A browser-based client whose origin is not in `MCP_ALLOWED_ORIGINS` |
| HTTP 405 | A `GET` request; the endpoint accepts `POST` only |
| `RATE_LIMITED` | More than 120 calls a minute from one address, or 10 `create_booking` calls |
| `VALIDATION_ERROR` on booking | `customer_confirmed` is not the boolean `true`, or an unknown argument was sent |
| Links in `llms.txt` point to the wrong host | `APP_URL` is not the public address |

**Fallback chat.** `/demo/chat` is an MCP client of the same endpoint: for each message it connects to
`{APP_URL}/mcp/{slug}` with the MCP Python client SDK (`mcp.client.Client`), lists the tools and calls them. So
`APP_URL` must be an address the application can reach itself. It needs `OPENAI_API_KEY`, and uses the provider named in `CHAT_PROVIDER` (only
`openai` is implemented). It answers 404 for a business that is unknown or not enabled, and 503 when the
MCP endpoint or the LLM is unavailable.

## Deployment

See `docs/DEPLOYMENT_GUIDE.md` and `docs/DEPLOYMENT_CHECKLIST.md`. Behind a reverse proxy the server must
be started with `--proxy-headers --forwarded-allow-ips=<proxy>`, otherwise rate limits treat all callers
as one.
