# AgentDesk: L0 specification (business and use cases)

**Version:** 0.1 · **Date:** 22 December 2026 · **Status:** Draft for L1

---

## 0. About this document

**What L0 is:** the *what* and *why* of AgentDesk: purpose, users, scope, use cases, business rules and success criteria. It deliberately avoids technical design.

**What L1 should add:** the *how*: architecture, data model, API and MCP tool schemas, page list, algorithms, and a task breakdown Claude Code can execute (see section 15).

**Priority labels used throughout:**
- **Must:** required for the hackathon demo
- **Should:** build if time allows within the week
- **Could:** nice to have
- **Won't (MVP):** explicitly out of scope for the hackathon

---

## 1. Product summary

**AgentDesk is the front desk for AI agents.** It makes businesses that take bookings readable and bookable by AI agents (ChatGPT, Claude, Perplexity and others) without the business rebuilding its website.

It has four parts:

1. **Audit:** shows how AI agents see the business today, as a readiness score.
2. **Agent-ready version:** accurate services, prices, hours and policies for AI agents, generated from the same data as the human website.
3. **Agent booking:** a secure interface (an MCP server) that lets any AI agent check availability and book directly.
4. **Dashboard:** tracks every AI visit and booking, and the value it brought.

**First vertical:** hotels. **Designed for:** any business that takes bookings: clinics, salons, restaurants, tours, home services.

**Target markets:** the US and the Middle East (English and Arabic).

---

## 2. Problem statement

- People increasingly ask AI assistants to find and book things for them.
- Typical business websites aren't readable by agents: content loads with JavaScript, facts sit in images, and booking systems are widgets agents can't operate.
- As a result, agents either book through commission-taking platforms (for hotels, Booking.com and Expedia take roughly 15–25%) or recommend competitors.
- Businesses can't see AI traffic at all, so they don't know what they're losing.

---

## 3. Goals and non-goals

### Hackathon goals (one week)

- **G1:** An AI assistant books a room at a demo hotel through AgentDesk, live and end to end.
- **G2:** The owner dashboard shows the booking as "via AI agent," with commission saved.
- **G3:** The audit shows a clear before/after improvement in AI readiness.
- **G4:** The agent-ready version is provably generated from the same data as the human site.
- **G5:** The system is built so a second industry (time-slot bookings, e.g. a clinic) fits the same model without a redesign.

### Product goals (after the hackathon)

- More direct bookings for businesses, through AI agents
- Measurable value: commission saved and bookings attributed to AI
- Sold through agencies and booking software companies

### Non-goals

- Not a replacement for the business's main website or booking engine
- Not an online travel agency or marketplace (for now)
- No payment processing in the MVP
- No machine-learning bot detection
- No content shown to agents that differs from what humans see

---

## 4. Users and personas

| ID | Persona | Description | Main need |
|---|---|---|---|
| **P1** | Business owner / manager | Runs an independent hotel (later a clinic, salon, etc.). Not technical. | Get more direct bookings and see what AI brings them |
| **P2** | End customer | A traveller or client who asks an AI assistant to book | Fast, correct booking without calls or forms |
| **P3** | AI agent | ChatGPT, Claude or another assistant acting for P2. A system user, not a human | Clear facts and reliable tools to check availability and book |
| **P4** | AI crawler | Bots that read websites for AI search and training (GPTBot, ClaudeBot, PerplexityBot, etc.) | Clean, complete, readable content |
| **P5** | Website visitor | A human browsing the business's site | The normal website experience, unchanged |
| **P6** | Agency (later) | Manages many business clients | Set up and report for several businesses. **Won't (MVP)** |
| **P7** | AgentDesk team / admin | Us, during the demo | Seed and reset demo data |

---

## 5. Scope

### In scope (MVP)

| Area | Item | Priority |
|---|---|---|
| Business data | One source of truth per business: profile, offerings (room types), rates, availability, policies | Must |
| Demo website | A realistic human website for the demo hotel, powered by the same data | Must |
| Agent-ready version | Markdown pages, structured data (schema.org) and llms.txt, generated from business data | Must |
| Agent-ready version | Arabic version of the agent-ready content | Should |
| Agent booking | MCP server: business info, availability search, create booking, get booking | Must |
| Agent booking | Cancel booking through an agent | Could |
| Tracking | Log known AI crawler visits and every agent tool call | Must |
| Tracking | Bookings tagged by channel: website, AI agent, OTA (simulated) | Must |
| Audit | Readiness score for a business website with check results and a before/after comparison | Must |
| Audit | Audit any public URL, not just the demo site | Should |
| Dashboard | Bookings by channel, AI revenue, commission saved, agent activity, readiness score | Must |
| Dashboard | Settings: commission rate, currency, business details | Should |
| Multi-business | Data model supports several businesses; demo uses 1–2 | Must (model), Should (second demo business) |
| Second vertical | Time-slot booking (e.g. a dental clinic in Austin) | Could |
| Demo tooling | One-click reset of demo data | Must |

### Out of scope (MVP)

- Real integrations with booking engines, channel managers, PMS, Calendly, WhatsApp
- Payments, deposits and refunds (bookings are "pay at property")
- Emails and SMS confirmations
- Syncing listings to Google, Bing, Apple and similar
- Monitoring what AI assistants say about the business
- Agency accounts, billing and subscriptions
- Full Arabic human website (only the agent version, as a Should)

---

## 6. Core concepts (glossary)

| Term | Meaning |
|---|---|
| **Business** | A customer of AgentDesk (one location / property). Has a name, vertical, address, time zone, currency, languages and policies. |
| **Vertical** | The industry template: `hotel` (MVP), `clinic`, `salon`, `restaurant`, etc. Determines labels and booking mode. |
| **Offering** | Something bookable: a hotel room type, a clinic service, a salon treatment. |
| **Booking mode** | `date_range` (hotels: check-in/check-out, nights) or `time_slot` (clinics, salons: start time and duration). MVP builds `date_range`; the model must allow `time_slot`. |
| **Inventory / availability** | How many units of an offering are free per date (hotels) or per slot (time-based). |
| **Rate** | Price of an offering per night or per slot, in the business's currency. May vary by date. |
| **Booking** | A confirmed reservation: offering, dates or slot, guest details, total price, channel, confirmation code, status. |
| **Channel** | Where a booking came from: `ai_agent`, `website`, `ota` (simulated for comparison). |
| **Agent event** | A logged interaction by an AI: a crawler page visit, or an MCP tool call. |
| **Agent-ready version** | The machine-readable representation of the business (markdown, structured data, llms.txt), generated from the same data as the human site. |
| **Audit / readiness score** | A 0–100 score measuring how well AI agents can read and use the business's website. |
| **Commission saved** | For each AI-agent booking: booking value × the business's typical platform commission rate. |

---

## 7. Use cases

Each use case gives an actor, a trigger, the main flow, the outcome and business-level acceptance criteria. L1 turns these into user stories and technical tasks.

### UC-01: Run AI readiness audit (Must)

- **Actor:** P1 (owner)
- **Trigger:** the owner enters their website URL or opens the audit for their business.
- **Flow:**
  1. The system fetches the site the way an AI crawler would (no JavaScript) and the way a human browser would (rendered).
  2. It runs the readiness checks (section 8.4).
  3. It shows the score, each check's pass or fail with a plain-language explanation, and a side-by-side "what humans see vs. what AI sees."
- **Outcome:** the owner understands the gap.
- **Acceptance:**
  - The demo hotel scores low before AgentDesk is enabled and high after.
  - Each failed check says what's wrong and how AgentDesk fixes it.

### UC-02: Set up the business profile (Must, can be seeded for the demo)

- **Actor:** P1 (seeded by P7 for the demo)
- **Flow:** enter or edit the business profile, offerings, rates, availability and policies.
- **Outcome:** one source of truth that powers both the human site and the agent version.
- **Acceptance:** changing a price in the business data changes it on the human site, the agent version and in the agent tools.

### UC-03: Enable the agent-ready version (Must)

- **Actor:** P1
- **Trigger:** the owner clicks "Enable AgentDesk."
- **Flow:** the system publishes the agent-ready version and links to it from the human site.
- **Outcome:** AI crawlers and agents can read the business correctly.
- **Acceptance:**
  - After enabling, the audit score rises.
  - The agent version contains the same facts (names, prices, policies) as the human site.

### UC-04: AI crawler reads the business (Must)

- **Actor:** P4
- **Flow:**
  1. A known AI crawler requests a page.
  2. It can reach the agent-ready version.
  3. The visit is logged with the crawler's name.
- **Acceptance:**
  - Visits from known AI crawlers appear in the dashboard's activity feed.
  - Human visitors see the normal site, unaffected.

### UC-05: AI agent gets business information (Must)

- **Actor:** P3 for P2
- **Flow:** the agent asks for the business's details: description, location, amenities or services, policies (check-in/out, cancellation, parking, children, payment).
- **Acceptance:**
  - Answers are complete and accurate.
  - The call is logged as an agent event.

### UC-06: AI agent searches availability (Must)

- **Actor:** P3
- **Flow:**
  1. The agent sends the dates and number of guests (for hotels) or the service and preferred time (for time-slot businesses).
  2. The system returns available offerings with live prices, the total for the stay, and what's included.
- **Acceptance:**
  - Only available offerings are returned, and prices come from current data.
  - Invalid requests get a clear, agent-readable message: past dates, check-out before check-in, too many guests.
  - Sold-out dates return "no availability," with the nearest alternatives if simple to compute (Should).

### UC-07: AI agent books on behalf of the customer (Must)

- **Actor:** P3 for P2
- **Precondition:** the customer has agreed to the offering, dates and price. The tool description instructs the agent to confirm with the user before booking.
- **Flow:**
  1. The agent submits the offering, dates or slot, guest count, and guest name and contact.
  2. The system re-checks availability and price.
  3. It creates the booking and returns a confirmation code, summary, total price and the "pay at property" note.
- **Outcome:** a confirmed booking tagged `channel = ai_agent`.
- **Acceptance:**
  - No double booking: inventory is reduced atomically.
  - If availability or price changed since the search, the booking is refused with an explanation.
  - A repeated identical request does not create two bookings.
  - The booking appears on the dashboard within seconds.

### UC-08: AI agent retrieves a booking (Must)

- **Actor:** P3
- **Flow:** the agent submits a confirmation code (plus the guest's contact for verification) and gets the booking details.
- **Acceptance:** without matching details, no booking data is revealed.

### UC-09: AI agent cancels a booking (Could)

- **Actor:** P3
- **Flow:** the agent cancels by confirmation code plus contact, according to the business's cancellation policy.
- **Acceptance:** inventory is released and the dashboard updates.

### UC-10: Human books via the website (Should)

- **Actor:** P5
- **Flow:** the standard booking flow on the demo website.
- **Purpose:** gives the dashboard a realistic `website` channel for comparison.
- **Acceptance:** bookings are tagged `channel = website`.

### UC-11: Owner views the dashboard (Must)

- **Actor:** P1
- **Shows:**
  - total bookings and revenue by channel (AI agent, website, OTA)
  - revenue from AI agents
  - commission saved (period total and per booking)
  - AI activity over time (crawler visits, tool calls) with a live recent-activity feed
  - top AI agents and crawlers by name
  - current readiness score
- **Acceptance:**
  - A booking made in UC-07 appears without a manual refresh, or within a few seconds of one.
  - Numbers add up exactly with the underlying bookings.

### UC-12: Configure settings (Should)

- **Actor:** P1
- **Flow:** set the commission rate used for "commission saved" (default 18%), currency, languages and contact details.
- **Acceptance:** changing the commission rate recalculates the dashboard figures.

### UC-13: Reset demo data (Must)

- **Actor:** P7
- **Flow:** one action restores seed data: businesses, offerings, availability, plus historic simulated bookings and agent events for realistic charts.
- **Acceptance:** reset takes under a minute and leaves the system ready for a clean live demo.

### UC-14: Second vertical demo (Could)

- **Actor:** P3
- **Flow:** the same agent flow for a time-slot business (e.g. a dental clinic in Austin): list services, find a slot, book it.
- **Acceptance:** works through the same tools and data model, with vertical-specific labels.

---

## 8. Business rules

### 8.1 Data and trust

- **BR-01:** All business facts come from one source of truth. The human site, the agent version and the agent tools all read from it.
- **BR-02:** The agent-ready version must never contain facts that differ from the human site. It's the same information in a different format.
- **BR-03:** The agent-ready version is publicly accessible to anyone, not hidden behind detection.
- **BR-04:** Prices and availability shown to agents are always live, never cached beyond a short window (L1 decides, e.g. ≤ 60 seconds for pages, live for tools).

### 8.2 Bookings

- **BR-05:** A booking needs an offering, dates or slot, guest count, guest name and at least one contact (phone or email).
- **BR-06:** Availability and price are re-checked at the moment of booking.
- **BR-07:** Inventory can never go below zero; concurrent requests must not overbook.
- **BR-08:** Identical repeated requests within a short window return the same booking, not a duplicate.
- **BR-09:** Every booking has a unique, human-friendly confirmation code.
- **BR-10:** MVP bookings are "pay at property"; no payment is taken.
- **BR-11:** Every booking records its channel. Tool calls through the MCP server count as `ai_agent`.
- **BR-12:** Dates and times use the business's time zone.
- **BR-13 (hotel):** check-in must be today or later; check-out must be after check-in; maximum stay length is set per business (default 30 nights); guests must not exceed the offering's capacity.

### 8.3 Value calculation

- **BR-14:** Commission saved = booking total × the business's commission rate, for `ai_agent` bookings only.
- **BR-15:** Amounts are shown in the business's currency (AED, USD, SAR).

### 8.4 Audit checks (business level; L1 defines scoring weights)

1. Key content visible without JavaScript: offerings, prices, contact, policies.
2. Structured data present and valid.
3. A machine-readable version is available and linked (markdown / alternate link).
4. An llms.txt file exists.
5. robots.txt doesn't block major AI crawlers.
6. Prices and policies are stated in text, not only in images or widgets.
7. Bookings can be made by an agent (a booking interface is published).
8. The agent version matches the human site (parity check).

### 8.5 Agents and privacy

- **BR-16:** Agent tool descriptions must tell the agent to confirm details and price with the user before booking.
- **BR-17:** Guest data collected is the minimum: name, contact, and optional special requests.
- **BR-18:** Booking lookups require the confirmation code plus a matching contact detail.
- **BR-19:** Basic rate limiting on agent tools prevents abuse.
- **BR-20:** Crawler identification for the MVP uses declared user agents only; no fingerprinting.

### 8.6 Languages

- **BR-21:** English everywhere. Arabic for agent-ready content is a Should, and agent tools should accept and return text in the user's language where practical (the AI assistant handles translation).

---

## 9. Industry generality requirements

The MVP demos a hotel, but L1 must design for every business that takes bookings.

- **GEN-01:** Use generic entities (business, offering, availability, booking) with a `vertical` and `booking_mode`, not hotel-specific tables only.
- **GEN-02:** Vertical-specific fields (e.g. hotel amenities, room capacity, clinic practitioner) live in a flexible attributes area or per-vertical extension.
- **GEN-03:** Agent tools have the same names across verticals. Parameters adapt to booking mode (dates for `date_range`, a start time for `time_slot`).
- **GEN-04:** Labels in the dashboard and agent version come from the vertical template ("room type" vs. "service," "guests" vs. "patients").
- **GEN-05:** The design includes a business identifier in every agent endpoint, so each business has its own agent address.

---

## 10. Demo scenario and seed data

**Primary demo business (fictional):** *Sandstone Boutique Hotel, Dubai Marina, UAE*

- Currency AED, time zone Asia/Dubai, languages English and Arabic
- 4 offerings (example; L1 finalizes):
  - Deluxe King, 2 guests, ~AED 650/night
  - Twin Room, 2 guests, ~AED 600/night
  - Family Room, 4 guests, ~AED 850/night
  - Marina Suite, 3 guests, ~AED 1,400/night
- Policies: check-in 15:00, check-out 12:00; free cancellation up to 48 hours before; breakfast included for Family and Suite; free parking; children welcome
- Availability for the next 60 days, with some dates sold out to show "no availability"
- Historic simulated data: ~30 days of bookings across all three channels and AI crawler visits, so charts look real

**Optional second business (fictional):** *Juniper Dental, Austin, Texas*: time-slot booking, USD, services like cleaning, consultation and whitening.

**The live demo script the system must support:**

1. The audit of the demo hotel shows a low score (e.g. ~28/100) with a human vs. AI view.
2. The owner enables AgentDesk, and the score rises (e.g. ~92/100).
3. In Claude or ChatGPT: *"Book a family room at Sandstone Boutique Hotel near Dubai Marina for January 15–18 for 2 adults and 2 kids."* The agent gets hotel info, searches availability, confirms the price with the user and books.
4. The dashboard updates: new AI booking, AED 2,550, about AED 459 commission saved.

---

## 11. Non-functional requirements (business level)

| ID | Requirement |
|---|---|
| NFR-01 | **Demo reliability:** the end-to-end booking must work on stage. There must be a recorded backup video and a fallback client (section 13). |
| NFR-02 | **Speed:** agent tool responses feel instant (target under 2 seconds). The dashboard reflects new bookings within ~5 seconds. |
| NFR-03 | **Correctness:** no overbooking, and totals reconcile exactly. |
| NFR-04 | **Security:** no secrets in the client; agent tools are rate limited; admin and dashboard require a login; guest data is minimal. |
| NFR-05 | **Hosting:** publicly reachable over HTTPS, required for remote MCP connectors. |
| NFR-06 | **Usability:** the owner dashboard is understandable without training, and the website works on mobile. |
| NFR-07 | **Observability:** agent tool calls and errors are logged, to debug during the demo. |
| NFR-08 | **Resettable:** the system returns to a clean demo state in one action. |

---

## 12. Success metrics

**Hackathon:**

- A live AI booking completed end to end in under 90 seconds of conversation
- Audit before/after score shown clearly
- The dashboard shows the booking and commission saved without manual steps
- Zero errors in at least 3 full rehearsals

**Product (after the hackathon):**

- AI-agent bookings per business per month
- Commission saved per business per month
- Conversion from free audit to paid
- Share of a business's bookings coming via AI agents

---

## 13. Constraints, assumptions and risks

### Constraints

- One week, a team of 2–3, using Claude Code for development
- All demo businesses are fictional
- No real third-party booking integrations

### Assumptions

- Claude and/or ChatGPT can connect to a remote MCP server as a custom connector on the team's accounts. **Verify on Day 1.**
- Judges accept a fictional business with realistic data.

### Risks and mitigations

| Risk | Mitigation |
|---|---|
| The MCP connector doesn't work in the target AI assistant (plan, auth or settings) | Test on Day 1. Fallback: a chat page inside AgentDesk that calls an LLM API with the same tools. |
| Live demo failure (network, AI behavior) | Recorded backup video, demo-data reset, and rehearsed prompts |
| The agent books without confirming | Strong tool descriptions, plus the demo prompt asks it to confirm |
| Scope creep | Priorities in this document are binding; cut Should and Could items first |
| "Is this cloaking?" from judges | BR-01 to BR-03, and the parity check shown in the audit |

---

## 14. Open questions for L1 to decide

1. Tech stack confirmation (suggested: Next.js, Supabase/Postgres, MCP TypeScript SDK with Streamable HTTP, deployed on Vercel)
2. MCP endpoint structure per business (path vs. subdomain) and whether agent tools need authentication for the demo
3. Exact MCP tool names, inputs, outputs and error formats
4. How "live" the dashboard is (polling vs. real-time subscription)
5. Audit scoring weights, and how the "AI view" is rendered side by side
6. The list of AI crawler user agents to recognize
7. Format and URL layout of the agent-ready version (markdown paths, llms.txt contents, schema.org types per vertical)
8. Idempotency approach for bookings
9. Whether the second vertical (UC-14) is attempted, and on which day
10. Owner authentication approach (simplest workable)

---

## 15. Guidance for the L1 spec (to prepare for Claude Code)

L1 should turn this document into a buildable plan. Recommended contents:

1. **Architecture overview:** components, how they connect, and a diagram
2. **Data model:** entities, fields, relationships and constraints, covering section 9's generality requirements
3. **MCP tool specifications:** name, description text (written for agents), input schema, output schema, errors, and the use case each serves
4. **Agent-ready version spec:** URLs, markdown templates, structured data mapping, llms.txt contents
5. **Audit spec:** each check, how it's measured, scoring and output format
6. **Screens:** a list of pages (hotel site, audit, dashboard, settings) with their contents
7. **User stories with acceptance criteria:** traceable to UC and BR IDs
8. **Seed data spec:** exact demo data from section 10
9. **Task breakdown:** small, ordered, independently testable tasks sized for Claude Code sessions, following the one-week plan:
   - Day 1: MCP connector proof
   - Day 2: data and site
   - Day 3: booking tools
   - Day 4: agent version and tracking
   - Day 5: audit
   - Day 6: polish and backup video
   - Day 7: rehearsal
10. **A CLAUDE.md draft for the repo:** project purpose, stack, folder conventions, commands, coding standards, and "never cut" rules (the booking flow, BR-01 to BR-03, BR-06 and BR-07)
11. **Test plan:** the demo script (section 10) as an end-to-end test, plus tests for the booking rules

**Rule for L1:** every requirement in L1 should trace back to an ID in this document (G, UC, BR, GEN, NFR). Anything that doesn't is out of scope unless the team agrees to add it.
