"""Audit engine: SSRF guard and checks (TC-30, TC-32), and the live demo flow (TC-31, TC-41, TC-42)."""
import os
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest

from app.domain import audit_checks
from app.errors import AppError
from app.services import safe_fetch

BACKEND = Path(__file__).resolve().parents[1]
BASE = "http://127.0.0.1:8765"
SLUG = "sandstone-boutique-hotel"
MCP = {"Accept": "application/json, text/event-stream", "User-Agent": "Claude-User"}


@pytest.mark.parametrize("url", [
    "http://127.0.0.1/", "http://localhost/", "http://10.0.0.5/", "http://192.168.1.1/", "http://169.254.169.254/latest",
    "http://[::1]/", "http://[::ffff:10.0.0.1]/", "ftp://example.com/", "file:///etc/passwd",
    "http://user:pw@example.com/", "http://example.com:8080/", "http://intranet/", "http://printer.local/"])
def test_tc30_ssrf_guard_refuses_private_and_malformed_targets(url):
    with pytest.raises(AppError) as e:
        safe_fetch.validate_url(url)
    assert e.value.code == "URL_NOT_ALLOWED"


def _material(**over):
    base = {"raw_text": "", "rendered_text": "Family Room AED 850 per night", "jsonld_nodes": [], "jsonld_parsed": 0,
            "markdown": {"declared": False, "body": None}, "llms": {"found": False, "body": None},
            "robots_allowed": {}, "mcp": {"endpoint": None, "responds": False, "tools": []},
            "agent_facts": None, "expected_facts": {"offerings": [], "prices": [], "contact": [], "policies": []}}
    base.update(over)
    return base


def test_tc32_parity_check_names_a_fact_that_is_not_on_the_human_site():
    ok = audit_checks.check_c8(_material(agent_facts=["Family Room", "AED 850"]))
    assert (ok["score"], ok["status"]) == (12, "pass")
    bad = audit_checks.check_c8(_material(agent_facts=["Family Room", "AED 790"]))
    assert bad["score"] == 0 and bad["evidence"]["missing"] == ["AED 790"]
    assert audit_checks.check_c8(_material())["score"] == 0  # no agent version to compare
    assert audit_checks.check_c8(_material(agent_facts=["x"], rendered_text=None))["status"] == "not_evaluated"


def test_robots_and_structured_data_checks():
    blocked = {t: t not in ("GPTBot", "ClaudeBot") for t in audit_checks.MAJOR_AI_ROBOTS_TOKENS}
    assert audit_checks.check_c5(_material(robots_allowed=blocked))["score"] == 8
    html = ('<html><head><script type="application/ld+json">{"@context":"https://schema.org","@type":"Hotel",'
            '"name":"H","telephone":"+1","address":{"addressLocality":"X","addressCountry":"AE"},"containsPlace":'
            '[{"@type":"HotelRoom","offers":{"@type":"Offer","priceSpecification":{"price":850,"priceCurrency":"AED"}}}]}'
            '</script></head><body><script>var hidden="AED 1"</script><p>Visible</p></body></html>')
    nodes, parsed = audit_checks.parse_jsonld(html)
    assert audit_checks.check_c2(_material(jsonld_nodes=nodes, jsonld_parsed=parsed))["score"] == 14
    assert audit_checks.extract_visible_text(html) == "Visible"


# ---------------------------------------------------------------- live server
def _login(email, password):
    c = httpx.Client(base_url=BASE, timeout=120)
    assert c.post("/login", data={"email": email, "password": password}).status_code == 303
    c.headers["X-CSRF-Token"] = c.get("/api/me").json()["csrf_token"]
    return c


def _audit(c):
    audit_id = c.post(f"/api/businesses/{SLUG}/audits", json={}).json()["audit"]["audit_id"]
    for _ in range(120):
        a = c.get(f"/api/businesses/{SLUG}/audits/{audit_id}").json()["audit"]
        if a["status"] in ("completed", "failed"):
            return a
        time.sleep(1)
    pytest.fail("audit did not finish")


def _tool(name, arguments):
    r = httpx.post(f"{BASE}/mcp/{SLUG}", headers=MCP, timeout=30, json={
        "jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": arguments}})
    return r.json()["result"]


def test_tc42_primary_demo_flow(server):
    from app.services import seed
    seed.seed_demo()  # admin and owner accounts must exist before the admin can sign in
    admin = _login("admin@agentdesk.example", "admin-test-password")
    reset = admin.post("/api/admin/demo/reset").json()
    stay = reset["demo_stay"]
    owner = _login("owner@sandstone-hotel.example", "owner-test-password")

    # 1. audit before: AgentDesk is off
    before = _audit(owner)
    assert before["status"] == "completed" and before["render_status"] == "ok", before
    assert {r["check_id"]: r["score"] for r in before["results"]} == {
        "C1": 8, "C2": 0, "C3": 0, "C4": 0, "C5": 10, "C6": 10, "C7": 0, "C8": 0}
    assert before["total_score"] == 28
    assert all(r["recommendation"] for r in before["results"] if r["status"] != "pass")
    assert httpx.get(f"{BASE}/sites/{SLUG}/llms.txt").status_code == 404

    # 2. enable AgentDesk
    assert owner.put(f"/api/businesses/{SLUG}/agent-ready", json={"enabled": True}).json()["enabled"] is True

    # 3. score improves
    after = _audit(owner)
    assert {r["check_id"]: r["score"] for r in after["results"]} == {
        "C1": 8, "C2": 14, "C3": 12, "C4": 6, "C5": 10, "C6": 10, "C7": 20, "C8": 12}
    assert after["total_score"] == 92
    readiness = owner.get(f"/api/businesses/{SLUG}/readiness").json()
    assert (readiness["before"]["total_score"], readiness["after"]["total_score"], readiness["delta"]) == (28, 92, 64)

    # 4. discover the booking interface from the website's machine-readable version
    endpoint = httpx.get(f"{BASE}/sites/{SLUG}/agent.json").json()["booking"]["mcp_endpoint"]
    assert endpoint == f"{BASE}/mcp/{SLUG}"

    # 5-6. information and availability
    info = _tool("get_business_information", {})["structuredContent"]
    assert info["business"]["name"] == "Sandstone Boutique Hotel" and len(info["offerings"]) == 4
    query = {"check_in": stay["check_in"], "check_out": stay["check_out"], "party_size": 4}
    found = _tool("search_availability", query)["structuredContent"]
    assert [(a["offering_id"], a["total"]) for a in found["available"]] == [("family-room", 2550)]

    # 7. no booking without the customer's confirmation
    booking = {**query, "offering_id": "family-room", "expected_total": 2550,
               "customer": {"name": "Sara Ahmed", "email": "sara.ahmed@example.com"}}
    refused = _tool("create_booking", {**booking, "customer_confirmed": False})
    assert refused["isError"] and "CONFIRMATION_REQUIRED" in refused["content"][0]["text"]

    # 8-9. book, then look the booking up
    created = _tool("create_booking", {**booking, "customer_confirmed": True})["structuredContent"]
    code = created["booking"]["confirmation_code"]
    assert created["booking"]["status"] == "confirmed" and created["booking"]["total"] == 2550
    assert code.startswith("SBH-") and len(code) == 10
    assert _tool("get_booking", {"confirmation_code": code, "contact": "sara.ahmed@example.com"})["structuredContent"]
    assert _tool("get_booking", {"confirmation_code": code, "contact": "wrong@example.com"})["isError"]

    # 10-11. dashboard figures and commission saved
    summary = owner.get(f"/api/businesses/{SLUG}/analytics/summary?period=all").json()
    assert summary["bookings"]["total"]["count"] == 78
    assert summary["bookings"]["by_channel"]["ai_agent"] == {"count": 11, "revenue": 21900}
    assert summary["ai"]["commission_saved"] == 3942
    newest = owner.get(f"/api/businesses/{SLUG}/bookings?channel=ai_agent").json()["bookings"][0]
    assert (newest["confirmation_code"], newest["commission_saved"], newest["agent_name"]) == (code, 459, "Claude")
    feed = owner.get(f"/api/businesses/{SLUG}/analytics/activity").json()["items"]
    newest_booking = next(i for i in feed if i["kind"] == "booking")   # later lookups sit above it in the feed
    assert (newest_booking["confirmation_code"], newest_booking["commission_saved"]) == (code, "AED 459")


def test_tc41_website_is_usable_on_mobile_and_shows_every_fact(server):
    from playwright.sync_api import sync_playwright
    facts = [f["text"] for f in httpx.get(f"{BASE}/api/public/businesses/{SLUG}").json()["facts"]]
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": 390, "height": 844})
        page.goto(f"{BASE}/sites/{SLUG}", wait_until="networkidle")
        text = page.evaluate("() => document.body.innerText")
        overflow = page.evaluate("() => document.documentElement.scrollWidth > window.innerWidth")
        browser.close()
    assert overflow is False
    assert [f for f in facts if f not in text] == []        # TC-21: every fact is on the rendered human page
