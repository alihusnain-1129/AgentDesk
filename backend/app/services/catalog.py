"""Creating what a business sells: the business itself, its offerings and their inventory (UC-02)."""
import re
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import func, select, text

from app import models as m
from app.domain import contact, money
from app.domain.verticals import get_template
from app.errors import AppError

STAY_DAYS = 60            # nights opened for a new room type
SLOT_DAYS = 30            # days of appointments opened for a new service
OPENING_HOURS = (9, 17)   # default appointment hours, business local time
RESERVED_SLUGS = {"admin", "api", "static", "mcp"}
DEFAULT_POLICIES = {
    "date_range": [("cancellation", "Cancellation", "Free cancellation up to 48 hours before check-in.",
                    {"free_cancellation_hours": 48})],
    "time_slot": [("cancellation", "Cancellation", "Free cancellation up to 24 hours before the appointment.",
                   {"free_cancellation_hours": 24})],
}
PAYMENT_POLICY = ("payment", "Payment", "Pay at the property. No prepayment is required.", {"method": "pay_at_property"})


def slugify(name: str, fallback: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:50].strip("-")
    return slug if len(slug) >= 2 else fallback


def _unique(slug: str, taken) -> str:
    candidate, n = slug, 1
    while taken(candidate):
        n += 1
        candidate = f"{slug}-{n}"
    return candidate


def _prefix(name: str) -> str:
    """Three letters for confirmation codes: initials first, then the letters that follow."""
    words = re.findall(r"[A-Za-z]+", name)
    letters = "".join(w[0] for w in words) + "".join(w[1:] for w in words)
    return (letters.upper() + "XXX")[:3]


def create_business(session, account_id, data: dict) -> m.Business:
    """A website hosted by AgentDesk with one business. It starts switched off and with nothing to sell."""
    try:
        ZoneInfo(data["timezone"])
    except (ZoneInfoNotFoundError, ValueError):
        raise AppError("VALIDATION_ERROR", "Unknown time zone. Use a name such as Asia/Dubai.") from None
    email = contact.normalize_email(data.get("email"))
    phone = contact.normalize_phone(data.get("phone"), data["country_code"])
    if not email and not phone:
        raise AppError("VALIDATION_ERROR", "Give at least one contact: an email or a phone number.")
    template = get_template(data["vertical"])
    name = re.sub(r"\s+", " ", data["name"]).strip()
    slug = _unique(slugify(name, "business"), lambda c: c in RESERVED_SLUGS or session.scalar(
        select(func.count()).select_from(m.Business).where(m.Business.slug == c)))
    site = m.Website(account_id=account_id, name=f"{name} website", is_hosted=True)
    session.add(site)
    session.flush()
    biz = m.Business(
        account_id=account_id, website_id=site.id, slug=slug, name=name, vertical=data["vertical"],
        booking_mode=template["booking_mode"], tagline=data.get("tagline") or None,
        description=data.get("description") or "", email=email, phone=phone, address_line1=data["address_line1"],
        city=data["city"], region=data.get("region") or None, country_code=data["country_code"],
        timezone=data["timezone"], currency=data["currency"], languages=["en"], confirmation_prefix=_prefix(name),
        attributes={}, i18n={})
    session.add(biz)
    session.flush()
    for order, (key, title, summary, value) in enumerate(DEFAULT_POLICIES[biz.booking_mode] + [PAYMENT_POLICY]):
        session.add(m.BusinessPolicy(business_id=biz.id, policy_key=key, title=title, summary=summary, value=value,
                                     sort_order=order))
    session.flush()
    return biz


def create_offering(session, biz: m.Business, data: dict, today: date) -> m.Offering:
    """An offering with its base rate, on sale from today."""
    name = re.sub(r"\s+", " ", data["name"]).strip()
    slug = _unique(slugify(name, "offering"), lambda c: session.scalar(
        select(func.count()).select_from(m.Offering).where(m.Offering.business_id == biz.id, m.Offering.slug == c)))
    duration = (data.get("duration_minutes") or 60) if biz.booking_mode == "time_slot" else None
    position = session.scalar(select(func.count()).select_from(m.Offering).where(m.Offering.business_id == biz.id))
    offering = m.Offering(business_id=biz.id, slug=slug, name=name, description=data.get("description") or "",
                          capacity=data["capacity"], default_units=data["units"], duration_minutes=duration,
                          attributes=data.get("attributes") or {}, i18n=data.get("i18n") or {}, sort_order=position)
    session.add(offering)
    session.flush()
    session.add(m.Rate(offering_id=offering.id, amount_minor=money.to_minor(float(data["base_rate"]))))
    session.flush()
    days = STAY_DAYS if biz.booking_mode == "date_range" else SLOT_DAYS
    set_inventory(session, biz, offering, today, today + timedelta(days=days - 1), data["units"])
    return offering


def set_inventory(session, biz: m.Business, offering: m.Offering, first: date, last: date, units: int) -> None:
    """Open (or resize) inventory for a range of days: one row per night, or one per appointment time
    during the default opening hours. Raises IntegrityError when more is already booked than `units`."""
    if biz.booking_mode == "date_range":
        session.execute(text("""
            INSERT INTO availability (id, business_id, offering_id, stay_date, units_total, units_booked)
            SELECT gen_random_uuid(), :b, :o, d::date, :u, 0 FROM generate_series(:a ::date, :z ::date, interval '1 day') d
            ON CONFLICT (offering_id, stay_date) WHERE stay_date IS NOT NULL DO UPDATE SET units_total = :u"""),
                        {"b": biz.id, "o": offering.id, "u": units, "a": first, "z": last})
    else:
        tz, minutes = ZoneInfo(biz.timezone), offering.duration_minutes or 60
        rows, day = [], first
        while day <= last:
            start = datetime(day.year, day.month, day.day, OPENING_HOURS[0], tzinfo=tz)
            close = datetime(day.year, day.month, day.day, OPENING_HOURS[1], tzinfo=tz)
            while start + timedelta(minutes=minutes) <= close:
                rows.append({"b": biz.id, "o": offering.id, "u": units, "s": start,
                             "e": start + timedelta(minutes=minutes)})
                start += timedelta(minutes=minutes)
            day += timedelta(days=1)
        if rows:
            session.execute(text("""
                INSERT INTO availability (id, business_id, offering_id, slot_start, slot_end, units_total, units_booked)
                VALUES (gen_random_uuid(), :b, :o, :s, :e, :u, 0)
                ON CONFLICT (offering_id, slot_start) WHERE slot_start IS NOT NULL DO UPDATE SET units_total = :u"""),
                            rows)
    session.flush()
