# AgentDesk

The front desk for AI agents: an MCP-based platform that makes business websites readable and bookable by
AI agents such as Claude and ChatGPT. See `docs/` for the specifications.

## Structure

```text
docs/        L0_SPEC.md, L1SPEC.md, TDD.md, TRACE.md, CODE_REVIEW.md, DEPLOYMENT_GUIDE.md, DEPLOYMENT_CHECKLIST.md
backend/
  app/       FastAPI application: REST API, pages, services, domain logic, models
  mcp/       MCP server (package agentdesk_mcp): tools and the /mcp/{slug} gateway
  alembic/   Database migrations
  scripts/   seed.py
  tests/     pytest suite (real PostgreSQL)
frontend/
  templates/ Jinja2 templates: dashboard, demo website, sign-in
  static/    JavaScript helper
```

The REST API and the MCP tools call the same services in `backend/app/services/`; neither contains
booking or pricing logic of its own.

## Set up

Requirements: Python 3.11+, PostgreSQL 16+.

```bash
cd backend
python -m venv .venv
.venv\Scripts\activate            # Windows   (source .venv/bin/activate on macOS/Linux)
pip install -r requirements.txt
python -m playwright install chromium   # used by the readiness audit
copy ..\.env.example ..\.env      # then edit .env
alembic upgrade head              # create the schema
python scripts/seed.py            # load the demo hotel (needs DEMO_MODE=true)
uvicorn app.main:asgi --port 8000
```

For a public deployment see `docs/DEPLOYMENT_GUIDE.md`. Behind a reverse proxy the server must be started
with `--proxy-headers --forwarded-allow-ips=<proxy>`, otherwise rate limits treat all callers as one.

Open http://localhost:8000. Sign in with `owner@sandstone-hotel.example` or `admin@agentdesk.example`
and the passwords you set in `SEED_OWNER_PASSWORD` / `SEED_ADMIN_PASSWORD`.

For local audits of the demo site set `AUDIT_ALLOW_PRIVATE_HOSTS=localhost:8000`.

## Tests

```bash
cd backend
pytest                 # needs TEST_DATABASE_URL pointing at a disposable database
```

## Connecting an AI assistant

1. Deploy to a public HTTPS URL and set `APP_URL`.
2. In the dashboard open Agent-ready and click "Enable AgentDesk".
3. In Claude: Settings → Connectors → Add custom connector → paste
   `https://<host>/mcp/sandstone-boutique-hotel` → choose "No sign-in".

The fallback chat (`/demo/chat`) uses the same MCP tools and needs `OPENAI_API_KEY`.
