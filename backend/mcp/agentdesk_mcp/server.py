"""MCP server and its HTTP gateway.

One stateless Streamable HTTP MCP app serves every business at /mcp/{slug}. The gateway resolves the
business, refuses unknown or unpublished ones with HTTP 404 (never 401), and passes the business to the
tools through request headers.
"""
import hashlib
import hmac
import json
import re

import anyio
from mcp.server.mcpserver import MCPServer
from mcp.server.transport_security import TransportSecuritySettings
from sqlalchemy import select

from app import models as m
from app.config import get_settings
from app.db import SessionLocal

from .tools import INSTRUCTIONS, register_tools

PATH = re.compile(r"^/mcp/([a-z0-9][a-z0-9-]{1,62})/?$")
CORS = [(b"access-control-allow-origin", b"*"), (b"access-control-allow-methods", b"POST, OPTIONS"),
        (b"access-control-allow-headers", b"*"), (b"access-control-max-age", b"86400")]
MAX_BODY = 65_536

mcp_server = MCPServer("agentdesk", title="AgentDesk booking desk", instructions=INSTRUCTIONS,
                       version=get_settings().app_version)
register_tools(mcp_server)
_inner = mcp_server.streamable_http_app(
    streamable_http_path="/", json_response=True, stateless_http=True, max_request_body_size=MAX_BODY,
    transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False))


def _published_business_id(slug: str) -> str | None:
    with SessionLocal() as s:
        row = s.execute(select(m.Business.id).where(m.Business.slug == slug, m.Business.agent_ready_enabled)).first()
        return str(row[0]) if row else None


def _origin_allowed(origin: str) -> bool:
    if not re.match(r"^https?://[A-Za-z0-9.-]+(:\d+)?$", origin):
        return False
    allowed = [o.strip() for o in get_settings().mcp_allowed_origins.split(",") if o.strip()]
    return "*" in allowed or origin in allowed


async def _respond(send, status: int, body: dict | None = None, extra=()):
    payload = json.dumps(body).encode() if body is not None else b""
    await send({"type": "http.response.start", "status": status,
                "headers": [(b"content-type", b"application/json"), *CORS, *extra]})
    await send({"type": "http.response.body", "body": payload})


def _client_name(body: bytes) -> str:
    try:
        params = json.loads(body).get("params") or {}
        info = (params.get("_meta") or {}).get("io.modelcontextprotocol/clientInfo") or params.get("clientInfo") or {}
        return str(info.get("name") or "")[:60]
    except (ValueError, AttributeError):
        return ""


class McpGateway:
    """ASGI middleware: handles /mcp/{slug}, passes every other request to the wrapped app."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        match = PATH.match(scope["path"]) if scope["type"] == "http" else None
        if not match:
            return await self.app(scope, receive, send)
        method = scope["method"]
        if method == "OPTIONS":
            return await _respond(send, 204)
        if method != "POST":
            return await _respond(send, 405, {"error": "Method not allowed"}, [(b"allow", b"POST, OPTIONS")])
        origin = dict(scope["headers"]).get(b"origin")
        if origin is not None and not _origin_allowed(origin.decode("latin-1")):
            return await _respond(send, 403, {"jsonrpc": "2.0", "id": None, "error": {
                "code": -32600, "message": "Origin not allowed"}})
        slug = match.group(1)
        business_id = await anyio.to_thread.run_sync(_published_business_id, slug)
        if business_id is None:
            return await _respond(send, 404, {"jsonrpc": "2.0", "id": None, "error": {
                "code": -32600, "message": f"Unknown or unpublished business: {slug}"}})
        body, more = b"", True
        while more:
            message = await receive()
            body += message.get("body", b"")
            more = message.get("more_body", False)
            if len(body) > MAX_BODY:
                return await _respond(send, 413, {"error": "Request body too large"})
        headers = [(k, v) for k, v in scope["headers"] if not k.startswith(b"x-agentdesk-")]
        client_ip = (scope.get("client") or ("unknown",))[0]  # set by uvicorn --proxy-headers behind a proxy
        key = hmac.new(get_settings().session_secret.encode(), client_ip.encode(), hashlib.sha256).hexdigest()[:32]
        headers += [(b"x-agentdesk-business-id", business_id.encode()), (b"x-agentdesk-client-key", key.encode()),
                    (b"x-agentdesk-client-name", _client_name(body).encode("ascii", "ignore"))]
        inner_scope = {**scope, "path": "/", "raw_path": b"/", "root_path": "", "headers": headers}
        sent = False

        async def replay():
            nonlocal sent
            if sent:
                await anyio.sleep_forever()  # never signal a disconnect the client did not send
            sent = True
            return {"type": "http.request", "body": body, "more_body": False}

        async def send_with_cors(message):
            if message["type"] == "http.response.start":
                message = {**message, "headers": [*message.get("headers", []), *CORS]}
            await send(message)

        await _inner(inner_scope, replay, send_with_cors)
