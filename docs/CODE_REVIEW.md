# AgentDesk — Code Review

**Date:** 22 December 2026
**Scope:** backend (`backend/app`), MCP server (`backend/mcp`), frontend templates, migration, tests, configuration.
**Method:** (1) author self-review; (2) an independent read-only review by a separate reviewer with no knowledge of the author's reasoning (Superpowers `requesting-code-review` workflow; the repository is not under git, so files were reviewed directly rather than a diff); (3) every fix covered by a test; (4) user journeys run in a real browser.

**Verdict:** **GO for a public HTTPS staging deployment with demo data only**, on the conditions in §6. **NO-GO for production use with real customers or guests.**

## 1. Summary

| | Count |
|---|---|
| Critical issues | 0 |
| Important issues found | 11 |
| Important issues fixed | 11 |
| Minor issues fixed | 9 |
| Minor issues accepted (documented) | 8 |
| Tests before review | 62 passed |
| Tests after review | **75 passed, 0 failed** |

## 2. What was checked and found sound

Confirmed by the independent reviewer against the code, and by tests where noted.

- **Tenant isolation.** Every owner route passes through `require_business`; queries for offerings, bookings, audits and screenshots are scoped by the business. No cross-tenant path found. Tests: owner routes return 401 without a session and 404 for another account's business; owner cancel of another business's booking returns 404.
- **Booking transaction.** Idempotency gate, ordered `FOR UPDATE` row locks, re-pricing and rollback are correct; no oversell or double-book path found. Tests: 20 concurrent bookings for 1 unit and for 3 units (5 repetitions each), identical requests in sequence and in parallel, price and availability changed since search.
- **Migration.** `alembic check` reports no difference from the models. All CHECK constraints, the three partial unique indexes and the deferrable foreign key are present.
- **SSRF pinning.** The HTTP client connects to the validated IP and uses the real host name for TLS; executed against live `https://example.com`. Alternate IP encodings, IPv4-mapped IPv6 and redirects are re-validated.
- **MCP gateway.** Internal `x-agentdesk-*` headers sent by a caller are stripped (test). Unknown or unpublished business returns 404, never 401 (test).
- **Injection.** No SQL built from user input. Jinja autoescaping is on. JSON-LD is embedded with `<` escaped.
- **Secrets.** No credentials in the repository; no `.env` file exists; `.gitignore` excludes `.env`.
- **Money.** Integer minor units throughout; commission arithmetic is correct (test).

## 3. Issues found and fixed

Severity: **Important** = fix before any public exposure. All are fixed and tested.

| # | Severity | Issue | Where | Fix | Test |
|---|---|---|---|---|---|
| 1 | Important | **Reflected XSS.** `audit_id` from the URL was placed inside inline JavaScript on the audit result page. A crafted link opened by a signed-in owner or admin could run script, read the CSRF token and act as that user. | `web/pages.py` `audit_result` | Parameter typed as `uuid.UUID`; anything else is rejected with 400. | `test_audit_result_page_rejects_a_non_uuid_id` |
| 2 | Important | **SSRF through the browser render.** Chromium resolved DNS itself and followed redirects without the address check, so an audited site could redirect the browser to an internal address and expose the response in the screenshot. | `services/render.py` | The browser no longer opens sockets: every request is fetched by the guarded client and returned with `route.fulfill()`. WebSockets are closed; non-GET, media and fonts are aborted; 80 requests per render. | `test_redirect_to_a_private_address_is_refused`; audit still scores 28 / 92 in `test_tc42_primary_demo_flow` |
| 3 | Important | **Insecure defaults.** Default session secret, default seed passwords and `DEMO_MODE=true` would work unchanged in production. The `.env.example` placeholders also passed a length check. | `config.py`, `main.py` | `DEMO_MODE` defaults to false. With `ENVIRONMENT=production` or an `https` `APP_URL` the app refuses to start on default or `CHANGE_ME` secrets, a non-HTTPS `APP_URL`, or a non-empty `AUDIT_ALLOW_PRIVATE_HOSTS`. | `test_production_settings_reject_insecure_defaults`, `test_placeholder_secrets_from_env_example_are_rejected`; refusal also executed by hand |
| 4 | Important | **No login throttling.** Passwords could be guessed without limit. | `web/pages.py` `login` | 10 failed attempts per client address and email per 15 minutes, then 429. Only failures count, so nobody can lock out another user's address. | `test_login_is_throttled_after_repeated_failures` |
| 5 | Important | **Rate limits could be bypassed.** The client key was taken from the `X-Forwarded-For` header, which any caller can set. | `api/routes.py`, `mcp/.../server.py` | The header is no longer read by the application. The server is started with `--proxy-headers` so the address comes from the trusted proxy. | `test_forwarded_header_cannot_be_used_to_dodge_the_rate_limit` |
| 6 | Important | **Connection-pool exhaustion.** Public routes held one pooled connection while services opened a second; about 30 concurrent anonymous requests could deadlock the pool. | `api/deps.py`, `db.py`, `services/booking.py` | `public_business` loads the business in its own short session; the failed-lookup counter is written after the session closes; pool raised to 20 + 30 with a 10-second timeout. | Covered indirectly by the suite; not load-tested (see §5) |
| 7 | Important | **Anonymous bookings could exhaust inventory with no remedy.** No owner cancel existed. | `services/booking.py`, `api/routes.py`, bookings page | Owner cancel endpoint and button that release inventory; 200 bookings per business per day cap. | `test_owner_can_cancel_a_booking_and_inventory_is_released` |
| 8 | Important | **MCP internal errors were not logged.** | `mcp/.../tools.py` | `log.exception` added; 5xx responses now log their `request_id`. | Code inspection |
| 9 | Important | **MCP Origin header was not validated** (the protocol requires it). | `mcp/.../server.py` | A present Origin must be well formed and match `MCP_ALLOWED_ORIGINS`; otherwise 403. | `test_mcp_rejects_malformed_origin_and_accepts_valid_or_absent` |
| 10 | Important | **Fallback chat could spend the LLM key without limit.** | `api/routes.py`, `schemas.py` | 30 messages per user per minute; 40 messages per request; business slug validated. | Code inspection |
| 11 | Important | **Two dashboard JavaScript errors** found in the browser: Chart.js broke inside Alpine's reactive state; duplicate list keys broke the activity feed on each poll. | `frontend/templates/dashboard/overview.html` | Chart kept outside reactive state; unique keys. | `test_journeys` asserts no page errors |

Minor issues fixed: guest data hidden from SQL error logs (`hide_parameters`); `null` for required fields and `Infinity` amounts now return 400 instead of 500; amounts capped below the integer column limit; a 0-hour cancellation policy is honoured; UTC offset correct for half-hour zones; audit fetch has a 20-second overall deadline; crawler-visit logging capped; rate-limit counters cleaned up; HSTS sent in production.

## 4. Tests executed

All run on 22 December 2026 against PostgreSQL 16 (local test database) with Python 3.11. Command: `pytest` in `backend/`.

| Suite | Tests | Result |
|---|---|---|
| Domain (`test_domain.py`) | 11 | Passed |
| Booking engine incl. concurrency (`test_booking.py`) | 13 | Passed |
| Seed, analytics, snapshot (`test_seed_analytics.py`) | 4 | Passed |
| REST API and MCP (`test_api_mcp.py`) | 17 | Passed |
| Audit unit tests and live demo flow (`test_audit.py`) | 17 | Passed |
| Hardening and review fixes (`test_hardening.py`) | 12 | Passed |
| Browser journeys (`test_browser.py`) | 1 | Passed |
| **Total** | **75** | **75 passed** |

**Browser journeys executed in Chromium against a live server** (`test_browser.py`): wrong password shows an error; correct sign-in reaches the dashboard and shows the seeded figures; changing a room rate saves and appears on the public website; an invalid profile change shows the server's message; "Enable AgentDesk" publishes `llms.txt`; the preview tab shows the file; the follow-up audit result page shows 92 and the per-check detail; settings save and change the commission figure; the bookings filter works; an owner is refused the demo reset; sign-out closes the dashboard; an admin can reset and the reset unpublishes the files. No JavaScript errors.

**Also executed by hand:** start-up refusal with unsafe production settings; start-up with valid ones; `alembic check`; guarded fetch of live HTTPS sites.

**Not executed** (stated so nothing is assumed):

- The Docker image was not built: the Docker daemon was not running on the review machine.
- No connection from Claude or ChatGPT: that needs a public URL.
- The fallback chat with a real LLM: no API key was available. It is tested with a scripted model.
- No load test of the connection pool or the rate limiter.
- The owner "Cancel" button, the audit page's URL field and the fallback chat page were not clicked in a browser; their API endpoints are tested.

## 5. Remaining risks

| Risk | Severity | Position |
|---|---|---|
| The MCP endpoint is unauthenticated: anyone with the URL can create bookings. | By design (L1SPEC §5) | Acceptable for demo data. Bounded by rate limits, the daily cap and owner cancel. Not acceptable for real inventory. |
| Rate limits key on the client address. AI assistants share addresses, so one abusive user of an assistant can consume the shared allowance. | Medium | Documented in L1SPEC §8.7. Needs agent identity to solve. |
| Rate limiting is only correct if the proxy configuration is right. | Medium | Deployment checklist item. With a wrong setting all callers share one key. |
| No Content-Security-Policy, and Tailwind, Alpine.js and Chart.js load from public CDNs without integrity hashes. | Medium | A compromised CDN could run script in the dashboard. Vendor the files and add a CSP before production. The Tailwind CDN build is also not meant for production use. |
| Sessions are signed cookies valid for 7 days; there is no server-side revocation. | Low | Rotating `SESSION_SECRET` signs everyone out. |
| Users can only be created by the seed, so staging must run with `DEMO_MODE=true`, which also enables the admin-only reset that wipes all business data. | Medium | Acceptable for demo data. A real deployment needs user management first. |
| No database backups are configured by the application. | High for real data | Demo data is reproducible with the seed. Enable provider backups before storing real data. |
| DNS for a sub-request could in theory change between check and fetch. | Low | Closed by pinning: every fetch, including the browser's, connects to the address that was checked. |
| `idempotency_keys` rows are never purged. | Low | Rows are tiny; add a periodic delete later. |
| Not load-tested. | Medium | Fine for a demo; test before real traffic. |
| The repository is not under version control and has no CI. | Medium | Initialise git and run `pytest` in CI before team development continues. |
| Python 3.11 is used; L1SPEC originally named 3.12. | Low | Documented in L1SPEC. |

## 6. Recommendation

**GO — public HTTPS staging, demo data only**, provided that:

1. Every item in `DEPLOYMENT_CHECKLIST.md` is ticked, in particular `ENVIRONMENT=production`, real secrets, and the proxy-header setting.
2. The Docker image is built and `pytest` passes in the deployment pipeline or on a clean machine, since the image has not been built yet.
3. The Claude connector is tested on the staging URL before any demonstration.

**NO-GO — production with real businesses or real guests** until: the MCP endpoint has an abuse answer beyond rate limits; user management exists so `DEMO_MODE` can be off; backups are enabled; a CSP is in place with vendored scripts; and a load test has been run.
