"""Dashboard figures, computed on read from the rows they describe (L1SPEC 13). No stored aggregates."""
from zoneinfo import ZoneInfo

from sqlalchemy import func, select, text

from app import models as m
from app.domain import money

PERIOD_DAYS = {"7d": 7, "30d": 30, "all": None}
CHANNELS = ("ai_agent", "website", "ota")


def period_start(session, biz, period: str):
    days = PERIOD_DAYS.get(period, 30)
    if days is None:
        return None
    return session.execute(text(
        "SELECT (((now() AT TIME ZONE :tz)::date - :d)::timestamp AT TIME ZONE :tz)"),
        {"tz": biz.timezone, "d": days}).scalar()


def _since(query, column, start):
    return query.where(column >= start) if start is not None else query


def summary(session, biz: m.Business, period: str = "30d") -> dict:
    start = period_start(session, biz, period)
    rows = session.execute(_since(
        select(m.Booking.channel, func.count(), func.coalesce(func.sum(m.Booking.total_amount_minor), 0))
        .where(m.Booking.business_id == biz.id, m.Booking.status == "confirmed"), m.Booking.created_at, start)
        .group_by(m.Booking.channel)).all()
    by_channel = {c: {"count": 0, "revenue": 0} for c in CHANNELS}
    for channel, count, revenue in rows:
        by_channel[channel] = {"count": count, "revenue": money.to_major(int(revenue))}
    ai_totals = session.scalars(_since(
        select(m.Booking.total_amount_minor).where(
            m.Booking.business_id == biz.id, m.Booking.status == "confirmed", m.Booking.channel == "ai_agent"),
        m.Booking.created_at, start)).all()
    commission = sum(money.commission_saved_minor(t, biz.commission_rate_bps, "ai_agent") for t in ai_totals)

    def events(event_type, tool=None):
        q = select(func.count()).select_from(m.AgentEvent).where(
            m.AgentEvent.business_id == biz.id, m.AgentEvent.event_type == event_type)
        if tool:
            q = q.where(m.AgentEvent.tool_name == tool)
        return session.scalar(_since(q, m.AgentEvent.occurred_at, start)) or 0

    searches = events("tool_call", "search_availability")
    total_count = sum(v["count"] for v in by_channel.values())
    latest = session.execute(select(m.Audit.id, m.Audit.total_score, m.Audit.completed_at).where(
        m.Audit.business_id == biz.id, m.Audit.status == "completed", m.Audit.is_own_site)
        .order_by(m.Audit.created_at.desc()).limit(1)).first()
    simulated = session.scalar(select(func.count()).select_from(m.Booking).where(
        m.Booking.business_id == biz.id, m.Booking.is_simulated)) or 0
    ai_count = by_channel["ai_agent"]["count"]
    return {
        "period": period, "currency": biz.currency, "commission_rate_bps": biz.commission_rate_bps,
        "bookings": {"total": {"count": total_count,
                               "revenue": money.to_major(sum(money.to_minor(v["revenue"]) for v in by_channel.values()))},
                     "by_channel": by_channel},
        "ai": {"revenue": by_channel["ai_agent"]["revenue"], "commission_saved": money.to_major(commission),
               "bookings": ai_count,
               "share_of_bookings": round(ai_count / total_count, 3) if total_count else 0,
               "search_to_booking_rate": round(ai_count / searches, 3) if searches else 0},
        "agent_activity": {"crawler_visits": events("crawler_visit"), "tool_calls": events("tool_call"),
                           "availability_searches": searches},
        "readiness": {"score": latest.total_score, "audit_id": str(latest.id)} if latest else None,
        "contains_simulated_data": simulated > 0,
    }


def timeseries(session, biz: m.Business, period: str = "30d") -> list[dict]:
    days = PERIOD_DAYS.get(period) or 30
    rows = session.execute(text("""
        SELECT d::date AS day,
          (SELECT count(*) FROM agent_events e WHERE e.business_id = :b AND e.event_type = 'tool_call'
             AND (e.occurred_at AT TIME ZONE :tz)::date = d::date) AS tool_calls,
          (SELECT count(*) FROM agent_events e WHERE e.business_id = :b AND e.event_type = 'crawler_visit'
             AND (e.occurred_at AT TIME ZONE :tz)::date = d::date) AS crawler_visits,
          (SELECT count(*) FROM bookings k WHERE k.business_id = :b AND k.status = 'confirmed'
             AND k.channel = 'ai_agent' AND (k.created_at AT TIME ZONE :tz)::date = d::date) AS ai_bookings,
          (SELECT count(*) FROM bookings k WHERE k.business_id = :b AND k.status = 'confirmed'
             AND (k.created_at AT TIME ZONE :tz)::date = d::date) AS bookings
        FROM generate_series((now() AT TIME ZONE :tz)::date - :n, (now() AT TIME ZONE :tz)::date,
                             interval '1 day') AS d ORDER BY d"""), {"b": biz.id, "tz": biz.timezone, "n": days})
    return [{"date": r.day.isoformat(), "tool_calls": r.tool_calls, "crawler_visits": r.crawler_visits,
             "ai_bookings": r.ai_bookings, "bookings": r.bookings} for r in rows]


def agents(session, biz: m.Business, period: str = "30d") -> dict:
    start = period_start(session, biz, period)

    def grouped(event_type):
        return session.execute(_since(
            select(m.AgentEvent.agent_name, func.count().label("n"), func.max(m.AgentEvent.occurred_at))
            .where(m.AgentEvent.business_id == biz.id, m.AgentEvent.event_type == event_type),
            m.AgentEvent.occurred_at, start).group_by(m.AgentEvent.agent_name).order_by(text("n DESC"))).all()

    return {"agents": [{"agent_name": n, "tool_calls": c, "last_seen_at": t.isoformat()} for n, c, t in grouped("tool_call")],
            "crawlers": [{"agent_name": n, "visits": c, "last_seen_at": t.isoformat()} for n, c, t in grouped("crawler_visit")]}


def activity(session, biz: m.Business, limit: int = 20) -> list[dict]:
    items = []
    for b in session.scalars(select(m.Booking).where(m.Booking.business_id == biz.id)
                             .order_by(m.Booking.created_at.desc()).limit(limit)):
        items.append({"kind": "booking", "occurred_at": b.created_at, "agent_name": b.agent_name,
                      "is_simulated": b.is_simulated, "channel": b.channel, "status": b.status,
                      "confirmation_code": b.confirmation_code, "offering_name": b.offering.name,
                      "total": money.format_money(b.total_amount_minor, b.currency),
                      "commission_saved": money.format_money(
                          money.commission_saved_minor(b.total_amount_minor, biz.commission_rate_bps, b.channel),
                          b.currency) if b.channel == "ai_agent" else None})
    for e in session.scalars(select(m.AgentEvent).where(m.AgentEvent.business_id == biz.id)
                             .order_by(m.AgentEvent.occurred_at.desc()).limit(limit)):
        if e.event_type == "tool_call" and e.booking_id is not None:
            continue  # already shown as a booking
        items.append({"kind": e.event_type, "occurred_at": e.occurred_at, "agent_name": e.agent_name,
                      "is_simulated": e.is_simulated, "tool_name": e.tool_name, "status": e.status,
                      "error_code": e.error_code, "path": e.path})
    items.sort(key=lambda i: i["occurred_at"], reverse=True)
    for i in items:
        i["occurred_at"] = i["occurred_at"].isoformat()
    return items[:limit]


def bookings_list(session, biz: m.Business, channel: str | None = None, limit: int = 100) -> list[dict]:
    q = select(m.Booking).where(m.Booking.business_id == biz.id)
    if channel:
        q = q.where(m.Booking.channel == channel)
    out, tz = [], ZoneInfo(biz.timezone)
    for b in session.scalars(q.order_by(m.Booking.created_at.desc()).limit(limit)):
        out.append({"booking_id": str(b.id), "confirmation_code": b.confirmation_code, "status": b.status,
                    "channel": b.channel, "agent_name": b.agent_name, "is_simulated": b.is_simulated,
                    "guest_name": b.guest.full_name, "guest_email": b.guest.email, "guest_phone": b.guest.phone,
                    "offering_name": b.offering.name, "booking_mode": b.booking_mode,
                    "check_in": b.check_in.isoformat() if b.check_in else None,
                    "check_out": b.check_out.isoformat() if b.check_out else None,
                    "nights": (b.check_out - b.check_in).days if b.check_in else None,
                    "slot_start": b.slot_start.astimezone(tz).isoformat(timespec="minutes") if b.slot_start else None,
                    "total": money.to_major(b.total_amount_minor), "currency": b.currency,
                    "commission_saved": money.to_major(money.commission_saved_minor(
                        b.total_amount_minor, biz.commission_rate_bps, b.channel)) if b.status == "confirmed" else 0,
                    "created_at": b.created_at.isoformat()})
    return out
