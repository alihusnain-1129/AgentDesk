"""Deployment hardening: production settings, login throttling, MCP origin check, proxy headers."""
import pytest
from starlette.testclient import TestClient

from app.config import DEV_ADMIN_PASSWORD, DEV_OWNER_PASSWORD, DEV_SESSION_SECRET, Settings
from app.main import asgi
from tests.conftest import make_business

MCP_HEADERS = {"Accept": "application/json, text/event-stream"}
LIST = {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}


def test_production_settings_reject_insecure_defaults():
    unsafe = Settings(app_url="https://agentdesk.example", demo_mode=True, audit_allow_private_hosts="localhost:8000",
                      session_secret=DEV_SESSION_SECRET, seed_owner_password=DEV_OWNER_PASSWORD,
                      seed_admin_password=DEV_ADMIN_PASSWORD)
    problems = " ".join(unsafe.production_problems())
    assert unsafe.is_production
    for name in ("SESSION_SECRET", "AUDIT_ALLOW_PRIVATE_HOSTS", "SEED_OWNER_PASSWORD", "SEED_ADMIN_PASSWORD"):
        assert name in problems
    safe = Settings(app_url="https://agentdesk.example", demo_mode=True, session_secret="x" * 40,
                    seed_owner_password="a-long-owner-password", seed_admin_password="a-long-admin-password",
                    audit_allow_private_hosts="")
    assert safe.production_problems() == []


def test_demo_mode_is_off_by_default(monkeypatch):
    monkeypatch.delenv("DEMO_MODE", raising=False)
    assert Settings(_env_file=None).demo_mode is False


def test_login_is_throttled_after_repeated_failures(client):
    email = "throttle-target@example.com"
    statuses = [client.post("/login", data={"email": email, "password": "wrong"}).status_code for _ in range(11)]
    assert statuses[:10] == [401] * 10 and statuses[10] == 429


def test_mcp_rejects_malformed_origin_and_accepts_valid_or_absent(client):
    _, slug, _, _ = make_business()
    assert client.post(f"/mcp/{slug}", json=LIST, headers=MCP_HEADERS).status_code == 200
    assert client.post(f"/mcp/{slug}", json=LIST, headers={**MCP_HEADERS, "Origin": "https://claude.ai"}).status_code == 200
    assert client.post(f"/mcp/{slug}", json=LIST, headers={**MCP_HEADERS, "Origin": "null"}).status_code == 403


def test_forwarded_header_cannot_be_used_to_dodge_the_rate_limit(client):
    _, slug, _, _ = make_business()
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "create_booking", "arguments": {
        "offering_id": "family-room", "check_in": "2027-01-15", "check_out": "2027-01-18", "party_size": 4,
        "expected_total": 2550, "customer": {"name": "Sara Ahmed", "email": "s@example.com"},
        "customer_confirmed": False}}}
    texts = [client.post(f"/mcp/{slug}", json=body, headers={**MCP_HEADERS, "X-Forwarded-For": f"203.0.113.{i}"})
             .json()["result"]["content"][0]["text"] for i in range(11)]
    assert "RATE_LIMITED" in texts[10] and "RATE_LIMITED" not in texts[9]


def test_spoofed_internal_headers_are_ignored(client):
    victim_id, _, _, _ = make_business()
    _, slug, _, _ = make_business()
    r = client.post(f"/mcp/{slug}", headers={**MCP_HEADERS, "x-agentdesk-business-id": str(victim_id)}, json={
        "jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "get_business_information", "arguments": {}}})
    assert r.json()["result"]["structuredContent"]["business"]["slug"] == slug


# ---- fixes from the independent code review ----
import http.server  # noqa: E402
import threading  # noqa: E402
from datetime import timedelta  # noqa: E402

from sqlalchemy import select, text  # noqa: E402

from app import models as m  # noqa: E402
from app.config import get_settings  # noqa: E402
from app.db import SessionLocal  # noqa: E402
from app.errors import AppError  # noqa: E402
from app.services import booking, safe_fetch  # noqa: E402
from tests.conftest import NOW, booking_input  # noqa: E402
from tests.test_api_mcp import login  # noqa: E402


def test_audit_result_page_rejects_a_non_uuid_id(client, business):
    _, slug, _, account_id = business
    login(client, account_id)
    r = client.get(f"/dashboard/{slug}/audit/%27%2Balert(document.domain)%2B%27")
    assert r.status_code == 400 and "alert(" not in r.text


def test_placeholder_secrets_from_env_example_are_rejected():
    s = Settings(app_url="https://agentdesk.example", demo_mode=True,
                 session_secret="CHANGE_ME_TO_A_LONG_RANDOM_STRING",
                 seed_owner_password="CHANGE_ME_AT_LEAST_12_CHARS", seed_admin_password="CHANGE_ME_AT_LEAST_12_CHARS",
                 audit_allow_private_hosts="")
    assert len(s.production_problems()) == 3
    behind_proxy = Settings(environment="production", app_url="http://internal:8000", session_secret="x" * 40)
    assert behind_proxy.is_production and "APP_URL" in " ".join(behind_proxy.production_problems())


def test_owner_can_cancel_a_booking_and_inventory_is_released(client, business):
    biz_id, slug, off_id, account_id = business
    booking.create_booking(biz_id, booking_input(), channel="website", now=NOW)
    csrf = login(client, account_id)
    row = client.get(f"/api/businesses/{slug}/bookings").json()["bookings"][0]
    _, other_slug, _, _ = make_business()
    assert client.post(f"/api/businesses/{other_slug}/bookings/{row['booking_id']}/cancel", headers=csrf).status_code == 404
    assert client.post(f"/api/businesses/{slug}/bookings/{row['booking_id']}/cancel").status_code == 403  # no CSRF token
    r = client.post(f"/api/businesses/{slug}/bookings/{row['booking_id']}/cancel", headers=csrf)
    assert r.status_code == 200 and r.json()["booking"]["status"] == "cancelled"
    with SessionLocal() as s:
        assert s.scalar(text("SELECT sum(units_booked) FROM availability WHERE offering_id = :o"), {"o": off_id}) == 0
    again, replay = booking.create_booking(biz_id, booking_input(), channel="website", now=NOW)
    assert replay is False and again["status"] == "confirmed"   # the cancelled booking is not replayed


def test_guest_cancellation_respects_the_free_cancellation_deadline(business):
    biz_id, _, off_id, _ = business
    view, _ = booking.create_booking(biz_id, booking_input(), channel="ai_agent", agent_name="Claude", now=NOW)
    code = view["confirmation_code"]
    late = NOW.replace(year=2027, month=1, day=14)                 # inside 48 hours of check-in on 15 Jan 15:00
    with pytest.raises(AppError) as e:
        booking.cancel_booking(biz_id, code, "sara.ahmed@example.com", True, now=late)
    assert e.value.code == "CANCELLATION_NOT_ALLOWED"
    with pytest.raises(AppError) as e:
        booking.cancel_booking(biz_id, code, "sara.ahmed@example.com", False, now=NOW)
    assert e.value.code == "CONFIRMATION_REQUIRED"
    done = booking.cancel_booking(biz_id, code, "sara.ahmed@example.com", True, now=NOW + timedelta(days=1))
    assert done["status"] == "cancelled"
    with SessionLocal() as s:
        assert s.scalar(text("SELECT sum(units_booked) FROM availability WHERE offering_id = :o"), {"o": off_id}) == 0


def test_invalid_owner_input_is_a_400_not_a_500(client, business):
    _, slug, _, account_id = business
    csrf = login(client, account_id)
    assert client.patch(f"/api/businesses/{slug}", json={"name": None}, headers=csrf).status_code == 400
    assert client.patch(f"/api/businesses/{slug}/settings", json={"max_stay_nights": None}, headers=csrf).status_code == 400
    r = client.post(f"/api/public/businesses/{slug}/bookings", content=(
        '{"offering_id":"family-room","check_in":"2027-01-15","check_out":"2027-01-18","party_size":4,'
        '"expected_total":1e999,"customer":{"name":"Sara Ahmed","email":"s@example.com"},"customer_confirmed":true}'),
        headers={"Content-Type": "application/json"})
    assert r.status_code == 400


def test_redirect_to_a_private_address_is_refused(monkeypatch):
    class Redirect(http.server.BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            self.send_response(302)
            self.send_header("Location", "http://127.0.0.1:1/internal-secret")
            self.end_headers()

        def log_message(self, *args):
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), Redirect)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        monkeypatch.setattr(get_settings(), "audit_allow_private_hosts", f"127.0.0.1:{server.server_port}")
        with pytest.raises(AppError) as e:
            safe_fetch.get(f"http://127.0.0.1:{server.server_port}/")
        assert e.value.code == "URL_NOT_ALLOWED"
    finally:
        server.shutdown()
