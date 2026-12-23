# AgentDesk — End-to-End Request Trace

**Status:** Verified against the code and by execution on 23 December 2026 (local, test database). Not verified with a real Claude or ChatGPT connector, which needs a public HTTPS deployment.
**Purpose:** Trace one representative request from input to final result.

## 1. Example Details

- **Example ID:** EX-001
- **Scenario:** A traveller asks an AI assistant to book the Family Room at Sandstone Boutique Hotel, 15–18 January 2027, 4 guests. The assistant has called `search_availability`, told the customer the total of AED 2,550, and the customer confirmed. The assistant now calls `create_booking` (UC-07).
- **Expected Outcome:** A confirmed pay-at-property booking with a confirmation code, `channel = ai_agent`, inventory reduced for three nights, one tool-call event logged.
- **Implementation Status:** Implemented

**Path:** customer → AI assistant (MCP client) → `POST /mcp/{slug}` (gateway) → MCP tool → application service → PostgreSQL.

## 2. Request Entry Point

- **Entry Point:** MCP tool call `create_booking` on the business's MCP endpoint
- **HTTP Method:** `POST`
- **Endpoint:** `/mcp/{slug}` → `/mcp/sandstone-boutique-hotel`
- **Source File:** `backend/mcp/agentdesk_mcp/server.py` (`McpGateway`), `backend/mcp/agentdesk_mcp/tools.py` (`AgentDeskServer`, `create_booking`)

## 3. Example Request

JSON-RPC `tools/call` over stateless Streamable HTTP. Header `Accept: application/json, text/event-stream`.

```json
{
  "jsonrpc": "2.0",
  "id": 4,
  "method": "tools/call",
  "params": {
    "name": "create_booking",
    "arguments": {
      "offering_id": "family-room",
      "check_in": "2027-01-15",
      "check_out": "2027-01-18",
      "party_size": 4,
      "expected_total": 2550,
      "customer": { "name": "Sara Ahmed", "email": "sara.ahmed@example.com" },
      "customer_confirmed": true
    }
  }
}
```

`customer_confirmed` must be the JSON boolean `true`. Unknown arguments are refused.

## 4. Processing Sequence

| Step | Component / Function | File Path | Input | Output / Effect | Status |
|---|---|---|---|---|---|
| 1 | `McpGateway.__call__` → `_published_business_id` | `backend/mcp/agentdesk_mcp/server.py` | `slug` from the path | Published business id, or HTTP 404. Caller-sent `x-agentdesk-*` headers are removed; business id, client key and client name are attached | Verified |
| 2 | `AgentDeskServer.call_tool` → `_precheck` | `backend/mcp/agentdesk_mcp/tools.py` | Tool name, raw arguments | Refuses an unknown tool, an unknown argument, or a boolean sent as a string, number or null (`VALIDATION_ERROR`) | Verified |
| 3 | MCP SDK argument validation (Pydantic model of the tool) | `mcp` SDK, called from `call_tool` | Arguments | Types, ranges and required fields checked; failures become `VALIDATION_ERROR` | Verified |
| 4 | `_run` → `rate_limit.consume` | `backend/mcp/agentdesk_mcp/tools.py`, `backend/app/services/rate_limit.py` | Business id, client key, tool | Allowed, or `RATE_LIMITED` | Verified |
| 5 | `booking.create_booking` | `backend/app/services/booking.py` | Validated data, `channel="ai_agent"`, agent name | `CONFIRMATION_REQUIRED` unless `customer_confirmed is True`; contact normalised (`contact.normalize_customer`); fingerprint (`booking_fingerprint`); daily booking cap | Verified |
| 6 | `_booking_transaction`: idempotency gate | `backend/app/services/booking.py` | Fingerprint | New key, or the existing booking with `idempotent_replay = true` | Verified |
| 7 | `validate_stay`, `check_capacity` | `backend/app/domain/stay_rules.py` | Dates, party size, offering | Pass, or `INVALID_DATES` / `OFFERING_NOT_FOUND` / `CAPACITY_EXCEEDED` | Verified |
| 8 | Lock availability rows (`FOR UPDATE`, date order), re-check units | `backend/app/services/booking.py` | Offering, nights 15–17 Jan | 3 rows locked; `NO_AVAILABILITY` if a night lacks units | Verified |
| 9 | `price_stay`, compare with `expected_total` | `backend/app/domain/pricing.py` | Current rates | 3 × 85,000 = 255,000 minor; `PRICE_CHANGED` if different | Verified |
| 10 | Write inventory, guest, booking (`codes.generate`); commit | `backend/app/services/booking.py`, `backend/app/domain/codes.py` | — | `units_booked + 1` on 3 rows; guest row; booking row | Verified |
| 11 | `_run`: format result | `backend/mcp/agentdesk_mcp/tools.py` | Booking view | Text summary + JSON, and structured content | Verified |
| 12 | `events.record_tool_call` | `backend/app/services/events.py` | Tool, agent, status, duration, non-personal summary | One `agent_events` row | Verified |

Steps 6–10 run in one database transaction. A call refused at step 2 or 3 never reaches a tool; `AgentDeskServer._rejected` records its event instead of step 12.

## 5. Data Read / Write Path

- **Data Read:** `businesses` (by slug), `offerings`, `availability` (3 rows, locked), `rates`, `business_policies`, `idempotency_keys`, `rate_limit_counters`.
- **Data Written:** `idempotency_keys` (1 row), `availability.units_booked` (+1 on 3 rows), `guests` (1 row), `bookings` (1 row, `channel = 'ai_agent'`, `total_amount_minor = 255000`), `agent_events` (1 row), `rate_limit_counters`.
- **Persistence Effects:** PostgreSQL. Booking, guest, inventory and idempotency key commit together or not at all. The event is written after the transaction; if it fails, the booking stays.

## 6. Example Response

HTTP Status: 200. Observed on the seeded demo hotel; the confirmation code and timestamp differ on every run.

```json
{
  "booking": {
    "confirmation_code": "SBH-TQAR3Z",
    "status": "confirmed",
    "offering": { "offering_id": "family-room", "name": "Family Room" },
    "check_in": "2027-01-15",
    "check_out": "2027-01-18",
    "nights": 3,
    "party_size": 4,
    "quantity": 1,
    "customer": { "name": "Sara Ahmed", "email": "s***@example.com", "phone": null },
    "total": 2550,
    "currency": "AED",
    "nightly_rates": [
      { "date": "2027-01-15", "amount": 850 },
      { "date": "2027-01-16", "amount": 850 },
      { "date": "2027-01-17", "amount": 850 }
    ],
    "payment": { "method": "pay_at_property", "note": "Pay at the property. No prepayment is required." },
    "policies": { "check_in_from": "15:00", "check_out_by": "12:00", "cancellation": "Free cancellation up to 48 hours before check-in." },
    "special_requests": null,
    "created_at": "2026-12-23T18:35:13.537946+05:00",
    "cancelled_at": null
  },
  "idempotent_replay": false,
  "message": "Booking confirmed. Give the customer the confirmation code SBH-TQAR3Z and tell them the total of AED 2,550 is paid at the property."
}
```

This object is the tool result's `structuredContent`. The text block carries the `message`, a blank line, then the same JSON.

Event written: `tool_name = create_booking`, `status = success`, `agent_name = Claude`, `request_summary = { offering_id, check_in, check_out, party_size, quantity, expected_total }`. No name, contact or confirmation code.

## 7. Endpoint Summary

| Endpoint | Method | Request | Resolution / Processing | Response |
|---|---|---|---|---|
| `/mcp/{slug}` | `POST` | JSON-RPC `tools/call`, `name: "create_booking"`, arguments of §3 | Resolve business → strict argument check → rate limit → booking transaction → log event | HTTP 200 with `{ booking, idempotent_replay, message }`, or a tool error |

Only this endpoint is involved in EX-001. The dashboard later reads the booking through `GET /api/businesses/{slug}/analytics/summary` and `.../activity`; those requests are outside this trace.

## 8. Error Behavior

Tool errors return HTTP 200 with `isError: true`. The text is an instruction for the agent, a blank line, then `{ "error": { "code", "message", "retryable", "details" } }`. All rows are verified by the tests named.

| Failure Scenario | Actual Behavior | Status / Error | Test |
|---|---|---|---|
| Unknown slug, or AgentDesk not enabled | No tool runs; nothing is logged | HTTP 404, JSON-RPC error `-32600` (never 401) | TC-38 |
| `customer_confirmed` is `false` | Nothing written | `CONFIRMATION_REQUIRED` | TC-34, TC-58 |
| `customer_confirmed` is `"yes"`, `"true"`, `"1"`, `1`, `null` or missing | Nothing written; one event | `VALIDATION_ERROR`, `details.issues[].path = "customer_confirmed"` | TC-58 |
| Missing, mistyped or out-of-range argument | Nothing written; one event with the field names only | `VALIDATION_ERROR` with `details.issues` | TC-59, TC-60 |
| Unknown argument (for example `channel`) | Nothing written; one event | `VALIDATION_ERROR`, issue "Unknown argument." | TC-61 |
| Unknown tool (for example `delete_booking`, or `cancel_booking` while its flag is off) | Nothing written; one event | `VALIDATION_ERROR`, `details.reason = "unknown_tool"`, `details.available_tools` | TC-60, TC-61 |
| Check-in in the past, check-out not after check-in, stay too long | Nothing written | `INVALID_DATES` | TC-05 |
| Party larger than capacity | Nothing written | `CAPACITY_EXCEEDED` | TC-05 |
| A night sold out since the search | Transaction rolled back | `NO_AVAILABILITY` | TC-13, TC-59 |
| Total differs from `expected_total` | Transaction rolled back; current total returned | `PRICE_CHANGED`, `details.current_total` | TC-12, TC-35 |
| Same request repeated within 600 s | No new booking; original returned | Success, `idempotent_replay: true` | TC-16, TC-36 |
| Too many calls | Tool not executed | `RATE_LIMITED` (retryable) | TC-29, TC-60 |
| Lock timeout or deadlock after 3 attempts | Nothing written | `TEMPORARILY_UNAVAILABLE` (retryable) | Not tested |

### Related scenarios

| Scenario | Path | Result | Implementation | Test |
|---|---|---|---|---|
| Successful booking | Customer confirms → assistant sends §3 | §6 | `tools.py` `create_booking`, `booking.py` | TC-11, TC-42 |
| Invalid confirmation | Assistant sends `"customer_confirmed": "yes"` | "The arguments for create_booking are not valid. customer_confirmed: Must be the JSON boolean true or false, not a string, number or null. Correct the arguments and call create_booking again." | `tools.py` `AgentDeskServer._precheck` | TC-58 |
| Booking without confirmation | Assistant sends `"customer_confirmed": false` | `CONFIRMATION_REQUIRED`; the message tells the agent to ask the customer first | `booking.py` `create_booking` | TC-34, TC-58 |
| Unknown business | Assistant calls `/mcp/no-such-hotel` | HTTP 404 `{"jsonrpc":"2.0","id":null,"error":{"code":-32600,"message":"Unknown or unpublished business: no-such-hotel"}}` | `server.py` `McpGateway` | TC-38 |
| Unknown business in the fallback chat | Owner opens `/demo/chat` for an unpublished business → `POST /api/demo/chat` | HTTP 404 `NOT_FOUND`; HTTP 503 `TEMPORARILY_UNAVAILABLE` if the MCP endpoint cannot be reached or times out | `backend/app/services/chat.py` `chat_session` | TC-63, TC-71 |

### Fallback chat as an MCP client

The fallback chat reaches EX-001 the same way an external assistant does. Verified in `backend/app/services/chat.py` and by TC-71 (scripted LLM; no real LLM has been run).

| Step | Component / Function | Effect |
|---|---|---|
| 1 | `POST /api/demo/chat` → `routes.py` `demo_chat` → `chat.run_chat` | Session, CSRF, demo mode and rate limit checked; one event loop for the request |
| 2 | `chat.chat_session` → `mcp.client.Client(streamable_http_client(mcp_url(slug)))` | One MCP session to `/mcp/{slug}`; client info `agentdesk-demo-chat`; protocol negotiated (`server/discover`, observed `2026-07-28`) |
| 3 | `Client.list_tools()` | The tools the server serves, converted to the LLM's function format; no tool list in the chat |
| 4 | LLM provider (`PROVIDERS[CHAT_PROVIDER]`), run in a worker thread | Reply, or tool calls |
| 5 | `Client.call_tool(name, arguments)` | EX-001 steps 1–12 on the server; the result text (or the structured error) is given back to the LLM |
| 6 | Leaving `async with Client`; `http.aclose()` | Session and HTTP client closed on success and on every error |

Errors: HTTP 404 from the gateway → `NOT_FOUND` (404); connection failure, timeout (30 s), invalid or error response → `TEMPORARILY_UNAVAILABLE` (503); an LLM error is not reported as an MCP outage.

### External assistants

Flow: user request → AI assistant → MCP client → `POST /mcp/{slug}` → tool → service → PostgreSQL → tool result → assistant's answer.

| Client | Evidence | Status |
|---|---|---|
| Official MCP Python client SDK over real HTTP (protocol `2026-07-28` negotiated, `tools` capability, four tools, search, refused and confirmed booking, lookup) | Executed locally, TC-65 | Verified (local) |
| Claude custom connector | None: needs a public HTTPS URL | Not executed |
| ChatGPT connector (developer mode) | None: needs a public HTTPS URL and an eligible account | Not executed |
| Fallback chat through the MCP client SDK, scripted LLM | Executed locally, TC-40, TC-63, TC-71 | Verified (local) |
| Fallback chat with a real LLM | None: no `OPENAI_API_KEY` | Not executed |

No conversation with a real assistant has been run, so this document contains no real-assistant trace. Add one here, with the observed tool calls, after the staging tests in `STAGING_VALIDATION.md` §10.

## 9. Verification and Open Questions

- **Verified:** Every step, path and function name in §4 was read in the code. §6 and the related scenarios are observed output. The error rows are covered by the tests named (195 tests passed locally on 23 December 2026).
- **Proposed / Unverified:** The same call made by a real Claude or ChatGPT connector; behaviour behind a public HTTPS proxy.
- **Open Questions:** None for this trace.
