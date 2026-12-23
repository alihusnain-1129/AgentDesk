"""REST API and MCP tools through the real ASGI app (TDD.md TC-21 to TC-24, TC-28, TC-29, TC-33 to TC-40)."""
import json

import pytest
from sqlalchemy import select, text
from starlette.testclient import TestClient

from app import models as m
from app.db import SessionLocal
from app.domain.verticals import TEMPLATES, TOOL_NAMES
from app.main import asgi
from app.services import chat
from app.services.auth import hash_password
from tests.conftest import make_business

MCP_HEADERS = {"Accept": "application/json, text/event-stream", "User-Agent": "Claude-User"}
STAY = {"check_in": "2027-01-15", "check_out": "2027-01-18", "party_size": 4}
BOOK = {**STAY, "offering_id": "family-room", "expected_total": 2550, "customer_confirmed": True,
        "customer": {"name": "Sara Ahmed", "email": "sara.ahmed@example.com"}}


def call(client, slug, name, arguments, client_name="claude-ai"):
    r = client.post(f"/mcp/{slug}", headers=MCP_HEADERS, json={
        "jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {
            "name": name, "arguments": arguments,
            "_meta": {"io.modelcontextprotocol/clientInfo": {"name": client_name, "version": "1"}}}})
    assert r.status_code == 200, r.text
    result = r.json()["result"]
    if result.get("isError"):
        return result, json.loads(result["content"][0]["text"].split("\n\n", 1)[1])["error"]
    return result, result["structuredContent"]


def events(biz_id):
    with SessionLocal() as s:
        return s.scalars(select(m.AgentEvent).where(m.AgentEvent.business_id == biz_id)
                         .order_by(m.AgentEvent.occurred_at)).all()


def login(client, account_id, admin=False):
    email = f"user-{account_id}-{admin}@example.com".lower()
    with SessionLocal() as s:
        if not s.scalar(select(m.User).where(m.User.email == email)):
            user = m.User(email=email, password_hash=hash_password("correct-horse-battery"), is_admin=admin)
            s.add(user)
            s.flush()
            s.add(m.AccountMember(account_id=account_id, user_id=user.id))
            s.commit()
    client.cookies.clear()
    r = client.post("/login", data={"email": email, "password": "correct-horse-battery"}, follow_redirects=False)
    assert r.status_code == 303
    return {"X-CSRF-Token": client.get("/api/me").json()["csrf_token"]}


# ---- MCP ----
def test_tc33_tool_list_matches_contract(client, business):
    _, slug, _, _ = business
    r = client.post(f"/mcp/{slug}", headers=MCP_HEADERS, json={"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}})
    tools = {t["name"]: t for t in r.json()["result"]["tools"]}
    assert list(tools) == TOOL_NAMES
    booking_tool = tools["create_booking"]
    assert "explicitly confirmed" in booking_tool["description"]
    # dates are optional in the schema because one server serves stays and appointments (TC-48 covers both)
    assert set(booking_tool["inputSchema"]["required"]) == {
        "offering_id", "party_size", "expected_total", "customer", "customer_confirmed"}
    assert set(tools["search_availability"]["inputSchema"]["required"]) == {"party_size"}
    assert tools["search_availability"]["annotations"]["readOnlyHint"] is True
    assert booking_tool["annotations"]["readOnlyHint"] is False


def test_tc33_legacy_initialize_client_is_served(client, business):
    _, slug, _, _ = business
    r = client.post(f"/mcp/{slug}/", headers=MCP_HEADERS, json={"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
        "protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "claude-ai", "version": "1"}}})
    assert r.status_code == 200 and "confirmation" in r.json()["result"]["instructions"]


def test_booking_conversation_through_mcp(client, business):
    biz_id, slug, _, _ = business
    _, info = call(client, slug, "get_business_information", {})
    assert info["offerings"][0]["price"]["formatted"] == "AED 850" and "facts" not in info
    _, found = call(client, slug, "search_availability", STAY)
    assert found["available"][0]["total"] == 2550
    result, booked = call(client, slug, "create_booking", BOOK)
    code = booked["booking"]["confirmation_code"]
    assert booked["idempotent_replay"] is False and booked["booking"]["total"] == 2550
    assert code in result["content"][0]["text"]
    _, again = call(client, slug, "create_booking", BOOK)                      # TC-36
    assert again["idempotent_replay"] is True and again["booking"]["confirmation_code"] == code
    _, looked = call(client, slug, "get_booking", {"confirmation_code": code, "contact": "sara.ahmed@example.com"})
    assert looked["booking"]["status"] == "confirmed"
    _, missing = call(client, slug, "get_booking", {"confirmation_code": code, "contact": "nope@example.com"})
    assert missing["code"] == "BOOKING_NOT_FOUND"
    with SessionLocal() as s:
        b = s.scalars(select(m.Booking).where(m.Booking.business_id == biz_id)).one()
        assert (b.channel, b.agent_name) == ("ai_agent", "Claude")
    logged = events(biz_id)                                                    # TC-37
    assert [e.tool_name for e in logged] == ["get_business_information", "search_availability", "create_booking",
                                             "create_booking", "get_booking", "get_booking"]
    assert [e.status for e in logged][-1] == "error" and logged[-1].error_code == "BOOKING_NOT_FOUND"
    assert sum(e.booking_id is not None for e in logged) == 1
    dump = json.dumps([e.request_summary for e in logged]) + "".join(e.agent_name for e in logged)
    assert "Sara" not in dump and "example.com" not in dump and code not in dump


def test_tc34_confirmation_required(client, business):
    biz_id, slug, _, _ = business
    _, err = call(client, slug, "create_booking", {**BOOK, "customer_confirmed": False})
    assert err["code"] == "CONFIRMATION_REQUIRED"
    with SessionLocal() as s:
        assert s.scalar(text("SELECT count(*) FROM bookings WHERE business_id = :b"), {"b": biz_id}) == 0


def test_tc35_wrong_expected_total(client, business):
    _, slug, _, _ = business
    _, err = call(client, slug, "create_booking", {**BOOK, "expected_total": 2400})
    assert err["code"] == "PRICE_CHANGED" and err["details"]["current_total"] == 2550


def test_tc38_unknown_or_unpublished_business_is_404_never_401(client):
    _, disabled_slug, _, _ = make_business(enabled=False)
    for slug in ("no-such-business", disabled_slug):
        r = client.post(f"/mcp/{slug}", headers=MCP_HEADERS, json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
        assert r.status_code == 404
    assert client.get(f"/mcp/{disabled_slug}").status_code == 405
    assert client.options(f"/mcp/{disabled_slug}").headers["access-control-allow-origin"] == "*"


def test_tc29_rate_limit_on_create_booking(client, business):
    biz_id, slug, _, _ = business
    codes = [call(client, slug, "create_booking", {**BOOK, "customer_confirmed": False})[1]["code"] for _ in range(11)]
    assert codes[:10] == ["CONFIRMATION_REQUIRED"] * 10 and codes[10] == "RATE_LIMITED"


def test_tc39_generality_same_tool_names_and_time_slot_rows():
    assert {t["booking_mode"] for t in TEMPLATES.values()} == {"date_range", "time_slot"}
    assert TEMPLATES["hotel"]["labels"]["offering_singular"] != TEMPLATES["clinic"]["labels"]["offering_singular"]
    assert TOOL_NAMES == ["get_business_information", "search_availability", "create_booking", "get_booking"]
    biz_id, _, off_id, _ = make_business(vertical="clinic", mode="time_slot", days=0)
    with SessionLocal() as s:
        s.execute(text("INSERT INTO availability (id, business_id, offering_id, slot_start, slot_end, units_total, units_booked) "
                       "VALUES (gen_random_uuid(), :b, :o, '2027-01-15 09:00+00', '2027-01-15 10:00+00', 1, 0)"),
                  {"b": biz_id, "o": off_id})
        s.commit()
    with SessionLocal() as s, pytest.raises(Exception):
        s.execute(text("INSERT INTO availability (id, business_id, offering_id, stay_date, slot_start, slot_end, units_total, units_booked) "
                       "VALUES (gen_random_uuid(), :b, :o, '2027-01-15', '2027-01-15 09:00+00', '2027-01-15 10:00+00', 1, 0)"),
                  {"b": biz_id, "o": off_id})


# ---- website and agent-ready files ----
def test_tc23_enable_switch_publishes_and_unpublishes(client):
    biz_id, slug, _, account_id = make_business(enabled=False)
    files = [f"/sites/{slug}/llms.txt", f"/sites/{slug}/index.md", f"/sites/{slug}/agent.json"]
    assert [client.get(f).status_code for f in files] == [404, 404, 404]
    assert "application/ld+json" not in client.get(f"/sites/{slug}").text
    csrf = login(client, account_id)
    assert client.put(f"/api/businesses/{slug}/agent-ready", json={"enabled": True}, headers=csrf).json()["enabled"] is True
    client.cookies.clear()  # published files need no credentials
    assert [client.get(f).status_code for f in files] == [200, 200, 200]
    page = client.get(f"/sites/{slug}").text
    assert 'type="text/markdown"' in page and "application/ld+json" in page
    assert client.get(f"/sites/{slug}/llms.txt").text.startswith("# Test Hotel")


def test_tc21_site_html_has_contact_and_policies_but_no_rooms_or_prices(client, business):
    _, slug, _, _ = business
    html = client.get(f"/sites/{slug}").text
    visible = html.split("<body", 1)[1].split("<script>", 1)[0]
    assert "Check-in is from 15:00." in visible and "info@test.example" in visible and "+971 4 555 0142" in visible
    assert "Family Room" not in visible and "AED 850" not in visible      # rendered in the browser on purpose
    md = client.get(f"/sites/{slug}/index.md").text
    snapshot = client.get(f"/api/public/businesses/{slug}").json()
    assert all(f["text"] in md for f in snapshot["facts"])


def test_tc22_same_body_for_browser_and_crawler_and_tc24_visit_logged(client, business):
    biz_id, slug, _, _ = business
    browser = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/131.0 Safari/537.36"}
    bot = {"User-Agent": "Mozilla/5.0 (compatible; ClaudeBot/1.0)"}
    for path in (f"/sites/{slug}", f"/sites/{slug}/index.md"):
        assert client.get(path, headers=browser).content == client.get(path, headers=bot).content
    visits = [e for e in events(biz_id) if e.event_type == "crawler_visit"]
    assert [(e.agent_name, e.path) for e in visits] == [("ClaudeBot", f"/sites/{slug}"), ("ClaudeBot", f"/sites/{slug}/index.md")]


def test_etag_changes_with_price_and_supports_revalidation(client, business):
    _, slug, off_id, _ = business
    first = client.get(f"/sites/{slug}/index.md")
    assert client.get(f"/sites/{slug}/index.md", headers={"If-None-Match": first.headers["etag"]}).status_code == 304
    with SessionLocal() as s:
        s.execute(text("UPDATE rates SET amount_minor = 91000 WHERE offering_id = :o"), {"o": off_id})
        s.commit()
    assert client.get(f"/sites/{slug}/index.md").headers["etag"] != first.headers["etag"]


# ---- owner API ----
def test_tc28_owner_routes_need_session_membership_and_csrf(client, business):
    _, slug, _, account_id = business
    _, other_slug, _, _ = make_business()
    client.cookies.clear()
    owner_gets = ["", "/offerings", "/availability", "/policies", "/bookings", "/audits", "/readiness", "/agent-ready",
                  "/analytics/summary", "/analytics/timeseries", "/analytics/activity"]
    assert {client.get(f"/api/businesses/{slug}{p}").status_code for p in owner_gets} == {401}
    assert client.post("/api/admin/demo/reset").status_code == 401
    assert client.get(f"/dashboard/{slug}", follow_redirects=False).status_code == 303
    csrf = login(client, account_id)
    assert {client.get(f"/api/businesses/{slug}{p}").status_code for p in owner_gets} == {200}
    assert {client.get(f"/api/businesses/{other_slug}{p}").status_code for p in owner_gets} == {404}
    assert client.patch(f"/api/businesses/{slug}/settings", json={"commission_rate_bps": 2000}).status_code == 403
    assert client.patch(f"/api/businesses/{slug}/settings", json={"commission_rate_bps": 2000}, headers=csrf).status_code == 200
    assert client.patch(f"/api/businesses/{slug}/settings", json={"commission_rate_bps": 20000}, headers=csrf).status_code == 400
    assert client.post("/api/admin/demo/reset", headers=csrf).status_code == 403
    assert client.post("/login", data={"email": "x@example.com", "password": "bad"}).status_code == 401


def test_tc20_owner_price_change_reaches_site_data_markdown_and_tool(client, business):
    _, slug, _, account_id = business
    csrf = login(client, account_id)
    r = client.put(f"/api/businesses/{slug}/offerings/family-room/base-rate", json={"amount": 900}, headers=csrf)
    assert r.status_code == 200 and r.json()["offering"]["base_rate"] == 900
    assert client.get(f"/api/public/businesses/{slug}").json()["offerings"][0]["price"]["formatted"] == "AED 900"
    assert "AED 900 per night" in client.get(f"/sites/{slug}/index.md").text
    assert call(client, slug, "search_availability", STAY)[1]["available"][0]["total"] == 2700


def test_public_booking_is_website_channel_and_rejects_channel_field(client, business):
    biz_id, slug, _, _ = business
    body = {**BOOK, "customer": {"name": "Web Guest", "email": "web@example.com"}}
    assert client.post(f"/api/public/businesses/{slug}/bookings", json={**body, "channel": "ota"}).status_code == 400
    r = client.post(f"/api/public/businesses/{slug}/bookings", json=body)
    assert r.status_code == 201
    code = r.json()["booking"]["confirmation_code"]
    with SessionLocal() as s:
        assert s.scalar(select(m.Booking.channel).where(m.Booking.confirmation_code == code)) == "website"
    ok = client.post(f"/api/public/businesses/{slug}/bookings/lookup", json={"confirmation_code": code, "contact": "web@example.com"})
    bad = client.post(f"/api/public/businesses/{slug}/bookings/lookup", json={"confirmation_code": code, "contact": "x@example.com"})
    assert (ok.status_code, bad.status_code) == (200, 404)


def test_health(client):
    assert client.get("/health").json()["status"] == "ok"


# ---- fallback chat ----
def test_tc40_fallback_chat_books_through_the_mcp_endpoint(client, business):
    biz_id, slug, _, _ = business
    script = iter([
        {"content": None, "tool_calls": [{"id": "1", "name": "search_availability", "arguments": STAY}]},
        {"content": None, "tool_calls": [{"id": "2", "name": "create_booking", "arguments": BOOK}]},
        {"content": "Your booking is confirmed.", "tool_calls": []}])

    class Local:  # routes the chat's HTTP calls to the in-process app
        def post(self, url, json, headers):
            return client.post(url.split("8765", 1)[1], json=json, headers=headers)

    result = chat.run_chat(slug, [{"role": "user", "content": "Book a family room"}],
                           llm=lambda messages, tools: next(script), http_client=Local())
    assert result["reply"] == "Your booking is confirmed."
    assert [t["name"] for t in result["tool_calls"]] == ["search_availability", "create_booking"]
    with SessionLocal() as s:
        b = s.scalars(select(m.Booking).where(m.Booking.business_id == biz_id)).one()
        assert (b.channel, b.agent_name) == ("ai_agent", "AgentDesk demo chat")
