# AgentDesk — Staging Validation

**Date:** 2026-12-22
**Scope:** Docker image and container validated on a local machine behind a local HTTPS proxy. **Nothing was deployed publicly.**
**Verdict:** Ready to deploy to a public HTTPS **staging** host, after owner approval. **Production remains NO-GO** (see `CODE_REVIEW.md`).

Every result below was executed unless it is listed under "Not executed".

## 1. Docker build result

| Item | Result |
|---|---|
| Command | `docker build -t agentdesk-app .` |
| Result | **Built** on the third attempt |
| Image | `agentdesk-app:latest`, 3.38 GB as reported by `docker images` (Chromium and its system libraries) |
| Base | `python:3.11-slim`, runs as non-root user `app` |

Problems found and fixed:

| Problem | Fix |
|---|---|
| Playwright install failed: `libatomic.so.1: cannot open shared object file` | `Dockerfile` now installs `libatomic1` before `playwright install --with-deps chromium` |
| `docker compose build` did nothing in Git Bash on Windows (bake builder asked for `--allow=fs.read`) | Build with plain `docker build`, then start with `COMPOSE_BAKE=false docker compose up -d --no-build` |

The first build is slow (about 10 minutes, mostly the Chromium download).

## 2. Container startup result

Started with `docker compose --env-file .env.docker up -d --no-build`.

| Container | Image | Result |
|---|---|---|
| `db` | `postgres:16` | Healthy |
| `app` | `agentdesk-app` | Healthy (`GET /health` health check) |
| `proxy` | `caddy:2` | Running, HTTPS on host port 8443 with a self-signed certificate |

- The application started with `ENVIRONMENT=production`, so the start-up safety checks passed with the supplied configuration.
- The process runs as user `app`, not root.
- The application port 8000 is not published to the host; it is reachable only through the proxy.
- Memory at rest: app 109 MiB, database 49 MiB, proxy 18 MiB.

## 3. Database and migration result

| Check | Result |
|---|---|
| `alembic upgrade head` at container start | Applied, revision `89f8bff26819` |
| Tables in `public` | 17 (16 application tables + `alembic_version`) |
| `/health` database field | `ok` |
| `python scripts/seed.py` inside the container | 1 business, 4 offerings, 240 availability rows, 77 bookings, 386 agent events, 863 ms |
| Demo stay | Family Room, 2027-01-15 to 2027-01-18, AED 2,550 |

Only fictional demo data was used.

**Later the same day**, after the remaining L1SPEC features were added (website booking page, alternatives, appointment vertical, add website, Arabic content): the image was rebuilt, the containers restarted and reseeded. The seed now gives 2 businesses, 7 offerings, 1,200 availability rows, 77 bookings, 386 agent events (2.4 s). `pytest` passed locally with 107 tests.

**Full validation repeated on the rebuilt image: 50 checks, 0 failed, no traceback in the application log.** Every check in sections 2 to 5 passed again (containers healthy, non-root user, migration revision, Chromium render, health, HSTS, cookie flags, default passwords rejected, CSRF, MCP flow, dashboard figures 77 / AED 120,950 and commission 3,483 → 3,942, sign-in throttling, admin reset, application port not published). Additional checks for the new features, all passed:

| Check | Result |
|---|---|
| Owner sees the hotel and the clinic | Pass |
| MCP stay search without dates is refused | Pass |
| `index.ar.md`: Arabic text, `AED 850` unchanged, `Content-Language: ar` | Pass |
| Booking page for the hotel and the clinic; linked from the home page | Pass |
| Website booking created and counted under channel `website` | Pass |
| Sold-out search returns alternatives | Pass |
| Clinic MCP endpoint 404 while disabled; enabled; three services with free times | Pass |
| Clinic booking through MCP (`MSD-…`); the same time refused for a second customer | Pass |
| Clinic JSON-LD uses `makesOffer` | Pass |
| Add website: refused without session (401) and without CSRF token (403); created with both | Pass |
| Add offering; new site live; new offering bookable | Pass |
| Admin reset removes the added website and unpublishes the files | Pass |

The items under "Not executed" below are unchanged.

## 4. Frontend and backend health result

All requests went through `https://localhost:8443`.

| Check | Result |
|---|---|
| `GET /health` | Pass |
| `Strict-Transport-Security` header | Pass |
| Demo website `/sites/sandstone-boutique-hotel` | Pass (200) |
| Static file `/static/app.js` | Pass |
| Public snapshot API (4 offerings) | Pass |
| Default owner and admin passwords rejected | Pass (401) |
| Owner sign-in with the generated password | Pass |
| Session cookie `Secure`, `HttpOnly`, `SameSite=Lax` | Pass |
| Dashboard figures: 77 bookings, AED 120,950, commission AED 3,483 | Pass |
| Dashboard page renders | Pass |
| Owner cannot reset demo data | Pass (403) |
| State change without CSRF token | Pass (403) |
| Sign-in throttling: 10 failures, then 429 | Pass |
| Admin demo reset | Pass (849 ms), agent-ready files unpublished again |
| Chromium render inside the container (`render_page` on a public page) | Pass (text and screenshot returned) |

## 5. MCP endpoint configuration

- **URL pattern:** `{APP_URL}/mcp/{business-slug}`; on staging: `https://<staging-host>/mcp/sandstone-boutique-hotel`.
- **Transport:** Streamable HTTP, stateless, JSON responses. No sign-in.
- **Availability:** 404 until the owner enables AgentDesk for the business.

| Check | Result |
|---|---|
| `tools/list` and `llms.txt` before enabling | Pass (404, never 401) |
| Enable AgentDesk; endpoint URL uses the public HTTPS origin | Pass |
| `llms.txt`, `index.md`, `agent.json` public; JSON-LD on the website | Pass |
| `tools/list` returns `get_business_information`, `search_availability`, `create_booking`, `get_booking` | Pass |
| Legacy `initialize` (protocol `2025-06-18`) | Pass |
| `search_availability`: Family Room AED 2,550 | Pass |
| `create_booking` without customer confirmation | Pass (refused) |
| `create_booking` with confirmation | Pass (`SBH-…` code, status `confirmed`) |
| `get_booking` with the wrong contact | Pass (refused) |
| Dashboard after the booking: AI 11 bookings / AED 21,900, commission AED 3,942 (+459) | Pass |
| Malformed `Origin` header | Pass (403) |

## 6. Environment configuration

File `.env.docker` (git-ignored, values generated randomly, never printed or committed).

| Variable | Value used |
|---|---|
| `ENVIRONMENT` | `production` |
| `APP_URL` | `https://localhost:8443` |
| `DATABASE_URL` | `postgresql+psycopg://…@db:5432/agentdesk` (set in `docker-compose.yml`) |
| `SESSION_SECRET`, `POSTGRES_PASSWORD` | Generated |
| `DEMO_MODE` | `true` |
| `SEED_OWNER_PASSWORD`, `SEED_ADMIN_PASSWORD` | Generated |
| `AUDIT_ALLOW_PRIVATE_HOSTS` | Empty |
| `MCP_ALLOWED_ORIGINS` | `*` |
| `ENABLE_CANCEL_BOOKING_TOOL` | `false` |
| `OPENAI_API_KEY` | Not set |

On a real host these values go in the host's secret store; `.env.docker` is for the local rehearsal only.

## 7. Tests executed and their results

| Test | Where | Result |
|---|---|---|
| `pytest` (unit, API, MCP, audit, hardening, browser) | Local virtual environment, local PostgreSQL | **75 passed** in 60 s |
| Container validation script (sections 2–5) | Running containers through the HTTPS proxy | **All checks passed** |
| Chromium render | Inside the `app` container | Passed |

### Not executed

| Item | Reason |
|---|---|
| `pytest` inside the container | The image contains no test database; the suite ran locally only |
| AI readiness audit of the demo site (28 before, 92 after) in the container | In production mode the audit refuses private addresses, and `localhost` is private. The refusal itself was verified (`URL_NOT_ALLOWED`). Needs a public URL. |
| Real client address through the proxy | Locally every request shows the Docker gateway address `172.19.0.1`. "Two networks are not throttled together" can only be checked on a real host. |
| Claude custom connector | Needs a public HTTPS URL |
| Fallback chat with a real LLM | No `OPENAI_API_KEY` supplied |
| Load test | Not in scope of this step |
| Deployment to a hosting provider, managed database, backups, real TLS certificate | Requires owner approval and an account |

## 8. Remaining blockers

**For public HTTPS staging — no technical blocker. Required from the owner:**

1. Explicit approval to expose the application publicly.
2. A hosting account and a managed PostgreSQL 16+ database (see `DEPLOYMENT_GUIDE.md`, section 1).
3. After deploying: complete the "After deploying" and "Demonstration readiness" items in `DEPLOYMENT_CHECKLIST.md`, starting with the audit (28 → 92) and the Claude connector.

**Known limits on staging:**

- The repository is not under version control; hosts that deploy from Git need it pushed first, others need the image pushed to a registry.
- The image is large (3.38 GB); the first deploy will be slow.
- Tailwind, Alpine.js and Chart.js load from public CDNs.

**For production — NO-GO** until the items under "Not ready for production until" in `DEPLOYMENT_CHECKLIST.md` are done.
