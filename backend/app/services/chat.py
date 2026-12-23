"""Fallback chat (NFR-01): an LLM that books through the same MCP endpoint an external assistant uses."""
import json

import httpx

from app.config import get_settings
from app.errors import AppError
from app.services.snapshot import mcp_url

SYSTEM = ("You are a booking assistant helping a customer book with a business. Use the tools provided to answer "
          "questions and to book. Before creating a booking, tell the customer the offering, the dates and the "
          "total price and wait for their explicit confirmation. Never invent availability, prices or "
          "confirmation codes: use only what the tools return.")
HEADERS = {"Accept": "application/json, text/event-stream", "User-Agent": "agentdesk-demo-chat/1.0"}
MAX_STEPS = 8


def _rpc(client: httpx.Client, url: str, method: str, params: dict) -> dict:
    params = {**params, "_meta": {"io.modelcontextprotocol/protocolVersion": "2025-06-18",
                                  "io.modelcontextprotocol/clientInfo": {"name": "agentdesk-demo-chat", "version": "1.0"}}}
    r = client.post(url, json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params}, headers=HEADERS)
    r.raise_for_status()
    return r.json()["result"]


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


def run_chat(slug: str, messages: list[dict], llm=None, http_client: httpx.Client | None = None) -> dict:
    """Run the tool loop. Returns {'reply', 'tool_calls': [{name, arguments, result, is_error}]}."""
    llm = llm or openai_llm
    url = mcp_url(slug)
    client = http_client or httpx.Client(timeout=30)
    try:
        tools = _rpc(client, url, "tools/list", {})["tools"]
        convo = [{"role": "system", "content": SYSTEM}] + [
            {"role": msg["role"], "content": str(msg.get("content", ""))} for msg in messages
            if msg.get("role") in ("user", "assistant")]
        trace = []
        for _ in range(MAX_STEPS):
            step = llm(convo, tools)
            if not step.get("tool_calls"):
                return {"reply": step.get("content") or "", "tool_calls": trace}
            convo.append({"role": "assistant", "content": step.get("content"), "tool_calls": [
                {"id": c["id"], "type": "function",
                 "function": {"name": c["name"], "arguments": json.dumps(c["arguments"])}} for c in step["tool_calls"]]})
            for call in step["tool_calls"]:
                result = _rpc(client, url, "tools/call", {"name": call["name"], "arguments": call["arguments"]})
                text = "\n".join(c.get("text", "") for c in result.get("content", []))
                trace.append({"name": call["name"], "arguments": call["arguments"],
                              "result": result.get("structuredContent") or text, "is_error": bool(result.get("isError"))})
                convo.append({"role": "tool", "tool_call_id": call["id"], "content": text})
        return {"reply": "I could not finish this request. Please try again.", "tool_calls": trace}
    finally:
        if http_client is None:
            client.close()
