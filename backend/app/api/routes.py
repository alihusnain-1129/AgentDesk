"""REST API (L1SPEC 7). Routes guard, validate, call one service and map the result."""
import uuid
from datetime import date, datetime, timedelta, timezone

from fastapi import APIRouter, BackgroundTasks, Depends, Request, Response
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError

from app import models as m, schemas
from app.api.deps import (csrf_token, current_user, csrf_protect, public_business, require_admin,
                          require_business)
from app.config import get_settings
from app.db import get_db
from app.domain import contact, money, pricing, stay_rules
from app.domain.verticals import get_template
from app.errors import AppError
from app.services import analytics, audit, auth, booking, catalog, chat, content, rate_limit, seed
from app.services.snapshot import build_snapshot, mcp_url, site_url

router = APIRouter(prefix="/api")


def _client_key(request: Request) -> str:
    # request.client already reflects the real client when uvicorn runs with --proxy-headers behind a
    # trusted proxy; reading X-Forwarded-For here would let any caller choose their own rate-limit key.
    return request.client.host if request.client else "unknown"


def _limit(request: Request, biz: m.Business, name: str, limit: int):
    if not rate_limit.consume(f"pub:{biz.id}:{_client_key(request)}:{name}", limit, 60):
        raise AppError("RATE_LIMITED", "Too many requests. Try again in a minute.", {"retry_after_seconds": 60})


def _profile(biz: m.Business) -> dict:
    return {"slug": biz.slug, "name": biz.name, "vertical": biz.vertical, "booking_mode": biz.booking_mode,
            "tagline": biz.tagline, "description": biz.description, "email": biz.email, "phone": biz.phone,
            "address": {"line1": biz.address_line1, "city": biz.city, "region": biz.region,
                        "country_code": biz.country_code},
            "timezone": biz.timezone, "currency": biz.currency, "languages": biz.languages}


def _settings(biz: m.Business) -> dict:
    return {"agent_ready_enabled": biz.agent_ready_enabled, "commission_rate_bps": biz.commission_rate_bps,
            "max_stay_nights": biz.max_stay_nights}


def _offering(o: m.Offering) -> dict:
    base = next((r for r in o.rates if r.valid_from is None), None)
    return {"offering_id": o.slug, "name": o.name, "description": o.description, "capacity": o.capacity,
            "default_units": o.default_units, "is_active": o.is_active, "duration_minutes": o.duration_minutes,
            "base_rate": money.to_major(base.amount_minor) if base else None}


def _get_offering(db, biz, offering_id) -> m.Offering:
    o = db.scalar(select(m.Offering).where(m.Offering.business_id == biz.id, m.Offering.slug == offering_id))
    if o is None:
        raise AppError("OFFERING_NOT_FOUND", "Offering not found.")
    return o


def _set_fields(row, data: dict) -> None:
    """Apply an edit. An edited English text makes its translations stale, so they are dropped and the other
    languages fall back to the new English text: no language may state an old fact (BR-02)."""
    changed = {k for k, v in data.items() if getattr(row, k) != v}
    for key in changed:
        setattr(row, key, data[key])
    if any(k in texts for texts in (row.i18n or {}).values() for k in changed):
        row.i18n = {lang: {k: v for k, v in texts.items() if k not in changed} for lang, texts in row.i18n.items()}


# ---- session ----
@router.get("/me")
def me(request: Request, user: m.User = Depends(current_user), db=Depends(get_db)):
    return {"user": {"email": user.email, "name": user.name, "is_admin": user.is_admin},
            "csrf_token": csrf_token(request),
            "businesses": [{"slug": b.slug, "name": b.name, "vertical": b.vertical,
                            "agent_ready_enabled": b.agent_ready_enabled} for b in auth.accessible_businesses(db, user)]}


# ---- websites (owner) ----
@router.post("/websites", status_code=201)
def create_website(body: schemas.WebsiteCreate, user: m.User = Depends(current_user), db=Depends(get_db),
                   _: None = Depends(csrf_protect)):
    """Add a website with one business to the user's account. It is hosted by AgentDesk at /sites/{slug}."""
    accounts = db.scalars(select(m.AccountMember.account_id).where(m.AccountMember.user_id == user.id)).all()
    account_id = body.account_id or (accounts[0] if accounts else None)
    if account_id is None or (account_id not in accounts and not user.is_admin) or db.get(m.Account, account_id) is None:
        raise AppError("VALIDATION_ERROR", "Choose one of your accounts for this website.")
    if not rate_limit.consume(f"create-website:{user.id}", 10, 3600):
        raise AppError("RATE_LIMITED", "You have added several websites in a short time. Try again later.")
    biz = catalog.create_business(db, account_id, body.model_dump(exclude={"account_id"}))
    return {"business": _profile(biz), "settings": _settings(biz)}


# ---- business data (owner) ----
@router.get("/businesses/{slug}")
def get_business(biz: m.Business = Depends(require_business)):
    return {"business": _profile(biz), "settings": _settings(biz)}


@router.patch("/businesses/{slug}")
def update_business(body: schemas.BusinessUpdate, biz: m.Business = Depends(require_business), db=Depends(get_db)):
    data = body.model_dump(exclude_unset=True)
    if "email" in data:
        data["email"] = contact.normalize_email(data["email"])
    if "phone" in data:
        data["phone"] = contact.normalize_phone(data["phone"], biz.country_code)
    _set_fields(biz, data)
    if not biz.email and not biz.phone:
        raise AppError("VALIDATION_ERROR", "Keep at least one contact: an email or a phone number.")
    db.flush()
    return {"business": _profile(biz)}


@router.get("/businesses/{slug}/offerings")
def list_offerings(biz: m.Business = Depends(require_business)):
    return {"currency": biz.currency, "booking_mode": biz.booking_mode,
            "unit": get_template(biz.vertical)["labels"]["unit_singular"],
            "offerings": [_offering(o) for o in biz.offerings]}


@router.post("/businesses/{slug}/offerings", status_code=201)
def create_offering(body: schemas.OfferingCreate, biz: m.Business = Depends(require_business), db=Depends(get_db)):
    """Adds an offering with its base rate and opens it for sale from today."""
    if len(biz.offerings) >= 50:
        raise AppError("CONFLICT", "This business already has the maximum number of offerings.")
    o = catalog.create_offering(db, biz, body.model_dump(), stay_rules.today_in_tz(biz.timezone, datetime.now(timezone.utc)))
    return {"offering": _offering(o)}


@router.patch("/businesses/{slug}/offerings/{offering_id}")
def update_offering(offering_id: str, body: schemas.OfferingUpdate, biz: m.Business = Depends(require_business),
                    db=Depends(get_db)):
    o = _get_offering(db, biz, offering_id)
    _set_fields(o, body.model_dump(exclude_unset=True))
    db.flush()
    return {"offering": _offering(o)}


@router.put("/businesses/{slug}/offerings/{offering_id}/base-rate")
def set_base_rate(offering_id: str, body: schemas.BaseRate, biz: m.Business = Depends(require_business),
                  db=Depends(get_db)):
    o = _get_offering(db, biz, offering_id)
    base = next((r for r in o.rates if r.valid_from is None), None)
    if base is None:
        base = m.Rate(offering_id=o.id, amount_minor=0)
        o.rates.append(base)
    base.amount_minor = money.to_minor(body.amount)
    db.flush()
    return {"offering": _offering(o)}


@router.get("/businesses/{slug}/availability")
def get_availability(date_from: date | None = None, date_to: date | None = None,
                     biz: m.Business = Depends(require_business), db=Depends(get_db)):
    start = date_from or stay_rules.today_in_tz(biz.timezone, datetime.now(timezone.utc))
    end = date_to or start + timedelta(days=13)
    if end < start or (end - start).days > 92:
        raise AppError("VALIDATION_ERROR", "The date range must be between 1 and 92 days.")
    out = []
    for o in biz.offerings if biz.booking_mode == "time_slot" else []:
        days = db.execute(text("""
            SELECT (slot_start AT TIME ZONE :tz)::date AS day, sum(units_total) AS total, sum(units_booked) AS booked
            FROM availability WHERE offering_id = :o
              AND slot_start >= (:a ::date)::timestamp AT TIME ZONE :tz
              AND slot_start < (:z ::date + 1)::timestamp AT TIME ZONE :tz
            GROUP BY 1 ORDER BY 1"""), {"o": o.id, "tz": biz.timezone, "a": start, "z": end}).all()
        out.append({"offering_id": o.slug, "name": o.name, "days": [
            {"date": d.day.isoformat(), "units_total": int(d.total), "units_booked": int(d.booked),
             "units_free": int(d.total - d.booked),
             "rate": money.to_major(pricing.nightly_rate(o.rates, d.day) or 0)} for d in days]})
    for o in biz.offerings if biz.booking_mode == "date_range" else []:
        rows = db.scalars(select(m.Availability).where(
            m.Availability.offering_id == o.id, m.Availability.stay_date >= start,
            m.Availability.stay_date <= end).order_by(m.Availability.stay_date)).all()
        out.append({"offering_id": o.slug, "name": o.name, "days": [
            {"date": r.stay_date.isoformat(), "units_total": r.units_total, "units_booked": r.units_booked,
             "units_free": r.units_total - r.units_booked,
             "rate": money.to_major(pricing.nightly_rate(o.rates, r.stay_date) or 0)} for r in rows]})
    return {"date_from": start.isoformat(), "date_to": end.isoformat(), "currency": biz.currency, "offerings": out}


@router.put("/businesses/{slug}/availability")
def set_availability(body: schemas.AvailabilityUpdate, biz: m.Business = Depends(require_business), db=Depends(get_db)):
    o = _get_offering(db, biz, body.offering_id)
    if body.date_to < body.date_from or (body.date_to - body.date_from).days > 366:
        raise AppError("VALIDATION_ERROR", "The date range is not valid.")
    try:
        catalog.set_inventory(db, biz, o, body.date_from, body.date_to, body.units_total)
    except IntegrityError:
        raise AppError("CONFLICT", "On some of these dates more units are already booked than this number.") from None
    return {"offering_id": o.slug, "units_total": body.units_total}


@router.put("/businesses/{slug}/policies/{policy_key}")
def upsert_policy(policy_key: str, body: schemas.PolicyUpdate, biz: m.Business = Depends(require_business),
                  db=Depends(get_db)):
    if policy_key not in get_template(biz.vertical)["policy_keys"]:
        raise AppError("VALIDATION_ERROR", "This policy is not used for this type of business.")
    p = db.scalar(select(m.BusinessPolicy).where(
        m.BusinessPolicy.business_id == biz.id, m.BusinessPolicy.policy_key == policy_key))
    if p is None:
        p = m.BusinessPolicy(business_id=biz.id, policy_key=policy_key, sort_order=99, i18n={})
    _set_fields(p, {"title": body.title, "summary": body.summary})
    p.value = body.value
    db.add(p)
    db.flush()
    return {"policy": {"policy_key": p.policy_key, "title": p.title, "summary": p.summary, "value": p.value}}


@router.get("/businesses/{slug}/policies")
def list_policies(biz: m.Business = Depends(require_business)):
    return {"policies": [{"policy_key": p.policy_key, "title": p.title, "summary": p.summary, "value": p.value}
                         for p in biz.policies], "allowed_keys": get_template(biz.vertical)["policy_keys"]}


@router.patch("/businesses/{slug}/settings")
def update_settings(body: schemas.SettingsUpdate, biz: m.Business = Depends(require_business), db=Depends(get_db)):
    for key, value in body.model_dump(exclude_unset=True).items():
        setattr(biz, key, value)
    db.flush()
    return {"settings": _settings(biz)}


# ---- agent-ready publishing ----
def _agent_ready(biz: m.Business, db) -> dict:
    snap = build_snapshot(db, biz)
    base = site_url(biz.slug)
    return {"enabled": biz.agent_ready_enabled, "content_version": snap["content_version"],
            "urls": {"website": base, "llms_txt": f"{base}/llms.txt", "markdown": f"{base}/index.md",
                     "json": f"{base}/agent.json", "mcp_endpoint": mcp_url(biz.slug)}}


@router.get("/businesses/{slug}/agent-ready")
def get_agent_ready(biz: m.Business = Depends(require_business), db=Depends(get_db)):
    return _agent_ready(biz, db)


@router.put("/businesses/{slug}/agent-ready")
def put_agent_ready(body: schemas.AgentReady, biz: m.Business = Depends(require_business), db=Depends(get_db)):
    if body.enabled and not any(o.is_active for o in biz.offerings):
        raise AppError("CONFLICT", "Add at least one offering before turning AgentDesk on.")
    biz.agent_ready_enabled = body.enabled
    if body.enabled:
        biz.agent_ready_enabled_at = datetime.now(timezone.utc)
    db.flush()
    return _agent_ready(biz, db)


@router.get("/businesses/{slug}/agent-ready/preview")
def preview(format: str = "markdown", lang: str = "en", biz: m.Business = Depends(require_business), db=Depends(get_db)):
    snap = build_snapshot(db, biz, lang, as_published=True)  # what will be published; nothing is saved
    renderers = {"markdown": lambda: content.render_markdown(snap), "llms_txt": lambda: content.render_llms_txt(snap),
                 "json_ld": lambda: content.json_ld_script(content.render_json_ld(snap, get_template(biz.vertical)["schema_org"])),
                 "json": lambda: __import__("json").dumps(snap, indent=2, ensure_ascii=False)}
    if format not in renderers:
        raise AppError("VALIDATION_ERROR", "Unknown format.")
    return {"format": format, "language": snap["language"], "content": renderers[format](),
            "content_version": snap["content_version"]}


# ---- bookings and analytics (owner) ----
@router.get("/businesses/{slug}/bookings")
def list_bookings(channel: str | None = None, biz: m.Business = Depends(require_business), db=Depends(get_db)):
    return {"currency": biz.currency, "commission_rate_bps": biz.commission_rate_bps,
            "bookings": analytics.bookings_list(db, biz, channel)}


@router.post("/businesses/{slug}/bookings/{booking_id}/cancel")
def owner_cancel_booking(booking_id: uuid.UUID, biz: m.Business = Depends(require_business)):
    """Lets the owner release inventory, for example after a bogus booking."""
    return {"booking": booking.cancel_booking_as_owner(biz.id, booking_id)}


@router.get("/businesses/{slug}/analytics/summary")
def analytics_summary(period: str = "30d", biz: m.Business = Depends(require_business), db=Depends(get_db)):
    return analytics.summary(db, biz, period)


@router.get("/businesses/{slug}/analytics/timeseries")
def analytics_timeseries(period: str = "30d", biz: m.Business = Depends(require_business), db=Depends(get_db)):
    return {"period": period, "timeseries": analytics.timeseries(db, biz, period)}


@router.get("/businesses/{slug}/analytics/activity")
def analytics_activity(biz: m.Business = Depends(require_business), db=Depends(get_db)):
    return {"items": analytics.activity(db, biz), **analytics.agents(db, biz)}


# ---- audit ----
@router.post("/businesses/{slug}/audits", status_code=202)
def start_audit(body: schemas.AuditStart, tasks: BackgroundTasks, biz: m.Business = Depends(require_business),
                db=Depends(get_db)):
    if not rate_limit.consume(f"audit:{biz.id}", 10, 600):
        raise AppError("RATE_LIMITED", "You have run several audits in a short time. Try again in a few minutes.")
    a = audit.start_audit(db, biz, body.url)
    tasks.add_task(audit.run_audit, a.id)
    return {"audit": audit.audit_view(a)}


def _audit(db, biz, audit_id: uuid.UUID) -> m.Audit:
    a = db.scalar(select(m.Audit).where(m.Audit.id == audit_id, m.Audit.business_id == biz.id))
    if a is None:
        raise AppError("NOT_FOUND", "Audit not found.")
    return a


@router.get("/businesses/{slug}/audits")
def list_audits(biz: m.Business = Depends(require_business), db=Depends(get_db)):
    rows = db.scalars(select(m.Audit).where(m.Audit.business_id == biz.id).order_by(m.Audit.created_at.desc()).limit(20))
    return {"audits": [audit.audit_view(a) for a in rows]}


@router.get("/businesses/{slug}/audits/{audit_id}")
def get_audit(audit_id: uuid.UUID, biz: m.Business = Depends(require_business), db=Depends(get_db)):
    a = _audit(db, biz, audit_id)
    if a.status in ("queued", "running") and a.created_at < datetime.now(timezone.utc) - timedelta(seconds=120):
        a.status, a.error_message = "failed", "The audit timed out."
        db.flush()
    return {"audit": audit.audit_view(a, full=True)}


@router.get("/businesses/{slug}/audits/{audit_id}/screenshot")
def get_screenshot(audit_id: uuid.UUID, biz: m.Business = Depends(require_business), db=Depends(get_db)):
    a = _audit(db, biz, audit_id)
    if not a.screenshot:
        raise AppError("NOT_FOUND", "No screenshot available.")
    return Response(a.screenshot, media_type="image/jpeg")


@router.get("/businesses/{slug}/readiness")
def get_readiness(biz: m.Business = Depends(require_business), db=Depends(get_db)):
    return audit.readiness(db, biz)


# ---- public (website channel) ----
@router.get("/public/businesses/{slug}")
def public_snapshot(lang: str = "en", biz: m.Business = Depends(public_business), db=Depends(get_db)):
    return build_snapshot(db, biz, lang)


@router.post("/public/businesses/{slug}/availability/search")
def public_search(body: schemas.SearchRequest, request: Request, biz: m.Business = Depends(public_business)):
    _limit(request, biz, "search", 60)
    return booking.search_availability(biz.id, body.check_in, body.check_out, body.party_size, body.quantity,
                                       body.offering_id, date=body.date)


@router.post("/public/businesses/{slug}/bookings")
def public_booking(body: schemas.BookingRequest, request: Request, response: Response,
                   biz: m.Business = Depends(public_business)):
    _limit(request, biz, "booking", 10)
    view, replay = booking.create_booking(biz.id, body.model_dump(), channel="website")  # channel is never client-set
    response.status_code = 200 if replay else 201
    return {"booking": view, "idempotent_replay": replay}


@router.post("/public/businesses/{slug}/bookings/lookup")
def public_lookup(body: schemas.Lookup, request: Request, biz: m.Business = Depends(public_business)):
    _limit(request, biz, "lookup", 20)
    return {"booking": booking.get_booking(biz.id, body.confirmation_code, body.contact)}


# ---- demo administration ----
@router.post("/admin/demo/reset")
def demo_reset(_: m.User = Depends(require_admin)):
    if not get_settings().demo_mode:
        raise AppError("FORBIDDEN", "Demo mode is not enabled.")
    return seed.seed_demo()


@router.get("/admin/demo/status")
def demo_status(_: m.User = Depends(require_admin), db=Depends(get_db)):
    biz = db.scalar(select(m.Business).where(m.Business.is_demo))
    stay = seed.demo_stay(stay_rules.today_in_tz(seed.TZ, datetime.now(timezone.utc)))
    return {"demo_mode": get_settings().demo_mode, "seed_version": seed.SEED_VERSION,
            "last_reset_at": biz.created_at.isoformat() if biz else None,
            "demo_prompt": seed.demo_prompt(stay), "mcp_endpoint": mcp_url(seed.SLUG),
            "demo_stay": {"check_in": stay[0].isoformat(), "check_out": stay[1].isoformat()}}


@router.post("/demo/chat")
def demo_chat(body: schemas.ChatRequest, user: m.User = Depends(current_user), __: None = Depends(csrf_protect)):
    if not get_settings().demo_mode:
        raise AppError("FORBIDDEN", "Demo mode is not enabled.")
    if not rate_limit.consume(f"chat:{user.id}", 30, 60):
        raise AppError("RATE_LIMITED", "Too many messages. Try again in a minute.")
    return chat.run_chat(body.business, body.messages)
