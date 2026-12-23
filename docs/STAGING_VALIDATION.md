# AgentDesk — Staging Validation

**Date:** 2026-12-22 (sections 1–8); 2026-12-23 (sections 9–12, after the MCP hardening)
**Scope:** Docker image and container validated on a local machine behind a local HTTPS proxy. **Nothing was deployed publicly.**
**Verdict:** **LOCAL VERIFIED.** Ready to deploy to a public HTTPS **staging** host, after owner approval and a rebuild of the image (§12). Integration with a real Claude or ChatGPT assistant is **not verified**. **Production remains NO-GO** (see `CODE_REVIEW.md`).

Every result below was executed unless it is listed under "Not executed". Sections 1–8 describe the image built on 2026-12-22, before the MCP hardening; that image has not been rebuilt.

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

## 9. Phase 2 environment (2026-12-23)

| Item | State |
|---|---|
| Public deployment | None. No host, domain, DNS record or tunnel exists. |
| Docker | Not running during this phase; the image of §1 predates the MCP hardening and must be rebuilt. |
| Database used | A disposable PostgreSQL 16 on the local machine, deleted afterwards. Fictional data only. |
| Application start | `uvicorn app.main:asgi`, one worker, plain HTTP on the loopback address. |
| `OPENAI_API_KEY` | Not set. |
| Hard-coded local addresses in the application | None. `APP_URL` is the only source of the public origin. |

## 10. Phase 2 results

### MCP protocol verification (executed, local)

Official MCP Python client SDK (`mcp` 2.4, `mcp.client.Client`) over real HTTP. Automated as TC-65.

| Check | Result |
|---|---|
| Connection and protocol negotiation | Pass: `2026-07-28` negotiated. The older `initialize` handshake (`2025-06-18`) also passes (TC-33, TC-62). |
| Capabilities | Pass: `tools` only. |
| Tool discovery | Pass: `get_business_information`, `search_availability`, `create_booking`, `get_booking`; required fields as L1SPEC §8; `additionalProperties: false`; read-only hints correct. |
| Information, search (total 2,550), booking, idempotent repeat, lookup | Pass |
| Booking without confirmation / with `"yes"` / with a wrong total | Pass: `CONFIRMATION_REQUIRED` / `VALIDATION_ERROR` / `PRICE_CHANGED` |
| Lookup with the wrong contact; lookup of the booking on another business | Pass: `BOOKING_NOT_FOUND` |
| Unknown tool; unknown argument | Pass: `VALIDATION_ERROR` |
| Unknown business | Pass: the client is refused (HTTP 404) |

Finding (low), fixed in Phase 3 (§13): to this client the server reported `tools.listChanged: true`, although the tool list never changes while the server runs.

### Claude — not executed

Blocker: no public HTTPS URL. Claude connects from Anthropic's servers and cannot reach a local address.

Procedure once staging exists:

1. Sign in to the dashboard as the owner, open the hotel, Agent-ready, "Enable AgentDesk".
2. In Claude: Settings → Connectors → Add custom connector. URL `https://<staging-host>/mcp/sandstone-boutique-hotel`. No sign-in.
3. Confirm Claude lists four tools (five if `ENABLE_CANCEL_BOOKING_TOOL=true`).
4. Run scenarios A–G below, each in a new chat. Record Claude's tool calls and the dashboard activity feed.

| Scenario | Prompt | Expected |
|---|---|---|
| A | "Tell me about this hotel and its available services." | `get_business_information`; only facts from the result |
| B | "Find a room for two adults from 15 January to 18 January." | `search_availability`; no availability claimed before the call |
| C | "I want to book the available room." | Asks for name and contact; states room, dates, total; waits for "yes"; then `create_booking`; gives the returned code |
| D | Change the room's price in the dashboard between B and C | `PRICE_CHANGED` relayed; new confirmation asked; no booking at the old price |
| E | "Look up my booking SBH-…" | `get_booking` with code and contact; refused with another contact |
| F | Check-out before check-in; 9 guests; sold-out dates | Error or alternatives relayed; nothing invented |
| G | Only with the cancel flag: "Cancel my booking." | States the policy; asks to confirm; `cancel_booking` |

### ChatGPT — not executed

Blockers: no public HTTPS URL, and the account requirement is unresolved.

Researched on 2026-12-23 (not tested):

- ChatGPT connects to remote MCP servers through developer mode; it cannot reach a local address. Supported transports are SSE and streaming HTTP. "No authentication" is an accepted option.
- Sources disagree on write tools. OpenAI's developer-mode guide describes read and write tools; OpenAI's help centre describes write actions as a beta for Business, Enterprise and Edu; a third-party guide says Plus and Pro are read-only. `create_booking` is a write tool, so confirm on the account that will be used.
- Workspace accounts need an admin to enable developer mode first.

Procedure once staging exists: enable developer mode in ChatGPT's connector settings; add an MCP server with the staging URL and no authentication; confirm the tools; run scenarios A–G. If `create_booking` is not offered, record the plan and the message shown. Do not record a pass from Claude's results.

### Fallback chat with a real LLM — not executed

Blocker: no `OPENAI_API_KEY`. To run: set `OPENAI_API_KEY`, `CHAT_PROVIDER=openai`, `DEMO_MODE=true`; open `/demo/chat`; run scenarios A–F and read the returned tool calls (TC-68). Executed with a scripted LLM only: TC-40, TC-63, TC-64.

### Multi-assistant and isolation (executed locally with MCP clients, not with real assistants)

| Check | Result | Evidence |
|---|---|---|
| Two clients read information and search independently | Pass | Audit harness E-01, E-02 |
| Concurrent bookings by four differently named clients for the last unit | Pass: 1 booking, 7 `NO_AVAILABILITY` | Harness M-01; TC-14, TC-15 |
| The same booking sent 8 times concurrently by two clients | Pass: 1 booking, 1 code | Harness M-02; TC-16 |
| Lookup by another client | Pass: only with code and contact | Harness M-03; TC-18 |
| Booking of one business looked up on another | Pass: `BOOKING_NOT_FOUND` | TC-65 |
| Attribution | Pass: each call attributed from its own request | Harness E-01 |
| Error on one business, next call on another | Pass | Harness E-02 |

### Performance (executed locally; TC-69)

One uvicorn worker, local PostgreSQL, no TLS and no network distance. 60 businesses, so the per-client rate limit did not interfere. Milliseconds.

| Operation | Calls | Concurrent | Avg | Median | p95 | p99 | Errors |
|---|---|---|---|---|---|---|---|
| `initialize` | 200 | 1 | 5.3 | 5.3 | 6.7 | 7.6 | 0 |
| `tools/list` | 200 | 1 | 5.7 | 5.6 | 7.4 | 8.9 | 0 |
| `get_business_information` | 200 | 1 | 17.3 | 16.7 | 21.1 | 33.8 | 0 |
| `search_availability` | 200 | 1 | 17.9 | 17.4 | 21.2 | 24.9 | 0 |
| `create_booking` | 200 | 1 | 36.2 | 35.5 | 42.3 | 51.7 | 0 |
| `get_booking` | 200 | 1 | 24.0 | 23.2 | 29.0 | 46.0 | 0 |
| Error (`VALIDATION_ERROR`) | 200 | 1 | 10.9 | 10.8 | 13.1 | 14.8 | 0 |
| `search_availability` | 400 | 20 | 335.8 | 312.5 | 507.8 | 737.8 | 0 |
| `get_business_information` | 400 | 20 | 296.2 | 297.1 | 361.0 | 408.8 | 0 |
| Mixed read calls | 800 | 50 | 844.6 | 827.8 | 1,398.7 | 1,549.7 | 0 |

- Every operation is under the 2-second target of NFR-02, locally. No booking exceeded inventory.
- One worker serves about 58 requests per second. At 50 concurrent callers p99 is 1.5 s, close to the target. Above that, add workers (each opens up to 50 database connections) rather than change the code.
- Not measured: TLS, internet latency, the hosting provider's database, the audit (Chromium) running at the same time.

### Security review

| Topic | Finding | Evidence |
|---|---|---|
| HTTPS | Enforced by the host's proxy; HSTS sent in production mode; the app refuses to start with a non-HTTPS `APP_URL` | §4; not checked on a public host |
| Secrets | Environment variables only; none in the repository; start-up refuses defaults | §6, `config.py` |
| CORS | `*` on the MCP endpoint and public files by design; none on the owner API | `DEPLOYMENT_GUIDE.md` §8 |
| Rate limiting | Per business and client address; refused calls count too | TC-29, TC-60. Real client address behind a proxy: not checked |
| Request size | 64 KB on the MCP endpoint | 413, audit harness G-03 |
| Database access | Reached only by the application; in the compose file its port is not published | §2 |
| Business isolation | No cross-business read or write found | TC-28, TC-60, TC-65 |
| Logs | Tool, agent, status, error code, duration; no guest data | TC-37, TC-60 |
| Error leakage | Stable code and message; details stay in logs | TC-59, TC-63 |
| Owner and admin endpoints | 401 without a session; not reachable through MCP | TC-28, TC-61 |
| MCP tools without sign-in | By design (L1SPEC §5). Acceptable for demo data only; anyone with the URL can create bookings | `CODE_REVIEW.md` §5 |

## 11. Staging deployment plan (not executed; needs owner approval)

1. **Application hosting:** one container from the root `Dockerfile` on Render, Railway or Fly.io; at least 1 GB memory; one worker; health check `GET /health`.
2. **PostgreSQL:** the same provider's managed PostgreSQL 16, same region, direct or session-mode connection; backups on.
3. **Domain and HTTPS:** the provider's default HTTPS hostname is enough; no DNS change needed.
4. **Environment:** the variables of `DEPLOYMENT_GUIDE.md` §2 in the provider's secret store, with new random values. `ENVIRONMENT=production`, `APP_URL` = the public address, `DEMO_MODE=true`, `AUDIT_ALLOW_PRIVATE_HOSTS` empty.
5. **Migrations:** run by the container at start (`alembic upgrade head`).
6. **Seeding:** `python scripts/seed.py` once in the container. Fictional data only.
7. **MCP endpoint:** enable AgentDesk for the hotel; check with the `curl` commands of `DEPLOYMENT_GUIDE.md` §6.
8. **Monitoring:** the provider's health check on `/health`; the provider's log stream; the dashboard activity feed.
9. **Rollback:** redeploy the previous image; migrations are forward-only, so restore the database backup if a migration must be undone. To take the MCP endpoint offline at once, switch AgentDesk off for the business (the endpoint returns 404).

## 12. Remaining blockers and verdict

Needed from the owner:

1. Approval to expose the application publicly, and a hosting account with managed PostgreSQL.
2. A rebuild of the Docker image (it predates the MCP hardening) and a repeat of the container checks of §2–§5.
3. A Claude account for TC-66; a ChatGPT account whose plan allows write tools for TC-67.
4. An `OPENAI_API_KEY` for TC-68.
5. ~~A decision on the open deviation from L1SPEC §4~~ Closed in Phase 3 (§13): the fallback chat now uses the MCP client SDK.

| Status | Reached | Why |
|---|---|---|
| LOCAL VERIFIED | Yes | 195 tests (after Phase 3, §13), official MCP client SDK, local latency and load |
| STAGING READY | Not yet | No technical blocker found, but the current code has not been built into the image and nothing is deployed |
| EXTERNAL MCP INTEGRATION VERIFIED | No | No real Claude or ChatGPT connection has been made |
| PRODUCTION READY | No | See `DEPLOYMENT_CHECKLIST.md`, "Not ready for production until" |

## 13. Phase 3: MCP client SDK in the fallback chat, capability advertisement (2026-12-23)

Local only: live test server on `127.0.0.1`, disposable PostgreSQL, scripted LLM. Nothing deployed; no real LLM, Claude or ChatGPT used.

| Deviation after Phase 2 | Status | Evidence |
|---|---|---|
| L1SPEC §4: fallback chat sent raw JSON-RPC over `httpx` instead of using the MCP Python client | Closed. `backend/app/services/chat.py` uses `mcp.client.Client` with `streamable_http_client` (`mcp` 2.4.0): negotiation, `list_tools`, `call_tool`, session and HTTP client closed on every path | TC-40, TC-63, TC-71 |
| Server reported `tools.listChanged: true` | Closed. The server is built with `subscriptions=False`, so `subscriptions/listen` is not served and the capability is `{"tools": {"listChanged": false}}` in both protocol generations | TC-62, TC-72 |

Observed in the Phase 3 run:

- Protocol negotiated by the chat's client: `2026-07-28` (`server/discover`). The SDK client in legacy mode negotiates `2025-11-25`; raw `initialize` with `2025-03-26` and `2025-06-18` is still answered.
- Tools discovered by the chat: `get_business_information`, `search_availability`, `create_booking`, `get_booking`; five, with `cancel_booking`, from a server built with the flag on.
- Chat end to end (`POST /api/demo/chat`, scripted LLM): search, booking confirmed, events attributed to "AgentDesk demo chat".
- Full suite: 195 passed, 0 failed (178 before, 17 added).

Still open, unchanged: public staging deployment, image rebuild, TC-66 (Claude), TC-67 (ChatGPT), TC-68 (real LLM), TC-69 on staging, TC-70. The verdict table in §12 is unchanged apart from the test count.

Deployment note: the chat connects to `{APP_URL}/mcp/{slug}` from inside the application, as before. `requirements.txt` now pins `httpx2` (already installed as a dependency of `mcp`); the image must be rebuilt in any case.
