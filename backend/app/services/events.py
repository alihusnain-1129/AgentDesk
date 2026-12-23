"""Agent event recording (L1SPEC 8.6). Recording never breaks the request it describes."""
import logging

from app import models as m
from app.db import SessionLocal
from app.domain.crawlers import identify_crawler

log = logging.getLogger("agentdesk.events")


def record_crawler_visit(business_id, user_agent: str | None, path: str) -> None:
    found = identify_crawler(user_agent)
    if not found:
        return
    from app.services import rate_limit
    if not rate_limit.consume(f"crawler-log:{business_id}", 2000, 3600):  # bound spoofed-user-agent floods
        return
    try:
        with SessionLocal() as s:
            s.add(m.AgentEvent(business_id=business_id, event_type="crawler_visit", agent_name=found[0],
                               user_agent=(user_agent or "")[:512], path=path))
            s.commit()
    except Exception:  # noqa: BLE001
        log.exception("could not record crawler visit")


def record_tool_call(business_id, *, tool_name, agent_name, user_agent, status, error_code, duration_ms,
                     summary, booking_id=None) -> None:
    log.info("tool_call business=%s tool=%s agent=%s status=%s error=%s ms=%s", business_id, tool_name,
             agent_name, status, error_code, duration_ms)
    try:
        with SessionLocal() as s:
            s.add(m.AgentEvent(business_id=business_id, event_type="tool_call", agent_name=agent_name,
                               user_agent=(user_agent or "")[:512] or None, tool_name=tool_name, status=status,
                               error_code=error_code, duration_ms=duration_ms, request_summary=summary,
                               booking_id=booking_id))
            s.commit()
    except Exception:  # noqa: BLE001
        log.exception("could not record tool call")
