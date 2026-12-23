"""Fallback chat (NFR-01): an LLM that books through the same MCP endpoint an external assistant uses.

The chat is an MCP client of this application's own endpoint (L1SPEC 4): it connects with the official MCP Python
client SDK, negotiates the protocol, lists the tools and calls them. It never imports the booking services.
"""
import asyncio
import json
import logging

import httpx2
from mcp import types
from mcp.client import Client
from mcp.client.streamable_http import streamable_http_client
from mcp.shared.exceptions import MCPError

from app.config import get_settings
from app.errors import AppError
from app.services.snapshot import mcp_url

SYSTEM = ("You are a booking assistant helping a customer book with a business. Use the tools provided to answer "
          "questions and to book. Before creating a booking, tell the customer the offering, the dates and the "
          "total price and wait for their explicit confirmation. Never invent availability, prices or "
          "confirmation codes: use only what the tools return.")
CLIENT_INFO = types.Implementation(name="agentdesk-demo-chat", version="1.0")
USER_AGENT = "agentdesk-demo-chat/1.0"
TIMEOUT = 30  # seconds: for each HTTP call and for each MCP request
MAX_STEPS = 8
log = logging.getLogger("agentdesk.chat")


def _unavailable() -> AppError:
    return AppError("TEMPORARILY_UNAVAILABLE", "The assistant cannot reach the booking tools right now. Try again "
                    "in a moment.")


def _not_found() -> AppError:
    return AppError("NOT_FOUND", "This business is not available to AI agents. Check the business and enable "
                    "AgentDesk for it on the Agent-ready page.")


def _http_client(transport: httpx2.AsyncBaseTransport | None = None) -> httpx2.AsyncClient:
    return httpx2.AsyncClient(headers={"User-Agent": USER_AGENT}, timeout=TIMEOUT, transport=transport)


def _leaves(exc: BaseException) -> list[BaseException]:
    """The SDK's task groups can wrap an error in an ExceptionGroup: return the errors inside it."""
    if isinstance(exc, BaseExceptionGroup):
        return [leaf for inner in exc.exceptions for leaf in _leaves(inner)]
    return [exc]


def openai_llm(messages: list[dict], tools: list[dict]) -> dict:
    settings = get_settings()
    if not settings.openai_api_key:
        raise AppError("TEMPORARILY_UNAVAILABLE", "The assistant is unavailable: no LLM API key is configured.")
    from openai import OpenAI
    reply = OpenAI(api_key=settings.openai_api_key).chat.completions.create(
        model=settings.chat_model, messages=messages,
        tools=[{"type": "function", "function": {"name": t["name"], "description": t.get("description", ""),
                                                 "parameters": t["inputSchema"]}} for t in tools]).choices[0].message
    return {"content": reply.content,
            "tool_calls": [{"id": c.id, "name": c.function.name, "arguments": json.loads(c.function.arguments or "{}")}
                           for c in (reply.tool_calls or [])]}


PROVIDERS = {"openai": openai_llm}  # CHAT_PROVIDER values


def _provider():
    name = get_settings().chat_provider.strip().lower()
    if name not in PROVIDERS:
        raise AppError("TEMPORARILY_UNAVAILABLE", "The assistant is unavailable: CHAT_PROVIDER is set to a provider "
                       f"that is not supported. Supported: {', '.join(PROVIDERS)}.")
    return PROVIDERS[name]


async def chat_session(slug: str, messages: list[dict], llm, transport: httpx2.AsyncBaseTransport | None = None) -> dict:
    """One chat turn over one MCP client session. The session and its HTTP client are closed on every path."""
    statuses: list[int] = []

    async def note_status(response: httpx2.Response) -> None:
        statuses.append(response.status_code)

    http = _http_client(transport)
    http.event_hooks["response"].append(note_status)
    try:
        async with Client(streamable_http_client(mcp_url(slug), http_client=http), client_info=CLIENT_INFO,
                          read_timeout_seconds=TIMEOUT) as mcp:
            log.info("chat: MCP session open, protocol %s", mcp.protocol_version)
            tools = [{"name": t.name, "description": t.description or "", "inputSchema": t.input_schema}
                     for t in (await mcp.list_tools()).tools]
            convo = [{"role": "system", "content": SYSTEM}] + [
                {"role": msg["role"], "content": str(msg.get("content", ""))} for msg in messages
                if msg.get("role") in ("user", "assistant")]
            trace = []
            for _ in range(MAX_STEPS):
                step = await asyncio.to_thread(llm, convo, tools)
                if not step.get("tool_calls"):
                    return {"reply": step.get("content") or "", "tool_calls": trace}
                convo.append({"role": "assistant", "content": step.get("content"), "tool_calls": [
                    {"id": c["id"], "type": "function",
                     "function": {"name": c["name"], "arguments": json.dumps(c["arguments"])}} for c in step["tool_calls"]]})
                for call in step["tool_calls"]:
                    result = await mcp.call_tool(call["name"], call["arguments"])
                    text = "\n".join(c.text for c in result.content if isinstance(c, types.TextContent))
                    trace.append({"name": call["name"], "arguments": call["arguments"],
                                  "result": result.structured_content or text, "is_error": bool(result.is_error)})
                    convo.append({"role": "tool", "tool_call_id": call["id"], "content": text})
            return {"reply": "I could not finish this request. Please try again.", "tool_calls": trace}
    except Exception as exc:
        leaves = _leaves(exc)
        for leaf in leaves:
            if isinstance(leaf, AppError):
                raise leaf from None
        for leaf in leaves:  # anything that is not the MCP connection failing (an LLM SDK error, a bug) stays visible
            if not isinstance(leaf, (MCPError, httpx2.HTTPError, TimeoutError, OSError)):
                raise leaf from None
        if 404 in statuses:  # the gateway's answer for an unknown business or one without AgentDesk enabled
            raise _not_found() from None
        log.warning("chat: MCP endpoint failed (%s)", ", ".join(sorted({type(leaf).__name__ for leaf in leaves})))
        raise _unavailable() from None
    finally:
        await http.aclose()


def run_chat(slug: str, messages: list[dict], llm=None, transport: httpx2.AsyncBaseTransport | None = None) -> dict:
    """Run the tool loop. Returns {'reply', 'tool_calls': [{name, arguments, result, is_error}]}.

    Synchronous entry point for the route (which runs in a worker thread); `transport` is a seam for tests.
    """
    return asyncio.run(chat_session(slug, messages, llm or _provider(), transport))
