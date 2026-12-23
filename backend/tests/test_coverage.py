"""TC-53 to TC-57: cancel_booking, audit of another public URL, availability edits, health and 404 cases."""
import time
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from mcp.server.mcpserver import MCPServer
from mcp.server.transport_security import TransportSecuritySettings
from sqlalchemy import select
from starlette.testclient import TestClient

from agentdesk_mcp.tools import INSTRUCTIONS, register_tools
from app import models as m
from app.config import get_settings
from app.db import SessionLocal
from app.errors import AppError
from app.services import booking
from tests.conftest import CHECK_IN, CHECK_OUT, LIVE_BASE, NOW, booking_input, make_business
from tests.test_api_mcp import MCP_HEADERS, call, login

EMAIL = "sara.ahmed@example.com"
# Free cancellation ends 48 hours before the 15:00 check-in on 2027-01-15, Dubai time (UTC+4).
DEADLINE = datetime(2027, 1, 13, 11, 0, tzinfo=timezone.utc)


def book(biz_id):
    view, _ = booking.create_booking(biz_id, booking_input(), channel="ai_agent", agent_name="Claude", now=NOW)
    return view["confirmation_code"]


def booked_units(off_id):
    with SessionLocal() as s:
        return sum(s.scalars(select(m.Availability.units_booked).where(m.Availability.offering_id == off_id)))


def error_code(fn):
    with pytest.raises(AppError) as e:
        fn()
    return e.value.code


# ---- TC-53: cancel_booking (UC-09) ----
def test_tc53_cancel_inside_the_free_period_releases_the_rooms(business):
    biz_id, _, off_id, _ = business
    code = book(biz_id)
    assert booked_units(off_id) == 3  # one room on each of three nights

    view = booking.cancel_booking(biz_id, code, EMAIL, True, now=DEADLINE)

    assert view["status"] == "cancelled" and view["cancelled_at"]
    assert booked_units(off_id) == 0
    again = booking.cancel_booking(biz_id, code, EMAIL, True, now=DEADLINE)  # repeating changes nothing
    assert again["status"] == "cancelled" and booked_units(off_id) == 0


def test_tc53_cancelled_dates_can_be_booked_again_by_the_same_customer(business):
    biz_id, _, off_id, _ = business
    first = book(biz_id)
    booking.cancel_booking(biz_id, first, EMAIL, True, now=NOW)

    view, replay = booking.create_booking(biz_id, booking_input(), channel="ai_agent", agent_name="Claude", now=NOW)

    assert replay is False and view["confirmation_code"] != first
    assert booked_units(off_id) == 3


def test_tc53_cancel_after_the_free_period_is_refused_and_keeps_the_booking(business):
    biz_id, _, off_id, _ = business
    code = book(biz_id)

    with pytest.raises(AppError) as e:
        booking.cancel_booking(biz_id, code, EMAIL, True, now=DEADLINE + timedelta(minutes=1))

    assert e.value.code == "CANCELLATION_NOT_ALLOWED"
    assert booking.get_booking(biz_id, code, EMAIL)["status"] == "confirmed"
    assert booked_units(off_id) == 3


def test_tc53_cancel_needs_customer_confirmation_and_the_matching_contact(business):
    biz_id, _, off_id, _ = business
    code = book(biz_id)

    assert error_code(lambda: booking.cancel_booking(biz_id, code, EMAIL, False, now=NOW)) == "CONFIRMATION_REQUIRED"
    assert error_code(lambda: booking.cancel_booking(biz_id, code, "other@example.com", True, now=NOW)) == "BOOKING_NOT_FOUND"
    assert booked_units(off_id) == 3


def test_tc53_owner_can_cancel_after_the_free_period(business):
    biz_id, _, off_id, _ = business
    code = book(biz_id)
    with SessionLocal() as s:
        booking_id = s.scalar(select(m.Booking.id).where(m.Booking.confirmation_code == code))

    view = booking.cancel_booking_as_owner(biz_id, booking_id, now=DEADLINE + timedelta(days=1))

    assert view["status"] == "cancelled" and booked_units(off_id) == 0


def test_tc53_cancel_tool_is_not_offered_while_the_flag_is_off(client, business):
    _, slug, _, _ = business
    r = client.post(f"/mcp/{slug}", headers=MCP_HEADERS, json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    assert "cancel_booking" not in [t["name"] for t in r.json()["result"]["tools"]]


def test_tc53_cancel_tool_cancels_through_mcp_when_the_flag_is_on(client, business, monkeypatch):
    biz_id, slug, off_id, _ = business
    stay = {"check_in": CHECK_IN.isoformat(), "check_out": CHECK_OUT.isoformat()}
    _, made = call(client, slug, "create_booking", {
        **stay, "offering_id": "family-room", "party_size": 4, "expected_total": 2550,
        "customer": {"name": "Sara Ahmed", "email": EMAIL}, "customer_confirmed": True})
    code = made["booking"]["confirmation_code"]

    monkeypatch.setattr(get_settings(), "enable_cancel_booking_tool", True)
    server = MCPServer("agentdesk-test", instructions=INSTRUCTIONS)
    register_tools(server)  # the tool set is fixed at start-up, so the flag needs a server of its own
    app = server.streamable_http_app(streamable_http_path="/", json_response=True, stateless_http=True,
                                     transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False))
    headers = {**MCP_HEADERS, "x-agentdesk-business-id": str(biz_id), "x-agentdesk-client-key": "tc53"}

    def rpc(c, method, params=None):
        return c.post("/", headers=headers, json={"jsonrpc": "2.0", "id": 1, "method": method,
                                                  "params": params or {}}).json()["result"]

    with TestClient(app) as c:
        tool = next(t for t in rpc(c, "tools/list")["tools"] if t["name"] == "cancel_booking")
        refused = rpc(c, "tools/call", {"name": "cancel_booking", "arguments": {
            "confirmation_code": code, "contact": EMAIL, "customer_confirmed": False}})
        done = rpc(c, "tools/call", {"name": "cancel_booking", "arguments": {
            "confirmation_code": code, "contact": EMAIL, "customer_confirmed": True}})

    assert tool["annotations"]["destructiveHint"] is True
    assert refused["isError"] is True and "CONFIRMATION_REQUIRED" in refused["content"][0]["text"]
    assert done.get("isError") is not True
    assert done["structuredContent"]["booking"]["status"] == "cancelled"
    assert booked_units(off_id) == 0
    with SessionLocal() as s:
        logged = s.scalars(select(m.AgentEvent.status).where(
            m.AgentEvent.business_id == biz_id, m.AgentEvent.tool_name == "cancel_booking")).all()
    assert sorted(logged) == ["error", "success"]


# ---- TC-54: audit of another public URL (UC-01, Should) ----
def test_tc54_audit_of_another_url_is_scored_but_never_counts_as_readiness(server, client):
    _, own_slug, _, account_id = make_business(enabled=False)
    _, other_slug, _, _ = make_business(enabled=True)
    login(client, account_id)  # creates the owner; the live server needs a session of its own
    c = httpx.Client(base_url=LIVE_BASE, timeout=120)
    signed_in = c.post("/login", data={"email": f"user-{account_id}-false@example.com", "password": "correct-horse-battery"})
    assert signed_in.status_code == 303
    c.headers["X-CSRF-Token"] = c.get("/api/me").json()["csrf_token"]
    target = f"{LIVE_BASE}/sites/{other_slug}"

    started = c.post(f"/api/businesses/{own_slug}/audits", json={"url": target})
    assert started.status_code == 202, started.text
    audit_id = started.json()["audit"]["audit_id"]
    assert started.json()["audit"]["is_own_site"] is False
    for _ in range(120):
        audit = c.get(f"/api/businesses/{own_slug}/audits/{audit_id}").json()["audit"]
        if audit["status"] in ("completed", "failed"):
            break
        time.sleep(1)

    assert audit["status"] == "completed", audit
    assert audit["target_url"] == target and audit["is_own_site"] is False
    assert [r["check_id"] for r in audit["results"]] == [f"C{i}" for i in range(1, 9)]
    assert audit["total_score"] == sum(r["score"] for r in audit["results"])
    assert 0 < audit["total_score"] <= 100
    readiness = c.get(f"/api/businesses/{own_slug}/readiness").json()
    assert readiness["score"] is None and readiness["audit_id"] is None  # only the own site sets readiness


def test_tc54_audit_of_a_private_address_is_refused_and_nothing_is_stored(client, business):
    biz_id, slug, _, account_id = business
    csrf = login(client, account_id)

    r = client.post(f"/api/businesses/{slug}/audits", headers=csrf, json={"url": "http://192.168.1.10/"})

    assert r.status_code == 422 and r.json()["error"]["code"] == "URL_NOT_ALLOWED"
    with SessionLocal() as s:
        assert s.scalars(select(m.Audit).where(m.Audit.business_id == biz_id)).all() == []


# ---- TC-55: availability edits (UC-02, BR-07) ----
def calendar(client, slug):
    r = client.get(f"/api/businesses/{slug}/availability", params={"date_from": CHECK_IN, "date_to": CHECK_OUT})
    return {d["date"]: d for d in r.json()["offerings"][0]["days"]}


def test_tc55_owner_changes_units_for_a_date_range(client, business):
    _, slug, _, account_id = business
    csrf = login(client, account_id)

    r = client.put(f"/api/businesses/{slug}/availability", headers=csrf, json={
        "offering_id": "family-room", "date_from": "2027-01-15", "date_to": "2027-01-16", "units_total": 5})

    assert r.status_code == 200 and r.json() == {"offering_id": "family-room", "units_total": 5}
    days = calendar(client, slug)
    assert [days[d]["units_total"] for d in ("2027-01-15", "2027-01-16", "2027-01-17")] == [5, 5, 3]
    found = client.post(f"/api/public/businesses/{slug}/availability/search", json={
        "check_in": "2027-01-15", "check_out": "2027-01-17", "party_size": 4}).json()
    assert found["available"][0]["units_available"] == 5


def test_tc55_units_cannot_go_below_what_is_already_booked(client, business):
    biz_id, slug, _, account_id = business
    booking.create_booking(biz_id, booking_input(quantity=2, expected_total=5100), channel="website", now=NOW)
    csrf = login(client, account_id)

    r = client.put(f"/api/businesses/{slug}/availability", headers=csrf, json={
        "offering_id": "family-room", "date_from": "2027-01-14", "date_to": "2027-01-16", "units_total": 1})

    assert r.status_code == 409 and r.json()["error"]["code"] == "CONFLICT"
    days = calendar(client, slug)
    assert days["2027-01-15"]["units_total"] == 3 and days["2027-01-15"]["units_booked"] == 2


@pytest.mark.parametrize("change, status, code", [
    ({"date_from": "2027-01-16", "date_to": "2027-01-15"}, 400, "VALIDATION_ERROR"),
    ({"units_total": -1}, 400, "VALIDATION_ERROR"),
    ({"offering_id": "no-such-room"}, 404, "OFFERING_NOT_FOUND"),
])
def test_tc55_invalid_availability_edits_are_refused(client, business, change, status, code):
    _, slug, _, account_id = business
    csrf = login(client, account_id)
    body = {"offering_id": "family-room", "date_from": "2027-01-15", "date_to": "2027-01-16", "units_total": 5, **change}

    r = client.put(f"/api/businesses/{slug}/availability", headers=csrf, json=body)

    assert (r.status_code, r.json()["error"]["code"]) == (status, code)
    assert calendar(client, slug)["2027-01-15"]["units_total"] == 3


# ---- TC-56: health (NFR-07) ----
def test_tc56_health_reports_the_application_and_the_database(client):
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok", "database": "ok", "version": get_settings().app_version}


# ---- TC-57: unknown business and missing language ----
def test_tc57_unknown_business_is_404_on_every_public_route(client):
    assert client.get("/api/public/businesses/no-such-business").json()["error"]["code"] == "NOT_FOUND"
    statuses = [client.get(path).status_code for path in (
        "/api/public/businesses/no-such-business", "/sites/no-such-business", "/sites/no-such-business/book",
        "/sites/no-such-business/llms.txt", "/sites/no-such-business/index.md", "/sites/no-such-business/agent.json")]
    search = client.post("/api/public/businesses/no-such-business/availability/search", json={
        "check_in": "2027-01-15", "check_out": "2027-01-18", "party_size": 2})
    assert statuses == [404] * 6 and search.status_code == 404


def test_tc57_arabic_markdown_is_404_when_the_business_has_no_arabic(client, business):
    _, slug, _, _ = business  # languages: English only

    assert client.get(f"/sites/{slug}/index.md").status_code == 200
    assert client.get(f"/sites/{slug}/index.ar.md").status_code == 404
