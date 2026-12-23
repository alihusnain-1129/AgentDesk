# AgentDesk — TDD

**Status:** Implemented. The suite in `backend/tests/` implements these cases: 195 tests passed locally on 2026-12-23 against a disposable PostgreSQL. TC-43 to TC-52 are in `test_features.py` and `test_browser.py`, TC-53 to TC-57 in `test_coverage.py`, TC-58 to TC-65 in `test_mcp_hardening.py`, TC-71 and TC-72 in `test_chat_mcp_client.py`. TC-66 to TC-70 need a real assistant, a real LLM or the staging deployment: they are manual and have not been executed (TC-69 was run locally only).
**Framework:** pytest
**Purpose:** Define the automated tests required to verify system requirements and traced behavior.

## 1. Test Scope and References

- **Requirements Source:** `L1SPEC.md` (requirement IDs are L0's: G, UC, BR, GEN, NFR; acceptance criteria AC-001 to AC-006)
- **Execution Trace:** `TRACE.md` (EX-001: `create_booking` through `POST /mcp/{slug}`)
- **Testing Framework:** pytest, pytest-asyncio, httpx `AsyncClient`; Playwright for end-to-end
- **Test Approach:** Unit (domain functions), Integration (database and booking engine), API (FastAPI routes), MCP (tools through an MCP client), Audit (fixture sites), End-to-end
- **External Dependencies:** The LLM used by the fallback chat is replaced by a scripted stub. Third-party websites are replaced by local fixture sites. No test calls a live LLM or external service. The database is never mocked.

Test IDs match `L1SPEC.md` §15. Endpoints, tool names and file paths were checked against the code for `TRACE.md` and for TC-58 to TC-64; the older cases keep their original wording.

## 2. Test Environment and Setup

- **Prerequisites:** Python 3.11+; PostgreSQL 16+ (Docker); Playwright Chromium for audit and end-to-end tests.
- **Configuration:** `TEST_DATABASE_URL` (must differ from `DATABASE_URL`), `SESSION_SECRET`, `DEMO_MODE=true`. No real secrets.
- **Fixtures / Mocks:** `db` (migrated schema), `business` factory (offerings, rates, availability), `user` factory, `client` (httpx against the app), `mcp_client`, fixed `now`, fixture sites `before`, `after`, `mismatch`, `redirect-private`, scripted LLM.
- **Database / Storage:** Real PostgreSQL. Each test creates its own business. Concurrency tests use one connection per call and repeat 20 times.

## 3. Test Cases

All tests are **Priority: Required** unless marked Optional. "Fails if" is the failure condition.

### Unit

### TC-01 — Stay price

- **Requirement Reference:** UC-06, BR-04
- **Trace Reference:** EX-001, step 9
- **Type:** Unit
- **Priority:** Required
- **Purpose:** Total is the sum of nightly rates.
- **Preconditions:** Base rate AED 850.
- **Input:** 2027-01-15 to 2027-01-18, quantity 1.
- **Mocks / Stubs:** None.
- **Execution:** Call the pricing function.
- **Expected Result:** Three nights of 85,000 minor; total 255,000.
- **Failure Condition:** Any other total or breakdown.

### TC-02 — Rate override

- **Requirement Reference:** UC-02
- **Trace Reference:** EX-001, step 9
- **Type:** Unit
- **Priority:** Required
- **Purpose:** A date-range override applies only to its nights.
- **Preconditions:** Base rate plus an override covering one night.
- **Input:** A 3-night stay including that night.
- **Mocks / Stubs:** None.
- **Execution:** Price the stay.
- **Expected Result:** Override price on the covered night, base on the others.
- **Failure Condition:** Override applied to other nights or ignored.

### TC-03 — Commission saved

- **Requirement Reference:** BR-14
- **Trace Reference:** N/A
- **Type:** Unit
- **Priority:** Required
- **Purpose:** Commission formula in integer arithmetic.
- **Preconditions:** None.
- **Input:** 255,000 minor, 1,800 bps; channels `ai_agent`, `website`, `ota`.
- **Mocks / Stubs:** None.
- **Execution:** Call the commission function.
- **Expected Result:** 45,900 for `ai_agent`; 0 for the others.
- **Failure Condition:** Any other value, or float rounding drift.

### TC-04 — "Today" in business time zone

- **Requirement Reference:** BR-12, BR-13
- **Trace Reference:** EX-001, step 7
- **Type:** Unit
- **Priority:** Required
- **Purpose:** Date rules use the business's local date.
- **Preconditions:** `now` = 21 Dec 21:30 UTC; time zone Asia/Dubai.
- **Input:** Check-in 21 Dec and 22 Dec.
- **Mocks / Stubs:** Fixed clock.
- **Execution:** Validate both stays.
- **Expected Result:** 21 Dec rejected (`INVALID_DATES`); 22 Dec accepted.
- **Failure Condition:** UTC date used.

### TC-05 — Stay and capacity rules

- **Requirement Reference:** BR-13
- **Trace Reference:** EX-001, step 7
- **Type:** Unit
- **Priority:** Required
- **Purpose:** Reject invalid stays.
- **Preconditions:** `max_stay_nights` 30; capacity 4.
- **Input:** Check-out ≤ check-in; 31 nights; party of 5.
- **Mocks / Stubs:** None.
- **Execution:** Validate each.
- **Expected Result:** `INVALID_DATES`, `INVALID_DATES`, `CAPACITY_EXCEEDED`; 30 nights and party of 4 accepted.
- **Failure Condition:** Any invalid stay accepted or boundary rejected.

### TC-06 — Confirmation code

- **Requirement Reference:** BR-09
- **Trace Reference:** EX-001, step 10
- **Type:** Unit
- **Priority:** Required
- **Purpose:** Code format and lookup normalization.
- **Preconditions:** Prefix `SBH`.
- **Input:** 1,000 generated codes; `sbh 7k2m9q`.
- **Mocks / Stubs:** None.
- **Execution:** Generate and normalize.
- **Expected Result:** Each matches `^SBH-[2-9A-HJKMNP-Z]{6}$`; `sbh 7k2m9q` equals `SBH-7K2M9Q`.
- **Failure Condition:** Ambiguous characters (0, 1, I, L, O) or failed normalization.

### TC-07 — Idempotency fingerprint

- **Requirement Reference:** BR-08
- **Trace Reference:** EX-001, step 5
- **Type:** Unit
- **Priority:** Required
- **Purpose:** Same booking content gives the same fingerprint.
- **Preconditions:** None.
- **Input:** Two requests differing only in `special_requests` / `expected_total`; two differing in date; two differing in contact.
- **Mocks / Stubs:** None.
- **Execution:** Compute fingerprints.
- **Expected Result:** Equal in the first pair; different in the other two.
- **Failure Condition:** Opposite result.

### TC-08 — Crawler and agent identification

- **Requirement Reference:** BR-20, BR-11
- **Trace Reference:** EX-001, step 12
- **Type:** Unit
- **Priority:** Required
- **Purpose:** Recognize declared user agents only.
- **Preconditions:** Token list of L1SPEC §13.
- **Input:** GPTBot, ClaudeBot and PerplexityBot strings; a desktop browser string; client names `claude-ai`, `openai-mcp`, none.
- **Mocks / Stubs:** None.
- **Execution:** Identify each.
- **Expected Result:** Tokens mapped; browser → none; "Claude", "ChatGPT", "Unknown agent".
- **Failure Condition:** Browser identified as a crawler, or wrong mapping.

### TC-09 — Audit weights

- **Requirement Reference:** UC-01
- **Trace Reference:** N/A
- **Type:** Unit
- **Priority:** Required
- **Purpose:** Scoring is internally consistent.
- **Preconditions:** None.
- **Input:** Check definitions.
- **Mocks / Stubs:** None.
- **Execution:** Sum weights and criteria.
- **Expected Result:** Weights sum to 100; each check's criteria sum to its weight.
- **Failure Condition:** Any mismatch.

### Integration

### TC-10 — Inventory constraint

- **Requirement Reference:** BR-07
- **Trace Reference:** EX-001, step 10
- **Type:** Integration
- **Priority:** Required
- **Purpose:** The database refuses overbooking.
- **Preconditions:** Availability row with `units_total` 3.
- **Input:** Direct update to `units_booked` 4 and −1.
- **Mocks / Stubs:** None.
- **Execution:** Run both updates.
- **Expected Result:** Both rejected by the `CHECK` constraint.
- **Failure Condition:** Either update succeeds.

### TC-11 — Create booking

- **Requirement Reference:** UC-07, BR-05, BR-10, BR-11
- **Trace Reference:** EX-001, steps 5–10
- **Type:** Integration
- **Priority:** Required
- **Purpose:** Happy path of the booking transaction.
- **Preconditions:** Seeded Family Room with availability.
- **Input:** The EX-001 request, channel `ai_agent`.
- **Mocks / Stubs:** None.
- **Execution:** Call `create_booking`.
- **Expected Result:** One confirmed booking, total 255,000 minor, `payment_method` pay-at-property, channel recorded; `units_booked` +1 on exactly three nights.
- **Failure Condition:** Wrong rows changed, wrong total or channel.

### TC-12 — Price changed

- **Requirement Reference:** BR-06
- **Trace Reference:** EX-001, step 9
- **Type:** Integration
- **Priority:** Required
- **Purpose:** Price is revalidated at booking time.
- **Preconditions:** Rate changed after the total was computed.
- **Input:** Booking with the old `expected_total`.
- **Mocks / Stubs:** None.
- **Execution:** Call `create_booking`.
- **Expected Result:** `PRICE_CHANGED` with the current total; no booking, no inventory change.
- **Failure Condition:** Booking created or anything written.

### TC-13 — Availability changed

- **Requirement Reference:** BR-06
- **Trace Reference:** EX-001, step 8
- **Type:** Integration
- **Priority:** Required
- **Purpose:** Availability is revalidated at booking time.
- **Preconditions:** Last unit sold after the search.
- **Input:** Booking for the same stay.
- **Mocks / Stubs:** None.
- **Execution:** Call `create_booking`.
- **Expected Result:** `NO_AVAILABILITY`; nothing written.
- **Failure Condition:** Booking created.

### TC-14 — Concurrency, last unit

- **Requirement Reference:** BR-07, NFR-03
- **Trace Reference:** EX-001, step 8
- **Type:** Integration
- **Priority:** Required
- **Purpose:** No overbooking under concurrent requests.
- **Preconditions:** One unit free.
- **Input:** 20 simultaneous bookings by different guests.
- **Mocks / Stubs:** None.
- **Execution:** Run concurrently, 20 repetitions.
- **Expected Result:** Exactly 1 confirmed; 19 `NO_AVAILABILITY`; `units_booked = units_total`.
- **Failure Condition:** More than one success, or any other error.

### TC-15 — Concurrency, three units

- **Requirement Reference:** BR-07
- **Trace Reference:** EX-001, step 8
- **Type:** Integration
- **Priority:** Required
- **Purpose:** Exactly the available units are sold.
- **Preconditions:** Three units free.
- **Input:** 20 simultaneous bookings.
- **Mocks / Stubs:** None.
- **Execution:** Run concurrently.
- **Expected Result:** Exactly 3 confirmed.
- **Failure Condition:** Any other count.

### TC-16 — Idempotent replay

- **Requirement Reference:** BR-08
- **Trace Reference:** EX-001, step 6
- **Type:** Integration
- **Priority:** Required
- **Purpose:** Identical requests create one booking.
- **Preconditions:** Availability exists.
- **Input:** The same request twice in sequence; then 10 times concurrently.
- **Mocks / Stubs:** None.
- **Execution:** Call `create_booking`.
- **Expected Result:** One booking row; same confirmation code every time; replays flagged; inventory reduced once.
- **Failure Condition:** Two bookings or two decrements.

### TC-17 — Idempotency window expiry

- **Requirement Reference:** BR-08
- **Trace Reference:** EX-001, step 6
- **Type:** Integration
- **Priority:** Required
- **Purpose:** The window is 600 seconds.
- **Preconditions:** A booking exists.
- **Input:** The identical request at `now + 601 s`.
- **Mocks / Stubs:** Fixed clock.
- **Execution:** Call `create_booking`.
- **Expected Result:** A second, separate booking.
- **Failure Condition:** Replay returned.

### TC-18 — Booking lookup verification

- **Requirement Reference:** UC-08, BR-18
- **Trace Reference:** N/A
- **Type:** Integration
- **Priority:** Required
- **Purpose:** Lookup needs code and matching contact.
- **Preconditions:** A booking exists.
- **Input:** Right code + right email; right code + wrong contact; unknown code.
- **Mocks / Stubs:** None.
- **Execution:** Call `get_booking`.
- **Expected Result:** Booking with masked contact; identical `BOOKING_NOT_FOUND` for the other two.
- **Failure Condition:** Any data leaked, or different errors.

### TC-19 — Inventory invariant

- **Requirement Reference:** NFR-03
- **Trace Reference:** EX-001, step 10
- **Type:** Integration
- **Priority:** Required
- **Purpose:** Inventory always matches bookings.
- **Preconditions:** A mixed sequence of bookings.
- **Input:** N/A.
- **Mocks / Stubs:** None.
- **Execution:** Compare each row with summed confirmed quantities.
- **Expected Result:** Equal for every row.
- **Failure Condition:** Any difference.

### TC-20 — One source of truth

- **Requirement Reference:** UC-02, BR-01, BR-04, G4
- **Trace Reference:** N/A
- **Type:** Integration
- **Priority:** Required
- **Purpose:** A price change reaches every surface.
- **Preconditions:** AgentDesk enabled.
- **Input:** New base rate.
- **Mocks / Stubs:** None.
- **Execution:** Change the rate; read website, `index.md`, JSON-LD, `agent.json`, both read tools.
- **Expected Result:** All show the new price immediately.
- **Failure Condition:** Any surface shows the old price.

### TC-21 — Parity

- **Requirement Reference:** BR-02
- **Trace Reference:** N/A
- **Type:** Integration
- **Priority:** Required
- **Purpose:** Agent version states the same facts as the website.
- **Preconditions:** AgentDesk enabled.
- **Input:** Snapshot facts.
- **Mocks / Stubs:** None.
- **Execution:** Render the website (browser) and `index.md`.
- **Expected Result:** Every fact appears verbatim in both.
- **Failure Condition:** Any fact missing or altered.

### TC-25 — Analytics reconcile

- **Requirement Reference:** UC-11, BR-14, NFR-03
- **Trace Reference:** N/A
- **Type:** Integration
- **Priority:** Required
- **Purpose:** Dashboard numbers equal the underlying rows.
- **Preconditions:** Known bookings and events, including a cancelled booking.
- **Input:** Period 30d.
- **Mocks / Stubs:** None.
- **Execution:** Compute the summary.
- **Expected Result:** Channel sums equal totals; commission total equals the sum per booking; cancelled excluded; crawler visits, tool calls and bookings reported separately.
- **Failure Condition:** Any mismatch.

### TC-26 — Commission rate change

- **Requirement Reference:** UC-12
- **Trace Reference:** N/A
- **Type:** Integration
- **Priority:** Optional (Should)
- **Purpose:** Changing the rate recalculates.
- **Preconditions:** AI bookings exist.
- **Input:** Rate 1,800 → 2,000 bps.
- **Mocks / Stubs:** None.
- **Execution:** Read the summary before and after.
- **Expected Result:** Commission recomputed; revenue unchanged.
- **Failure Condition:** Stale figure.

### TC-27 — Seed and reset

- **Requirement Reference:** UC-13, NFR-08
- **Trace Reference:** N/A
- **Type:** Integration
- **Priority:** Required
- **Purpose:** Reset gives a known clean state.
- **Preconditions:** Any prior state.
- **Input:** Reset.
- **Mocks / Stubs:** None.
- **Execution:** Run the reset twice.
- **Expected Result:** 77 bookings, AED 120,950; AI 10 / AED 19,350; commission AED 3,483; 316 crawler visits; 70 tool calls; demo stay bookable for AED 2,550; AgentDesk disabled; under 60 s.
- **Failure Condition:** Any figure differs, or live bookings survive.

### TC-39 — Generality

- **Requirement Reference:** GEN-01, GEN-02, GEN-03, GEN-04, G5
- **Trace Reference:** N/A
- **Type:** Integration
- **Priority:** Required
- **Purpose:** The model fits a `time_slot` vertical.
- **Preconditions:** Hotel and clinic templates.
- **Input:** A `time_slot` availability row and booking; tool definitions for both verticals.
- **Mocks / Stubs:** None.
- **Execution:** Insert rows; build tool definitions.
- **Expected Result:** Rows accepted; mixed date/slot row rejected; identical tool names with vertical labels.
- **Failure Condition:** Schema change needed or names differ.

### API

### TC-22 — No cloaking

- **Requirement Reference:** BR-03
- **Trace Reference:** N/A
- **Type:** API
- **Priority:** Required
- **Purpose:** Content does not depend on the caller.
- **Preconditions:** AgentDesk enabled.
- **Input:** `GET /sites/{slug}` and `/sites/{slug}/index.md` as a browser and as `GPTBot`.
- **Mocks / Stubs:** None.
- **Execution:** Compare bodies.
- **Expected Result:** Identical.
- **Failure Condition:** Any difference.

### TC-23 — Enable / disable

- **Requirement Reference:** UC-03
- **Trace Reference:** EX-001, step 1
- **Type:** API
- **Priority:** Required
- **Purpose:** One switch publishes the agent-ready version.
- **Preconditions:** Seeded business.
- **Input:** `PUT /api/businesses/{slug}/agent-ready` false, then true.
- **Mocks / Stubs:** None.
- **Execution:** Request `llms.txt`, `index.md`, `agent.json`, MCP endpoint in each state.
- **Expected Result:** 404 when disabled; 200 without credentials when enabled.
- **Failure Condition:** Published while disabled, or login required.

### TC-24 — Crawler visit logging

- **Requirement Reference:** UC-04, BR-20
- **Trace Reference:** N/A
- **Type:** API
- **Priority:** Required
- **Purpose:** Known crawler visits are logged.
- **Preconditions:** AgentDesk enabled.
- **Input:** Requests as `ClaudeBot` and as a browser.
- **Mocks / Stubs:** None.
- **Execution:** Request the website and `index.md`.
- **Expected Result:** One `crawler_visit` event per bot request with token and path; none for the browser.
- **Failure Condition:** Browser logged or bot missed.

### TC-28 — Access control and isolation

- **Requirement Reference:** NFR-04
- **Trace Reference:** N/A
- **Type:** API
- **Priority:** Required
- **Purpose:** Owner routes are protected and tenant-scoped.
- **Preconditions:** Two accounts.
- **Input:** Every owner and admin route without a session; with a session of the other account; reset as non-admin.
- **Mocks / Stubs:** None.
- **Execution:** Call each route.
- **Expected Result:** 401 without session; 404 for the other account; 403 for reset.
- **Failure Condition:** Any data returned.

### TC-29 — Rate limit

- **Requirement Reference:** BR-19
- **Trace Reference:** EX-001, step 4
- **Type:** API
- **Priority:** Required
- **Purpose:** Agent tools are rate limited.
- **Preconditions:** `create_booking` limit 10 per minute.
- **Input:** 11 calls in one window.
- **Mocks / Stubs:** Fixed clock.
- **Execution:** Call the tool.
- **Expected Result:** 11th returns `RATE_LIMITED`; next window allowed.
- **Failure Condition:** No limit applied.

### MCP

### TC-33 — Tool list

- **Requirement Reference:** BR-16, GEN-03, UC-05 to UC-08
- **Trace Reference:** EX-001, steps 2–3
- **Type:** API
- **Priority:** Required
- **Purpose:** The MCP contract is as specified.
- **Preconditions:** AgentDesk enabled.
- **Input:** `tools/list`.
- **Mocks / Stubs:** None.
- **Execution:** List tools through an MCP client.
- **Expected Result:** Exactly `get_business_information`, `search_availability`, `create_booking`, `get_booking`; input schemas as L1SPEC §8; `create_booking` description requires explicit customer confirmation.
- **Failure Condition:** Missing tool, changed schema or missing instruction.

### TC-34 — Confirmation required

- **Requirement Reference:** BR-16
- **Trace Reference:** EX-001, step 5
- **Type:** API
- **Priority:** Required
- **Purpose:** No booking without confirmation.
- **Preconditions:** Availability exists.
- **Input:** EX-001 request with `customer_confirmed: false`.
- **Mocks / Stubs:** None.
- **Execution:** Call `create_booking`.
- **Expected Result:** `CONFIRMATION_REQUIRED`; no booking.
- **Failure Condition:** Booking created.

### TC-35 — Wrong expected total

- **Requirement Reference:** BR-06
- **Trace Reference:** EX-001, step 9
- **Type:** API
- **Priority:** Required
- **Purpose:** Price check through the tool.
- **Preconditions:** Total is 2,550.
- **Input:** `expected_total: 2400`.
- **Mocks / Stubs:** None.
- **Execution:** Call `create_booking`.
- **Expected Result:** `PRICE_CHANGED` with `current_total` 2550.
- **Failure Condition:** Booking created.

### TC-36 — Duplicate tool call

- **Requirement Reference:** BR-08
- **Trace Reference:** EX-001, step 6
- **Type:** API
- **Priority:** Required
- **Purpose:** Idempotency through the tool.
- **Preconditions:** None.
- **Input:** EX-001 request twice.
- **Mocks / Stubs:** None.
- **Execution:** Call `create_booking` twice.
- **Expected Result:** Same confirmation code; second has `idempotent_replay: true`.
- **Failure Condition:** Two bookings.

### TC-37 — Tool-call events

- **Requirement Reference:** NFR-07, BR-17, UC-05
- **Trace Reference:** EX-001, step 12
- **Type:** API
- **Priority:** Required
- **Purpose:** Every tool call is logged without personal data.
- **Preconditions:** None.
- **Input:** Info, search, booking and lookup calls.
- **Mocks / Stubs:** None.
- **Execution:** Read `agent_events`.
- **Expected Result:** One event per call with tool, status, duration and agent name; no name, email, phone, special request or full code.
- **Failure Condition:** Missing event or personal data present.

### TC-38 — Unknown business

- **Requirement Reference:** GEN-05
- **Trace Reference:** EX-001, step 1
- **Type:** API
- **Priority:** Required
- **Purpose:** Each business has its own endpoint.
- **Preconditions:** None.
- **Input:** `POST /mcp/no-such-business`.
- **Mocks / Stubs:** None.
- **Execution:** Send a tool call.
- **Expected Result:** HTTP 404; never 401.
- **Failure Condition:** Any other status.

### TC-40 — Fallback chat

- **Requirement Reference:** NFR-01
- **Trace Reference:** EX-001
- **Type:** API
- **Priority:** Required
- **Purpose:** The fallback client completes a booking with the same tools.
- **Preconditions:** `DEMO_MODE=true`.
- **Input:** A scripted conversation.
- **Mocks / Stubs:** Scripted LLM (fixed tool-call sequence).
- **Execution:** `POST /api/demo/chat`.
- **Expected Result:** A booking with channel `ai_agent`.
- **Failure Condition:** Booking not created, or tools bypassed.

### Audit

### TC-30 — SSRF protection

- **Requirement Reference:** NFR-04
- **Trace Reference:** N/A
- **Type:** Validation
- **Priority:** Required
- **Purpose:** The audit cannot reach private addresses.
- **Preconditions:** Fixture servers.
- **Input:** Private and loopback IPs, metadata address, redirect to a private IP, oversized body, unresponsive server.
- **Mocks / Stubs:** Local fixture servers.
- **Execution:** Run the safe fetch.
- **Expected Result:** Private targets refused; body cut at the limit; timeout ends the fetch.
- **Failure Condition:** Any request reaches a private address.

### TC-31 — Audit scores

- **Requirement Reference:** UC-01, UC-03, G3
- **Trace Reference:** N/A
- **Type:** Integration
- **Priority:** Required
- **Purpose:** Scores follow from the rules.
- **Preconditions:** `before` and `after` fixture sites.
- **Input:** Both URLs.
- **Mocks / Stubs:** Fixture sites.
- **Execution:** Run the audit on each.
- **Expected Result:** Before: C1 8, C5 10, C6 10, others 0, total 28. After: 8, 14, 12, 6, 10, 10, 20, 12, total 92. Each failed check has an explanation and a fix.
- **Failure Condition:** Any score differs.

### TC-32 — Parity check

- **Requirement Reference:** BR-02
- **Trace Reference:** N/A
- **Type:** Integration
- **Priority:** Required
- **Purpose:** The audit detects a differing fact.
- **Preconditions:** `mismatch` fixture (agent version states a different price).
- **Input:** Fixture URL.
- **Mocks / Stubs:** Fixture site.
- **Execution:** Run the audit.
- **Expected Result:** C8 = 0 and names the fact.
- **Failure Condition:** C8 passes.

### End-to-end

### TC-41 — Mobile website

- **Requirement Reference:** NFR-06
- **Trace Reference:** N/A
- **Type:** Integration
- **Priority:** Required
- **Purpose:** The website works on mobile.
- **Preconditions:** Running app.
- **Input:** Viewport 390 × 844.
- **Mocks / Stubs:** None.
- **Execution:** Open `/sites/{slug}` in Playwright.
- **Expected Result:** No horizontal scroll; rooms, prices and Book visible.
- **Failure Condition:** Horizontal scroll or hidden content.

### TC-42 — Primary demo flow

- **Requirement Reference:** G1, G2, G3, G4, AC-001 to AC-004
- **Trace Reference:** EX-001 (steps 8–9 of this test)
- **Type:** Integration (end-to-end)
- **Priority:** Required
- **Purpose:** The L0 demo script works as one automated test.
- **Preconditions:** Running app, `DEMO_MODE=true`.
- **Input:** Demo stay 15–18 January 2027, 4 guests.
- **Mocks / Stubs:** None (an MCP client plays the assistant).
- **Execution:** (1) Reset; audit → (2) enable AgentDesk → (3) audit again → (4) read `agent.json`, connect to the MCP endpoint → (5) `get_business_information` → (6) `search_availability` → (7) `create_booking` without confirmation → (8) `create_booking` confirmed with `expected_total` 2550 → (9) `get_booking` → (10) open dashboard → (11) read commission.
- **Expected Result:** 28; 92; four tools; Family Room total 2550; step 7 refused; booking confirmed with code `SBH-XXXXXX`; lookup works only with the right contact; dashboard shows the AI booking within 5 s; commission saved AED 459.
- **Failure Condition:** Any step fails.

### TC-43 — Nearest alternatives

- **Requirement Reference:** UC-06 (Should)
- **Trace Reference:** N/A
- **Type:** Integration
- **Priority:** Required (feature is built)
- **Purpose:** A sold-out search offers the nearest dates that can be booked.
- **Preconditions:** One offering with 1 unit; the stay 15–18 January 2027 is booked.
- **Input:** Search the same stay; search for today; search for 9 guests.
- **Mocks / Stubs:** None.
- **Execution:** Call `search_availability`, then book the first alternative.
- **Expected Result:** `available` empty; `alternatives` = stays of the same length starting 12, 18 and 11 January (closest first, earlier before later), each with `offering_id` and `total`; the first can be booked; none starts in the past; none when the party exceeds capacity; empty when something is available.
- **Failure Condition:** An alternative that cannot be booked, starts in the past, or is ordered differently.

### TC-44 — Website booking page

- **Requirement Reference:** UC-10 (Should), NFR-06
- **Trace Reference:** N/A
- **Type:** API and browser
- **Priority:** Required (feature is built)
- **Purpose:** A visitor books on the website through the public API.
- **Preconditions:** Seeded demo data; running app for the browser part.
- **Input:** Stay 15–18 January 2027, 4 guests, name and email.
- **Mocks / Stubs:** None.
- **Execution:** GET `/sites/{slug}` and `/sites/{slug}/book`; in Playwright at 390 px: search, choose Family Room, enter details, tick the confirmation, submit.
- **Expected Result:** Home page links to the booking page; page returns 200 (404 for an unknown business); booking is confirmed with a code `SBH-XXXXXX` and channel `website`; no horizontal scroll; a sold-out public search returns three alternatives.
- **Failure Condition:** No link, booking not created, channel not `website`, or horizontal scroll.

### TC-45 — Slot search

- **Requirement Reference:** UC-14 (Could), GEN-01
- **Trace Reference:** N/A
- **Type:** Integration
- **Priority:** Required (feature is built)
- **Purpose:** An appointment business lists free times with a price.
- **Preconditions:** Clinic with one 60-minute service (AED 350) and slots at 09:00, 10:00 and 11:00 on 15 January 2027.
- **Input:** `date` 2027-01-15; the day before; a past date.
- **Mocks / Stubs:** None.
- **Execution:** Call `search_availability` with `date`.
- **Expected Result:** Three slots with local start times (`2027-01-15T09:00+04:00` …), `total` 350, `duration_minutes` 60; the day before: `NOT_PUBLISHED` and `alternatives[0].date` = 2027-01-15; past date: `INVALID_DATES`.
- **Failure Condition:** Wrong times, price or reason.

### TC-46 — Slot booking

- **Requirement Reference:** UC-14 (Could), BR-05, BR-06, BR-08, BR-13, BR-16, BR-18
- **Trace Reference:** N/A
- **Type:** Integration
- **Priority:** Required (feature is built)
- **Purpose:** The booking transaction works for one appointment time.
- **Preconditions:** Clinic as in TC-45.
- **Input:** `slot_start` 2027-01-15T09:00, 1 person, `expected_total` 350, confirmed.
- **Mocks / Stubs:** None.
- **Execution:** Create; repeat with the same time written in UTC; book the same time as another customer; look up; list for the owner; cancel as owner. Then one change at a time: unknown time, past time, no `slot_start`, unparsable time, wrong total, 2 people, not confirmed. Also send `slot_start` to a hotel and `date` to a hotel search.
- **Expected Result:** Confirmed with `slot_start`/`slot_end` and no `check_in`; only that slot's `units_booked` is 1; repeat is an idempotent replay; second customer gets `NO_AVAILABILITY`; cancel releases the slot. Changes give `NO_AVAILABILITY`, `INVALID_DATES`, `VALIDATION_ERROR`, `VALIDATION_ERROR`, `PRICE_CHANGED`, `CAPACITY_EXCEEDED`, `CONFIRMATION_REQUIRED`, and write nothing. Wrong fields for the booking mode give `VALIDATION_ERROR`.
- **Failure Condition:** Any other outcome, or inventory changed by a refused booking.

### TC-47 — Concurrent slot bookings

- **Requirement Reference:** BR-07, NFR-03
- **Trace Reference:** N/A
- **Type:** Integration
- **Priority:** Required (feature is built)
- **Purpose:** One appointment time is never sold twice.
- **Preconditions:** Clinic with one slot, 1 unit.
- **Input:** 20 different customers, same slot.
- **Mocks / Stubs:** None.
- **Execution:** Run 20 `create_booking` calls in parallel.
- **Expected Result:** Exactly 1 succeeds; the others get `NO_AVAILABILITY`; `units_booked` = 1.
- **Failure Condition:** More than one success.

### TC-48 — Appointment business on every surface

- **Requirement Reference:** UC-14 (Could), GEN-03, GEN-04, BR-02
- **Trace Reference:** N/A
- **Type:** API
- **Priority:** Required (feature is built)
- **Purpose:** The same four tools and the public files serve an appointment business.
- **Preconditions:** Clinic as in TC-45, AgentDesk enabled.
- **Input:** MCP calls; `index.md`; website.
- **Mocks / Stubs:** None.
- **Execution:** `tools/list`; `get_business_information`; `search_availability` with `date`; `create_booking` with `slot_start`; `search_availability` with stay dates; read the files; render JSON-LD.
- **Expected Result:** Tool names unchanged; schemas accept `check_in`/`check_out` and `date`/`slot_start`, only `party_size` (search) and `offering_id`, `party_size`, `expected_total`, `customer`, `customer_confirmed` (booking) are required; mode `time_slot`; price text `AED 350 per appointment`; booking confirmed; stay dates refused with `VALIDATION_ERROR`; markdown has "Services and rates" and "Duration: 60 minutes" and every fact; JSON-LD uses `makesOffer` with a `Service`, not `containsPlace`; website says "Services and rates".
- **Failure Condition:** Hotel wording or hotel-only fields on an appointment business.

### TC-49 — Seeded clinic

- **Requirement Reference:** UC-13, UC-14 (Could)
- **Trace Reference:** N/A
- **Type:** Integration
- **Priority:** Required (feature is built)
- **Purpose:** The seed adds a bookable clinic and leaves the hotel figures unchanged.
- **Preconditions:** `DEMO_MODE=true`.
- **Input:** Seed.
- **Mocks / Stubs:** None.
- **Execution:** Seed; read both businesses; search tomorrow at the clinic; book the first slot.
- **Expected Result:** Clinic `marina-smile-dental-clinic`: `clinic`, `time_slot`, same account, 0 bookings; hotel still 77 bookings / AED 120,950; three services available; booking code starts `MSD-`.
- **Failure Condition:** Hotel figures change or the clinic cannot be booked.

### TC-50 — Add a website

- **Requirement Reference:** UC-02, NFR-04 (dashboard: adding a website is Should)
- **Trace Reference:** N/A
- **Type:** API and browser
- **Priority:** Required (feature is built)
- **Purpose:** An owner adds a website with a business and an offering, and can publish it.
- **Preconditions:** Two accounts with one user each.
- **Input:** Name, vertical, address, city, country, time zone, currency, email; then an offering with capacity, units, base rate.
- **Mocks / Stubs:** None.
- **Execution:** POST `/api/websites` without session, without CSRF token, then correctly, twice; POST `/api/businesses/{slug}/offerings`; enable AgentDesk before and after adding the offering; search; read the calendar; repeat as the other account; send invalid bodies.
- **Expected Result:** 401/403 without session or token; 201 with slug from the name (second one gets a different slug); booking mode from the vertical; email normalized; hosted website returns 200; enabling with no offering is 409; a clinic service gets eight 60-minute slots a day (09:00–17:00) and a hotel offering 60 nights; duplicate offering name gets a `-2` slug; other account gets 404; unknown time zone, currency, vertical, 3-letter country, empty name, no contact, bad email or an unknown field give 400.
- **Failure Condition:** A business created in another account, or an invalid body accepted.

### TC-51 — Arabic agent-ready content

- **Requirement Reference:** BR-21 (Should), BR-02
- **Trace Reference:** N/A
- **Type:** API
- **Priority:** Required (feature is built)
- **Purpose:** Arabic content translates text and never numbers, prices, times or identifiers.
- **Preconditions:** Seeded demo data, AgentDesk enabled.
- **Input:** `index.ar.md`; `get_business_information` with `language: ar`.
- **Mocks / Stubs:** None.
- **Execution:** Build the English and Arabic snapshots; GET both markdown files; call the tool.
- **Expected Result:** Same offering ids; Arabic names, descriptions, policies, labels and fixed wording; `AED 850`, `AED 1,400`, `family-room`, `15:00`, `12:00`, `48`, phone, email, MCP URL and tool names unchanged; no English policy sentence, offering name or fixed label remains; every Arabic fact is in the Arabic markdown; `Content-Language: ar`; English file unchanged.
- **Failure Condition:** A translated number or identifier, or English text left in the Arabic file.

### TC-52 — Stale translations are dropped

- **Requirement Reference:** BR-21 (Should), BR-02
- **Trace Reference:** N/A
- **Type:** API
- **Priority:** Required (feature is built)
- **Purpose:** After an English edit no language states the old fact.
- **Preconditions:** Seeded demo data, AgentDesk enabled, owner signed in.
- **Input:** Change the check-in policy to 14:00, rename Family Room, change the tagline; save Deluxe King's name unchanged.
- **Mocks / Stubs:** None.
- **Execution:** PUT policy, PATCH offering, PATCH business; GET `index.ar.md`.
- **Expected Result:** The Arabic file shows the new English texts and no `15:00`; untouched translations remain; saving an unchanged value keeps its translation.
- **Failure Condition:** The Arabic file still states 15:00 or the old name.

### TC-53 — Cancel booking

- **Requirement Reference:** UC-09 (Could), BR-07, BR-16, BR-18
- **Trace Reference:** N/A
- **Type:** Integration, MCP
- **Priority:** Required (feature is built)
- **Purpose:** A booking is cancelled only inside the free-cancellation period, with customer confirmation and the matching contact, and its inventory is released.
- **Preconditions:** Business with 3 units and a 48-hour cancellation policy; one confirmed 3-night booking for 2027-01-15.
- **Input:** Cancel at the deadline (2027-01-13 15:00 Dubai time); one minute later; with `customer_confirmed` false; with another contact; as the owner after the deadline; through the `cancel_booking` tool.
- **Mocks / Stubs:** None. The tool is registered only when `ENABLE_CANCEL_BOOKING_TOOL` is true at start-up, so the tool test builds an MCP server with the flag on.
- **Execution:** Call `cancel_booking` and `cancel_booking_as_owner` in `services/booking`; list tools with the flag off; call the tool with the flag on.
- **Expected Result:** At the deadline: status `cancelled`, booked units 0, a repeat changes nothing, and the same customer can book the dates again. After the deadline: `CANCELLATION_NOT_ALLOWED`, booking still confirmed. Not confirmed: `CONFIRMATION_REQUIRED`. Wrong contact: `BOOKING_NOT_FOUND`. The owner may cancel after the deadline. Flag off: the tool is not listed. Flag on: the tool is listed as destructive, refuses without confirmation, then cancels, and both calls are recorded as agent events.
- **Failure Condition:** Inventory stays booked after a cancellation, a late or unconfirmed cancellation succeeds, or the tool is offered while the flag is off.

### TC-54 — Audit of another public URL

- **Requirement Reference:** UC-01 (Should part), NFR-04
- **Trace Reference:** N/A
- **Type:** End-to-end, API
- **Priority:** Required (feature is built)
- **Purpose:** A URL that is not the business's own site is audited and scored without changing the business's readiness.
- **Preconditions:** Live test server; business A (AgentDesk off) with a signed-in owner; business B published on the same server.
- **Input:** `POST /api/businesses/{A}/audits` with `url` = B's hosted site; the same request with `http://192.168.1.10/`.
- **Mocks / Stubs:** None. The target is a page of the local test server, so no external site is called.
- **Execution:** Start the audit, poll `GET .../audits/{audit_id}` until it finishes, then `GET .../readiness`.
- **Expected Result:** 202 with `is_own_site` false; the audit completes with checks C1 to C8 and `total_score` equal to their sum; readiness of A still has no score. The private address is refused with 422 `URL_NOT_ALLOWED` and no audit row is stored.
- **Failure Condition:** The audit of another URL sets the readiness score, or a private address is fetched.

### TC-55 — Availability edits

- **Requirement Reference:** UC-02 (Should), BR-07
- **Trace Reference:** N/A
- **Type:** API
- **Priority:** Required (feature is built)
- **Purpose:** The owner changes units for a date range, never below what is booked.
- **Preconditions:** Business with 3 units per night; owner signed in.
- **Input:** `PUT /api/businesses/{slug}/availability` with 5 units for 2 nights; 1 unit over nights where 2 are booked; `date_to` before `date_from`; `units_total` −1; an unknown `offering_id`.
- **Mocks / Stubs:** None.
- **Execution:** PUT, then read the calendar and search availability.
- **Expected Result:** 200 and the calendar and the public search show 5 units on the edited nights only. Below booked: 409 `CONFLICT`, nothing changed. Invalid range or units: 400 `VALIDATION_ERROR`. Unknown offering: 404 `OFFERING_NOT_FOUND`.
- **Failure Condition:** Units fall below booked units, or a refused edit changes a night.

### TC-56 — Health

- **Requirement Reference:** NFR-07
- **Trace Reference:** N/A
- **Type:** API
- **Priority:** Required
- **Purpose:** The liveness endpoint reports the application and the database.
- **Preconditions:** Application and database running.
- **Input:** `GET /health`.
- **Mocks / Stubs:** None.
- **Execution:** Send the request without a session.
- **Expected Result:** 200 with `status` ok, `database` ok and the application version.
- **Failure Condition:** Another status, or a missing field.

### TC-57 — Unknown business and missing language

- **Requirement Reference:** GEN-05, BR-21 (Should)
- **Trace Reference:** N/A
- **Type:** API
- **Priority:** Required
- **Purpose:** Public routes answer 404 for a business that does not exist and for a language the business does not have.
- **Preconditions:** A published business whose only language is English.
- **Input:** The public snapshot, hosted site, booking page, `llms.txt`, `index.md`, `agent.json` and availability search for slug `no-such-business`; `index.ar.md` of the English-only business.
- **Mocks / Stubs:** None.
- **Execution:** Send each request.
- **Expected Result:** 404 for every unknown-business request (code `NOT_FOUND` on the API). `index.md` is 200 and `index.ar.md` is 404 for the English-only business.
- **Failure Condition:** Any of these requests returns content.

### MCP hardening

Implemented in `backend/tests/test_mcp_hardening.py`. All passing on 2026-12-23.

### TC-58 — Strict customer confirmation

- **Requirement Reference:** BR-16, UC-07, UC-09
- **Trace Reference:** EX-001, steps 2 and 5
- **Type:** MCP, API
- **Priority:** Required
- **Purpose:** Only the JSON boolean `true` confirms a booking or a cancellation.
- **Preconditions:** A published business with a free Family Room.
- **Input:** The EX-001 request with `customer_confirmed` set to `true`, `false`, `"yes"`, `"true"`, `"1"`, `1`, `null`, and missing. The same values on `POST /api/public/businesses/{slug}/bookings` and on `cancel_booking`.
- **Mocks / Stubs:** None.
- **Execution:** `tools/call` through `/mcp/{slug}`; the public booking route; `cancel_booking` on a server built with the flag on.
- **Expected Result:** `true` books. `false` gives `CONFIRMATION_REQUIRED`. Every other value gives `VALIDATION_ERROR` with `customer_confirmed` in `details.issues` (HTTP 400 on the public route). No booking, guest or inventory change in any refused case.
- **Failure Condition:** A booking exists after anything but `true`.

### TC-59 — Structured validation errors

- **Requirement Reference:** L1SPEC §8, §8.5, UC-06, UC-07
- **Trace Reference:** EX-001, steps 2–3
- **Type:** MCP
- **Priority:** Required
- **Purpose:** Invalid arguments are answered in the L1 error format, not as raw validator text.
- **Preconditions:** A published business.
- **Input:** Ten invalid calls across the four tools: missing, mistyped and out-of-range arguments, an unknown field inside `customer`. Also `customer` sent as a JSON string.
- **Mocks / Stubs:** None.
- **Execution:** `tools/call` through `/mcp/{slug}`.
- **Expected Result:** `isError: true`; `error` has exactly `code`, `message`, `retryable`, `details`; `code = VALIDATION_ERROR`; `details.issues` names the field; the message names the tool and says to call it again. No Pydantic text, stack trace or submitted value. `PRICE_CHANGED`, `INVALID_DATES`, `BOOKING_NOT_FOUND` and `NO_AVAILABILITY` are unchanged. A `customer` JSON string is still accepted.
- **Failure Condition:** Raw validator text, a leaked value, or a changed business error code.

### TC-60 — Rejected calls are logged

- **Requirement Reference:** NFR-07, BR-17, BR-19, L1SPEC §8.6
- **Trace Reference:** EX-001, steps 2 and 12
- **Type:** MCP
- **Priority:** Required
- **Purpose:** Every call writes exactly one event, including calls refused before a tool runs.
- **Preconditions:** Two published businesses.
- **Input:** One valid search, the same invalid search twice, a booking with a non-boolean confirmation and an unknown `card_number` argument, an unknown tool, a 300-character tool name containing `<script>`.
- **Mocks / Stubs:** `rate_limit.consume` forced to refuse in one test.
- **Execution:** `tools/call`, then read `agent_events`.
- **Expected Result:** Six events in order, one per call. Rejected ones have `status = error`, `error_code = VALIDATION_ERROR`, the caller's agent name, no booking, and a summary of `{rejected, fields}` (field names only) or `{rejected: "unknown_tool"}`. The long tool name is stored as a safe placeholder. No name, email, card number or confirmation code in any event. Nothing is logged on the other business. When the limit is reached the answer and the event are `RATE_LIMITED`.
- **Failure Condition:** Missing or duplicate event, an event on another business, or personal data in an event.

### TC-61 — Unknown arguments and unknown tools

- **Requirement Reference:** L1SPEC §8, BR-11, NFR-04, UC-09
- **Trace Reference:** EX-001, step 2
- **Type:** MCP
- **Priority:** Required
- **Purpose:** Every published tool refuses arguments it does not define; operations that are not tools cannot be reached.
- **Preconditions:** A published business; for `cancel_booking`, a server built with the flag on.
- **Input:** Valid arguments plus `channel: "website"` for each of the four tools; `force: true` for `cancel_booking`; calls to `cancel_booking` (flag off), `update_rate`, `set_agent_ready`, `reset_demo`, `delete_booking`, `list_bookings`.
- **Mocks / Stubs:** None.
- **Execution:** `tools/list` and `tools/call`.
- **Expected Result:** Every `inputSchema` (and `Customer`) has `additionalProperties: false`. An unknown argument gives `VALIDATION_ERROR` with the issue "Unknown argument." and nothing is booked. Valid arguments still work on every tool. Four tools with the flag off, five with it on. An unknown tool gives `VALIDATION_ERROR` with `details.reason = "unknown_tool"` and `details.available_tools`; the booking, the rate and the enable switch are unchanged.
- **Failure Condition:** An unknown argument is accepted or ignored, or a non-tool operation changes data.

### TC-62 — Server capabilities

- **Requirement Reference:** L1SPEC §5
- **Trace Reference:** None
- **Type:** MCP
- **Priority:** Required
- **Purpose:** The server advertises only what it serves.
- **Preconditions:** A published business.
- **Input:** `initialize`, `resources/list`, `resources/templates/list`, `prompts/list`, `tools/list`. The `listChanged` value and the other unserved methods are in TC-72.
- **Mocks / Stubs:** None.
- **Execution:** JSON-RPC through `/mcp/{slug}`.
- **Expected Result:** `capabilities` is `{"tools": {"listChanged": false}}`; the resource and prompt methods answer JSON-RPC `-32601`; `tools/list` returns four tools.
- **Failure Condition:** A prompts or resources capability is advertised.

### TC-63 — Fallback chat error handling

- **Requirement Reference:** NFR-01
- **Trace Reference:** None
- **Type:** API
- **Priority:** Required
- **Purpose:** The chat fails with a controlled error, never an unhandled one.
- **Preconditions:** `DEMO_MODE=true`; a signed-in user for the route test.
- **Input:** A published business; an unknown slug; an unpublished business; an MCP endpoint that refuses the connection, times out, answers 500, 502, non-JSON, or a JSON-RPC error; an LLM that calls an unknown tool and then books with `customer_confirmed: "yes"`.
- **Mocks / Stubs:** Scripted LLM; an HTTP transport with canned responses (`httpx2.MockTransport`) for the failing endpoint.
- **Execution:** `chat.run_chat` against the live test server, and `POST /api/demo/chat`.
- **Expected Result:** Published business: normal reply. Unknown or unpublished: `NOT_FOUND`, HTTP 404. Unreachable or failing endpoint: `TEMPORARILY_UNAVAILABLE`, HTTP 503. The response has `code`, `message`, `details`, `request_id` and no internal detail. A failing tool call is returned to the LLM as an error and nothing is booked.
- **Failure Condition:** HTTP 500, a stack trace, or an internal address in the response.

### TC-64 — Chat provider setting

- **Requirement Reference:** L1SPEC §4, NFR-01
- **Trace Reference:** None
- **Type:** API
- **Priority:** Required
- **Purpose:** `CHAT_PROVIDER` selects the LLM provider.
- **Preconditions:** No `OPENAI_API_KEY`.
- **Input:** `CHAT_PROVIDER=OpenAI`; `CHAT_PROVIDER=some-other-llm`.
- **Mocks / Stubs:** None; no LLM is called.
- **Execution:** `chat.run_chat` without an injected LLM.
- **Expected Result:** `openai` (any case) reaches the OpenAI client and reports the missing key. Another value gives `TEMPORARILY_UNAVAILABLE` naming `CHAT_PROVIDER`.
- **Failure Condition:** The setting is ignored.

### TC-65 — Official MCP client SDK

- **Requirement Reference:** G1 (mechanism), GEN-05, L1SPEC §5
- **Trace Reference:** EX-001
- **Type:** Integration (real HTTP, local)
- **Priority:** Required
- **Purpose:** A standard MCP client can negotiate, discover and use the endpoint.
- **Preconditions:** Live test server; two published businesses.
- **Input:** `mcp.client.Client` connected to `/mcp/{slug}`.
- **Mocks / Stubs:** None.
- **Execution:** Connect, list tools, search, book with `customer_confirmed: "yes"`, book with `true`, look the booking up on the other business.
- **Expected Result:** Capabilities are `tools` only; four tools; total 2550; the string confirmation is refused; one booking; the other business answers `BOOKING_NOT_FOUND`.
- **Failure Condition:** The client cannot connect, or any result differs.

### TC-71 — Fallback chat as an MCP client

- **Requirement Reference:** L1SPEC §4, NFR-01; BR-06, BR-07, BR-08, BR-16 (unchanged through the chat)
- **Trace Reference:** `TRACE.md` "Fallback chat as an MCP client"; EX-001
- **Type:** Integration (real HTTP, local)
- **Priority:** Required
- **Purpose:** The chat loads and calls its tools through the MCP Python client SDK, on our own endpoint.
- **Preconditions:** Live test server; published businesses; no API key.
- **Input:** Scripted LLM steps: no tool; information, search, booking, lookup; invalid arguments, string confirmation, `false` confirmation, wrong total, unknown argument, unknown tool; the same booking twice and a second guest for the last unit.
- **Mocks / Stubs:** Scripted LLM only. Failures are injected at the HTTP transport (`httpx2.MockTransport`, a transport that drops `tools/call`, a port nothing listens on). A second MCP server with `cancel_booking` enabled is served in-process for the discovery case.
- **Execution:** `chat.run_chat`, `chat.chat_session`, and `POST /api/demo/chat`.
- **Expected Result:** Protocol `2026-07-28` negotiated; capabilities `{"tools": {"listChanged": false}}`; the LLM receives the four tools from `tools/list` (five from the server with cancellation; `chat.py` names no tool); bookings are made and logged as "AgentDesk demo chat"; every tool error reaches the LLM in the L1 §8 format and nothing is written; a repeat returns the same booking and the last unit is sold once; unknown or unpublished business `NOT_FOUND` (404); unreachable server, timeout and a connection lost during a tool call `TEMPORARILY_UNAVAILABLE` (503); an LLM failure is raised as itself; the session and HTTP client are closed on every path; a booking of one business is not found on another; two chats at once stay on their own business.
- **Failure Condition:** A tool is called without the MCP client, the tool list is fixed in the chat, a session is left open, or any result differs.

### TC-72 — Capability advertisement

- **Requirement Reference:** L1SPEC §5
- **Trace Reference:** None
- **Type:** MCP; Integration (real HTTP, local)
- **Priority:** Required
- **Purpose:** The advertised capabilities match what the server does.
- **Preconditions:** A published business; live test server for the SDK client.
- **Input:** `initialize` with `2025-03-26` and `2025-06-18`; `tools/list`; the unserved methods; the SDK client in `auto` and `legacy` mode.
- **Mocks / Stubs:** None.
- **Execution:** JSON-RPC through `/mcp/{slug}`; `mcp.client.Client`.
- **Expected Result:** Capabilities are exactly `{"tools": {"listChanged": false}}` in every case; `tools/list` returns the four tools after `initialize`; `subscriptions/listen`, `resources/*`, `prompts/*`, `logging/setLevel` and `completion/complete` answer `-32601`; the SDK client negotiates `2026-07-28` (`auto`) and `2025-11-25` (`legacy`), lists the tools and searches (total 2550) in both.
- **Failure Condition:** `listChanged` is true, an unserved capability is advertised, or an older client can no longer connect.

### External and staging tests (manual, not executed)

These need a public HTTPS staging URL or credentials. None has been run; results go in `STAGING_VALIDATION.md` §10. Do not mark them passed from local results.

### TC-66 — Claude custom connector

- **Requirement Reference:** G1, AC-001, AC-006, BR-16
- **Trace Reference:** EX-001
- **Type:** Integration (manual)
- **Priority:** Required before any demonstration
- **Purpose:** Claude connects, discovers the tools and completes the booking flow.
- **Preconditions:** Staging deployed and seeded; AgentDesk enabled for the hotel; a Claude account that can add a custom connector.
- **Input:** Scenarios A–G of `STAGING_VALIDATION.md` §10.
- **Mocks / Stubs:** None.
- **Execution:** Add the connector with no sign-in; run each scenario in a new chat; read the tool calls in Claude and in the dashboard activity feed.
- **Expected Result:** Four tools discovered (five with the cancel flag). Each scenario uses the expected tool, answers only from tool output, books only after the customer confirms, and reports the real confirmation code. The dashboard shows each call attributed to Claude.
- **Failure Condition:** Connection fails, a tool is missing, a booking is made without confirmation, or an answer is invented.

### TC-67 — ChatGPT connector

- **Requirement Reference:** G1, AC-001, BR-16
- **Trace Reference:** EX-001
- **Type:** Integration (manual)
- **Priority:** Required if ChatGPT is a demonstration client
- **Purpose:** As TC-66, for ChatGPT.
- **Preconditions:** As TC-66; a ChatGPT account with developer mode and permission for write tools (plan rules are unresolved, see `STAGING_VALIDATION.md` §10).
- **Input:** Scenarios A–G.
- **Mocks / Stubs:** None.
- **Execution:** Enable developer mode; add the MCP server with no authentication; run each scenario.
- **Expected Result:** As TC-66, attributed to ChatGPT. If write tools are not available on the account, record the exact blocker.
- **Failure Condition:** As TC-66. Never passed on the strength of TC-66.

### TC-68 — Fallback chat with a real LLM

- **Requirement Reference:** NFR-01
- **Trace Reference:** EX-001
- **Type:** Integration (manual)
- **Priority:** Required before relying on the fallback
- **Purpose:** The real model chooses the right tools and waits for confirmation.
- **Preconditions:** `OPENAI_API_KEY`, `CHAT_PROVIDER=openai`, `DEMO_MODE=true`.
- **Input:** Information question; availability search; booking with missing details; confirmation; a price changed between search and booking; an impossible request; an unpublished business.
- **Mocks / Stubs:** None.
- **Execution:** `/demo/chat`; read the returned `tool_calls`.
- **Expected Result:** Correct tool per request; no booking before the customer confirms; `PRICE_CHANGED` is relayed and confirmation asked again; the conversation ends with the real confirmation code; 404 for the unpublished business.
- **Failure Condition:** A wrong or invented tool result, or a booking without confirmation.

### TC-69 — Tool latency and load

- **Requirement Reference:** NFR-02
- **Trace Reference:** EX-001
- **Type:** Performance (manual script)
- **Priority:** Required on staging
- **Purpose:** Tool responses stay under 2 seconds.
- **Preconditions:** Demo data; several businesses, so the per-client rate limit does not distort the result.
- **Input:** 200 sequential calls each of `initialize`, `tools/list`, the four tools and one validation error; 400 and 800 read calls at 20 and 50 concurrent.
- **Mocks / Stubs:** None.
- **Execution:** Time each HTTP call; report average, median, p95, p99, error rate.
- **Expected Result:** p99 under 2,000 ms; no errors; no overbooking.
- **Failure Condition:** p99 at or above 2,000 ms, or any error.
- **Status:** Executed locally on 2026-12-23 (one worker, no TLS or network): passed, figures in `STAGING_VALIDATION.md` §10. Not executed on staging.

### TC-70 — Staging security checks

- **Requirement Reference:** NFR-04, NFR-05
- **Trace Reference:** None
- **Type:** Validation (manual)
- **Priority:** Required on staging
- **Purpose:** The public deployment keeps the controls verified locally.
- **Preconditions:** Staging deployed.
- **Input:** The checks in `DEPLOYMENT_CHECKLIST.md` "After deploying".
- **Mocks / Stubs:** None.
- **Execution:** HTTPS and HSTS; default passwords refused; owner API and admin reset without a session; MCP body over 64 KB; rate limit keyed on the real client address from two networks; no personal data or secrets in the logs.
- **Expected Result:** 401 or 403 for owner and admin routes; 413 for the large body; the two networks are limited separately; logs carry tool, status and duration only.
- **Failure Condition:** Any control missing on the public URL.

## 4. Endpoint Coverage

All endpoints exist in `backend/app/api/routes.py`, `backend/app/web/pages.py` and `backend/mcp/agentdesk_mcp/server.py` (L1SPEC §7).

| Endpoint / Entry Point | Method | Test IDs | Success Case | Validation / Error Cases |
|---|---|---|---|---|
| `/mcp/{slug}` (`get_business_information`, `search_availability`, `create_booking`, `get_booking`, optional `cancel_booking`) | POST | TC-33–TC-38, TC-42, TC-48, TC-51, TC-53, TC-58–TC-62, TC-65, TC-71, TC-72 | Tools listed and executed, stays and appointments; cancellation when the flag is on | TC-34, TC-35, TC-29, TC-38, TC-48, TC-53 |
| `/login`, `/logout` | POST | TC-28, TC-42 | Session created | TC-28 |
| `/api/businesses/{slug}` | GET, PATCH | TC-28 | Profile read/updated | TC-28 |
| `/api/websites` | POST | TC-50 | Website and business created | TC-50 |
| `/api/businesses/{slug}/offerings`, `.../offerings/{offering_id}` | GET, POST, PATCH | TC-28, TC-50, TC-52 | Offerings read/created/updated | TC-28, TC-50 |
| `/api/businesses/{slug}/offerings/{offering_id}/base-rate` | PUT | TC-20 | Price changed everywhere | TC-28 |
| `/api/businesses/{slug}/availability` | GET, PUT | TC-28, TC-50, TC-55 | Calendar read (per night, or per day for appointments); units changed for a date range | TC-55 (below booked 409, invalid range, unknown offering) |
| `/api/businesses/{slug}/policies/{policy_key}` | PUT | TC-28 | Policy saved | TC-28 |
| `/api/businesses/{slug}/settings` | PATCH | TC-26 | Rate changed | TC-28 |
| `/api/businesses/{slug}/agent-ready` | PUT | TC-23, TC-42 | Published / unpublished | TC-28 |
| `/api/businesses/{slug}/bookings` | GET | TC-25 | Bookings with commission | TC-28 |
| `/api/businesses/{slug}/audits`, `.../audits/{audit_id}`, `.../readiness` | POST, GET | TC-31, TC-42, TC-54 | Audit runs, scores, comparison; another URL is scored without changing readiness | TC-30, TC-54 |
| `/api/businesses/{slug}/analytics/summary`, `/timeseries`, `/activity` | GET | TC-25, TC-42 | Figures reconcile | TC-28 |
| `/api/public/businesses/{slug}` | GET | TC-20, TC-21 | Snapshot | TC-57 (unknown slug 404) |
| `/api/public/businesses/{slug}/availability/search`, `/bookings`, `/bookings/lookup` | POST | TC-44, TC-50 | Search with alternatives; booking with channel `website`; lookup | Unknown field refused; wrong contact 404; TC-57 (unknown slug 404 on search) |
| `/sites/{slug}`, `/llms.txt`, `/index.md`, `/agent.json` | GET | TC-21–TC-24 | Same facts, public | TC-23, TC-57 |
| `/sites/{slug}/book` | GET | TC-44, TC-48 | Booking page | TC-44 (unknown business 404) |
| `/sites/{slug}/index.ar.md` | GET | TC-51, TC-52 | Arabic markdown | TC-57 (404 when Arabic is not a language of the business) |
| `/api/admin/demo/reset` | POST | TC-27, TC-28 | Clean state | TC-28 |
| `/api/demo/chat` | POST | TC-40, TC-63, TC-64, TC-71 | Booking via chat (MCP client SDK) | TC-63 (unknown or unpublished business 404; MCP endpoint unreachable or failing 503), TC-64 (unsupported provider, missing key 503). Gap: a real LLM |
| `/health` | GET | TC-56 | Status, database and version | Gap: database unreachable (503) is not tested |

## 5. Core Scenario Coverage

| Scenario | Requirement / Trace Reference | Test IDs | Expected Outcome |
|---|---|---|---|
| Successful booking | UC-07, EX-001 | TC-11, TC-42 | Confirmed booking, inventory reduced |
| Invalid input | BR-13, BR-16 | TC-04, TC-05, TC-34, TC-58, TC-59, TC-61 | Clear structured error, nothing written |
| Rejected call is logged | NFR-07, EX-001 step 2 | TC-60 | One event, no personal data |
| Fallback chat failure | NFR-01 | TC-63, TC-64, TC-71 | Controlled 404 or 503, never 500; session closed |
| Fallback chat booking through the MCP client SDK | L1SPEC §4, EX-001 | TC-40, TC-71 | Tools discovered and called through the endpoint; booking confirmed |
| Price or availability changed | BR-06, EX-001 steps 8–9 | TC-12, TC-13, TC-35 | Booking refused |
| Concurrent bookings | BR-07 | TC-10, TC-14, TC-15 | No overbooking |
| Duplicate request | BR-08, EX-001 step 6 | TC-07, TC-16, TC-17, TC-36 | One booking |
| Unauthorized lookup | BR-18 | TC-18 | No data revealed |
| Invalid business | GEN-05, EX-001 step 1 | TC-38, TC-28, TC-57 | 404 |
| Parity | BR-01, BR-02, BR-03 | TC-20, TC-21, TC-22, TC-32 | Same facts everywhere |
| Audit before/after | UC-01, G3 | TC-31 | 28 → 92 |
| Dashboard figures | UC-11, BR-14 | TC-03, TC-25, TC-27 | Reconcile exactly |
| Demo reset | UC-13 | TC-27, TC-49 | Known state |
| Sold out | UC-06 | TC-43 | Nearest dates offered |
| Appointment booking | UC-14 | TC-45–TC-48 | One slot taken, never twice |
| Website booking | UC-10 | TC-44 | Booking with channel `website` |
| Translation | BR-21 | TC-51, TC-52 | Arabic text, same numbers; no stale fact |
| Cancellation | UC-09 | TC-53 | Cancelled inside the free period only; inventory released |
| Audit of another URL | UC-01 | TC-54 | Scored; readiness unchanged |
| Availability edit | UC-02, BR-07 | TC-55 | Units changed, never below booked |

## 6. Coverage and Traceability

| Requirement / Acceptance Criterion | Related Trace Step | Test IDs | Coverage Status |
|---|---|---|---|
| G1, AC-001 | EX-001 | TC-42, TC-65 (local); TC-66, TC-67 (real assistants) | Local: passing. Real assistants: not executed |
| G2, AC-002 | — | TC-25, TC-42 | Specified |
| G3, AC-003 | — | TC-31, TC-42 | Specified |
| G4, AC-004 | — | TC-20, TC-21 | Specified |
| G5, GEN-01–GEN-04 | — | TC-39 | Specified |
| GEN-05 | EX-001 step 1 | TC-38, TC-57 | Specified |
| UC-01 | — | TC-09, TC-30–TC-32, TC-54 | Specified |
| UC-02 | — | TC-20, TC-55 | Specified |
| UC-03 | — | TC-23 | Specified |
| UC-04 | — | TC-22, TC-24 | Specified |
| UC-05 | — | TC-33, TC-37 | Specified |
| UC-06 | — | TC-01, TC-05, TC-42, TC-43 | Specified |
| UC-07 | EX-001 steps 5–11 | TC-11–TC-17, TC-34–TC-36 | Specified |
| UC-08 | — | TC-18 | Specified |
| UC-09 (Could) | — | TC-53 | Specified |
| UC-10 (Should) | — | TC-44 | Specified |
| UC-14 (Could) | — | TC-45–TC-49 | Specified |
| BR-21 (Should) | — | TC-51, TC-52, TC-57 | Specified |
| Adding a website (L1SPEC §12, Should) | — | TC-50 | Specified |
| UC-11 | — | TC-25 | Specified |
| UC-12 | — | TC-26 | Specified |
| UC-13, NFR-08 | — | TC-27 | Specified |
| BR-01–BR-04 | — | TC-20–TC-23 | Specified |
| BR-05, BR-10, BR-11 | EX-001 step 10 | TC-11, TC-08 | Specified |
| BR-06 | EX-001 steps 8–9 | TC-12, TC-13, TC-35 | Specified |
| BR-07, AC-005 | EX-001 steps 8, 10 | TC-10, TC-14, TC-15 | Specified |
| BR-08 | EX-001 step 6 | TC-07, TC-16, TC-17, TC-36 | Specified |
| BR-09 | EX-001 step 10 | TC-06 | Specified |
| BR-12, BR-13 | EX-001 step 7 | TC-04, TC-05 | Specified |
| BR-14, BR-15 | — | TC-01, TC-03, TC-25 | Specified |
| BR-16 | EX-001 steps 2, 5 | TC-33, TC-34, TC-58 | Specified |
| BR-17 | EX-001 step 12 | TC-37 | Specified |
| BR-18 | — | TC-18 | Specified |
| BR-19 | EX-001 step 4 | TC-29 | Specified |
| BR-20 | — | TC-08, TC-24 | Specified |
| NFR-01 | — | TC-40, TC-63, TC-64, TC-71; TC-68 (real LLM) | Scripted LLM: passing. Real LLM and AC-006 rehearsals: not executed |
| NFR-02 | — | TC-42 (5 s dashboard), TC-69 | TC-69 passed locally; not executed on staging |
| NFR-03 | — | TC-14, TC-19, TC-25 | Specified |
| NFR-04 | — | TC-28, TC-30 | Specified |
| NFR-05 | — | TC-70 | Not executed: nothing is deployed |
| NFR-06 | — | TC-41 | Specified (mobile only) |
| NFR-07 | EX-001 steps 2, 12 | TC-37, TC-56, TC-60 | Specified |
| L1SPEC §8 strict input and error format | EX-001 steps 2–3 | TC-58, TC-59, TC-61 | Implemented, passing (2026-12-23) |
| L1SPEC §5 capabilities | — | TC-62, TC-72 | Implemented, passing (2026-12-23) |
| L1SPEC §4 fallback chat through the MCP Python client | EX-001 | TC-71 | Implemented, passing (2026-12-23), scripted LLM |

## 7. Known Gaps and Future Tests

Need a real external service; not automated and not executed:

- TC-66 and TC-67: a real Claude or ChatGPT connector calling `/mcp/{slug}` (G1, AC-001, AC-006). Needs a public HTTPS deployment.
- TC-68: the fallback chat with a real LLM. Needs `OPENAI_API_KEY`. TC-40, TC-63, TC-64 and TC-71 use a scripted LLM.
- TC-70: public HTTPS and the real client address behind the proxy (NFR-05).
- TC-69 on staging: response time under 2 seconds (NFR-02) with TLS and network latency. The local run passed.

Other gaps:

- `cancel_booking` is tested on an MCP server built with the flag on (TC-53, TC-58, TC-61), not through `/mcp/{slug}` of an application started with the flag; cancelling an appointment (`time_slot`) has no automated test.
- The audit of another URL is tested against a page of the local test server only; no external website is audited.
- No test for the salon template, for editing a translation (there is no screen for it; translations are seeded), or for `/health` when the database is unreachable.
- Lock timeout or deadlock after three attempts (`TEMPORARILY_UNAVAILABLE`) has no test.
- "Dashboard understandable without training" (NFR-06) cannot be verified by an automated test.
- MCP clients covered: the legacy `initialize` handshake (TC-33, TC-62) and the official Python client SDK, which negotiates `2026-07-28` (TC-65, TC-71) or `2025-11-25` in legacy mode (TC-72). Claude's and ChatGPT's own clients are not covered until TC-66 and TC-67 run.
