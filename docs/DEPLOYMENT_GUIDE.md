# AgentDesk — Deployment Guide (public HTTPS staging)

This guide deploys one container that serves the dashboard, the REST API, the demo website, the agent-ready files and the MCP endpoint, plus one managed PostgreSQL database. It is for a **staging deployment with demo data**. See `CODE_REVIEW.md` for why production use is not yet recommended.

Nothing in this guide has been executed against a hosting provider. On 2026-12-22 the Docker image was built and the container was run and checked locally behind an HTTPS proxy; results are in `STAGING_VALIDATION.md`.

## 1. What you need

- A container host that gives a public HTTPS URL on port 443 (for example Render, Railway or Fly.io).
- A managed PostgreSQL 16+ database in the same region as the container.
- The repository, including the root `Dockerfile`.
- Optional: an OpenAI API key for the fallback chat.

## 2. Environment variables

Set these in the hosting provider's secret store. Never commit them.

| Variable | Required | Value for staging |
|---|---|---|
| `ENVIRONMENT` | Yes | `production` (turns on the start-up safety checks) |
| `APP_URL` | Yes | The public address, for example `https://agentdesk-staging.example.com`. No trailing slash. Must start with `https://`. |
| `DATABASE_URL` | Yes | `postgresql+psycopg://USER:PASSWORD@HOST:5432/DBNAME`. Note the `+psycopg`. Add `?sslmode=require` if the provider requires TLS. |
| `SESSION_SECRET` | Yes | At least 32 random characters. Generate: `python -c "import secrets; print(secrets.token_urlsafe(48))"` |
| `DEMO_MODE` | Yes for staging | `true`. Needed to seed the demo hotel and the two user accounts. It also enables the admin-only reset. |
| `SEED_OWNER_PASSWORD` | When `DEMO_MODE=true` | At least 12 characters, not the default. Password of `owner@sandstone-hotel.example`. |
| `SEED_ADMIN_PASSWORD` | When `DEMO_MODE=true` | At least 12 characters, not the default. Password of `admin@agentdesk.example`. |
| `AUDIT_ALLOW_PRIVATE_HOSTS` | Yes | **Empty.** The app refuses to start otherwise. |
| `MCP_ALLOWED_ORIGINS` | No | `*` (default). Server-to-server callers such as Claude send no Origin. |
| `ENABLE_CANCEL_BOOKING_TOOL` | No | `false` (default). |
| `CHAT_PROVIDER`, `CHAT_MODEL`, `OPENAI_API_KEY` | Only for the fallback chat | `openai`, a current chat model, and the key. |
| `PORT` | Set by most hosts | The container listens on `${PORT:-8000}`. |

If any required value is unsafe, the container exits at start-up with a message that names the variable.

## 3. Database

- Create an empty database. The application user needs permission to create tables.
- Connection pool: each application process opens up to 50 connections (20 + 30 overflow). Run **one worker** on a small database, or make sure the provider's connection limit is above 50 per worker.
- If the provider offers only a transaction-mode pooler (for example Supabase port 6543), use its session-mode or direct connection instead: the application has not been tested through a transaction-mode pooler.
- Enable the provider's automated backups before storing anything you cannot recreate.

## 4. Build and start

The root `Dockerfile` installs the Python dependencies and Chromium (used by the audit), copies `backend/` and `frontend/`, and starts the app. Its start command is:

```bash
alembic upgrade head && exec uvicorn app.main:asgi --host 0.0.0.0 --port ${PORT:-8000} --proxy-headers --forwarded-allow-ips='*'
```

- `alembic upgrade head` applies migrations on every start; it is safe to repeat.
- `app.main:asgi` (not `app.main:app`) is required: `asgi` includes the MCP gateway.
- `--proxy-headers --forwarded-allow-ips='*'` makes the client address come from the platform's proxy. **Rate limiting depends on it.** `'*'` is correct only when the container is reachable solely through the platform's proxy, which is the case on the hosts named above. If the container port is exposed directly, set the proxy's address instead of `*`.
- Health check path: `GET /health` (returns 200 with `{"status":"ok"}`, or 503 if the database is unreachable).
- Give the container at least 1 GB of memory: the audit starts Chromium.

- The image is about 3.4 GB and the first build takes about 10 minutes (Chromium download).
- The `Dockerfile` installs `libatomic1`; without it the Playwright install fails on `python:3.11-slim`.

### Local rehearsal (verified)

`docker-compose.yml` starts PostgreSQL, the app and a Caddy proxy that serves HTTPS on `https://localhost:8443` with a self-signed certificate. The app port is not published; this matches a real host where only the proxy is reachable.

1. Create `.env.docker` in the project root (git-ignored) with `ENVIRONMENT=production`, `APP_URL=https://localhost:8443`, `POSTGRES_PASSWORD`, `SESSION_SECRET`, `DEMO_MODE=true`, `SEED_OWNER_PASSWORD`, `SEED_ADMIN_PASSWORD` and an empty `AUDIT_ALLOW_PRIVATE_HOSTS`. Use new random values.
2. Build and start:

```bash
docker build -t agentdesk-app .
docker compose --env-file .env.docker up -d --no-build
docker exec agentdesk-app-1 python scripts/seed.py
```

3. Open `https://localhost:8443` and accept the certificate warning.
4. Stop: `docker compose --env-file .env.docker down` (add `-v` to delete the database volume).

Notes:

- In Git Bash on Windows, `docker compose build` can fail silently. Use `docker build` as above and prefix the compose command with `COMPOSE_BAKE=false MSYS_NO_PATHCONV=1`.
- The AI readiness audit of the demo site cannot run in this rehearsal: in production mode the audit refuses private addresses, and `localhost` is one. This is intended; test the audit on the public staging URL.
- Every request appears to come from the Docker gateway address, so per-client rate limiting cannot be judged locally.

## 5. First-time setup

After the first successful start, seed the demo data once. Run inside the container (most hosts offer a shell or a one-off job):

```bash
cd /srv/backend && python scripts/seed.py
```

This creates the demo hotel, 60 days of availability, simulated history and the two accounts. It **deletes all existing business data**, so run it only on a demo database. It can also be run later from the dashboard: sign in as admin → Demo admin → Reset demo data.

## 6. Verify the deployment

Replace `$URL` with the public address.

```bash
curl -s $URL/health                                   # {"status":"ok","database":"ok",...}
curl -s -o /dev/null -w "%{http_code}\n" $URL/sites/sandstone-boutique-hotel            # 200
curl -s -o /dev/null -w "%{http_code}\n" $URL/sites/sandstone-boutique-hotel/llms.txt   # 404 until AgentDesk is enabled
curl -s -o /dev/null -w "%{http_code}\n" -X POST $URL/mcp/sandstone-boutique-hotel \
  -H "Content-Type: application/json" -H "Accept: application/json, text/event-stream" \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/list","params":{}}'                        # 404 until enabled
```

Then in a browser:

1. Open `$URL/login`, sign in as the owner.
2. Open the hotel → AI readiness audit → Run audit. Expect 28.
3. Open Agent-ready → Enable AgentDesk. The follow-up audit should show 92.
4. Repeat the last two `curl` commands: both now return 200, and the MCP response lists four tools.

## 7. Connect an AI assistant

1. In Claude: Settings → Connectors → Add custom connector.
2. URL: `$URL/mcp/sandstone-boutique-hotel`. Sign-in method: **No sign-in**.
3. Ask: "Book a family room at Sandstone Boutique Hotel for January 15–18 for 2 adults and 2 kids."
4. The dashboard overview should show the booking within a few seconds, with AED 459 commission saved.

This step has **not** been tested yet; it is the first thing to check on staging. If it fails, use the fallback chat at `$URL/demo/chat` (needs `OPENAI_API_KEY`).

## 8. Frontend and backend connectivity, CORS

- The frontend is server-rendered by the same process, so there is no separate frontend deployment and no cross-origin API call. No CORS configuration is needed for the dashboard.
- The dashboard loads Tailwind, Alpine.js and Chart.js from public CDNs; the browser needs internet access to them.
- Agent-ready files and the MCP endpoint send `Access-Control-Allow-Origin: *` because they are public.
- The owner API has no CORS headers and requires the session cookie plus the `X-CSRF-Token` header.

## 9. Updating and rolling back

- Deploy a new image; migrations run at start. Use the host's rollback to return to the previous image. Migrations are forward-only: do not deploy a migration that drops data without a backup.
- To sign everyone out or after a suspected leak, change `SESSION_SECRET` and redeploy.

## 10. Local development

See `README.md`. Locally, leave `ENVIRONMENT` unset, set `DEMO_MODE=true`, and set `AUDIT_ALLOW_PRIVATE_HOSTS=localhost:8000` so the audit may fetch the local site.
