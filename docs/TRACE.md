# AgentDesk — End-to-End Request Trace

**Status:** Proposed (no application code exists yet; every name below comes from `L1SPEC.md`, not from verified code)
**Purpose:** Trace one representative request from input to final result.

## 1. Example Details

- **Example ID:** EX-001
- **Scenario:** An AI agent creates a booking for the Family Room at Sandstone Boutique Hotel, 15–18 January 2027, 4 guests, after the customer confirmed the total of AED 2,550 (UC-07).
- **Expected Outcome:** A confirmed pay-at-property booking with a confirmation code, tagged `channel = ai_agent`, inventory reduced for three nights, one tool-call event logged.
- **Implementation Status:** Proposed

## 2. Request Entry Point

- **Entry Point:** MCP tool call `create_booking` on the business's MCP endpoint
- **HTTP Method:** `POST` (Proposed)
- **Endpoint:** `/mcp/{slug}` → `/mcp/sandstone-boutique-hotel` (Proposed, L1SPEC §5)
- **Source File:** `backend/mcp/agentdesk_mcp/server.py` (gateway), `backend/mcp/agentdesk_mcp/tools.py` (tool)

## 3. Example Request

Proposed. JSON-RPC `tools/call` over Streamable HTTP. The envelope fields follow MCP revision `2026-07-28`; the `arguments` follow L1SPEC §8.3.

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

Assumption: the agent called `search_availability` first and the customer confirmed room type, dates and total.

## 4. Processing Sequence

| Step | Component / Function | File Path | Input | Output / Effect | Status |
|---|---|---|---|---|---|
| 1 | `McpGateway`: resolve business by `slug` | `backend/mcp/agentdesk_mcp/server.py` | `slug` from the path | Published business, or HTTP 404 if unknown or AgentDesk not enabled | Proposed |
| 2 | Rate limiter | `backend/app/services/rate_limit.py` | Business id, client address hash, tool name | Allowed, or tool error `RATE_LIMITED` | Proposed |
| 3 | Tool `create_booking`: validate arguments | `backend/mcp/agentdesk_mcp/tools.py` | Tool arguments | Pydantic model; `VALIDATION_ERROR` or `CONFIRMATION_REQUIRED` on failure | Proposed |
| 4 | `create_booking(...)`: normalize contact, compute fingerprint | `backend/app/services/booking.py`, `backend/app/domain/fingerprint.py`, `backend/app/domain/contact.py` | Validated input | SHA-256 idempotency fingerprint | Proposed |
| 5 | Idempotency gate | `backend/app/services/booking.py` | Fingerprint | New key inserted; or existing booking returned with `idempotent_replay = true` | Proposed |
| 6 | Date, offering and capacity rules | `backend/app/domain/stay_rules.py` | Dates, party size, offering | Pass, or `INVALID_DATES` / `OFFERING_NOT_FOUND` / `CAPACITY_EXCEEDED` | Proposed |
| 7 | Lock availability rows (`FOR UPDATE`, date order) and re-check units | `backend/app/services/booking.py` | Offering, nights 15–17 Jan | 3 rows locked; `NO_AVAILABILITY` if any night lacks units | Proposed |
| 8 | Re-price and compare with `expected_total` | `backend/app/domain/pricing.py` | Current rates | 3 × 85,000 = 255,000 minor; `PRICE_CHANGED` if different | Proposed |
| 9 | Write inventory, guest and booking; commit | `backend/app/services/booking.py`, `backend/app/domain/codes.py` | — | `units_booked + 1` on 3 rows; guest row; booking row with confirmation code | Proposed |
| 10 | Format tool result (`_run`) | `backend/mcp/agentdesk_mcp/tools.py` | Booking | Text summary + structured content | Proposed |
| 11 | Record tool-call event | `backend/app/services/events.py` | Tool, agent name, status, duration, non-personal summary | One `agent_events` row | Proposed |

Steps 5–9 run in one database transaction (L1SPEC §9).

## 5. Data Read / Write Path

- **Data Read:** `businesses` (by slug), `offerings`, `availability` (3 rows, locked), `rates`, `idempotency_keys`, `rate_limit_counters`. (Proposed)
- **Data Written:** `idempotency_keys` (1 row), `availability.units_booked` (+1 on 3 rows), `guests` (1 row), `bookings` (1 row, `channel = 'ai_agent'`, `total_amount_minor = 255000`), `agent_events` (1 row), `rate_limit_counters`. (Proposed)
- **Persistence Effects:** PostgreSQL. The booking, guest, inventory and idempotency key commit together or not at all. The event is written after the transaction; its failure does not undo the booking. (Proposed)

## 6. Example Response

HTTP Status: 200 (expected). This is an illustrative expected response, not observed runtime output.

```json
{
  "booking": {
    "confirmation_code": "SBH-7K2M9Q",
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
    "payment": { "method": "pay_at_property", "note": "Pay at the property. No prepayment is required." }
  },
  "idempotent_replay": false,
  "message": "Booking confirmed. Give the customer the confirmation code SBH-7K2M9Q."
}
```

The MCP result carries this object as structured content plus a text block (L1SPEC §8).

## 7. Endpoint Summary

| Endpoint | Method | Request | Resolution / Processing | Response |
|---|---|---|---|---|
| `/mcp/{slug}` (Proposed) | `POST` | JSON-RPC `tools/call` with `name: "create_booking"` and the arguments of §3 | Resolve business → rate limit → validate → booking transaction → log event | HTTP 200 with tool result: `{ booking, idempotent_replay, message }`, or a tool error |

Only this endpoint is involved in EX-001. The dashboard later reads the booking through `GET /api/businesses/{slug}/analytics/summary` and `.../activity` (L1SPEC §7); those requests are outside this trace.

## 8. Error Behavior

All Proposed (L1SPEC §8.5, §9). Tool errors return HTTP 200 with `isError: true` and an error code.

| Failure Scenario | Expected Behavior | Status / Error |
|---|---|---|
| Unknown slug, or AgentDesk not enabled | No tool runs | HTTP 404 (never 401) |
| `customer_confirmed` is not `true` | Nothing written | `CONFIRMATION_REQUIRED` |
| Check-in in the past, check-out not after check-in, stay too long | Nothing written | `INVALID_DATES` |
| Party larger than capacity | Nothing written | `CAPACITY_EXCEEDED` |
| A night sold out since the search | Transaction rolled back | `NO_AVAILABILITY` |
| Total differs from `expected_total` | Transaction rolled back; current total returned | `PRICE_CHANGED` |
| Same request repeated within 600 s | No new booking; original returned | Success, `idempotent_replay: true` |
| Too many calls | Tool not executed | `RATE_LIMITED` |
| Lock timeout or deadlock after 3 attempts | Nothing written | `TEMPORARILY_UNAVAILABLE` |

## 9. Verification and Open Questions

- **Verified:** Nothing. No code exists and nothing has been executed.
- **Proposed / Unverified:** Every path, function name, file path, table and response shape above (source: `L1SPEC.md` §5–§9, §16).
- **Open Questions:**
  - Whether the MCP Python SDK app can be mounted at `/mcp/{slug}` and read `slug` inside a tool (L1SPEC §5, "Verify on Day 1").
  - Exact JSON-RPC envelope fields and HTTP status the SDK returns for tool errors.
  - Whether the event is written inside the tool or by the route after the response; L1SPEC only requires one event per call.
