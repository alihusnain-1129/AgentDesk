"""MCP tools (L1SPEC 8). Thin adapters: every rule lives in app.services, shared with the REST API."""
import json
import logging
import re
import time
from typing import Annotated

import anyio
from mcp.server.mcpserver import Context, MCPServer
from mcp.server.mcpserver.exceptions import ToolError, UnexpectedToolError
from mcp.shared.exceptions import MCPError
from mcp.types import CallToolResult, TextContent, ToolAnnotations
from pydantic import BaseModel, ConfigDict, Field, StrictBool, ValidationError

from app import models as m
from app.config import get_settings
from app.db import SessionLocal
from app.domain.crawlers import identify_agent
from app.errors import AppError
from app.services import booking, events, rate_limit
from app.services.snapshot import build_snapshot

log = logging.getLogger("agentdesk.mcp")

INSTRUCTIONS = (
    "This server is the booking desk of one business. Use get_business_information to learn what can be booked, "
    "search_availability to get live availability and prices, and create_booking to book. Always tell the customer "
    "the offering, the dates or time and the total price, and get their explicit confirmation before creating a "
    "booking. "
    "Payment is taken at the property: never ask for card details. All dates and times are in the business's time "
    "zone. A business takes either stays (check_in and check_out) or appointments (date, then slot_start): "
    "get_business_information says which.")
TOOL_LIMITS = {"create_booking": 10, "get_booking": 20, "cancel_booking": 20}
READ_ONLY = ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True)
WRITE = ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=True)


class Customer(BaseModel):
    """The lead guest. Provide an email address or a phone number, or both."""
    model_config = ConfigDict(extra="forbid")
    name: Annotated[str, Field(min_length=2, max_length=120, description="Full name of the lead guest.")]
    email: Annotated[str | None, Field(default=None, description="Email address of the lead guest.")] = None
    phone: Annotated[str | None, Field(default=None, max_length=32,
                                       description="Phone number, preferably with country code.")] = None


def _caller(ctx: Context | None):
    """The business, client key and agent name the gateway attached to this request."""
    headers = (ctx.headers if ctx is not None else None) or {}
    agent = identify_agent(headers.get("x-agentdesk-client-name"), headers.get("user-agent"))
    return headers, headers.get("x-agentdesk-business-id"), headers.get("x-agentdesk-client-key", "unknown"), agent


def _error_result(err: AppError) -> CallToolResult:
    """L1SPEC 8: an instruction for the agent, then {"error": {code, message, retryable, details}}."""
    return CallToolResult(content=[TextContent(
        type="text", text=f"{err.message}\n\n{json.dumps({'error': err.to_dict()}, ensure_ascii=False)}")], isError=True)


async def _run(ctx: Context, tool: str, summary: dict, work, describe) -> CallToolResult:
    """Tool pipeline: rate limit -> execute -> format -> record one event."""
    headers, business_id, client, agent = _caller(ctx)
    started = time.monotonic()
    status, error_code, booking_id = "success", None, None
    try:
        def guarded():
            if not rate_limit.consume(f"mcp:{business_id}:{client}", 120, 60):
                raise AppError("RATE_LIMITED", "Too many requests. Wait a minute and try again.",
                               {"retry_after_seconds": 60})
            if tool in TOOL_LIMITS and not rate_limit.consume(f"tool:{business_id}:{client}:{tool}",
                                                              TOOL_LIMITS[tool], 60):
                raise AppError("RATE_LIMITED", "Too many requests. Wait a minute and try again.",
                               {"retry_after_seconds": 60})
            return work(business_id, agent)
        output, booking_id = await anyio.to_thread.run_sync(guarded)
        result = CallToolResult(
            content=[TextContent(type="text", text=f"{describe(output)}\n\n{json.dumps(output, ensure_ascii=False)}")],
            structuredContent=output, isError=False)
    except AppError as e:
        status, error_code = "error", e.code
        result = _error_result(e)
    except Exception:  # noqa: BLE001 - never leak internals to the agent
        log.exception("tool %s failed", tool)
        status, error_code = "error", "INTERNAL_ERROR"
        result = _error_result(AppError("INTERNAL_ERROR", "Something went wrong. Try again."))
    await anyio.to_thread.run_sync(lambda: events.record_tool_call(
        business_id, tool_name=tool, agent_name=agent, user_agent=headers.get("user-agent"), status=status,
        error_code=error_code, duration_ms=int((time.monotonic() - started) * 1000), summary=summary,
        booking_id=booking_id))
    return result


SAFE_NAME = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")


def _safe(name: object, limit: int = 64) -> str:
    """A caller-supplied tool or argument name that is safe to store and to repeat."""
    text = str(name)
    return text if SAFE_NAME.match(text) and len(text) <= limit else "(invalid name)"


def _invalid(tool: str, issues: list[dict]) -> AppError:
    listed = "; ".join(f"{i['path']}: {i['message']}" for i in issues[:10])
    return AppError("VALIDATION_ERROR", f"The arguments for {tool} are not valid. {listed} Correct the arguments "
                    f"and call {tool} again.", {"issues": issues[:20]})


class AgentDeskServer(MCPServer):
    """MCPServer whose rejected calls (unknown tool, invalid or unexpected arguments) are answered in the
    L1SPEC 8 error format and recorded as one agent event, like every call that reaches a tool."""

    def seal(self) -> "AgentDeskServer":
        """Call once after the tools are registered: publish strict schemas and only the tools capability."""
        for tool in self._tool_manager.list_tools():
            tool.parameters["additionalProperties"] = False
        for method in ("prompts/list", "prompts/get", "resources/list", "resources/read", "resources/templates/list"):
            self._lowlevel_server._request_handlers.pop(method, None)  # nothing to serve: do not advertise them
        return self

    def _precheck(self, name: str, arguments: dict) -> AppError | None:
        tool = self._tool_manager.get_tool(name)
        if tool is None:
            names = [t.name for t in self._tool_manager.list_tools()]
            return AppError("VALIDATION_ERROR", f"There is no tool named {_safe(name)}. Use one of: {', '.join(names)}.",
                            {"reason": "unknown_tool", "available_tools": names})
        properties = tool.parameters.get("properties", {})
        issues = [{"path": _safe(key, 40), "message": "Unknown argument."} for key in arguments if key not in properties]
        # The SDK parses JSON inside strings, so "true" would otherwise pass as a boolean.
        issues += [{"path": key, "message": "Must be the JSON boolean true or false, not a string, number or null."}
                   for key, spec in properties.items()
                   if spec.get("type") == "boolean" and key in arguments and not isinstance(arguments[key], bool)]
        return _invalid(name, sorted(issues, key=lambda i: i["path"])) if issues else None

    async def call_tool(self, name: str, arguments: dict, context: Context | None = None):
        started = time.monotonic()
        error = self._precheck(name, arguments)
        if error is None:
            try:
                return await super().call_tool(name, arguments, context)
            except MCPError:
                raise
            except UnexpectedToolError:
                log.exception("tool %s crashed outside its pipeline", _safe(name))
                error = AppError("INTERNAL_ERROR", "Something went wrong. Try again.")
            except ToolError as exc:  # the arguments do not match the tool's schema
                found = exc.__cause__.errors() if isinstance(exc.__cause__, ValidationError) else []
                error = _invalid(name, sorted(({"path": ".".join(str(p) for p in e["loc"]), "message": e["msg"] + "."}
                                               for e in found), key=lambda i: i["path"])
                                 or [{"path": "arguments", "message": "Not valid."}])
        return await self._rejected(context, name, error, started)

    async def _rejected(self, context: Context | None, name: str, error: AppError, started: float) -> CallToolResult:
        headers, business_id, client, agent = _caller(context)
        if business_id is None:  # not called through the gateway: nothing to attribute the event to
            return _error_result(error)
        if error.details.get("reason") == "unknown_tool":
            summary = {"rejected": "unknown_tool"}
        else:
            summary = {"rejected": "invalid_arguments", "fields": [i["path"] for i in error.details.get("issues", [])][:10]}

        def record():
            nonlocal error
            if error.code != "INTERNAL_ERROR" and not rate_limit.consume(f"mcp:{business_id}:{client}", 120, 60):
                error = AppError("RATE_LIMITED", "Too many requests. Wait a minute and try again.",
                                 {"retry_after_seconds": 60})
            events.record_tool_call(
                business_id, tool_name=_safe(name), agent_name=agent, user_agent=headers.get("user-agent"),
                status="error", error_code=error.code, duration_ms=int((time.monotonic() - started) * 1000),
                summary=summary)
        await anyio.to_thread.run_sync(record)
        return _error_result(error)


def build_server(name: str = "agentdesk") -> AgentDeskServer:
    """The MCP server with the tools enabled by the current settings. The tool set is fixed once built."""
    # subscriptions=False: the tool list never changes while the server runs, so subscriptions/listen is not
    # served and tools.listChanged is advertised as false.
    server = AgentDeskServer(name, title="AgentDesk booking desk", instructions=INSTRUCTIONS,
                             version=get_settings().app_version, subscriptions=False)
    register_tools(server)
    return server.seal()


def register_tools(server: MCPServer) -> None:
    @server.tool(title="Get business information", annotations=READ_ONLY, description=(
        "Get the official information for this business: description, location, contact details, offerings "
        "(for a hotel: room types) with prices and capacity, amenities and policies. Call this first to answer "
        "questions and to learn the offering_id values the other tools need. The information comes from the "
        "business's own records and is current."))
    async def get_business_information(
            ctx: Context,
            language: Annotated[str, Field(description="Language for descriptive text: 'en' or 'ar'.")] = "en",
    ) -> CallToolResult:
        def work(business_id, agent):
            with SessionLocal() as s:
                snap = build_snapshot(s, s.get(m.Business, business_id), language if language in ("en", "ar") else "en")
            snap.pop("facts")
            return snap, None

        def describe(o):
            rooms = ", ".join(f"{x['name']} ({x['price_text']}, {x['capacity_text'].lower()})" for x in o["offerings"])
            return f"{o['business']['summary']} {rooms}. Full details follow as JSON."
        return await _run(ctx, "get_business_information", {"language": language}, work, describe)

    @server.tool(title="Search availability", annotations=READ_ONLY, description=(
        "Check live availability and prices. The booking mode from get_business_information decides the input. "
        "For a business that takes stays (mode date_range, for example a hotel) pass check_in and check_out: the "
        "result lists each available offering with its price per night and the total for the whole stay. For a "
        "business that takes appointments (mode time_slot, for example a clinic) pass date: the result lists each "
        "available service with its price and its free start times. When nothing is available, alternatives "
        "lists the nearest dates that can be booked. Nothing is held: availability and prices can change until a "
        "booking is created. Before booking, tell the customer the offering, the dates or time and the total "
        "price, and ask them to confirm."))
    async def search_availability(
            ctx: Context,
            party_size: Annotated[int, Field(ge=1, le=50, description="Total people, adults and children.")],
            check_in: Annotated[str | None, Field(description=(
                "Stays only: arrival date YYYY-MM-DD, business local time. Today or later."))] = None,
            check_out: Annotated[str | None, Field(description=(
                "Stays only: departure date YYYY-MM-DD. After check_in."))] = None,
            date: Annotated[str | None, Field(description=(
                "Appointments only: the day to look at, YYYY-MM-DD, business local time. Today or later."))] = None,
            quantity: Annotated[int, Field(ge=1, le=10, description="Units (rooms) of the same type. Usually 1.")] = 1,
            offering_id: Annotated[str | None, Field(description="Optional: limit the search to one offering.")] = None,
    ) -> CallToolResult:
        def work(business_id, agent):
            return booking.search_availability(business_id, check_in, check_out, party_size, quantity, offering_id,
                                               date=date), None

        def describe(o):
            nearest = ""
            if o["alternatives"]:
                nearest = " Nearest alternatives: " + "; ".join(
                    a["date"] if "date" in a else f"{a['check_in']} to {a['check_out']}" for a in o["alternatives"]) + "."
            if "date" in o:
                if not o["available"]:
                    return f"No free times on {o['date']}.{nearest} {o['message']}"
                opts = "; ".join(f"{a['name']} (offering_id {a['offering_id']}): {o['currency']} {a['total']:,}, "
                                 f"{len(a['slots'])} free times" for a in o["available"])
                return f"{o['date']}. Available: {opts}. {o['message']}"
            if not o["available"]:
                return (f"No availability for {o['party_size']} guests from {o['check_in']} to {o['check_out']}."
                        f"{nearest} {o['message']}")
            opts = "; ".join(f"{a['name']} (offering_id {a['offering_id']}): {o['currency']} {a['total']:,} in total"
                             for a in o["available"])
            return f"{o['nights']} nights, {o['check_in']} to {o['check_out']}. Available: {opts}. {o['message']}"
        summary = {"check_in": check_in, "check_out": check_out, "date": date, "party_size": party_size,
                   "quantity": quantity, "offering_id": offering_id}
        return await _run(ctx, "search_availability", {k: v for k, v in summary.items() if v is not None}, work, describe)

    @server.tool(title="Create booking", annotations=WRITE, description=(
        "Create a confirmed booking. Only call this after the customer has explicitly confirmed the offering, the "
        "dates or time and the total price returned by search_availability. Never book on an assumption. For a "
        "stay pass check_in and check_out; for an appointment pass slot_start exactly as returned by "
        "search_availability. Pass the confirmed total as expected_total. If the price or availability has "
        "changed since the search, the booking is refused: tell the customer the new details and ask them to "
        "confirm again. Payment is taken at the property, so do not ask for card details. Returns a confirmation "
        "code to give to the customer. Calling this again with the same details returns the same booking instead "
        "of creating a second one."))
    async def create_booking(
            ctx: Context,
            offering_id: Annotated[str, Field(description="The offering to book, from search_availability.")],
            party_size: Annotated[int, Field(ge=1, le=50, description="Total people, adults and children.")],
            expected_total: Annotated[float, Field(ge=0, description=(
                "The total price the customer confirmed, exactly as returned by search_availability."))],
            customer: Customer,
            customer_confirmed: Annotated[StrictBool, Field(description=(
                "The JSON boolean true, set only after the customer has explicitly confirmed the offering, the "
                "dates or time and the total price. A string such as \"yes\" or \"true\" is refused."))],
            check_in: Annotated[str | None, Field(description="Stays only: arrival date YYYY-MM-DD.")] = None,
            check_out: Annotated[str | None, Field(description="Stays only: departure date YYYY-MM-DD.")] = None,
            slot_start: Annotated[str | None, Field(description=(
                "Appointments only: the start time, exactly as returned by search_availability."))] = None,
            quantity: Annotated[int, Field(ge=1, le=10, description="Units (rooms) of this type. Usually 1.")] = 1,
            special_requests: Annotated[str | None, Field(max_length=500, description="Optional requests.")] = None,
    ) -> CallToolResult:
        data = {"offering_id": offering_id, "check_in": check_in, "check_out": check_out, "slot_start": slot_start,
                "party_size": party_size, "quantity": quantity, "expected_total": expected_total,
                "customer": customer.model_dump(), "special_requests": special_requests,
                "customer_confirmed": customer_confirmed}

        def work(business_id, agent):
            view, replay = booking.create_booking(business_id, data, channel="ai_agent", agent_name=agent)
            message = ("This booking already exists: the same request was made a moment ago, so no new booking was "
                       f"created. The confirmation code is {view['confirmation_code']}." if replay else
                       f"Booking confirmed. Give the customer the confirmation code {view['confirmation_code']} "
                       f"and tell them the total of {view['currency']} {view['total']:,} is paid at the property.")
            with SessionLocal() as s:
                bid = None if replay else s.query(m.Booking.id).filter_by(
                    confirmation_code=view["confirmation_code"]).scalar()
            return {"booking": view, "idempotent_replay": replay, "message": message}, bid
        summary = {k: data[k] for k in ("offering_id", "check_in", "check_out", "slot_start", "party_size", "quantity",
                                        "expected_total") if data[k] is not None}
        return await _run(ctx, "create_booking", summary, work, lambda o: o["message"])

    @server.tool(title="Look up booking", annotations=READ_ONLY, description=(
        "Look up an existing booking. Requires the confirmation code and the email address or phone number that "
        "was given when the booking was made. Both must match; otherwise no booking information is returned."))
    async def get_booking(
            ctx: Context,
            confirmation_code: Annotated[str, Field(min_length=1, max_length=32, description="The confirmation code.")],
            contact: Annotated[str, Field(min_length=3, max_length=254, description=(
                "The email address or phone number given when the booking was made."))],
    ) -> CallToolResult:
        def work(business_id, agent):
            view = booking.get_booking(business_id, confirmation_code, contact)
            return {"booking": view, "message": f"Booking {view['confirmation_code']} is {view['status']}."}, None
        return await _run(ctx, "get_booking", {"code_prefix": confirmation_code[:3].upper()}, work,
                          lambda o: o["message"])

    if get_settings().enable_cancel_booking_tool:
        @server.tool(title="Cancel booking", description=(
            "Cancel a booking. Only call this after the customer has explicitly confirmed that they want to cancel. "
            "Requires the confirmation code and the email or phone given when booking. If the free cancellation "
            "period has passed, the cancellation is refused and the customer should contact the property."),
            annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=True, idempotentHint=True))
        async def cancel_booking(ctx: Context, confirmation_code: str, contact: str,
                                 customer_confirmed: StrictBool) -> CallToolResult:
            def work(business_id, agent):
                view = booking.cancel_booking(business_id, confirmation_code, contact, customer_confirmed)
                return {"booking": view, "message": f"Booking {view['confirmation_code']} is cancelled."}, None
            return await _run(ctx, "cancel_booking", {"code_prefix": confirmation_code[:3].upper()}, work,
                              lambda o: o["message"])
