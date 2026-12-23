"""Booking engine: the only code that prices a stay, changes inventory or creates a booking (L1SPEC 9)."""
import hmac
import random
import time
import uuid
from datetime import date, datetime, time as dtime, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import func, select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError, OperationalError

from app import models as m
from app.db import SessionLocal
from app.domain import codes, contact, money, pricing, stay_rules
from app.domain.fingerprint import booking_fingerprint
from app.errors import AppError
from app.services import rate_limit

IDEMPOTENCY_WINDOW_SECONDS = 600
DAILY_BOOKING_CAP = 200  # per business; bounds anonymous inventory exhaustion
PAYMENT_NOTE = "Pay at the property. No prepayment is required."
NOT_FOUND = AppError("BOOKING_NOT_FOUND", "No booking matches that confirmation code and contact detail. "
                     "Ask the customer to check both and try again.")


def _now(now):
    return now or datetime.now(timezone.utc)


def _as_date(value) -> date:
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value))
    except ValueError:
        raise AppError("VALIDATION_ERROR", "Dates must be in YYYY-MM-DD format.") from None


def _as_slot(value, tz: str) -> datetime:
    """A slot start as given by search_availability; a time without an offset is business local time."""
    try:
        slot = value if isinstance(value, datetime) else datetime.fromisoformat(str(value))
    except ValueError:
        raise AppError("VALIDATION_ERROR", "slot_start must be a date and time such as 2027-01-15T09:00, "
                       "exactly as returned by search_availability.") from None
    return slot if slot.tzinfo else slot.replace(tzinfo=ZoneInfo(tz))


def _local_iso(moment: datetime, tz: str) -> str:
    return moment.astimezone(ZoneInfo(tz)).isoformat(timespec="minutes")


def _policy(session, business_id, key, field):
    value = session.scalar(select(m.BusinessPolicy.value).where(
        m.BusinessPolicy.business_id == business_id, m.BusinessPolicy.policy_key == key))
    return (value or {}).get(field)


def booking_view(session, b: m.Booking, *, mask: bool = True) -> dict:
    guest, offering = b.guest, b.offering
    summary = session.scalar(select(m.BusinessPolicy.summary).where(
        m.BusinessPolicy.business_id == b.business_id, m.BusinessPolicy.policy_key == "cancellation"))
    if b.booking_mode == "time_slot":
        tz = session.get(m.Business, b.business_id).timezone
        when = {"slot_start": _local_iso(b.slot_start, tz), "slot_end": _local_iso(b.slot_end, tz),
                "duration_minutes": int((b.slot_end - b.slot_start).total_seconds() // 60)}
    else:
        when = {"check_in": b.check_in.isoformat(), "check_out": b.check_out.isoformat(),
                "nights": (b.check_out - b.check_in).days}
    return {
        "confirmation_code": b.confirmation_code, "status": b.status,
        "offering": {"offering_id": offering.slug, "name": offering.name},
        **when, "party_size": b.party_size, "quantity": b.quantity,
        "customer": {"name": guest.full_name,
                     "email": contact.mask_email(guest.email) if mask else guest.email,
                     "phone": contact.mask_phone(guest.phone) if mask else guest.phone},
        "total": money.to_major(b.total_amount_minor), "currency": b.currency,
        **({"nightly_rates": [{"date": r["date"], "amount": money.to_major(r["amount_minor"])}
                              for r in b.price_breakdown]} if b.booking_mode == "date_range" else {}),
        "payment": {"method": "pay_at_property", "note": PAYMENT_NOTE},
        "policies": {"check_in_from": _policy(session, b.business_id, "check_in", "time"),
                     "check_out_by": _policy(session, b.business_id, "check_out", "time"),
                     "cancellation": summary},
        "special_requests": b.special_requests,
        "created_at": b.created_at.isoformat() if b.created_at else None,
        "cancelled_at": b.cancelled_at.isoformat() if b.cancelled_at else None,
    }


def _rates(session, offering_ids):
    rows = session.scalars(select(m.Rate).where(m.Rate.offering_id.in_(offering_ids))).all()
    by_offering: dict = {}
    for r in rows:
        by_offering.setdefault(r.offering_id, []).append(r)
    return by_offering


ALTERNATIVE_WINDOW_DAYS = 7
ALTERNATIVE_LIMIT = 3


def _offerings(s, business_id, offering_id):
    query = select(m.Offering).where(m.Offering.business_id == business_id, m.Offering.is_active)
    if offering_id:
        query = query.where(m.Offering.slug == offering_id)
    offerings = s.scalars(query.order_by(m.Offering.sort_order)).all()
    if offering_id and not offerings:
        raise AppError("OFFERING_NOT_FOUND", "Unknown offering_id. Call get_business_information for valid values.")
    return offerings


def search_availability(business_id, check_in=None, check_out=None, party_size=1, quantity=1, offering_id=None,
                        now=None, date=None) -> dict:
    """Stays (date_range) take check_in and check_out; appointments (time_slot) take date."""
    with SessionLocal() as s:
        biz = s.get(m.Business, business_id)
        if biz.booking_mode == "time_slot":
            if date is None:
                raise AppError("VALIDATION_ERROR", "This business takes appointments. Pass date (YYYY-MM-DD) "
                               "instead of check_in and check_out.")
            return _search_slots(s, biz, _as_date(date), party_size, quantity, offering_id, _now(now))
        if check_in is None or check_out is None:
            raise AppError("VALIDATION_ERROR", "This business takes stays. Pass check_in and check_out "
                           "(YYYY-MM-DD) instead of date.")
        return _search_stays(s, biz, _as_date(check_in), _as_date(check_out), party_size, quantity, offering_id,
                             _now(now))


def _search_stays(s, biz, check_in, check_out, party_size, quantity, offering_id, now) -> dict:
    nights = stay_rules.validate_stay(check_in, check_out, biz.max_stay_nights, biz.timezone, now)
    offerings = _offerings(s, biz.id, offering_id)
    inventory = {row.offering_id: row for row in s.execute(
        select(m.Availability.offering_id, func.count().label("found"),
               func.min(m.Availability.units_total - m.Availability.units_booked).label("free"))
        .where(m.Availability.business_id == biz.id, m.Availability.stay_date >= check_in,
               m.Availability.stay_date < check_out).group_by(m.Availability.offering_id))}
    rates = _rates(s, [o.id for o in offerings])
    available, unavailable = [], []
    for o in offerings:
        def skip(reason):
            unavailable.append({"offering_id": o.slug, "name": o.name, "reason": reason})
        inv = inventory.get(o.id)
        if party_size > o.capacity * quantity:
            skip("CAPACITY_EXCEEDED")
        elif inv is None or inv.found < nights:
            skip("NOT_PUBLISHED")
        elif inv.free < quantity:
            skip("SOLD_OUT")
        else:
            try:
                breakdown, total = pricing.price_stay(rates.get(o.id, []), check_in, check_out, quantity)
            except AppError:
                skip("NO_RATE")
                continue
            available.append({
                "offering_id": o.slug, "name": o.name, "capacity": o.capacity, "units_available": inv.free,
                "nightly_rates": [{"date": b["date"], "amount": money.to_major(b["amount_minor"])} for b in breakdown],
                "total": money.to_major(total), "inclusions": o.attributes.get("inclusions", [])})
    available.sort(key=lambda a: a["total"])
    alternatives = [] if available else _stay_alternatives(
        s, biz, [o for o in offerings if party_size <= o.capacity * quantity], rates, check_in, nights, quantity,
        stay_rules.today_in_tz(biz.timezone, now))
    if available:
        message = ("Tell the customer the room type, the dates and the total price, and ask them to confirm "
                   "before calling create_booking.")
    elif alternatives:
        message = ("Nothing is available for these dates and this party size. The nearest dates that can be "
                   "booked are listed in alternatives: offer them to the customer.")
    else:
        message = "Nothing is available for these dates and this party size. Offer the customer other dates."
    return {"check_in": check_in.isoformat(), "check_out": check_out.isoformat(), "nights": nights,
            "party_size": party_size, "quantity": quantity, "currency": biz.currency,
            "available": available, "unavailable": unavailable, "alternatives": alternatives,
            "payment_note": PAYMENT_NOTE, "message": message}


def _stay_alternatives(s, biz, offerings, rates, check_in, nights, quantity, today) -> list[dict]:
    """The nearest stays of the same length that can be booked now: earlier or later by up to a week,
    closest first, the cheapest fitting offering for each start date."""
    if not offerings:
        return []
    first = max(today, check_in - timedelta(days=ALTERNATIVE_WINDOW_DAYS))
    last = check_in + timedelta(days=ALTERNATIVE_WINDOW_DAYS + nights)
    free = {(r.offering_id, r.stay_date): r.free for r in s.execute(
        select(m.Availability.offering_id, m.Availability.stay_date,
               (m.Availability.units_total - m.Availability.units_booked).label("free"))
        .where(m.Availability.business_id == biz.id, m.Availability.stay_date >= first,
               m.Availability.stay_date < last, m.Availability.offering_id.in_([o.id for o in offerings])))}
    out = []
    shifts = sorted((d for d in range(-ALTERNATIVE_WINDOW_DAYS, ALTERNATIVE_WINDOW_DAYS + 1) if d), key=lambda d: (abs(d), d))
    for shift in shifts:
        start = check_in + timedelta(days=shift)
        end = start + timedelta(days=nights)
        if start < today:
            continue
        best = None
        for o in offerings:
            if any(free.get((o.id, night), 0) < quantity for night in pricing.each_night(start, end)):
                continue
            try:
                _, total = pricing.price_stay(rates.get(o.id, []), start, end, quantity)
            except AppError:
                continue
            if best is None or total < best[1]:
                best = (o, total)
        if best:
            out.append({"check_in": start.isoformat(), "check_out": end.isoformat(), "nights": nights,
                        "offering_id": best[0].slug, "name": best[0].name, "total": money.to_major(best[1])})
        if len(out) == ALTERNATIVE_LIMIT:
            break
    return out


def _search_slots(s, biz, day, party_size, quantity, offering_id, now) -> dict:
    today = stay_rules.today_in_tz(biz.timezone, now)
    if day < today:
        raise AppError("INVALID_DATES", f"The date {day} is in the past. Today at the business is {today}. "
                       "Ask the customer for today or a later date.", {"today": today.isoformat()})
    tz = ZoneInfo(biz.timezone)
    day_start = datetime.combine(day, dtime.min, tz)
    offerings = _offerings(s, biz.id, offering_id)
    rows = s.execute(select(m.Availability).where(
        m.Availability.business_id == biz.id, m.Availability.slot_start >= day_start,
        m.Availability.slot_start < day_start + timedelta(days=1)).order_by(m.Availability.slot_start)).scalars().all()
    by_offering: dict = {}
    for r in rows:
        by_offering.setdefault(r.offering_id, []).append(r)
    rates = _rates(s, [o.id for o in offerings])
    available, unavailable, eligible = [], [], []
    for o in offerings:
        def skip(reason):
            unavailable.append({"offering_id": o.slug, "name": o.name, "reason": reason})
        if party_size > o.capacity * quantity:
            skip("CAPACITY_EXCEEDED")
            continue
        eligible.append(o)
        slots = [r for r in by_offering.get(o.id, []) if r.slot_start > now]
        open_slots = [r for r in slots if r.units_total - r.units_booked >= quantity]
        rate = pricing.nightly_rate(rates.get(o.id, []), day)
        if not slots:
            skip("NOT_PUBLISHED")
        elif not open_slots:
            skip("SOLD_OUT")
        elif rate is None:
            skip("NO_RATE")
        else:
            available.append({
                "offering_id": o.slug, "name": o.name, "capacity": o.capacity, "duration_minutes": o.duration_minutes,
                "price": money.to_major(rate), "total": money.to_major(rate * quantity),
                "slots": [{"slot_start": _local_iso(r.slot_start, biz.timezone),
                           "slot_end": _local_iso(r.slot_end, biz.timezone),
                           "units_available": r.units_total - r.units_booked} for r in open_slots]})
    alternatives = [] if available else _slot_alternatives(s, biz, eligible, day_start, quantity, now)
    if available:
        message = ("Tell the customer the service, the date and time and the total price, and ask them to confirm "
                   "before calling create_booking with the chosen slot_start.")
    elif alternatives:
        message = ("Nothing is available on this date. The next dates with free times are listed in alternatives: "
                   "offer them to the customer.")
    else:
        message = "Nothing is available on this date. Offer the customer another date."
    return {"date": day.isoformat(), "party_size": party_size, "quantity": quantity, "currency": biz.currency,
            "available": available, "unavailable": unavailable, "alternatives": alternatives,
            "payment_note": PAYMENT_NOTE, "message": message}


def _slot_alternatives(s, biz, offerings, day_start, quantity, now) -> list[dict]:
    """The next dates (within two weeks) on which a fitting service still has a free time."""
    if not offerings:
        return []
    names = {o.id: o for o in offerings}
    rows = s.execute(select(m.Availability.offering_id, m.Availability.slot_start).where(
        m.Availability.business_id == biz.id, m.Availability.offering_id.in_(list(names)),
        m.Availability.slot_start >= max(day_start + timedelta(days=1), now),
        m.Availability.slot_start < day_start + timedelta(days=15),
        m.Availability.units_total - m.Availability.units_booked >= quantity).order_by(m.Availability.slot_start)).all()
    out, seen = [], set()
    for offering_id, slot_start in rows:
        day = slot_start.astimezone(ZoneInfo(biz.timezone)).date()
        if day in seen:
            continue
        seen.add(day)
        out.append({"date": day.isoformat(), "offering_id": names[offering_id].slug, "name": names[offering_id].name,
                    "first_slot_start": _local_iso(slot_start, biz.timezone)})
        if len(out) == ALTERNATIVE_LIMIT:
            break
    return out


def create_booking(business_id, data: dict, *, channel: str, agent_name: str | None = None, now=None,
                   is_simulated: bool = False) -> tuple[dict, bool]:
    """Returns (booking view, idempotent_replay). Raises AppError; on error nothing is written."""
    now = _now(now)
    if data.get("customer_confirmed") is not True:
        raise AppError("CONFIRMATION_REQUIRED",
                       "The booking was not created because customer_confirmed is not true. Tell the customer the "
                       "room type, the dates and the total price, get their explicit confirmation, then call "
                       "create_booking with customer_confirmed set to true.")
    party_size, quantity = int(data["party_size"]), int(data.get("quantity") or 1)
    if not (1 <= party_size <= 50 and 1 <= quantity <= 10):
        raise AppError("VALIDATION_ERROR", "party_size must be 1-50 and quantity 1-10.")
    expected_minor = money.to_minor(float(data["expected_total"]))
    special = (data.get("special_requests") or "").strip()[:500] or None
    customer = data.get("customer") or {}
    with SessionLocal() as s:
        biz = s.get(m.Business, business_id)
    slot = None
    if biz.booking_mode == "time_slot":
        if not data.get("slot_start"):
            raise AppError("VALIDATION_ERROR", "This business takes appointments. Pass slot_start exactly as "
                           "returned by search_availability, instead of check_in and check_out.")
        slot = _as_slot(data["slot_start"], biz.timezone).astimezone(timezone.utc)
        check_in, check_out = slot.isoformat(), ""  # only used to tell requests apart
    else:
        if not data.get("check_in") or not data.get("check_out"):
            raise AppError("VALIDATION_ERROR", "This business takes stays. Pass check_in and check_out "
                           "(YYYY-MM-DD) instead of slot_start.")
        check_in, check_out = _as_date(data["check_in"]), _as_date(data["check_out"])
    name, email, phone = contact.normalize_customer(customer.get("name", ""), customer.get("email"),
                                                    customer.get("phone"), biz.country_code)
    key = booking_fingerprint(business_id=business_id, channel=channel, offering_id=data["offering_id"],
                              check_in=check_in, check_out=check_out, party_size=party_size, quantity=quantity,
                              name=name, email=email, phone=phone)
    if not is_simulated and not rate_limit.consume(f"book-day:{business_id}", DAILY_BOOKING_CAP, 86400):
        raise AppError("TEMPORARILY_UNAVAILABLE", "This business is not accepting more online bookings today. "
                       "Ask the customer to contact the property directly.")
    for attempt in range(3):
        try:
            return _booking_transaction(biz, key, data["offering_id"], check_in, check_out, party_size, quantity,
                                        expected_minor, name, email, phone, special, channel, agent_name, now,
                                        is_simulated, slot)
        except OperationalError:  # deadlock or lock timeout
            time.sleep(random.uniform(0.05, 0.15))
    raise AppError("TEMPORARILY_UNAVAILABLE", "The booking system is busy. Try again in a moment.")


def _booking_transaction(biz, key, offering_slug, check_in, check_out, party_size, quantity, expected_minor,
                         name, email, phone, special, channel, agent_name, now, is_simulated, slot=None):
    new_id = uuid.uuid4()
    with SessionLocal() as s:
        try:
            s.execute(text("SET LOCAL lock_timeout = '3s'"))
            # 1. idempotency gate (BR-08): own the key, or replay the booking it points at
            gate = pg_insert(m.IdempotencyKey).values(
                business_id=biz.id, key=key, booking_id=new_id, created_at=now,
                expires_at=now + timedelta(seconds=IDEMPOTENCY_WINDOW_SECONDS))
            gate = gate.on_conflict_do_update(
                index_elements=["business_id", "key"],
                set_={"booking_id": gate.excluded.booking_id, "expires_at": gate.excluded.expires_at,
                      "created_at": gate.excluded.created_at},
                where=m.IdempotencyKey.expires_at <= now).returning(m.IdempotencyKey.booking_id)
            if s.execute(gate).first() is None:
                existing = s.scalar(select(m.Booking).join(
                    m.IdempotencyKey, m.IdempotencyKey.booking_id == m.Booking.id).where(
                    m.IdempotencyKey.business_id == biz.id, m.IdempotencyKey.key == key))
                view = booking_view(s, existing)
                s.commit()
                return view, True
            # 2. date, offering and capacity rules
            if slot is None:
                nights = stay_rules.validate_stay(check_in, check_out, biz.max_stay_nights, biz.timezone, now)
            elif slot <= now:
                raise AppError("INVALID_DATES", "That time has already passed. Call search_availability again and "
                               "offer the customer a later time.", {"reason": "SLOT_IN_PAST"})
            offering = s.scalar(select(m.Offering).where(
                m.Offering.business_id == biz.id, m.Offering.slug == offering_slug, m.Offering.is_active))
            if offering is None:
                raise AppError("OFFERING_NOT_FOUND",
                               "Unknown offering_id. Call get_business_information for valid values.")
            stay_rules.check_capacity(party_size, offering.capacity, quantity)
            # 3. lock the inventory rows in order and re-check availability (BR-06, BR-07)
            inventory = select(m.Availability).where(m.Availability.offering_id == offering.id)
            if slot is None:
                inventory = inventory.where(m.Availability.stay_date >= check_in, m.Availability.stay_date < check_out
                                            ).order_by(m.Availability.stay_date)
            else:
                inventory = inventory.where(m.Availability.slot_start == slot)
            rows = s.execute(inventory.with_for_update()).scalars().all()
            rate_rows = s.scalars(select(m.Rate).where(m.Rate.offering_id == offering.id)).all()
            if slot is None:
                short = [r.stay_date.isoformat() for r in rows if r.units_total - r.units_booked < quantity]
                if len(rows) != nights or short:
                    raise AppError("NO_AVAILABILITY",
                                   f"The {offering.name} is no longer available for {check_in} to {check_out}. "
                                   "Call search_availability again and offer the customer what is available now.",
                                   {"reason": "SOLD_OUT" if short else "NOT_PUBLISHED", "unavailable_dates": short})
                # 4. re-price and compare with what the customer agreed to (BR-06)
                breakdown, total = pricing.price_stay(rate_rows, check_in, check_out, quantity)
            else:
                local_day = slot.astimezone(ZoneInfo(biz.timezone)).date()
                rate = pricing.nightly_rate(rate_rows, local_day)
                if not rows or rows[0].units_total - rows[0].units_booked < quantity or rate is None:
                    raise AppError("NO_AVAILABILITY",
                                   f"{offering.name} is not available at {_local_iso(slot, biz.timezone)}. "
                                   "Call search_availability again and offer the customer a time that is free now.",
                                   {"reason": "SOLD_OUT" if rows and rate is not None else "NOT_PUBLISHED"})
                breakdown, total = [{"date": local_day.isoformat(), "amount_minor": rate}], rate * quantity
            if total != expected_minor:
                raise AppError("PRICE_CHANGED",
                               f"The price changed since your search. The total is now "
                               f"{money.format_money(total, biz.currency)}. Tell the customer the new total and "
                               "ask them to confirm before trying again.",
                               {"current_total": money.to_major(total), "currency": biz.currency})
            # 5. write inventory, guest and booking
            s.execute(update(m.Availability).where(m.Availability.id.in_([r.id for r in rows]))
                      .values(units_booked=m.Availability.units_booked + quantity))
            guest = m.Guest(business_id=biz.id, full_name=name, email=email, phone=phone)
            s.add(guest)
            s.flush()
            booking = None
            for _ in range(5):
                booking = m.Booking(
                    id=new_id, business_id=biz.id, offering_id=offering.id, guest_id=guest.id,
                    confirmation_code=codes.generate(biz.confirmation_prefix), channel=channel,
                    agent_name=agent_name if channel == "ai_agent" else None, is_simulated=is_simulated,
                    booking_mode="date_range" if slot is None else "time_slot",
                    check_in=check_in if slot is None else None, check_out=check_out if slot is None else None,
                    slot_start=slot, slot_end=rows[0].slot_end if slot is not None else None, party_size=party_size,
                    quantity=quantity, currency=biz.currency, total_amount_minor=total, price_breakdown=breakdown,
                    special_requests=special, created_at=now)
                try:
                    with s.begin_nested():
                        s.add(booking)
                        s.flush()
                    break
                except IntegrityError:  # confirmation code collision: try another code
                    booking = None
            if booking is None:
                raise AppError("INTERNAL_ERROR", "Could not generate a confirmation code.")
            s.refresh(booking)
            view = booking_view(s, booking)
            s.commit()
            return view, False
        except Exception:
            s.rollback()
            raise


def _contact_matches(guest: m.Guest, supplied: str, country_code: str) -> bool:
    supplied = (supplied or "").strip()
    try:
        if "@" in supplied:
            candidate, stored = contact.normalize_email(supplied), guest.email
        else:
            candidate, stored = contact.normalize_phone(supplied, country_code), guest.phone
    except AppError:
        candidate, stored = None, None
    return hmac.compare_digest((candidate or "\x00").encode(), (stored or "\x01").encode())


def get_booking(business_id, confirmation_code: str, contact_value: str, *, mask: bool = True) -> dict:
    """BR-18: the code and a matching contact are both required; failures are indistinguishable."""
    normalized = codes.normalize(confirmation_code or "")
    lock_key = f"lookup-fail:{business_id}:{normalized[:20]}"
    if rate_limit.current_count(lock_key, 900) >= 5:
        raise AppError("RATE_LIMITED", "Too many failed attempts for this booking. Try again later.",
                       {"retry_after_seconds": 900})
    with SessionLocal() as s:
        biz = s.get(m.Business, business_id)
        b = s.scalar(select(m.Booking).where(
            m.Booking.business_id == business_id,
            func.replace(m.Booking.confirmation_code, "-", "") == normalized))
        ok = _contact_matches(b.guest, contact_value, biz.country_code) if b else (
            hmac.compare_digest(b"\x00", b"\x01"))
        view = booking_view(s, b, mask=mask) if b and ok else None
    if view is None:  # counted after the session is closed: never hold two pooled connections
        rate_limit.consume(lock_key, 5, 900)
        raise AppError(NOT_FOUND.code, NOT_FOUND.message)
    return view


def cancel_booking(business_id, confirmation_code: str, contact_value: str, customer_confirmed: bool, now=None) -> dict:
    """UC-09 (Could): cancel inside the free-cancellation window and release inventory."""
    if customer_confirmed is not True:
        raise AppError("CONFIRMATION_REQUIRED", "Confirm with the customer that they want to cancel, then call "
                       "cancel_booking with customer_confirmed set to true.")
    code = get_booking(business_id, confirmation_code, contact_value)["confirmation_code"]
    return _cancel(business_id, m.Booking.confirmation_code == code, _now(now), enforce_deadline=True)


def cancel_booking_as_owner(business_id, booking_id, now=None) -> dict:
    """The owner may release any booking of their business, whatever the policy says."""
    return _cancel(business_id, m.Booking.id == booking_id, _now(now), enforce_deadline=False, mask=False)


def _cancel(business_id, condition, now, *, enforce_deadline: bool, mask: bool = True) -> dict:
    with SessionLocal() as s:
        b = s.scalar(select(m.Booking).where(m.Booking.business_id == business_id, condition).with_for_update())
        if b is None:
            raise AppError("NOT_FOUND", "Booking not found.")
        if b.status == "cancelled":
            return booking_view(s, b, mask=mask)
        hours = _policy(s, business_id, "cancellation", "free_cancellation_hours")
        hours = 48 if hours is None else hours
        check_in_time = _policy(s, business_id, "check_in", "time") or "15:00"
        if b.booking_mode == "time_slot":
            deadline = b.slot_start - timedelta(hours=hours)
        else:
            deadline = s.execute(text(
                "SELECT ((:d ::date + :t ::time) AT TIME ZONE :tz) - make_interval(hours => :h)"),
                {"d": b.check_in, "t": check_in_time, "tz": s.get(m.Business, business_id).timezone, "h": hours}).scalar()
        if enforce_deadline and now > deadline:
            raise AppError("CANCELLATION_NOT_ALLOWED",
                           "This booking can no longer be cancelled free of charge. Ask the customer to contact "
                           "the property directly.", {"deadline": deadline.isoformat()})
        inventory = select(m.Availability).where(m.Availability.offering_id == b.offering_id)
        if b.booking_mode == "time_slot":
            inventory = inventory.where(m.Availability.slot_start == b.slot_start)
        else:
            inventory = inventory.where(m.Availability.stay_date >= b.check_in, m.Availability.stay_date < b.check_out
                                        ).order_by(m.Availability.stay_date)
        rows = s.execute(inventory.with_for_update()).scalars().all()
        for r in rows:
            r.units_booked -= b.quantity
        b.status, b.cancelled_at = "cancelled", now
        s.execute(text("DELETE FROM idempotency_keys WHERE booking_id = :b"), {"b": b.id})
        view = booking_view(s, b, mask=mask)
        s.commit()
        return view
