"""TC-71 and TC-72: the fallback chat as an MCP client (official SDK, L1SPEC 4) and the advertised capabilities.

The chat talks to the live local server (`server` fixture) over real HTTP. Only the LLM is scripted: no API key,
no public deployment.
"""
import asyncio
import json
import threading

import anyio
import httpx2
import pytest
from mcp.client import Client
from mcp.server.transport_security import TransportSecuritySettings

from agentdesk_mcp.tools import build_server
from app import models as m
from app.config import get_settings
from app.errors import AppError
from app.services import chat
from tests.conftest import LIVE_BASE, make_business
from tests.test_api_mcp import BOOK, MCP_HEADERS, STAY, events
from tests.test_mcp_hardening import rows

ASK = [{"role": "user", "content": "Book a family room"}]
TOOLS = ["get_business_information", "search_availability", "create_booking", "get_booking"]
CONTACT = "sara.ahmed@example.com"


def step(*calls, say=None):
    return {"content": say, "tool_calls": [{"id": str(i), "name": name, "arguments": args}
                                            for i, (name, args) in enumerate(calls)]}


class Script:
    """A scripted LLM: replays the given steps and keeps what the chat handed to it."""

    def __init__(self, *steps):
        self.steps, self.tools, self.messages = iter(steps), None, None

    def __call__(self, messages, tools):
        self.tools, self.messages = tools, messages
        return next(self.steps)

    def tool_messages(self):
        return [msg["content"] for msg in self.messages if msg["role"] == "tool"]


@pytest.fixture
def spy(monkeypatch):
    """Record what the chat's MCP client negotiated and whether the session and HTTP client were closed."""
    seen = {"sessions": 0, "closed_sessions": 0, "http": []}

    class SpyClient(Client):
        async def __aenter__(self):
            entered = await super().__aenter__()
            seen["sessions"] += 1
            seen["protocol"] = self.protocol_version
            seen["capabilities"] = self.server_capabilities.model_dump(exclude_none=True, by_alias=True)
            seen["server"] = self.server_info.name if self.server_info else None
            return entered

        async def __aexit__(self, *exc):
            try:
                await super().__aexit__(*exc)
            finally:
                seen["closed_sessions"] += 1  # the SDK has unwound the session and its transport

    make_http = chat._http_client

    def http_client(transport=None):
        seen["http"].append(make_http(transport))
        return seen["http"][-1]

    monkeypatch.setattr(chat, "Client", SpyClient)
    monkeypatch.setattr(chat, "_http_client", http_client)
    return seen


# ---- TC-71: the fallback chat is an MCP client of our own endpoint ----
def test_tc71_connects_negotiates_and_discovers_the_tools(server, spy):
    _, slug, _, _ = make_business()
    llm = Script(step(say="Hello"))
    assert chat.run_chat(slug, ASK, llm=llm) == {"reply": "Hello", "tool_calls": []}
    assert spy["protocol"] == "2026-07-28" and spy["server"] == "agentdesk"
    assert spy["capabilities"] == {"tools": {"listChanged": False}}
    assert [t["name"] for t in llm.tools] == TOOLS  # what tools/list returned, in the server's order
    for tool in llm.tools:
        assert tool["description"] and tool["inputSchema"]["additionalProperties"] is False
    assert "customer_confirmed" in llm.tools[2]["inputSchema"]["required"]
    assert llm.tools[2]["inputSchema"]["properties"]["customer_confirmed"]["type"] == "boolean"


def test_tc71_the_tool_list_is_discovered_not_hard_coded(monkeypatch):
    """A server with cancel_booking enabled: the chat offers the LLM five tools without any change to the chat."""
    monkeypatch.setattr(get_settings(), "enable_cancel_booking_tool", True)
    app = build_server("agentdesk-test").streamable_http_app(
        streamable_http_path="/", json_response=True, stateless_http=True,
        transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False))
    monkeypatch.setattr(chat, "mcp_url", lambda slug: "http://mcp.test/")
    llm = Script(step(say="Hello"))

    async def scenario():
        async with app.router.lifespan_context(app):
            return await chat.chat_session("any", ASK, llm, httpx2.ASGITransport(app=app))

    assert anyio.run(scenario)["reply"] == "Hello"
    assert [t["name"] for t in llm.tools] == TOOLS + ["cancel_booking"]
    assert "TOOLS" not in vars(chat) and not any(name in open(chat.__file__, encoding="utf-8").read() for name in TOOLS)


def test_tc71_several_tools_in_one_conversation_book_and_are_logged(server):
    biz_id, slug, _, _ = make_business()
    llm = Script(step(("get_business_information", {})), step(("search_availability", STAY)),
                 step(("create_booking", BOOK)), say_code := step(say="Booked."))
    out = chat.run_chat(slug, ASK, llm=llm)
    assert out["reply"] == "Booked." and [t["name"] for t in out["tool_calls"]] == TOOLS[:3]
    assert [t["is_error"] for t in out["tool_calls"]] == [False, False, False]
    assert out["tool_calls"][1]["result"]["available"][0]["total"] == 2550
    code = out["tool_calls"][2]["result"]["booking"]["confirmation_code"]
    assert code.startswith("TST-") and code in llm.tool_messages()[2]  # the LLM is given the tool's own text

    # a second conversation looks the booking up: two tool calls in one LLM step
    lookup = Script(step(("get_booking", {"confirmation_code": code, "contact": CONTACT}),
                         ("search_availability", STAY)), step(say="Found."))
    found = chat.run_chat(slug, ASK, llm=lookup)
    assert found["tool_calls"][0]["result"]["booking"]["status"] == "confirmed"
    assert found["tool_calls"][1]["result"]["available"][0]["units_available"] == 2

    logged = [(e.tool_name, e.status, e.agent_name) for e in events(biz_id)]
    assert [name for name, _, _ in logged] == TOOLS[:3] + ["get_booking", "search_availability"]
    assert {(status, agent) for _, status, agent in logged} == {("success", "AgentDesk demo chat")}
    assert rows(m.Booking, biz_id) == 1 and say_code["content"] == "Booked."


def test_tc71_tool_errors_reach_the_llm_as_structured_errors(server):
    biz_id, slug, _, _ = make_business()
    llm = Script(
        step(("search_availability", {"check_in": "not-a-date", "check_out": "2027-01-18", "party_size": 4})),
        step(("create_booking", {**BOOK, "customer_confirmed": "yes"})),
        step(("create_booking", {**BOOK, "customer_confirmed": False})),
        step(("create_booking", {**BOOK, "expected_total": 1})),
        step(("create_booking", {**BOOK, "unknown_argument": 1})),
        step(("delete_booking", {})),
        step(say="I could not book."))
    out = chat.run_chat(slug, ASK, llm=llm)
    assert [t["is_error"] for t in out["tool_calls"]] == [True] * 6
    codes = [json.loads(text.split("\n\n", 1)[1])["error"]["code"] for text in llm.tool_messages()]
    assert codes == ["VALIDATION_ERROR", "VALIDATION_ERROR", "CONFIRMATION_REQUIRED", "PRICE_CHANGED",
                     "VALIDATION_ERROR", "VALIDATION_ERROR"]
    assert all(set(json.loads(text.split("\n\n", 1)[1])["error"]) == {"code", "message", "retryable", "details"}
               for text in llm.tool_messages())
    assert rows(m.Booking, biz_id) == 0 and len(events(biz_id)) == 6


def test_tc71_idempotent_booking_and_no_overbooking_through_the_chat(server):
    biz_id, slug, _, _ = make_business(units=1)
    other_guest = {**BOOK, "customer": {"name": "Omar Khan", "email": "omar.khan@example.com"}}
    llm = Script(step(("create_booking", BOOK)), step(("create_booking", BOOK)),
                 step(("create_booking", other_guest)), step(say="Done."))
    first, replay, sold_out = chat.run_chat(slug, ASK, llm=llm)["tool_calls"]
    assert replay["result"]["booking"]["confirmation_code"] == first["result"]["booking"]["confirmation_code"]
    assert replay["result"]["idempotent_replay"] is True
    assert sold_out["is_error"] and '"NO_AVAILABILITY"' in llm.tool_messages()[2]
    assert rows(m.Booking, biz_id) == 1


def test_tc71_unknown_and_unpublished_business(server, spy):
    _, unpublished, _, _ = make_business(enabled=False)
    for slug in ("no-such-business", unpublished):
        with pytest.raises(AppError) as caught:
            chat.run_chat(slug, ASK, llm=Script(step(say="Hello")))
        assert (caught.value.code, caught.value.http_status) == ("NOT_FOUND", 404)
    assert spy["sessions"] == 0 and all(http.is_closed for http in spy["http"]) and len(spy["http"]) == 2


def test_tc71_unavailable_server(monkeypatch, spy):
    monkeypatch.setattr(get_settings(), "app_url", "http://127.0.0.1:9")  # nothing listens here
    with pytest.raises(AppError) as caught:
        chat.run_chat("any-business", ASK, llm=Script(step(say="Hello")))
    assert (caught.value.code, caught.value.http_status) == ("TEMPORARILY_UNAVAILABLE", 503)
    assert "127.0.0.1" not in caught.value.message and spy["http"][0].is_closed


def test_tc71_timeout(monkeypatch, spy):
    async def never_answers(request):
        await anyio.sleep(30)

    monkeypatch.setattr(chat, "TIMEOUT", 0.3)
    with pytest.raises(AppError) as caught:
        chat.run_chat("any-business", ASK, llm=Script(step(say="Hello")), transport=httpx2.MockTransport(never_answers))
    assert (caught.value.code, caught.value.http_status) == ("TEMPORARILY_UNAVAILABLE", 503)
    assert spy["http"][0].is_closed


def test_tc71_connection_lost_during_a_tool_call(server, spy):
    """The endpoint answers the handshake and tools/list, then stops answering: no half-finished reply."""
    biz_id, slug, _, _ = make_business()

    class DropsToolCalls(httpx2.AsyncBaseTransport):
        def __init__(self):
            self.real = httpx2.AsyncHTTPTransport()

        async def handle_async_request(self, request):
            if b'"tools/call"' in request.content:
                raise httpx2.ConnectError("connection lost")
            return await self.real.handle_async_request(request)

        async def aclose(self):
            await self.real.aclose()

    with pytest.raises(AppError) as caught:
        chat.run_chat(slug, ASK, llm=Script(step(("create_booking", BOOK))), transport=DropsToolCalls())
    assert caught.value.code == "TEMPORARILY_UNAVAILABLE" and rows(m.Booking, biz_id) == 0
    assert (spy["sessions"], spy["closed_sessions"]) == (1, 1) and spy["http"][0].is_closed


def test_tc71_session_and_http_client_are_closed_on_every_path(server, spy):
    _, slug, _, _ = make_business()
    chat.run_chat(slug, ASK, llm=Script(step(("search_availability", STAY)), step(say="Hello")))

    def broken_llm(messages, tools):
        raise RuntimeError("LLM SDK failure")

    with pytest.raises(RuntimeError, match="LLM SDK failure"):  # not disguised as an MCP outage
        chat.run_chat(slug, ASK, llm=broken_llm)
    out = chat.run_chat(slug, ASK, llm=Script(*[step(("search_availability", STAY))] * chat.MAX_STEPS))
    assert out["reply"].startswith("I could not finish") and len(out["tool_calls"]) == chat.MAX_STEPS
    assert (spy["sessions"], spy["closed_sessions"]) == (3, 3)
    assert len(spy["http"]) == 3 and all(http.is_closed for http in spy["http"])
    assert not [t for t in threading.enumerate() if t.name.startswith("asyncio") and not t.daemon]


def test_tc71_business_isolation(server):
    a_id, a_slug, _, _ = make_business()
    b_id, b_slug, _, _ = make_business()
    booked = chat.run_chat(a_slug, ASK, llm=Script(step(("create_booking", BOOK)), step(say="Booked.")))
    code = booked["tool_calls"][0]["result"]["booking"]["confirmation_code"]
    llm = Script(step(("get_booking", {"confirmation_code": code, "contact": CONTACT})), step(say="Not found."))
    other = chat.run_chat(b_slug, ASK, llm=llm)["tool_calls"][0]
    assert other["is_error"] and '"BOOKING_NOT_FOUND"' in llm.tool_messages()[0]
    assert (rows(m.Booking, a_id), rows(m.Booking, b_id)) == (1, 0)
    assert [e.tool_name for e in events(a_id)] == ["create_booking"]
    assert [e.tool_name for e in events(b_id)] == ["get_booking"]


def test_tc71_two_chats_at_once_stay_on_their_own_business(server):
    businesses = [make_business() for _ in range(2)]
    results = {}

    def one(slug):
        results[slug] = chat.run_chat(slug, ASK, llm=Script(step(("get_business_information", {})),
                                                             step(("create_booking", BOOK)), step(say="Booked.")))

    threads = [threading.Thread(target=one, args=(slug,)) for _, slug, _, _ in businesses]
    for t in threads:
        t.start()
    for t in threads:
        t.join(60)
    for biz_id, slug, _, _ in businesses:
        info, booking = results[slug]["tool_calls"]
        assert info["result"]["business"]["slug"] == slug and booking["is_error"] is False
        assert rows(m.Booking, biz_id) == 1


def test_tc71_chat_route_end_to_end(client, business, server, monkeypatch):
    """POST /api/demo/chat -> chat -> MCP client SDK -> live /mcp/{slug} -> booking, with only the LLM scripted."""
    from tests.test_api_mcp import login
    biz_id, slug, _, account_id = business
    monkeypatch.setitem(chat.PROVIDERS, "openai", Script(step(("search_availability", STAY)),
                                                         step(("create_booking", BOOK)), step(say="Booked.")))
    r = client.post("/api/demo/chat", json={"business": slug, "messages": ASK}, headers=login(client, account_id))
    client.cookies.clear()
    assert r.status_code == 200, r.text
    assert r.json()["reply"] == "Booked." and [t["name"] for t in r.json()["tool_calls"]] == TOOLS[1:3]
    assert rows(m.Booking, biz_id) == 1


# ---- TC-72: the server advertises exactly what it serves ----
def rpc(client, slug, method, params=None):
    return client.post(f"/mcp/{slug}", headers=MCP_HEADERS,
                       json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}).json()


def test_tc72_initialize_advertises_tools_without_list_changed(client, business):
    _, slug, _, _ = business
    for version in ("2025-03-26", "2025-06-18"):
        init = rpc(client, slug, "initialize", {"protocolVersion": version, "capabilities": {},
                                                "clientInfo": {"name": "claude-ai", "version": "1"}})["result"]
        assert init["protocolVersion"] == version
        assert init["capabilities"] == {"tools": {"listChanged": False}}
        assert init["serverInfo"]["name"] == "agentdesk"
    assert [t["name"] for t in rpc(client, slug, "tools/list")["result"]["tools"]] == TOOLS


def test_tc72_nothing_else_is_served(client, business):
    _, slug, _, _ = business
    calls = {"subscriptions/listen": {}, "resources/list": {}, "resources/templates/list": {}, "prompts/list": {},
             "resources/read": {"uri": "agentdesk://business"}, "resources/subscribe": {"uri": "agentdesk://business"},
             "prompts/get": {"name": "book"}, "logging/setLevel": {"level": "info"},
             "completion/complete": {"ref": {"type": "ref/prompt", "name": "book"}, "argument": {"name": "a", "value": ""}}}
    for method, params in calls.items():
        assert rpc(client, slug, method, params)["error"]["code"] == -32601, method  # method not found


@pytest.mark.parametrize("mode,protocol", [("auto", "2026-07-28"), ("legacy", "2025-11-25")])
def test_tc72_official_client_sees_the_same_capabilities_in_both_protocol_eras(server, mode, protocol):
    biz_id, slug, _, _ = make_business()

    async def scenario():
        async with Client(f"{LIVE_BASE}/mcp/{slug}", mode=mode) as c:
            tools = [t.name for t in (await c.list_tools()).tools]
            found = await c.call_tool("search_availability", STAY)
            return (c.protocol_version, c.server_capabilities.model_dump(exclude_none=True, by_alias=True), tools,
                    found.structured_content["available"][0]["total"])

    negotiated, capabilities, tools, total = asyncio.run(scenario())
    assert negotiated == protocol
    assert capabilities == {"tools": {"listChanged": False}}
    assert tools == TOOLS and total == 2550
