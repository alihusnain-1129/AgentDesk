"""TC-58 to TC-64: strict MCP input, structured errors, rejected-call events, capabilities, fallback chat errors."""
import json

import httpx2
import pytest
from sqlalchemy import func, select
from starlette.testclient import TestClient

from mcp.server.transport_security import TransportSecuritySettings

from agentdesk_mcp.tools import build_server
from app import models as m
from app.config import get_settings
from app.db import SessionLocal
from app.errors import AppError
from app.services import chat
from tests.conftest import make_business
from tests.test_api_mcp import BOOK, MCP_HEADERS, STAY, call, events, login

LOOKUP = {"confirmation_code": "TST-AAAAAA", "contact": "sara.ahmed@example.com"}
VALID_ARGS = {"get_business_information": {}, "search_availability": STAY, "create_booking": BOOK, "get_booking": LOOKUP,
              "cancel_booking": {**LOOKUP, "customer_confirmed": True}}


def rows(model, biz_id):
    with SessionLocal() as s:
        return s.scalar(select(func.count()).select_from(model).where(model.business_id == biz_id))


def units_booked(biz_id):
    with SessionLocal() as s:
        return int(s.scalar(select(func.coalesce(func.sum(m.Availability.units_booked), 0)).where(
            m.Availability.business_id == biz_id)))


def raw_call(client, slug, name, arguments):
    r = client.post(f"/mcp/{slug}", headers=MCP_HEADERS, json={"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                                               "params": {"name": name, "arguments": arguments}})
    assert r.status_code == 200, r.text
    return r.json()["result"]


@pytest.fixture
def cancel_server(monkeypatch):
    """A server of its own with cancel_booking registered: the tool set is fixed when a server is built."""
    monkeypatch.setattr(get_settings(), "enable_cancel_booking_tool", True)
    app = build_server("agentdesk-test").streamable_http_app(
        streamable_http_path="/", json_response=True, stateless_http=True,
        transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False))
    with TestClient(app) as c:
        def rpc(biz_id, method, params=None):
            headers = {**MCP_HEADERS, "x-agentdesk-business-id": str(biz_id), "x-agentdesk-client-key": "tc61"}
            return c.post("/", headers=headers, json={"jsonrpc": "2.0", "id": 1, "method": method,
                                                      "params": params or {}}).json()
        yield rpc


def error_of(result):
    assert result["isError"] is True
    return json.loads(result["content"][0]["text"].split("\n\n", 1)[1])["error"]


# ---- TC-58: strict customer confirmation (BR-16) ----
def test_tc58_boolean_true_books(client, business):
    biz_id, slug, _, _ = business
    _, booked = call(client, slug, "create_booking", {**BOOK, "customer_confirmed": True})
    assert booked["booking"]["status"] == "confirmed" and rows(m.Booking, biz_id) == 1


def test_tc58_boolean_false_is_confirmation_required(client, business):
    biz_id, slug, _, _ = business
    _, err = call(client, slug, "create_booking", {**BOOK, "customer_confirmed": False})
    assert err["code"] == "CONFIRMATION_REQUIRED" and rows(m.Booking, biz_id) == 0


@pytest.mark.parametrize("value", ["yes", "true", "1", 1, None, "MISSING"], ids=repr)
def test_tc58_anything_but_a_boolean_is_refused(client, business, value):
    biz_id, slug, _, _ = business
    args = {k: v for k, v in BOOK.items() if k != "customer_confirmed"}
    if value != "MISSING":
        args["customer_confirmed"] = value
    _, err = call(client, slug, "create_booking", args)
    assert err["code"] == "VALIDATION_ERROR" and err["retryable"] is False
    assert "customer_confirmed" in [i["path"] for i in err["details"]["issues"]]
    assert "customer_confirmed" in err["message"]
    assert rows(m.Booking, biz_id) == 0 and rows(m.Guest, biz_id) == 0 and units_booked(biz_id) == 0


@pytest.mark.parametrize("value", ["yes", "true", 1, None], ids=repr)
def test_tc58_website_booking_api_is_strict_too(client, business, value):
    biz_id, slug, _, _ = business
    r = client.post(f"/api/public/businesses/{slug}/bookings", json={**BOOK, "customer_confirmed": value})
    assert r.status_code == 400 and r.json()["error"]["code"] == "VALIDATION_ERROR"
    assert rows(m.Booking, biz_id) == 0


def test_tc58_cancel_booking_confirmation_is_strict(business, cancel_server):
    biz_id, _, _, _ = business
    for value in ("yes", "true", 1, None):
        err = error_of(cancel_server(biz_id, "tools/call", {"name": "cancel_booking", "arguments": {
            **LOOKUP, "customer_confirmed": value}})["result"])
        assert err["code"] == "VALIDATION_ERROR"


# ---- TC-59: structured validation errors (L1SPEC 8) ----
@pytest.mark.parametrize("tool,arguments,path", [
    ("search_availability", {"check_in": "2027-01-15", "check_out": "2027-01-18"}, "party_size"),
    ("search_availability", {**STAY, "party_size": "four"}, "party_size"),
    ("search_availability", {**STAY, "party_size": 0}, "party_size"),
    ("create_booking", {k: v for k, v in BOOK.items() if k != "customer"}, "customer"),
    ("create_booking", {**BOOK, "customer": {"name": "S", "email": "s@example.com"}}, "customer.name"),
    ("create_booking", {**BOOK, "customer": {"name": "Sara Ahmed", "email": "s@example.com", "card": "4111"}}, "customer.card"),
    ("create_booking", {**BOOK, "quantity": 11}, "quantity"),
    ("create_booking", {**BOOK, "special_requests": "x" * 501}, "special_requests"),
    ("get_booking", {"confirmation_code": "TST-AAAAAA"}, "contact"),
    ("get_business_information", {"language": 123}, "language"),
])
def test_tc59_invalid_arguments_use_the_l1_error_format(client, business, tool, arguments, path):
    _, slug, _, _ = business
    result = raw_call(client, slug, tool, arguments)
    text = result["content"][0]["text"]
    err = error_of(result)
    assert set(err) == {"code", "message", "retryable", "details"}
    assert err["code"] == "VALIDATION_ERROR" and err["retryable"] is False
    assert path in [i["path"] for i in err["details"]["issues"]]
    assert text.startswith(err["message"]) and tool in err["message"] and "again" in err["message"]
    for leak in ("pydantic", "Arguments\n", "Traceback", "Error executing tool", "4111"):
        assert leak not in text


def test_tc59_business_error_codes_are_unchanged(client, business):
    _, slug, _, _ = business
    _, price = call(client, slug, "create_booking", {**BOOK, "expected_total": 2400})
    assert price["code"] == "PRICE_CHANGED" and price["details"]["current_total"] == 2550
    _, dates = call(client, slug, "search_availability", {**STAY, "check_out": "2027-01-10"})
    assert dates["code"] == "INVALID_DATES"
    _, missing = call(client, slug, "get_booking", LOOKUP)
    assert missing["code"] == "BOOKING_NOT_FOUND"
    _, sold_slug, _, _ = make_business(units=1)
    call(client, sold_slug, "create_booking", BOOK)
    _, sold = call(client, sold_slug, "create_booking", {**BOOK, "customer": {"name": "Omar Khan", "email": "o@example.com"}})
    assert sold["code"] == "NO_AVAILABILITY"


def test_tc59_customer_object_sent_as_a_json_string_still_works(client, business):
    _, slug, _, _ = business
    _, booked = call(client, slug, "create_booking", {**BOOK, "customer": json.dumps(BOOK["customer"])})
    assert booked["booking"]["status"] == "confirmed"


# ---- TC-60: one event for every call, rejected ones included (L1SPEC 8.6, NFR-07) ----
def test_tc60_one_event_for_each_successful_invalid_and_unknown_call(client, business):
    biz_id, slug, _, _ = business
    call(client, slug, "search_availability", STAY)
    raw_call(client, slug, "search_availability", {"check_in": "2027-01-15", "check_out": "2027-01-18"})
    raw_call(client, slug, "search_availability", {"check_in": "2027-01-15", "check_out": "2027-01-18"})
    raw_call(client, slug, "create_booking", {**BOOK, "customer_confirmed": "yes", "card_number": "4111111111111111"})
    raw_call(client, slug, "delete_booking", {"confirmation_code": "TST-AAAAAA", "note": "Sara Ahmed"})
    raw_call(client, slug, "x" * 300 + "<script>", {})
    logged = events(biz_id)
    assert [(e.tool_name, e.status, e.error_code) for e in logged[:5]] == [
        ("search_availability", "success", None),
        ("search_availability", "error", "VALIDATION_ERROR"),
        ("search_availability", "error", "VALIDATION_ERROR"),
        ("create_booking", "error", "VALIDATION_ERROR"),
        ("delete_booking", "error", "VALIDATION_ERROR")]
    assert len(logged) == 6 and logged[5].error_code == "VALIDATION_ERROR" and len(logged[5].tool_name) <= 64
    assert "<" not in logged[5].tool_name
    assert all(e.event_type == "tool_call" and e.agent_name == "Claude" and e.booking_id is None for e in logged[1:])
    assert logged[1].request_summary == {"rejected": "invalid_arguments", "fields": ["party_size"]}
    assert logged[3].request_summary["fields"] == ["card_number", "customer_confirmed"]
    assert logged[4].request_summary == {"rejected": "unknown_tool"}
    dump = json.dumps([e.request_summary for e in logged]) + "".join(e.tool_name for e in logged)
    for secret in ("Sara", "example.com", "4111", "TST-AAAAAA"):
        assert secret not in dump


def test_tc60_rejected_calls_stay_inside_their_business_and_count_towards_the_limit(client, business):
    biz_id, slug, _, _ = business
    other_id, _, _, _ = make_business()
    for _ in range(3):
        raw_call(client, slug, "no_such_tool", {})
    assert len(events(biz_id)) == 3 and len(events(other_id)) == 0


def test_tc60_rejected_calls_are_rate_limited(client, business, monkeypatch):
    from app.services import rate_limit
    biz_id, slug, _, _ = business
    monkeypatch.setattr(rate_limit, "consume", lambda *a, **k: False)
    err = error_of(raw_call(client, slug, "no_such_tool", {}))
    assert err["code"] == "RATE_LIMITED" and err["retryable"] is True
    assert [(e.status, e.error_code) for e in events(biz_id)] == [("error", "RATE_LIMITED")]


# ---- TC-61: unknown arguments are rejected by every tool; schemas say so (L1SPEC 8) ----
def test_tc61_published_schemas_forbid_additional_properties(client, business):
    _, slug, _, _ = business
    r = client.post(f"/mcp/{slug}", headers=MCP_HEADERS, json={"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}})
    tools = r.json()["result"]["tools"]
    assert len(tools) == 4
    for tool in tools:
        assert tool["inputSchema"]["additionalProperties"] is False, tool["name"]
    booking_tool = next(t for t in tools if t["name"] == "create_booking")
    assert booking_tool["inputSchema"]["properties"]["customer_confirmed"]["type"] == "boolean"
    assert booking_tool["inputSchema"]["$defs"]["Customer"]["additionalProperties"] is False


@pytest.mark.parametrize("tool", ["get_business_information", "search_availability", "create_booking", "get_booking"])
def test_tc61_every_tool_rejects_an_unknown_argument(client, business, tool):
    biz_id, slug, _, _ = business
    err = error_of(raw_call(client, slug, tool, {**VALID_ARGS[tool], "channel": "website"}))
    assert err["code"] == "VALIDATION_ERROR" and "channel" in err["message"]
    assert {"path": "channel", "message": "Unknown argument."} in err["details"]["issues"]
    assert rows(m.Booking, biz_id) == 0
    assert [(e.tool_name, e.error_code) for e in events(biz_id)] == [(tool, "VALIDATION_ERROR")]


def test_tc61_valid_arguments_still_work_on_every_tool(client, business):
    _, slug, _, _ = business
    _, info = call(client, slug, "get_business_information", {"language": "en"})
    _, found = call(client, slug, "search_availability", {**STAY, "quantity": 1, "offering_id": "family-room"})
    _, booked = call(client, slug, "create_booking", {**BOOK, "quantity": 1, "special_requests": "Late arrival"})
    _, looked = call(client, slug, "get_booking", {"confirmation_code": booked["booking"]["confirmation_code"],
                                                   "contact": "sara.ahmed@example.com"})
    assert info["booking"]["mode"] == "date_range" and found["available"][0]["total"] == 2550
    assert looked["booking"]["status"] == "confirmed"


def test_tc61_cancel_booking_with_the_flag_on(business, cancel_server):
    biz_id, _, _, _ = business
    tools = {t["name"]: t for t in cancel_server(biz_id, "tools/list")["result"]["tools"]}
    assert list(tools)[-1] == "cancel_booking" and len(tools) == 5
    assert all(t["inputSchema"]["additionalProperties"] is False for t in tools.values())
    err = error_of(cancel_server(biz_id, "tools/call", {"name": "cancel_booking", "arguments": {
        **VALID_ARGS["cancel_booking"], "force": True}})["result"])
    assert err["code"] == "VALIDATION_ERROR" and {"path": "force", "message": "Unknown argument."} in err["details"]["issues"]
    known = error_of(cancel_server(biz_id, "tools/call", {"name": "cancel_booking",
                                                          "arguments": VALID_ARGS["cancel_booking"]})["result"])
    assert known["code"] == "BOOKING_NOT_FOUND"
    assert [e.error_code for e in events(biz_id)] == ["VALIDATION_ERROR", "BOOKING_NOT_FOUND"]


def test_tc61_cancel_booking_with_the_flag_off_is_an_unknown_tool(client, business):
    biz_id, slug, _, _ = business
    _, booked = call(client, slug, "create_booking", BOOK)
    err = error_of(raw_call(client, slug, "cancel_booking", {
        "confirmation_code": booked["booking"]["confirmation_code"], "contact": "sara.ahmed@example.com",
        "customer_confirmed": True}))
    assert err["code"] == "VALIDATION_ERROR" and err["details"]["reason"] == "unknown_tool"
    assert err["details"]["available_tools"] == ["get_business_information", "search_availability", "create_booking",
                                                 "get_booking"]
    with SessionLocal() as s:
        assert s.scalar(select(m.Booking.status).where(m.Booking.business_id == biz_id)) == "confirmed"


@pytest.mark.parametrize("tool", ["update_rate", "set_agent_ready", "reset_demo", "delete_booking", "list_bookings"])
def test_tc61_owner_and_admin_operations_are_not_reachable_through_mcp(client, business, tool):
    biz_id, slug, _, _ = business
    err = error_of(raw_call(client, slug, tool, {"enabled": False, "amount": 1}))
    assert err["details"]["reason"] == "unknown_tool"
    with SessionLocal() as s:
        biz = s.get(m.Business, biz_id)
        assert biz.agent_ready_enabled is True
        assert s.scalar(select(m.Rate.amount_minor).join(m.Offering).where(m.Offering.business_id == biz_id)) == 85000


# ---- TC-62: the server advertises only what it serves (tools) ----
def test_tc62_capabilities_are_tools_only(client, business):
    _, slug, _, _ = business

    def rpc(method, params):
        return client.post(f"/mcp/{slug}", headers=MCP_HEADERS,
                           json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).json()
    init = rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                              "clientInfo": {"name": "claude-ai", "version": "1"}})["result"]
    assert init["capabilities"] == {"tools": {"listChanged": False}}
    for method in ("resources/list", "resources/templates/list", "prompts/list"):
        assert rpc(method, {})["error"]["code"] == -32601, method
    assert len(rpc("tools/list", {})["result"]["tools"]) == 4


# ---- TC-63: fallback chat fails cleanly (NFR-01) ----
HELLO = [{"role": "user", "content": "Hello"}]


def canned(status=200, body=b"", error=None):
    """An HTTP transport for the chat's MCP client that answers every request the same way."""
    def handler(request):
        if error:
            raise error
        return httpx2.Response(status, content=body, headers={"content-type": "application/json"})
    return httpx2.MockTransport(handler)


def chat_error(slug, transport=None, llm=None):
    with pytest.raises(AppError) as caught:
        chat.run_chat(slug, HELLO, llm=llm or (lambda messages, tools: {"content": "Hi", "tool_calls": []}),
                      transport=transport)
    return caught.value


def test_tc63_published_business_still_chats(server):
    _, slug, _, _ = make_business()
    out = chat.run_chat(slug, HELLO, llm=lambda messages, tools: {"content": "Hi", "tool_calls": []})
    assert out == {"reply": "Hi", "tool_calls": []}


def test_tc63_unknown_and_unpublished_business_are_not_found(server):
    _, unpublished, _, _ = make_business(enabled=False)
    for slug in ("no-such-business", unpublished):
        err = chat_error(slug)
        assert (err.code, err.http_status) == ("NOT_FOUND", 404)
        assert "Traceback" not in err.message and "httpx" not in err.message and "127.0.0.1" not in err.message


@pytest.mark.parametrize("transport", [
    canned(error=httpx2.ConnectError("connection refused")),
    canned(error=httpx2.ReadTimeout("timed out")),
    canned(500, b"Internal Server Error"),
    canned(502, b"<html>bad gateway</html>"),
    canned(200, b"not json"),
    canned(200, b'{"jsonrpc": "2.0", "id": 1, "error": {"code": -32603, "message": "boom"}}'),
], ids=["connect-error", "timeout", "http-500", "http-502", "not-json", "jsonrpc-error"])
def test_tc63_unreachable_or_failing_mcp_endpoint_is_temporarily_unavailable(transport):
    err = chat_error("any-business", transport)
    assert (err.code, err.http_status) == ("TEMPORARILY_UNAVAILABLE", 503)
    for leak in ("boom", "refused", "html", "Traceback", "pydantic"):
        assert leak not in err.message


def test_tc63_a_failing_tool_call_is_given_to_the_model_not_raised(server):
    biz_id, slug, _, _ = make_business()
    script = iter([
        {"content": None, "tool_calls": [{"id": "1", "name": "refund_payment", "arguments": {"amount": 100}}]},
        {"content": None, "tool_calls": [{"id": "2", "name": "create_booking", "arguments": {**BOOK, "customer_confirmed": "yes"}}]},
        {"content": "I cannot do that.", "tool_calls": []}])
    out = chat.run_chat(slug, HELLO, llm=lambda messages, tools: next(script))
    assert out["reply"] == "I cannot do that." and [t["is_error"] for t in out["tool_calls"]] == [True, True]
    assert rows(m.Booking, biz_id) == 0


def test_tc63_chat_route_returns_controlled_errors(client, business, server, monkeypatch):
    _, slug, _, account_id = business
    _, unpublished, _, _ = make_business(enabled=False)
    csrf = login(client, account_id)
    for target in ("no-such-business", unpublished):
        r = client.post("/api/demo/chat", json={"business": target, "messages": HELLO}, headers=csrf)
        body = r.json()["error"]
        assert (r.status_code, body["code"]) == (404, "NOT_FOUND"), r.text
        assert set(body) == {"code", "message", "details", "request_id"} and "Traceback" not in r.text
    monkeypatch.setattr(get_settings(), "app_url", "http://127.0.0.1:9")  # nothing listens here
    r = client.post("/api/demo/chat", json={"business": slug, "messages": HELLO}, headers=csrf)
    assert (r.status_code, r.json()["error"]["code"]) == (503, "TEMPORARILY_UNAVAILABLE")
    client.cookies.clear()


# ---- TC-64: CHAT_PROVIDER selects the LLM provider (L1SPEC 4) ----
def test_tc64_chat_provider_setting_is_used(server, monkeypatch):
    _, slug, _, _ = make_business()
    monkeypatch.setattr(get_settings(), "openai_api_key", "")
    monkeypatch.setattr(get_settings(), "chat_provider", "OpenAI")
    with pytest.raises(AppError) as no_key:
        chat.run_chat(slug, HELLO)
    assert no_key.value.code == "TEMPORARILY_UNAVAILABLE" and "API key" in no_key.value.message
    monkeypatch.setattr(get_settings(), "chat_provider", "some-other-llm")
    with pytest.raises(AppError) as unsupported:
        chat.run_chat(slug, HELLO)
    assert unsupported.value.code == "TEMPORARILY_UNAVAILABLE" and "CHAT_PROVIDER" in unsupported.value.message


# ---- TC-65: the official MCP Python client SDK can use the endpoint over real HTTP ----
def test_tc65_official_mcp_client_sdk_negotiates_lists_and_books(server):
    import asyncio

    from mcp.client import Client

    from tests.conftest import LIVE_BASE

    biz_id, slug, _, _ = make_business()
    _, other, _, _ = make_business()

    async def scenario():
        out = {}
        async with Client(f"{LIVE_BASE}/mcp/{slug}") as c:
            out["capabilities"] = set(c.server_capabilities.model_dump(exclude_none=True))
            out["tools"] = [t.name for t in (await c.list_tools()).tools]
            found = await c.call_tool("search_availability", STAY)
            out["total"] = found.structured_content["available"][0]["total"]
            refused = await c.call_tool("create_booking", {**BOOK, "customer_confirmed": "yes"})
            out["refused"] = refused.is_error and "VALIDATION_ERROR" in refused.content[0].text
            booked = await c.call_tool("create_booking", BOOK)
            out["code"] = booked.structured_content["booking"]["confirmation_code"]
        async with Client(f"{LIVE_BASE}/mcp/{other}") as c:
            lookup = await c.call_tool("get_booking", {"confirmation_code": out["code"], "contact": "sara.ahmed@example.com"})
            out["other_business"] = lookup.is_error and "BOOKING_NOT_FOUND" in lookup.content[0].text
        return out

    out = asyncio.run(scenario())
    assert out["capabilities"] == {"tools"}  # TC-72 checks the listChanged value
    assert out["tools"] == ["get_business_information", "search_availability", "create_booking", "get_booking"]
    assert out["total"] == 2550 and out["refused"] and out["other_business"]
    assert out["code"].startswith("TST-") and rows(m.Booking, biz_id) == 1
