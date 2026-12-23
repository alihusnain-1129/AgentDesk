# AgentDesk — L1 Specification

**Version:** 2.2 · **Date:** 23 December 2026 · **Status:** In Progress
**Purpose:** Define how AgentDesk is built: architecture, data model, API, MCP tools, algorithms and tests.
**Source of truth:** `L0_SPEC.md` v0.1. 
**Technical stack:** Python 3.11+, FastAPI, official MCP Python SDK v2, Pydantic v2, SQLAlchemy 2, PostgreSQL, Jinja2 + Alpine.js + Tailwind CSS, pytest.


---

## 1. Product Overview and Business Model

**Purpose:** AgentDesk is an MCP-based platform that makes business websites readable and bookable by AI agents (ChatGPT, Claude and others) without rebuilding the website.

**Two components**

| Component | Role |
|---|---|
| **MCP server** (core backend) | Lets an AI agent discover a business, read offerings, prices and policies, check live availability, create a booking after the user confirms, and retrieve it. Every call is tracked. |
| **Dashboard** (SaaS management interface) | Lets a customer manage websites and businesses, run readiness audits, compare the human view with the AI view, see the agent-ready version, and monitor crawler visits, tool calls, bookings and revenue. |

**Customers.** A paying customer is an **account**. An account may be a single business (hotel, clinic) or an organization that manages many websites for clients (SEO, marketing or web agency). The model supports both from day one; agency management screens, subscriptions and billing are future scope (L0: Won't, MVP).

**First vertical:** hotels (`date_range` bookings). The model also fits `time_slot` verticals such as clinics and salons (G5).

---

## 2. MVP Scope and Future Scope

| Area | MVP (one week) | Priority |
|---|---|---|
| Business data: profile, offerings, rates, availability, policies | One source of truth per business | Must |
| Demo hotel website powered by the same data | Yes | Must |
| Agent-ready version: markdown, schema.org JSON-LD, `llms.txt` | Yes | Must |
| MCP server: business info, availability search, create booking, get booking | Yes | Must |
| Tracking: known AI crawler visits, every tool call, bookings by channel | Yes | Must |
| Audit: 8 checks, score, before/after | Yes, for the business's own site | Must |
| Dashboard: bookings by channel, AI revenue, commission saved, activity, readiness | Yes | Must |
| Demo reset in one action | Yes | Must |
| Fallback chat client using the same MCP tools (NFR-01) | Yes | Must |
| Multi-account, multi-website, multi-business data model | Model only; demo uses one account | Must (model) |
| Arabic agent-ready content; audit of any public URL; settings page; website booking; nearest alternatives; adding a website | Built | Should |
| Cancel booking via agent (behind a flag); second vertical demo (dental clinic, `time_slot`) | Built | Could |

**Future scope (designed for, not built):** agency accounts and member invitations, client-level reporting across websites, subscription plans and billing, real PMS/booking-engine integrations, payments, email/SMS, attaching to a customer's externally hosted website.

**Out of scope:** everything in L0 §5 "Out of scope" and §3 "Non-goals".

---

## 3. User Roles and Permissions

| Role | Who | Can do | MVP |
|---|---|---|---|
| `admin` (platform) | AgentDesk team (P7) | Everything, all accounts; demo reset | Yes (seeded) |
| `owner` (account member) | Business owner or agency lead (P1, P6) | Manage all websites and businesses of the account; settings | Yes (seeded) |
| `member` (account member) | Agency staff | As owner, without account settings | Model only |
| AI agent (P3) | MCP client | Public tools of one business; booking lookup with code + contact | Yes, no login |
| AI crawler (P4), visitor (P5) | Anyone | Read public website and agent-ready files; visitor may book (Should) | Yes, no login |

**Authorization rule.** A user may access a business only if the business's `account_id` is one of the user's memberships, or the user is `admin`. One dependency, `require_business(slug)`, enforces this on every dashboard and owner API route. Sign-up, invitations and role management screens are future scope; accounts are seeded.

---

## 4. Technology Stack and Justification

| Concern | Choice | Why | Rejected |
|---|---|---|---|
| Language | Python 3.11+ | Team preference; one language for API, MCP, audit and tests | — |
| Web framework | FastAPI | Async, Pydantic-native, mounts the MCP ASGI app in the same process | Django (heavier; MCP mounting less direct), Flask (no async/typing) |
| MCP | Official MCP Python SDK v2 (`mcp`, its `MCPServer` class, formerly `FastMCP`), Streamable HTTP, stateless, JSON responses | Official, maintained with the spec; decorators generate schemas from type hints/Pydantic | Standalone `fastmcp` package (extra dependency, no needed feature) |
| Validation | Pydantic v2 | Shared models for REST and MCP | — |
| Database | PostgreSQL 16+ | Transactions, row locks, `CHECK`, partial unique indexes: the booking guarantees rely on them | SQLite (weak locking) |
| ORM / migrations | SQLAlchemy 2 (synchronous sessions, `psycopg` 3) + Alembic | Standard, explicit transactions, `with_for_update()` | Raw SQL only; Tortoise |
| Frontend | Jinja2 templates + Alpine.js + Tailwind CSS (CDN) | Server-rendered from the same Python services; no build pipeline or second codebase; pages call the REST API with `fetch` and poll for live updates | React + TypeScript: a second stack and API surface with no MVP benefit |
| Charts | Chart.js (CDN) | Small, fed by JSON endpoints | — |
| Auth | Session cookie (Starlette `SessionMiddleware`), Argon2 password hashes (`argon2-cffi`), CSRF token on forms | Simplest workable (L0 §14 Q10); seeded users only | OAuth/SSO, JWT |
| Multi-tenancy | `account_id` on tenant tables + one guard dependency + scoped queries | Simple, testable | Schema-per-tenant |
| Background tasks | FastAPI `BackgroundTasks` (audit run only) | One bounded job under a minute | Celery, Redis queue |
| Caching | None | Guarantees parity and live prices (BR-01, BR-04) | Redis |
| Rate limiting | Fixed-window counters in PostgreSQL | Correct across workers, no new service | In-memory (per worker), Redis |
| Real-time dashboard | Browser polling of the REST API every 3 s | Meets NFR-02 (~5 s) with nothing to break on stage | WebSockets, SSE |
| Audit rendering | Playwright for Python (Chromium) | Works reliably in a container | Serverless Chromium |
| HTML / robots parsing | `selectolax` or BeautifulSoup; `protego` (robots.txt); `httpx` | Mature | — |
| Fallback chat | LLM API with native tool calling; tools loaded through the MCP Python client from our own endpoint (implemented with the SDK's `mcp.client.Client`, verified by TC-71). Provider set by `CHAT_PROVIDER` (default OpenAI; `openai` is the only provider implemented, any other value makes the chat answer `TEMPORARILY_UNAVAILABLE`) | Exercises the real endpoint; no agent framework needed for one model and four tools | LangChain / LangGraph: no multi-step orchestration to justify them |
| Testing | pytest, pytest-asyncio, httpx `AsyncClient`, Playwright (e2e), real PostgreSQL | Concurrency and constraints cannot be shown with mocks | SQLite in tests |
| Deployment | One Docker image on a container host with HTTPS (Render, Railway or Fly.io) + managed PostgreSQL in the same region | Long-lived process suits Playwright and the MCP app; public HTTPS (NFR-05) | Serverless (Chromium and ASGI lifespans are awkward) |
| Monitoring | Structured JSON logs (`structlog`), `agent_events` table, `GET /health` | NFR-07 | APM suite |

No LLM is used in pricing, availability, booking or audit scoring. The only LLM call is the fallback chat.

---

## 5. System Architecture

```mermaid
flowchart LR
    owner["Customer user<br/>browser"] --> dash["Dashboard<br/>Jinja2 + Alpine.js"]
    visitor["Website visitor"] --> site["Demo website<br/>/sites/slug"]
    crawler["AI crawler"] --> site
    crawler --> files["Agent-ready files<br/>llms.txt, index.md, agent.json"]
    agent["AI agent<br/>Claude, ChatGPT"] --> mcp["MCP server<br/>/mcp/slug"]

    subgraph app["One FastAPI process"]
        dash
        site
        files
        mcp
        api["REST API /api"]
        svc["Services<br/>snapshot, booking engine, audit,<br/>analytics, events, seed"]
    end

    dash --> svc
    api --> svc
    site --> svc
    files --> svc
    mcp --> svc
    svc --> db[("PostgreSQL")]
    svc -- "audit fetch + render" --> web["Audited website"]
```

**Layers** (imports point downward only)

| Layer | Package | Rule |
|---|---|---|
| Adapters | `app/web` (pages), `app/api` (REST), `backend/mcp/agentdesk_mcp` (MCP gateway and tools) | Authenticate, validate, call one service, format. No business rules. |
| Services | `app/services` | Use cases; own transactions; no FastAPI imports |
| Domain | `app/domain` | Pure functions: pricing, stay rules, money, codes, fingerprints, audit checks |
| Data | `app/db` | SQLAlchemy models, session |

**How the two components share data.** The MCP server and the dashboard run in one process and call the same services over the same database. There is no network hop and no second copy of any fact.

**Request flows**

| Flow | Steps |
|---|---|
| Agent tool call | `POST /mcp/{slug}` → resolve published business (404 if unknown or not enabled) → rate limit → tool → snapshot or booking engine → result (text + structured) → one `agent_events` row |
| Public page / file | `GET /sites/{slug}[/file]` → build snapshot → render (same output for every caller) → after response, log a visit if the user agent is a known AI crawler |
| Dashboard action | Session check → `require_business` → CSRF check → service → JSON response rendered by the page |
| Audit | `POST` creates audit (`queued`) → background task fetches, renders, scores → page polls until `completed` |

**MCP endpoint structure (GEN-05, L0 §14 Q2).** `https://{host}/mcp/{slug}`: one address per business, path-based (no wildcard DNS needed). Stateless Streamable HTTP with JSON responses. No authentication in the MVP: the tools do what a public booking form does; protection is rate limiting, validation and verified lookups. The endpoint never returns HTTP 401 (Claude would start a sign-in flow).

Implementation (verified against `mcp` 2.4): one `MCPServer` app (`stateless_http=True`, `json_response=True`) serves every business. An ASGI gateway in `backend/mcp/agentdesk_mcp/server.py` matches `/mcp/{slug}`, returns 404 for an unknown or unpublished business, and passes the business to the tools in request headers. Both the stateless protocol revision `2026-07-28` and older `initialize`-based clients are served on the same URL. Because one server serves all businesses, tool descriptions are worded generically ("this business", "the offering") instead of naming the business. The server class `AgentDeskServer` (a subclass of the SDK's `MCPServer`, in `tools.py`) checks every call before a tool runs (§8) and is built by `build_server()`. The server advertises the `tools` capability only, with `listChanged: false`: the tool list is fixed when the server is built, so `subscriptions/listen` is not served (`subscriptions=False`). It has no prompts and no resources, so `prompts/*`, `resources/*` and `subscriptions/listen` answer JSON-RPC `-32601` (method not found). The fallback chat (`backend/app/services/chat.py`) is itself an MCP client of this endpoint: for each chat request it opens one session with the SDK's `Client` over Streamable HTTP, negotiates the protocol, lists the tools, calls them, and closes the session; it never calls the booking services directly. AgentDesk contains no internal agents and no agent-to-agent communication: external assistants are MCP clients of this one server. Still to verify on the team's own account: Claude connecting as a custom connector with "No sign-in".

**Security boundaries.** Public: website, agent-ready files, MCP tools, `/health`. Session-protected: dashboard and owner API. Admin-only: demo reset. Outbound: only the audit fetcher, behind an SSRF guard (§14).

**Synchronous vs asynchronous.** Everything is synchronous except the audit run (background task) and crawler-visit logging (after the response).

---

## 6. Database Schema

**Status: Proposed.** Conventions: UUID primary keys; `timestamptz` in UTC; stay dates are `date` in the business time zone (BR-12); money is integer minor units; rates are basis points; every tenant table carries `account_id` and, where relevant, `business_id`.

```mermaid
erDiagram
    accounts ||--o{ account_members : has
    users ||--o{ account_members : joins
    accounts ||--o{ websites : owns
    websites ||--o{ businesses : presents
    businesses ||--o{ business_policies : states
    businesses ||--o{ offerings : sells
    offerings ||--o{ rates : "priced by"
    offerings ||--o{ availability : "inventory"
    businesses ||--o{ guests : records
    guests ||--o{ bookings : makes
    offerings ||--o{ bookings : "booked as"
    bookings ||--o| idempotency_keys : "guarded by"
    businesses ||--o{ agent_events : logs
    websites ||--o{ audits : audited
    audits ||--o{ audit_results : contains
```

| Table | Purpose | Key columns and constraints |
|---|---|---|
| `accounts` | A customer | `name`; `type` (`business`, `agency`); `plan` text default `'free'` (reserved for subscriptions, unused in MVP) |
| `users` | A login | `email` unique; `password_hash`; `is_admin` bool |
| `account_members` | User ↔ account | `account_id`, `user_id`, `role` (`owner`, `member`); unique (`account_id`, `user_id`) |
| `websites` | A site an account manages | `account_id`; `url`; `name`; `is_hosted` bool (true for the AgentDesk-hosted demo site) |
| `businesses` | One bookable location (property) | `account_id`, `website_id`; `slug` unique (the MCP endpoint identifier); `name`; `vertical` (`hotel`, `clinic`, `salon`); `booking_mode` (`date_range`, `time_slot`); description, contact, address; `timezone`; `currency` CHECK in (`AED`,`USD`,`SAR`); `languages`; `confirmation_prefix`; `attributes` jsonb (vertical-specific, GEN-02); `i18n` jsonb; **settings:** `agent_ready_enabled` bool default false, `commission_rate_bps` int default 1800, `max_stay_nights` int default 30 |
| `business_policies` | Policies | `business_id`; `policy_key` (`check_in`, `check_out`, `cancellation`, `payment`, `parking`, `children`); `title`; `summary` (one sentence shown verbatim everywhere); `value` jsonb; unique (`business_id`, `policy_key`) |
| `offerings` | Room type / service | `business_id`; `slug` (public `offering_id`); `name`; `description`; `capacity` ≥ 1; `default_units` ≥ 0; `duration_minutes` null (time_slot); `attributes` jsonb; `is_active`; unique (`business_id`, `slug`) |
| `rates` | Price per night or slot | `offering_id`; `amount_minor` ≥ 0; `valid_from`, `valid_to` (both null = base rate); `priority`; partial unique: one base rate per offering |
| `availability` | Inventory per night or slot | `offering_id`; `stay_date` date null; `slot_start`, `slot_end` timestamptz null; `units_total`; `units_booked`; **CHECK `0 <= units_booked <= units_total`** (BR-07); CHECK exactly one of date / slot; partial unique (`offering_id`, `stay_date`) and (`offering_id`, `slot_start`) |
| `guests` | Minimum guest data (BR-17) | `business_id`; `full_name`; `email` null; `phone` null; CHECK email or phone present |
| `bookings` | Reservation | `business_id`, `offering_id`, `guest_id`; `confirmation_code` unique; `status` (`confirmed`, `cancelled`); `channel` (`ai_agent`, `website`, `ota`); `agent_name` null; `is_simulated`; `check_in`, `check_out` or `slot_start`, `slot_end`; `party_size`; `quantity`; `currency`; `total_amount_minor`; `price_breakdown` jsonb; `special_requests` ≤ 500; `payment_method` CHECK = `'pay_at_property'` (BR-10); CHECK `channel <> 'ota' OR is_simulated` |
| `idempotency_keys` | BR-08 | PK (`business_id`, `key`); `booking_id` FK deferrable; `expires_at` |
| `agent_events` | Crawler visits and tool calls | `business_id`; `event_type` (`crawler_visit`, `tool_call`); `agent_name`; `user_agent`; `path` (visits); `tool_name`, `status`, `error_code`, `duration_ms`, `request_summary` jsonb (tool calls); `booking_id` null; `is_simulated`; `occurred_at` |
| `audits` | One audit run | `website_id`, `business_id` null; `target_url`; `status` (`queued`,`running`,`completed`,`failed`); `agent_ready_enabled_at_run`; `engine_version`; `total_score`; `raw_text`; `rendered_text`; `screenshot` bytea; `render_status` |
| `audit_results` | One check of one audit | `audit_id`; `check_id` (`C1`–`C8`); `status`; `score`; `max_score`; `summary`; `recommendation`; `evidence` jsonb |
| `rate_limit_counters` | BR-19 | PK (`key`, `window_start`); `count` |

**Entity distinctions requested by the business model**

| Concept | Table | Notes |
|---|---|---|
| Customer / account, agency | `accounts` (`type`) | An agency is an account with many websites |
| Website | `websites` | What is audited |
| Business / property | `businesses` | What is booked; has its own MCP endpoint |
| Vertical | `businesses.vertical` + a template in `app/domain/verticals/` (labels, attribute schema, GEN-04) | |
| MCP endpoint | Derived: `/mcp/{businesses.slug}`, live when `agent_ready_enabled` | No separate table needed |
| Readiness score | `audits.total_score` of the latest completed audit | |

**Hotel nights and time slots in one table.** A booking consumes `quantity` units from a set of `availability` rows: one row per night for `date_range`, exactly one row for `time_slot`. The booking transaction is the same; only row selection differs. A missing row means "not on sale".

**Data isolation.** Every query filters by the business or account returned by the guard; lookups by booking or audit id also filter by `business_id` and return 404 otherwise. Tests assert that one account cannot read another's rows.

---

## 7. Backend API

JSON, `snake_case`, dates `YYYY-MM-DD`, money as major-unit numbers. Errors: `{ "error": { "code", "message", "details" } }`. Dashboard pages load and save all their data through this API.

| Method and path | Purpose | Auth | Traces | Priority |
|---|---|---|---|---|
| `POST /login`, `POST /logout` | Session sign-in / sign-out (form) | Public / session | NFR-04 | Must |
| `POST /api/websites` | Add a website and its business to the user's account (hosted at `/sites/{slug}`; slug, booking mode and code prefix are derived; starts disabled with default cancellation and payment policies) | Session + CSRF | UC-02 | Should |
| `GET /api/businesses/{slug}` | Profile + settings | Owner | UC-02 | Must |
| `PATCH /api/businesses/{slug}` | Update profile | Owner | UC-02 | Must |
| `GET /api/businesses/{slug}/offerings` | List offerings with base rate | Owner | UC-02 | Must |
| `POST /api/businesses/{slug}/offerings` | Add an offering with base rate; opens 60 nights, or 30 days of slots 09:00–17:00 for `time_slot` | Owner | UC-02 | Should |
| `PATCH /api/businesses/{slug}/offerings/{offering_id}` | Update offering | Owner | UC-02 | Must |
| `PUT /api/businesses/{slug}/offerings/{offering_id}/base-rate` | Change price | Owner | UC-02, BR-01 | Must |
| `GET /api/businesses/{slug}/availability?from&to` | Calendar: units and rate per night (per day, summed over slots, for `time_slot`) | Owner | UC-02 | Must |
| `PUT /api/businesses/{slug}/availability` | Set `units_total` for a date range (409 if below booked) | Owner | UC-02, BR-07 | Should |
| `PUT /api/businesses/{slug}/policies/{policy_key}` | Upsert policy | Owner | UC-02 | Must |
| `PATCH /api/businesses/{slug}/settings` | Commission rate, max stay | Owner | UC-12 | Should |
| `PUT /api/businesses/{slug}/agent-ready` | `{ "enabled": bool }` — the "Enable AgentDesk" switch | Owner | UC-03 | Must |
| `GET /api/businesses/{slug}/bookings` | Bookings with `commission_saved` per row | Owner | UC-11 | Must |
| `POST /api/businesses/{slug}/bookings/{booking_id}/cancel` | Owner cancels a booking and releases its inventory (added after code review, so a bogus booking can be undone) | Owner | UC-09, NFR-04 | Should |
| `POST /api/businesses/{slug}/audits` | Start audit (`{ "url"? }`) → 202 | Owner | UC-01 | Must |
| `GET /api/businesses/{slug}/audits/{audit_id}` | Result, checks, both text views | Owner | UC-01 | Must |
| `GET /api/businesses/{slug}/readiness` | Current score + before/after | Owner | UC-01, G3 | Must |
| `GET /api/businesses/{slug}/analytics/summary?period` | Headline figures (§13) | Owner | UC-11 | Must |
| `GET /api/businesses/{slug}/analytics/timeseries?period` | Daily series | Owner | UC-11 | Must |
| `GET /api/businesses/{slug}/analytics/activity` | Recent activity feed | Owner | UC-11 | Must |
| `GET /api/public/businesses/{slug}` | Business snapshot (used by the demo site's rooms section) | Public | BR-01 | Must |
| `POST /api/public/businesses/{slug}/availability/search` | Search + prices | Public, rate limited | UC-06, UC-10 | Should |
| `POST /api/public/businesses/{slug}/bookings` | Create booking, channel `website` | Public, rate limited | UC-10 | Should |
| `POST /api/public/businesses/{slug}/bookings/lookup` | Retrieve by code + contact | Public, rate limited | UC-08 | Should |
| `POST /api/admin/demo/reset` | Wipe and reseed | Admin | UC-13 | Must |
| `POST /api/demo/chat` | Fallback chat (returns the reply and the tool calls). 404 `NOT_FOUND` for an unknown business or one without AgentDesk enabled; 503 `TEMPORARILY_UNAVAILABLE` when the MCP endpoint cannot be reached or answers with an error, when no LLM key is set, or when `CHAT_PROVIDER` is not supported | Session | NFR-01 | Must |
| `GET /health` | Liveness + database | Public | NFR-07 | Must |

Public search and booking bodies take `check_in`/`check_out` for `date_range` businesses and `date` / `slot_start` for `time_slot` businesses; the wrong set for the business's mode is a `VALIDATION_ERROR`.

Validation: one Pydantic model per body, unknown fields rejected. Public booking endpoints use the same models and rules as the MCP tools (§8). HTTP mapping: 400 validation, 401/403 auth, 404 not found, 409 `NO_AVAILABILITY` / `PRICE_CHANGED` / conflict, 422 date and capacity rules, 429 rate limit.

---

## 8. MCP Tools

Tool names are identical for every vertical (GEN-03); labels in descriptions come from the vertical template. The `date_range` schemas are below. For `time_slot` businesses `search_availability` takes `date` (and optionally `offering_id`) and returns each service with its price and free `slots[]`; `create_booking` takes `slot_start` (exactly as returned) instead of `check_in`/`check_out`; the booking result carries `slot_start`, `slot_end` and `duration_minutes` instead of the stay dates. Because one server serves every business, the published schemas list both sets of fields as optional and the booking engine enforces the set that matches the business's mode (`VALIDATION_ERROR` otherwise). Required in the schema: `party_size` for search; `offering_id`, `party_size`, `expected_total`, `customer`, `customer_confirmed` for booking.

Every result has a short text summary followed by the same data as JSON, and structured content matching the output model. Tool errors use `isError: true` with a message written as an instruction to the agent plus `{ "error": { "code", "message", "retryable", "details" } }`. The `message` is the instruction; there is no separate instruction field.

**Strict input.** Every published input schema has `additionalProperties: false`. Before a tool runs, the server refuses with `VALIDATION_ERROR`: an argument the tool does not define; a boolean argument that is not a JSON boolean (`"yes"`, `"true"`, `"1"`, `1` and `null` are refused); and a missing, mistyped or out-of-range argument. `details.issues` lists `{ path, message }` for each problem, without the submitted values. A call to a tool that does not exist (including `cancel_booking` while its flag is off) is also a `VALIDATION_ERROR`, with `details.reason = "unknown_tool"` and `details.available_tools`. One leniency is kept for assistants that send an object as a JSON string: `customer` may arrive as such a string.

| Tool | Purpose | Read-only | Use case | Priority |
|---|---|---|---|---|
| `get_business_information` | Description, location, contact, offerings with prices and capacity, amenities, policies | Yes | UC-05 | Must |
| `search_availability` | Live availability and total price for a stay | Yes | UC-06 | Must |
| `create_booking` | Confirmed pay-at-property booking | No | UC-07 | Must |
| `get_booking` | Booking by code + contact | Yes | UC-08 | Must |
| `cancel_booking` | Cancel within policy (behind a flag) | No | UC-09 | Could |

Read-only tools carry `readOnlyHint: true` so assistants can run them without a prompt; `create_booking` does not, so the assistant asks its user to approve the call.

### 8.1 `get_business_information`

Description: "Get the official information for {name}: description, location, contact details, room types with prices and capacity, amenities and policies. Call this first to answer questions and to learn the offering_id values the other tools need."

Input: `{ "language"?: "en" | "ar" }`. Output: the business snapshot (§11): `business`, `labels`, `offerings[]` (`offering_id`, `name`, `description`, `capacity`, `price { amount, currency, unit, formatted }`, `inclusions[]`), `policies[]` (`key`, `title`, `summary`), `booking { mode, payment_note, max_stay_nights }`, `content_version`.

### 8.2 `search_availability`

Description: "Check live availability and prices at {name} for a stay. Returns each available room type with its price per night and the total for the stay. Nothing is held: availability and prices can change until a booking is created. Before booking, tell the customer the room type, the dates and the total price, and ask them to confirm."

```json
{
  "type": "object",
  "required": ["check_in", "check_out", "party_size"],
  "properties": {
    "check_in":    { "type": "string", "format": "date", "description": "Arrival date YYYY-MM-DD, business local time. Today or later." },
    "check_out":   { "type": "string", "format": "date", "description": "Departure date YYYY-MM-DD. After check_in." },
    "party_size":  { "type": "integer", "minimum": 1, "maximum": 50, "description": "Total guests, adults and children." },
    "quantity":    { "type": "integer", "minimum": 1, "maximum": 10, "default": 1, "description": "Rooms of the same type." },
    "offering_id": { "type": "string", "description": "Optional: limit to one room type." }
  },
  "additionalProperties": false
}
```

Output example (the demo):

```json
{
  "check_in": "2027-01-15", "check_out": "2027-01-18", "nights": 3, "party_size": 4, "quantity": 1, "currency": "AED",
  "available": [
    { "offering_id": "family-room", "name": "Family Room", "capacity": 4, "units_available": 3,
      "nightly_rates": [ { "date": "2027-01-15", "amount": 850 }, { "date": "2027-01-16", "amount": 850 }, { "date": "2027-01-17", "amount": 850 } ],
      "total": 2550, "inclusions": ["Breakfast included"] }
  ],
  "unavailable": [ { "offering_id": "deluxe-king", "name": "Deluxe King", "reason": "CAPACITY_EXCEEDED" } ],
  "alternatives": [],
  "message": "Tell the customer the room type, the dates and the total price, and ask them to confirm before calling create_booking."
}
```

No availability is not an error: `available` is empty, each offering has a reason (`SOLD_OUT`, `NOT_PUBLISHED`, `NO_RATE`, `CAPACITY_EXCEEDED`), and `alternatives` lists up to three nearby options: for stays, the same number of nights starting up to 7 days earlier or later (closest first, never in the past, cheapest fitting offering per start date) as `{ check_in, check_out, nights, offering_id, name, total }`; for appointments, the next dates within 14 days with a free time as `{ date, offering_id, name, first_slot_start }`. `alternatives` is empty whenever something is available.

### 8.3 `create_booking`

Description (carries BR-16): "Create a confirmed booking at {name}. Only call this after the customer has explicitly confirmed the room type, the dates and the total price returned by search_availability. Pass that total as expected_total. If the price or availability has changed, the booking is refused: tell the customer the new details and ask again. Payment is taken at the property; do not ask for card details. Calling this again with the same details returns the same booking."

```json
{
  "type": "object",
  "required": ["offering_id", "check_in", "check_out", "party_size", "expected_total", "customer", "customer_confirmed"],
  "properties": {
    "offering_id": { "type": "string" },
    "check_in":    { "type": "string", "format": "date" },
    "check_out":   { "type": "string", "format": "date" },
    "party_size":  { "type": "integer", "minimum": 1, "maximum": 50 },
    "quantity":    { "type": "integer", "minimum": 1, "maximum": 10, "default": 1 },
    "expected_total": { "type": "number", "minimum": 0, "description": "The total the customer confirmed, exactly as returned by search_availability." },
    "customer": {
      "type": "object", "required": ["name"],
      "properties": {
        "name":  { "type": "string", "minLength": 2, "maxLength": 120 },
        "email": { "type": "string", "format": "email" },
        "phone": { "type": "string", "maxLength": 32 }
      },
      "additionalProperties": false,
      "description": "Lead guest. Provide an email or a phone number, or both."
    },
    "special_requests":   { "type": "string", "maxLength": 500 },
    "customer_confirmed": { "type": "boolean", "description": "The JSON boolean true, only after the customer explicitly confirmed room type, dates and total price. Strings and numbers are refused." }
  },
  "additionalProperties": false
}
```

Output: `{ "booking": Booking, "idempotent_replay": bool, "message": str }` where `Booking` = `confirmation_code`, `status`, `offering { offering_id, name }`, `check_in`, `check_out`, `nights`, `party_size`, `quantity`, `customer { name, email (masked), phone (masked) }`, `total`, `currency`, `nightly_rates[]`, `payment { method: "pay_at_property", note }`, `policies { check_in_from, check_out_by, cancellation }`, `created_at`.

Example success: `confirmation_code: "SBH-7K2M9Q"`, `total: 2550`, `currency: "AED"`, `idempotent_replay: false`.
Example failure: `PRICE_CHANGED` — "The price changed since your search. The total is now AED 2,700. Tell the customer and ask them to confirm before trying again." with `details.current_total`.

### 8.4 `get_booking` and `cancel_booking`

`get_booking` input: `{ "confirmation_code": str, "contact": str }` (the email or phone given when booking). Output: `{ "booking": Booking }`. Unknown code and wrong contact return the identical error `BOOKING_NOT_FOUND`.
`cancel_booking` input adds `customer_confirmed` (JSON boolean `true`, as for `create_booking`); refuses with `CANCELLATION_NOT_ALLOWED` after the free-cancellation deadline.

### 8.5 Error codes (shared by MCP and REST)

`VALIDATION_ERROR` (invalid, unknown or missing arguments; unknown tool), `CONFIRMATION_REQUIRED` (`customer_confirmed` is `false`), `INVALID_DATES` (past check-in, check-out not after check-in, stay too long), `OFFERING_NOT_FOUND`, `CAPACITY_EXCEEDED`, `NO_AVAILABILITY`, `PRICE_CHANGED`, `BOOKING_NOT_FOUND`, `CANCELLATION_NOT_ALLOWED`, `RATE_LIMITED` (retryable), `TEMPORARILY_UNAVAILABLE` (retryable), `INTERNAL_ERROR`.

### 8.6 Tracking and attribution

One `agent_events` row per tool call: tool, status, error code, duration, agent name and a summary of non-personal arguments (dates, offering, party size, total). Never the guest's name, contact or special requests. A call refused before a tool runs (unknown tool, invalid or unknown arguments) also writes one row: `status = error`, the error code, and a summary of `{ "rejected": "invalid_arguments", "fields": [...] }` (field names only) or `{ "rejected": "unknown_tool" }`. A tool or argument name that is not a plain identifier of at most 64 characters is stored as `(invalid name)`. A request for an unknown or unpublished business is refused by the gateway with HTTP 404 and is not logged, because there is no business to attribute it to. Agent name comes from the MCP client's declared name, else the `User-Agent`, mapped to "Claude", "ChatGPT", etc., else "Unknown agent". Every booking through this endpoint has `channel = 'ai_agent'`, set by the adapter, never by the caller (BR-11).

### 8.7 Rate limits (BR-19)

Per business per client address, 60-second windows: all tools 120 (calls refused before a tool runs count too); `create_booking` 10; `get_booking` 20; 5 failed lookups of one code lock that code for 15 minutes. Assistants share outbound addresses, so limits are generous and bound abuse rather than identify abusers.

---

## 9. Booking and Availability Logic

The booking engine (`app/services/booking.py`) is the only code that prices a stay, changes inventory or creates a booking.

**Pricing.** Each offering has one base rate and optional date-range overrides; for a night, the applicable override with the highest priority wins, else the base rate. `total = sum(nightly) × quantity`, in integer minor units. A night with no rate makes the offering unsellable, never free. Demo: Family Room, 15–18 January 2027, 3 × AED 850 = **AED 2,550**.

**Validation (BR-05, BR-12, BR-13).** Check-in ≥ today in the business time zone; check-out > check-in; nights ≤ `max_stay_nights`; party ≤ capacity × quantity; name plus email or phone; `customer_confirmed` is true.

**Availability.** An offering is available when an `availability` row exists for every night and each has `units_total - units_booked >= quantity`. Search holds nothing.

**Booking transaction**

```text
create_booking(input, business, channel, agent_name, now):
  validate shape; normalize name, email (lowercase), phone (E.164)
  fingerprint = sha256(business, channel, offering, check_in, check_out, party_size, quantity, name, email, phone)
  BEGIN (READ COMMITTED); SET LOCAL lock_timeout = '3s'

  1. Idempotency gate (BR-08):
       INSERT INTO idempotency_keys (business_id, key, booking_id, expires_at = now + 600 s)
       ON CONFLICT (business_id, key) DO UPDATE ... WHERE existing.expires_at <= now()   -- take over expired key
       RETURNING booking_id
     no row returned → a live key exists → COMMIT; return that booking with idempotent_replay = true
  2. Date, offering and capacity rules.
  3. SELECT ... FROM availability WHERE offering AND stay_date in [check_in, check_out)
       ORDER BY stay_date FOR UPDATE                              -- row locks in date order (BR-07)
     rows != nights or any row lacks units → NO_AVAILABILITY      -- availability revalidated (BR-06)
  4. Recompute the total from current rates.
     total != expected_total → PRICE_CHANGED with current total   -- price revalidated (BR-06)
  5. UPDATE availability SET units_booked = units_booked + quantity
  6. INSERT guest; INSERT booking (status confirmed, channel, confirmation code, price_breakdown)
  COMMIT
  any error → ROLLBACK (the idempotency key disappears with it)
  deadlock / lock timeout → retry up to 3 times, then TEMPORARILY_UNAVAILABLE
```

| Rule | Enforcement | Tests |
|---|---|---|
| BR-06 revalidate availability and price | Steps 3–4 inside the transaction; `expected_total` required | TC-12, TC-13, TC-35 |
| BR-07 inventory never negative | Ordered `FOR UPDATE` locks + `CHECK (0 <= units_booked <= units_total)` as a database backstop | TC-10, TC-14, TC-15 |
| BR-08 no duplicates | Content fingerprint, 600 s window, atomic gate on the primary key; key and booking commit together | TC-16, TC-17, TC-36 |

The fingerprint excludes `special_requests` and `expected_total`, so a retry that rephrases a request is still the same booking. Two identical rooms are booked with `quantity: 2`.

**Confirmation codes (BR-09).** `{PREFIX}-{6 chars}` from `23456789ABCDEFGHJKMNPQRSTUVWXYZ` using `secrets`; unique constraint with retry. Example `SBH-7K2M9Q`.

**Guest contact verification (BR-18).** Lookup needs the code and a contact equal to the booking's email or phone after normalization, compared in constant time. One generic failure response. Contacts are masked in results.

**Cancellation (Could).** Allowed until `check-in time − free_cancellation_hours` (from policies, in the business time zone); releases inventory in the same transaction and deletes the idempotency key.

**Appointments (`time_slot`).** Same transaction with one inventory row: the row whose `slot_start` equals the requested time is locked, must be in the future and have a free unit; the price is the rate that applies on the slot's local date × quantity; the fingerprint uses the slot start in place of the stay dates. Cancellation releases that row; the deadline is `slot_start − free_cancellation_hours`. A time without a UTC offset is read as business local time.

**Status.** `confirmed` → `cancelled`. No pending state: no payment is taken (BR-10).

---

## 10. Website Audit and Readiness Scoring

Deterministic and explainable: checks are pure functions of fetched material, no LLM, weights are constants, every audit stores `engine_version`.

**Pipeline.** Validate URL (SSRF rules, §14) → fetch page without JavaScript (`httpx`) → render page in Chromium (Playwright): visible text + screenshot → fetch `robots.txt`, `llms.txt`, linked markdown and JSON → probe the advertised MCP endpoint (`tools/list`) → run checks → store results.

**Expected facts.** For a business's own site, the facts are the business's recorded data (offering names, formatted prices, contact details, policy sentences) from the snapshot (§11). A category is "present" when ≥ 75 % of its facts appear in the text. For other URLs (Should) generic patterns are used and results are labelled estimates.

| ID | Check (L0 §8.4) | Weight | Evaluated on | Scoring |
|---|---|---|---|---|
| C1 | Key content visible without JavaScript | 16 | Text of the HTML as delivered | 4 points each: offerings, prices, contact, policies present |
| C2 | Structured data present and valid | 14 | JSON-LD in the HTML | 4: parses, schema.org context · 5: business type with name, address, phone or email · 5: an `Offer` with numeric price and currency |
| C3 | Machine-readable version available and linked | 12 | `<link rel="alternate" type="text/markdown">`, then the linked file | 4: declared · 4: retrievable · 4: substantive (H1, H2, ≥ 500 chars) |
| C4 | `llms.txt` exists | 6 | `{site}/llms.txt`, then `/llms.txt` | 3: exists · 3: starts with H1 and contains a link |
| C5 | `robots.txt` does not block major AI crawlers | 10 | `/robots.txt` for 10 tokens: `GPTBot`, `OAI-SearchBot`, `ChatGPT-User`, `ClaudeBot`, `Claude-SearchBot`, `Claude-User`, `PerplexityBot`, `Perplexity-User`, `Google-Extended`, `Applebot-Extended` | 1 point per token allowed (missing file = all allowed) |
| C6 | Prices and policies stated in text | 10 | Rendered page text (not images, iframes, canvas) | 5: prices · 5: policies |
| C7 | An agent can make a booking | 20 | Advertised MCP endpoint (from `agent.json`, JSON-LD or `llms.txt`) | 6: advertised · 7: answers as MCP · 7: has a booking tool |
| C8 | Agent version matches the human site | 12 | Facts published in `agent.json` vs rendered human page | 12: all found · 6: ≥ 90 % · 0 otherwise |

`total_score` = sum (0–100). Each failed check stores a plain-language explanation and how AgentDesk fixes it (UC-01).

**Demonstration targets (not hard-coded).** The demo website server-renders name, contact and policies, and loads rooms and prices with JavaScript (as typical booking widgets do). This is deliberate and must not be "fixed".

| | C1 | C2 | C3 | C4 | C5 | C6 | C7 | C8 | Total |
|---|---|---|---|---|---|---|---|---|---|
| Before AgentDesk | 8 | 0 | 0 | 0 | 10 | 10 | 0 | 0 | **28** |
| After AgentDesk | 8 | 14 | 12 | 6 | 10 | 10 | 20 | 12 | **92** |

**Before/after.** Each audit records `agent_ready_enabled_at_run`. "Before" = latest completed own-site audit with the switch off; "after" = latest with it on. Enabling AgentDesk starts a new audit automatically.

**Human vs AI view.** Left: screenshot and rendered text. Right: text of the no-JavaScript HTML. Each expected fact is marked found or missing on both sides.

**Failure handling.** If rendering fails, the audit still completes; C6 and C8 are `not_evaluated` and the page offers a retry. Limits: single page, JSON-LD only, no image reading.

---

## 11. Agent-Ready Content Generation

**One snapshot, many renderings.** `build_snapshot(business, language)` reads the business, active offerings, rates and policies in one transaction and returns a `BusinessSnapshot` (Pydantic). The website, markdown, JSON-LD, `llms.txt`, `agent.json` and `get_business_information` all render from it, and renderers receive nothing else. So facts cannot differ between surfaces (BR-01, BR-02). Nothing is cached, so prices are live (BR-04).

The snapshot carries a `facts` list (exact strings: offering names, `AED 850`, phone, email, each policy sentence, capacity text). Every surface must print each fact verbatim using shared formatters (`format_money`, `format_time`, `format_phone`); this is what the audit's parity check (C8) verifies.

| URL | Content | Published when |
|---|---|---|
| `/sites/{slug}` | Human website (+ JSON-LD, alternate links and a footer link when enabled) | Always |
| `/sites/{slug}/llms.txt` | H1 name, blockquote summary, link sections: business information, booking (MCP endpoint), languages | Enabled |
| `/sites/{slug}/index.md` | Markdown: introduction, location and contact, room types and rates, policies, how to book, content version | Enabled |
| `/sites/{slug}/book` | Website booking page (UC-10): search, choose, guest details, explicit confirmation; calls the public API, channel `website` | Always |
| `/sites/{slug}/index.ar.md` | Arabic rendering (Should, BR-21). Numbers, prices, times and identifiers are never translated | Enabled and `ar` is a language of the business |
| `/sites/{slug}/agent.json` | The snapshot as JSON, including `facts` and `booking.mcp_endpoint` | Enabled |

When disabled these return 404 and the website carries no links: that is what makes "before" real.

**Translations (BR-21).** English is the base. Other languages are stored per row in `i18n` (`businesses`, `offerings`, `business_policies`) and fall back to English field by field; labels and fixed wording come from the vertical template and the renderer. When an owner edits an English text, its stored translations are dropped, so no language can keep stating the old fact (BR-02). Translations are seeded; there is no editing screen.

**Structured data.** schema.org `Hotel` with address, contact, `checkinTime`, `checkoutTime`; each room as `HotelRoom` in `containsPlace` with `occupancy` and an `Offer` whose `priceSpecification` is a `UnitPriceSpecification` (`price`, `priceCurrency`, `unitCode: "DAY"`); `potentialAction` `ReserveAction` pointing to the MCP endpoint and to the booking page. Other verticals map through their template; `time_slot` businesses publish `makesOffer` (an `Offer` per service with `itemOffered` and a price) instead of `containsPlace`.

**No cloaking (BR-03).** Agent-ready files need no login and are identical for every caller. The user agent is read only after the response is built, to log a visit.

**Publishing.** "Enable AgentDesk" sets one flag. Content is rendered on demand, so there is no build step, and an edit appears everywhere on the next request (UC-02).

---

## 12. Dashboard Pages

Server-rendered Jinja2 page shells; each page loads its data from the REST API with Alpine.js. English UI. Every page has loading, empty and error states. Routes are under `/dashboard`; all require a session.

| Page | Route | Shows / does | Priority |
|---|---|---|---|
| Sign in | `/login` | Email + password | Must |
| Websites | `/dashboard` | The account's websites and businesses with readiness score and AgentDesk status; entry point for agencies with many sites. "Add website" form (Should) creates a hosted website and business, then opens its Business data page | Must |
| Overview | `/dashboard/{slug}` | Tiles: total bookings, AI revenue, commission saved, readiness score. Bookings and revenue by channel. AI activity chart. Top agents and crawlers. Live recent-activity feed (polled every 3 s) | Must |
| Bookings | `/dashboard/{slug}/bookings` | Table with channel, agent, total, commission saved per booking | Must |
| Audit | `/dashboard/{slug}/audit` | Run audit; score; before/after comparison; history | Must |
| Audit result | `/dashboard/{slug}/audit/{id}` | Eight checks with explanation and fix; human vs AI view | Must |
| Business data | `/dashboard/{slug}/business` | Profile, offerings with base rate (edit, add), availability calendar, policies (edit) | Must |
| Agent-ready | `/dashboard/{slug}/agent-ready` | Enable switch; preview of `llms.txt`, markdown, JSON-LD, JSON; MCP endpoint URL with connect instructions | Must |
| Settings | `/dashboard/{slug}/settings` | Commission rate, currency, languages, contact | Should |
| Demo admin | `/dashboard/admin/demo` | Reset demo data; demo prompt; health | Must |
| Fallback chat | `/demo/chat` | Chat that books through the MCP tools | Must |
| Demo website | `/sites/{slug}`, `/sites/{slug}/book` | Hosted site for any vertical (mobile-friendly, labels from the template); booking page for stays and appointments (Should) | Must |

A booking made through MCP appears on the overview within about 3.5 seconds with no manual refresh (UC-11, NFR-02).

---

## 13. Analytics and Formulas

All figures are computed on read from `bookings`, `agent_events` and `audits`. No stored aggregates, so numbers always reconcile with the rows (NFR-03). Periods (`7d`, `30d`, `all`) start at local midnight in the business time zone. Only `confirmed` bookings count.

**Three distinct things are reported separately and never merged:**

| Metric | Definition | Meaning |
|---|---|---|
| Known AI crawler visits | `count(agent_events)` where `event_type = 'crawler_visit'` | A declared AI bot read a page. Not a booking opportunity |
| MCP tool calls | `count(agent_events)` where `event_type = 'tool_call'`; also by tool and by agent | An agent interacted with the business |
| Availability searches | tool calls where `tool_name = 'search_availability'` | Booking intent |
| Successful AI bookings | `count(bookings)` where `channel = 'ai_agent'` | Completed conversions |
| Search-to-booking rate | AI bookings ÷ availability searches (0 if none) | Conversion of MCP interactions only |
| Bookings / revenue by channel | `count`, `sum(total_amount_minor)` grouped by `channel` | AI agent, website, OTA (simulated) |
| AI booking revenue | revenue where `channel = 'ai_agent'` | |
| Commission saved (BR-14) | per booking: `floor((total_minor × commission_rate_bps + 5000) / 10000)`, `ai_agent` only; period total = sum of per-booking values | Computed with the current rate, so changing it recalculates (UC-12) |
| Readiness score | latest completed own-site audit | |

Worked example: 255,000 minor × 1,800 bps → 45,900 minor = **AED 459.00**.

OTA bookings are seed data only (`is_simulated = true`) and always labelled "OTA (simulated)". Crawler recognition uses declared user-agent tokens only (BR-20): `GPTBot`, `OAI-SearchBot`, `ChatGPT-User`, `ClaudeBot`, `Claude-SearchBot`, `Claude-User`, `PerplexityBot`, `Perplexity-User`, `Google-CloudVertexBot`, `Amazonbot`, `meta-externalagent`, `MistralAI-User`, `DuckAssistBot`, `CCBot`. No fingerprinting.

Account-level view (future, agencies): the same queries grouped by `account_id` across businesses.

---

## 14. Security and Data Isolation

| Topic | Control |
|---|---|
| Authentication | Email + password; Argon2 hashes; signed, `HttpOnly`, `SameSite=Lax`, `Secure` session cookie; no public sign-up in MVP |
| Authorization | `require_business(slug)` on every owner route; `require_admin` on admin routes |
| Tenant isolation | Queries scoped by the guard's `account_id` / `business_id`; cross-tenant ids return 404; test per route |
| CSRF | Session token sent as `X-CSRF-Token` on every state-changing dashboard request; public booking endpoints carry no session |
| MCP endpoint | No auth in MVP; no cookies read; rate limited; strict validation; one business per endpoint; never 401 |
| Input validation | Pydantic at every boundary; unknown fields rejected; length limits |
| Output encoding | Jinja2 autoescape on; JSON-LD embedded with `<` escaped; markdown escaping for owner text |
| SQL injection | SQLAlchemy bound parameters only |
| Guest data (BR-17) | Name, one contact, optional requests; only in `guests` / `bookings`; never in logs or events; masked in tool results |
| Payment | None collected, anywhere (BR-10) |
| SSRF (audit) | `http`/`https` only; default ports; reject private, loopback, link-local and metadata addresses for every resolved IP; connect to the checked IP; re-validate each redirect (max 5); timeouts (10 s) and size limits (2 MB); the browser renderer opens no sockets itself: every request it makes is fetched through the same guarded client |
| Secrets | Environment variables only (`DATABASE_URL`, `SESSION_SECRET`, `SEED_*_PASSWORD`, `CHAT_PROVIDER`, LLM key, `DEMO_MODE`, `APP_URL`); `.env.example` with placeholders |
| Transport | HTTPS from the host; HSTS; security headers |
| Errors | Stable code + message + request id to callers; details only in logs |
| Abuse limits | Login: 10 failed attempts per address and email per 15 minutes. Bookings: 200 per business per day. Crawler-visit logging: 2,000 per business per hour. The server must run with `--proxy-headers` behind a proxy so limits key on the real client address |
| Production guard | With `ENVIRONMENT=production` (or an `https` `APP_URL`) the app refuses to start with default or placeholder secrets, a non-HTTPS `APP_URL`, or a non-empty `AUDIT_ALLOW_PRIVATE_HOSTS` |
| Reliability | Demo reset (NFR-08); fallback chat and backup video (NFR-01); `GET /health` |
| Backups | Demo data is reproducible by the seed; real backups are required before real customers (not in MVP) |

---

## 15. Testing and Acceptance Criteria

pytest, tests written first. Real PostgreSQL (`TEST_DATABASE_URL`); the database is never mocked. Only the LLM and third-party websites (local fixture sites) are replaced. Detailed cases belong in `TDD.md`; this is the required set.

| ID | Test | Expected | Traces |
|---|---|---|---|
| TC-01 | Price 3 nights at AED 850 | 255,000 minor (AED 2,550) | UC-06, BR-04 |
| TC-02 | Date-range override on some nights | Override on covered nights only | UC-02 |
| TC-03 | Commission 255,000 × 1,800 bps | 45,900; zero for other channels | BR-14 |
| TC-04 | "Today" when UTC and Asia/Dubai dates differ | Business date used | BR-12, BR-13 |
| TC-05 | Check-out ≤ check-in; stay > max; party > capacity | `INVALID_DATES`, `CAPACITY_EXCEEDED` | BR-13 |
| TC-06 | Confirmation code format and normalization | Matches pattern; `sbh 7k2m9q` = `SBH-7K2M9Q` | BR-09 |
| TC-07 | Fingerprint | Same for rephrased requests; differs on date or contact | BR-08 |
| TC-08 | Crawler and agent identification | Known tokens mapped; browser → none | BR-20, BR-11 |
| TC-09 | Audit weights sum to 100; criteria sum to weights | Pass | UC-01 |
| TC-10 | Write `units_booked > units_total` directly | Rejected by `CHECK` | BR-07 |
| TC-11 | Create booking | Confirmed; inventory reduced on exactly those nights | UC-07 |
| TC-12 | Rate changed after search | `PRICE_CHANGED`; nothing written | BR-06 |
| TC-13 | Last unit sold after search | `NO_AVAILABILITY` | BR-06 |
| TC-14 | 20 concurrent bookings, last unit | Exactly 1 succeeds | BR-07, NFR-03 |
| TC-15 | 20 concurrent bookings, 3 units | Exactly 3 succeed | BR-07 |
| TC-16 | Same request twice / 10 times concurrently | One booking, same code, `idempotent_replay` | BR-08 |
| TC-17 | Same request after 600 s | New booking | BR-08 |
| TC-18 | Lookup with wrong contact / unknown code | Identical `BOOKING_NOT_FOUND` | UC-08, BR-18 |
| TC-19 | Inventory invariant after mixed operations | `units_booked` = sum of confirmed quantities | NFR-03 |
| TC-20 | Change base rate | Website, markdown, JSON-LD, `agent.json` and tools show it | UC-02, BR-01, G4 |
| TC-21 | Every snapshot fact on rendered website and in `index.md` | Verbatim | BR-02 |
| TC-22 | Same URL as browser and as `GPTBot` | Identical bodies | BR-03 |
| TC-23 | Agent-ready URLs and MCP endpoint when disabled / enabled | 404 / 200 | UC-03 |
| TC-24 | Crawler visit logged; browser visit not | One event with token and path | UC-04 |
| TC-25 | Analytics reconcile | Channel sums = totals; commission total = sum per booking | UC-11, NFR-03 |
| TC-26 | Change commission rate | Figures recalculated | UC-12 |
| TC-27 | Seed / reset | 77 bookings, AED 120,950; AI 10 / AED 19,350; commission AED 3,483; demo stay bookable; under 60 s | UC-13, NFR-08 |
| TC-28 | Owner routes without session / other account | 401 / 404 | NFR-04 |
| TC-29 | Rate limit exceeded | `RATE_LIMITED` | BR-19 |
| TC-30 | SSRF: private IP, redirect to private, oversize, timeout | Refused / bounded | NFR-04 |
| TC-31 | Audit "before" fixture / "after" fixture | 28 / 92 with per-check scores of §10 | UC-01, G3 |
| TC-32 | Parity fixture with a differing price | C8 = 0, names the fact | BR-02 |
| TC-33 | MCP `tools/list` | Four tools; schemas as §8; `create_booking` description requires confirmation | BR-16, GEN-03 |
| TC-34 | `create_booking` without `customer_confirmed` | `CONFIRMATION_REQUIRED` | BR-16 |
| TC-35 | `create_booking` wrong `expected_total` | `PRICE_CHANGED` | BR-06 |
| TC-36 | `create_booking` twice | Same code | BR-08 |
| TC-37 | Tool-call events | One per call; no personal data | NFR-07, BR-17 |
| TC-38 | Unknown slug | HTTP 404, never 401 | GEN-05 |
| TC-39 | `time_slot` rows and booking insertable; hotel and clinic templates give same tool names | Pass | GEN-01, GEN-03, G5 |
| TC-40 | Fallback chat with scripted LLM completes a booking | Booking with channel `ai_agent` | NFR-01 |
| TC-41 | Website at 390 px wide | Usable, no horizontal scroll | NFR-06 |
| TC-42 | **Primary end-to-end** (below) | All steps pass | G1–G4 |
| TC-43 | Sold-out search | Three nearest bookable stays, closest first | UC-06 |
| TC-44 | Website booking page | Booking with channel `website`; usable at 390 px | UC-10, NFR-06 |
| TC-45–TC-47 | Slot search, slot booking rules, 20 concurrent bookings of one slot | Free times with price; same guarantees as stays; exactly 1 succeeds | UC-14, BR-06–BR-08 |
| TC-48 | Appointment business through MCP and public files | Same four tools; service wording; `makesOffer` | UC-14, GEN-03, GEN-04 |
| TC-49 | Seeded clinic | Bookable; hotel figures unchanged | UC-13, UC-14 |
| TC-50 | Add a website and an offering | Created in the user's account only; can be published | UC-02, NFR-04 |
| TC-51, TC-52 | Arabic content; edit of English text | Text translated, numbers and identifiers unchanged; stale translation dropped | BR-21, BR-02 |
| TC-53 | Cancel inside and after the free period; without confirmation; wrong contact; tool with the flag off and on | Cancelled and inventory released only inside the period with confirmation and matching contact; tool listed only when the flag is on | UC-09, BR-07 |
| TC-54 | Audit of another public URL; private address | Scored with eight checks, readiness unchanged; private address refused | UC-01, NFR-04 |
| TC-55 | Owner sets units for a date range; below booked; invalid input | Units changed; 409 below booked; invalid input refused | UC-02, BR-07 |
| TC-56 | `GET /health` | Status, database and version | NFR-07 |
| TC-57 | Unknown business on public routes; Arabic file for an English-only business | 404 | GEN-05, BR-21 |
| TC-58 | `customer_confirmed` as `true`, `false`, `"yes"`, `"true"`, `"1"`, `1`, `null`, missing (MCP, website API, `cancel_booking`) | Only `true` books; `false` is `CONFIRMATION_REQUIRED`; the rest `VALIDATION_ERROR`; nothing written | BR-16 |
| TC-59 | Invalid tool arguments | L1 §8 error format with `details.issues`; no validator text or submitted value; business error codes unchanged | UC-06, UC-07 |
| TC-60 | Successful, invalid and unknown-tool calls | Exactly one event each; no personal data; stays inside the business; counts towards the rate limit | NFR-07, BR-17, BR-19 |
| TC-61 | Unknown argument on every tool; unknown tools; `cancel_booking` flag on and off | Refused; schemas carry `additionalProperties: false`; owner and admin operations unreachable | BR-11, NFR-04, UC-09 |
| TC-62 | Server capabilities | `tools` only; `prompts/*` and `resources/*` are not served | L1 §5 (no L0 ID) |
| TC-63 | Fallback chat for an unknown or unpublished business; MCP endpoint unreachable or failing | 404 `NOT_FOUND`; 503 `TEMPORARILY_UNAVAILABLE`; never 500 | NFR-01 |
| TC-64 | `CHAT_PROVIDER` | `openai` used; another value refused | NFR-01 |
| TC-65 | Official MCP Python client SDK over real HTTP | Negotiates, lists four tools, searches, books, is refused on another business | G1 (mechanism), GEN-05 |
| TC-71 | Fallback chat as an MCP client (SDK `Client`, scripted LLM, live local server) | Negotiates `2026-07-28`; tools discovered, not hard-coded; several tools in one conversation; tool errors given to the LLM; 404 / 503 on unknown business, unreachable server, timeout; session closed on every path; businesses isolated | L1 §4, NFR-01 |
| TC-72 | Capability advertisement | `initialize` and the SDK client report `{"tools": {"listChanged": false}}` in both protocol generations; nothing else served | L1 §5 (no L0 ID) |

**TC-42, the demo script.** (1) Reset; audit with AgentDesk off → 28. (2) Enable AgentDesk. (3) New audit → 92. (4) Read `agent.json`, find the MCP endpoint, connect an MCP client. (5) `get_business_information` → Sandstone, 4 room types. (6) `search_availability` 15–18 Jan, 4 guests → Family Room, 2,550. (7) `create_booking` without confirmation is refused. (8) `create_booking` with `customer_confirmed` and `expected_total: 2550` → confirmed. (9) Code matches `SBH-XXXXXX`; `get_booking` works only with the right contact. (10) Dashboard shows the AI booking within 5 s. (11) Commission saved for it is AED 459.

**Acceptance criteria**

- **AC-001:** An AI assistant books the demo stay end to end on the public deployment (G1).
- **AC-002:** The dashboard shows that booking as AI agent with AED 2,550 revenue and AED 459 commission saved, without a manual refresh (G2).
- **AC-003:** The audit shows 28 before and 92 after enabling, with explanations (G3).
- **AC-004:** Changing a price changes the website, the agent-ready files and tool output at once (G4).
- **AC-005:** No concurrency test produces an overbooking or a duplicate.
- **AC-006:** Three full rehearsals with the real assistant complete without error (L0 §12).

---

## 16. Project Folder Structure

**Implemented.**

```text
AgentDesk/
├── docs/                          L0_SPEC.md, L1SPEC.md, TDD.md, TRACE.md, review and deployment notes
├── frontend/
│   ├── templates/                 Jinja2: base, login, index, dashboard/, site/
│   └── static/app.js              fetch helper (CSRF header, errors)
├── backend/
│   ├── app/
│   │   ├── main.py                FastAPI app; `asgi` = MCP gateway around it
│   │   ├── config.py  db.py  models.py  schemas.py  errors.py
│   │   ├── domain/                money, pricing, stay_rules, codes, fingerprint, contact,
│   │   │                          crawlers, verticals, audit_checks (pure functions)
│   │   ├── services/              snapshot, booking, catalog, content, audit, safe_fetch, render, events,
│   │   │                          analytics, rate_limit, seed, auth, chat
│   │   ├── api/                   deps.py (guards, CSRF), routes.py (REST API)
│   │   └── web/pages.py           Page routes, demo website, agent-ready files
│   ├── mcp/agentdesk_mcp/         server.py (gateway), tools.py (AgentDeskServer, build_server, tools)
│   ├── alembic/                   Migrations
│   ├── scripts/seed.py
│   ├── tests/                     pytest suite (real PostgreSQL)
│   └── requirements.txt
├── .env.example  .gitignore  README.md
```

The MCP code lives in the package `agentdesk_mcp` inside `backend/mcp/`. The folder itself is not a Python package, because a package named `mcp` would shadow the MCP SDK. REST routes and MCP tools both call `backend/app/services/`; neither holds booking or pricing logic.

---

## 17. Demo Seed Data (UC-13)

Sandstone Boutique Hotel, Dubai Marina: AED, Asia/Dubai, English and Arabic. Deluxe King (2 guests, AED 650, 6 rooms), Twin Room (2, AED 600, 5), Family Room (4, AED 850, 3), Marina Suite (3, AED 1,400, 2). Room counts are an L1 decision. Policies as L0 §10. Availability for 60 days; Marina Suite sold out on nights D+3 to D+5, Family Room on D+8 and D+9; the Family Room is kept free for the demo stay 15–18 January 2027. Deterministic simulated history: 77 bookings (OTA 47, website 20, AI agent 10), 316 crawler visits, 70 tool calls. The seed leaves AgentDesk disabled so the demo starts with the "before" audit. The hotel carries Arabic translations of its name, tagline, description, amenities, room types and policies.

Second vertical (UC-14): Marina Smile Dental Clinic (`marina-smile-dental-clinic`, `clinic`, `time_slot`, same account, English only, code prefix `MSD`). Services, one unit each: Check-up and cleaning (60 min, AED 350), Teeth whitening (60 min, AED 900), Consultation (30 min, AED 150). Slots 09:00–17:00 for 30 days. No simulated history, so the hotel figures are unchanged.

---

## 18. Requirements Traceability Matrix

| L0 ID | Requirement | Implementation | Module | Interface | Tests | Priority |
|---|---|---|---|---|---|---|
| G1 | AI assistant books end to end | MCP tools over booking engine | `mcp`, `services/booking` | MCP tools | TC-42, AC-001 | Must |
| G2 | Dashboard shows AI booking + commission | Channel attribution, analytics on read, polling | `services/analytics` | Overview, summary API | TC-25, TC-42 | Must |
| G3 | Audit before/after | Eight weighted checks, audits tagged by switch state | `services/audit` | Audit pages, readiness API | TC-31 | Must |
| G4 | Agent version from same data | One snapshot, pure renderers, parity check | `services/snapshot`, `content` | Agent-ready files | TC-20, TC-21 | Must |
| G5 | Second industry without redesign | Generic tables, templates, one inventory table | `db`, `domain/verticals` | Same tools | TC-39 | Must (design) |
| UC-01 | Run audit | §10 | `services/audit` | Audit API | TC-09, TC-30–TC-32, TC-54 | Must |
| UC-02 | Business profile | Catalog service, no cache; add website and offering (Should) | `services/catalog` | Business API/pages | TC-20, TC-50, TC-55 | Must |
| UC-03 | Enable agent-ready | One flag, on-demand rendering | `services/content` | `PUT agent-ready` | TC-23 | Must |
| UC-04 | Crawler reads business | Public files; token recognition; visit logged | `services/events` | `/sites/{slug}/*` | TC-22, TC-24 | Must |
| UC-05 | Agent gets information | Snapshot tool | `mcp/tools` | `get_business_information` | TC-33, TC-37 | Must |
| UC-06 | Agent searches availability | Search with reasons; alternatives (Should) | `services/booking` | `search_availability` | TC-01, TC-05, TC-43 | Must |
| UC-07 | Agent books | Booking transaction | `services/booking` | `create_booking` | TC-11–TC-17, TC-34–TC-36 | Must |
| UC-08 | Agent retrieves booking | Code + contact | `services/booking` | `get_booking` | TC-18 | Must |
| UC-09 | Agent cancels | Policy deadline, inventory release | `services/booking` | `cancel_booking` | TC-53 | Could |
| UC-10 | Human books via website | Booking page + public API, same engine, channel `website` | `web/pages`, `templates/site/book.html` | `/sites/{slug}/book`, public booking API | TC-44 | Should |
| UC-11 | Owner dashboard | §12, §13 | `services/analytics` | Overview | TC-25, TC-42 | Must |
| UC-12 | Settings | Commission in bps, applied on read | `services/catalog` | Settings | TC-26 | Should |
| UC-13 | Reset demo data | Deterministic seed in one transaction | `services/seed` | Reset API | TC-27 | Must |
| UC-14 | Second vertical demo | Clinic template + slot path + seeded clinic | `domain/verticals`, `services/booking`, `services/catalog` | Same tools | TC-39, TC-45–TC-49 | Could |
| BR-01 | One source of truth | Single snapshot | `services/snapshot` | All surfaces | TC-20 | Must |
| BR-02 | Agent version never differs | Facts printed verbatim; C8 | `services/content` | Files | TC-21, TC-32 | Must |
| BR-03 | Public, no detection | No auth; same body for all | `web/site` | Files | TC-22, TC-23 | Must |
| BR-04 | Live prices | No cache | — | Files, tools | TC-20 | Must |
| BR-05 | Booking needs offering, dates, count, name, contact | Pydantic model + `CHECK` | `schemas`, `db` | `create_booking` | TC-11 | Must |
| BR-06 | Recheck availability and price | Transaction steps 3–4 | `services/booking` | `create_booking` | TC-12, TC-13, TC-35 | Must |
| BR-07 | No overbooking | Row locks + `CHECK` | `services/booking`, `db` | — | TC-10, TC-14, TC-15 | Must |
| BR-08 | Idempotent | Fingerprint gate | `services/booking` | `create_booking` | TC-07, TC-16, TC-17, TC-36 | Must |
| BR-09 | Confirmation code | §9 | `domain/codes` | Booking result | TC-06 | Must |
| BR-10 | Pay at property | No payment fields; `CHECK` | `db` | — | TC-11 | Must |
| BR-11 | Channel recorded | Set by adapter | `mcp`, `api` | — | TC-08, TC-11 | Must |
| BR-12 | Business time zone | `date` columns; local "today" | `domain/stay_rules` | — | TC-04 | Must |
| BR-13 | Date, stay, capacity rules | §9 validation | `domain/stay_rules` | Tools | TC-05 | Must |
| BR-14 | Commission saved | Integer formula on read | `services/analytics` | Summary | TC-03, TC-25 | Must |
| BR-15 | Business currency | `CHECK`; `format_money` | `domain/money` | — | TC-01 | Must |
| BR-16 | Agent must confirm | Description, `customer_confirmed`, `expected_total` | `mcp/tools` | `create_booking` | TC-33, TC-34, TC-58 | Must |
| BR-17 | Minimal guest data | `guests`; not logged | `services/events` | — | TC-37 | Must |
| BR-18 | Lookup needs code + contact | §9 | `services/booking` | `get_booking` | TC-18 | Must |
| BR-19 | Rate limiting | PostgreSQL counters | `services/rate_limit` | Tools | TC-29 | Must |
| BR-20 | Declared user agents only | Token list | `domain/crawlers` | — | TC-08, TC-24 | Must |
| BR-21 | English; Arabic agent content | `i18n`, `index.ar.md`, stale translations dropped on edit | `services/snapshot`, `services/content` | Files, `get_business_information` | TC-51, TC-52 | Should |
| GEN-01 | Generic entities | §6 | `db` | — | TC-39 | Must |
| GEN-02 | Vertical attributes | `attributes` jsonb validated by template | `domain/verticals` | — | TC-39 | Must |
| GEN-03 | Same tool names | §8 | `mcp/tools` | Tools | TC-33, TC-39 | Must |
| GEN-04 | Labels from template | Snapshot `labels` | `domain/verticals` | — | TC-39 | Must |
| GEN-05 | Business id in agent endpoint | `/mcp/{slug}` | `mcp/server` | — | TC-38, TC-57 | Must |
| NFR-01 | Demo reliability | Fallback chat, backup video, reset, rehearsals | `services/chat` | Chat | TC-40, TC-63, TC-64, TC-71, AC-006 | Must |
| NFR-02 | Speed | No LLM or cache in tool path; 3 s polling | — | — | TC-42 | Must |
| NFR-03 | Correctness | Constraints; analytics on read | — | — | TC-14, TC-19, TC-25 | Must |
| NFR-04 | Security | §14 | `services/auth` | — | TC-28, TC-30 | Must |
| NFR-05 | Public HTTPS | Container host | Deployment | — | Day 1 check | Must |
| NFR-06 | Usability, mobile | Plain labels; responsive site | `templates` | — | TC-41 | Must |
| NFR-07 | Observability | `agent_events`, JSON logs, `/health` | `services/events`, `mcp/tools` | — | TC-37, TC-56, TC-60 | Must |
| NFR-08 | Resettable | Reset endpoint | `services/seed` | — | TC-27 | Must |

**Additions beyond L0 (technical decisions, each serving an L0 ID):** `expected_total` and `customer_confirmed` on `create_booking` (BR-06, BR-16); `quantity` (BR-08); `accounts`, `websites`, `account_members` tables (multi-customer model requested for the SaaS; MVP seeds one account); `is_simulated` flag (UC-13); SSRF guard (NFR-04); `agent.json` (BR-01, G4).

**Assumptions and open questions**

- L0 lists agency accounts, billing and subscriptions as Won't (MVP). They are modelled (`accounts.type`, `accounts.plan`, memberships) but not built. Confirm this is the intended boundary.
- Primary demo client: Claude (custom connector, no sign-in, all plans). ChatGPT write tools are confirmed only for Business/Enterprise workspaces. Verify on Day 1.
- The MCP Python SDK behaviour in §5 was verified against `mcp` 2.4 during implementation (per-business routing, both protocol generations, custom tool results). `AgentDeskServer` relies on two SDK internals (`_tool_manager` to publish strict schemas, the low-level handler table to drop the unused prompt and resource methods); TC-61, TC-62 and TC-72 fail if an SDK upgrade changes them. The fallback chat uses only the SDK's public client API (`mcp.client.Client`, `streamable_http_client`) and `httpx2`, the HTTP library the SDK itself requires.
- **Deviation from §4 closed (23 December 2026).** The fallback chat used to send JSON-RPC over `httpx`; it now loads and calls its tools through the MCP Python client SDK as §4 requires (TC-71). The requirement was not changed.
- An identical booking sent through the website and through an agent creates two bookings, because the idempotency fingerprint includes the channel (§9). Confirm whether that is intended.
- Hosting provider and region, and the LLM provider/key for the fallback chat, are the team's choice.
- Taxes and fees are not modelled; totals are the amount due at the property. L0 is silent.
- Seed details invented by L1 (address, phone, room counts, the clinic and its services) and Arabic copy need confirmation; Arabic needs a native review.
- Appointment inventory is kept per service: two services of one clinic can be booked at the same time. Shared staff or rooms are not modelled. L0 is silent.
- New services open on default hours (09:00–17:00, every day); there is no screen for opening hours. The owner can resize or close days with `PUT availability`.
- A new website is always AgentDesk-hosted, English only, in AED, USD or SAR, and added without review. Confirm limits before real customers.
- Not designed: attaching AgentDesk to a customer's externally hosted website. The demo site is hosted by AgentDesk.
