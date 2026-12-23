# AgentDesk — Deployment Checklist (public HTTPS staging)

Tick every item. Details for each step are in `DEPLOYMENT_GUIDE.md`. Do not deploy with an item unticked.

Marks: `[x]` verified in the local Docker rehearsal on 2026-12-22 (results in `STAGING_VALIDATION.md`); `[ ]` not yet verified. Items marked "repeat on host" passed locally but depend on the hosting configuration and must be checked again after deploying.

## Before deploying

- [ ] Approval to expose the application publicly has been given by the project owner.
- [x] `pytest` passes (75 passed, local environment; not a clean checkout, the project is not under version control).
- [x] The Docker image builds: `docker build -t agentdesk-app .`
- [ ] The repository contains no `.env` file and no real credentials (`.env` and `.env.docker` exist locally and are git-ignored; confirm before the first push).

## Configuration

All items in this section: repeat on host with the host's own values.

- [x] `ENVIRONMENT=production`
- [x] `APP_URL` is the public `https://` address, no trailing slash (locally `https://localhost:8443`)
- [x] `DATABASE_URL` uses `postgresql+psycopg://` and points at the staging database (locally the compose database)
- [x] `SESSION_SECRET` is a new random value of at least 32 characters
- [x] `DEMO_MODE=true` (staging only) and both `SEED_OWNER_PASSWORD` and `SEED_ADMIN_PASSWORD` are new values of at least 12 characters
- [x] `AUDIT_ALLOW_PRIVATE_HOSTS` is empty
- [ ] `OPENAI_API_KEY` set if the fallback chat will be used
- [ ] Secrets are stored in the host's secret store, not in the image or the repository

## Database

- [ ] PostgreSQL 16+ in the same region as the container (locally `postgres:16` in compose)
- [ ] Connection limit is above 50 per application worker, or one worker is used
- [ ] Not using a transaction-mode pooler
- [ ] Automated backups enabled (required before any real data)

## Container

- [x] Start command uses `app.main:asgi`
- [ ] Start command includes `--proxy-headers --forwarded-allow-ips` and the container port is not reachable except through the platform's proxy (locally: flags present and port 8000 not published; the host's network must be checked)
- [x] Health check is `GET /health`
- [ ] At least 1 GB of memory (host setting; locally the app used 109 MiB at rest, more while Chromium runs)
- [x] Migrations applied (`alembic upgrade head` runs at start; revision `89f8bff26819`)

## After deploying

Items marked `[x]` passed locally through the HTTPS proxy; repeat all of them on the host.

- [x] `GET /health` returns `{"status":"ok","database":"ok"}`
- [x] Demo data seeded once (`python scripts/seed.py` or Demo admin → Reset)
- [x] `/sites/sandstone-boutique-hotel` returns 200 over HTTPS
- [x] Sign-in works for the owner and the admin with the new passwords
- [x] The default passwords `owner-demo-password` and `admin-demo-password` do **not** work
- [x] Session cookie is marked `Secure` and `HttpOnly`
- [x] Response headers include `Strict-Transport-Security`
- [ ] Audit runs and shows 28 before enabling AgentDesk (cannot run against `localhost` in production mode; needs the public URL)
- [ ] After "Enable AgentDesk": `llms.txt`, `index.md`, `agent.json` return 200 and the audit shows 92 (the three files: verified; the audit score: not verified, same reason)
- [x] `POST /mcp/sandstone-boutique-hotel` with `tools/list` returns four tools
- [x] Eleven wrong sign-in attempts for one email end with "Too many attempts"
- [ ] Two different networks are not throttled together (confirms the proxy header setting; cannot be checked locally)

## Demonstration readiness

- [ ] Claude custom connector added with "No sign-in" and lists the tools
- [ ] A booking made from Claude appears on the dashboard with AED 459 commission saved
- [ ] Fallback chat completes a booking (if it will be used as a backup)
- [ ] Demo reset run immediately before the demonstration

## Not ready for production until

- [ ] The MCP endpoint has abuse protection beyond rate limits
- [ ] User management exists so `DEMO_MODE` can be `false`
- [ ] Scripts are vendored and a Content-Security-Policy is set
- [ ] A load test has been run
- [ ] The repository is under version control with CI running the tests
