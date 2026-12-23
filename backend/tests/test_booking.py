"""Booking engine against real PostgreSQL (TDD.md TC-10 to TC-19)."""
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError

from app import models as m
from app.db import SessionLocal
from app.errors import AppError
from app.services import booking
from tests.conftest import CHECK_IN, CHECK_OUT, NOW, booking_input, make_business


def create(biz_id, **over):
    return booking.create_booking(biz_id, booking_input(**over), channel="ai_agent", agent_name="Claude", now=NOW)


def booked(off_id):
    with SessionLocal() as s:
        rows = s.execute(select(m.Availability.stay_date, m.Availability.units_booked)
                         .where(m.Availability.offering_id == off_id, m.Availability.units_booked > 0)
                         .order_by(m.Availability.stay_date)).all()
        return {d.isoformat(): n for d, n in rows}


def count_bookings(biz_id):
    with SessionLocal() as s:
        return s.scalar(select(func.count()).select_from(m.Booking).where(m.Booking.business_id == biz_id))


def test_tc10_database_rejects_overbooking(business):
    _, _, off_id, _ = business
    for bad in (4, -1):
        with SessionLocal() as s, pytest.raises(IntegrityError):
            s.execute(text("UPDATE availability SET units_booked = :n WHERE offering_id = :o"), {"n": bad, "o": off_id})
            s.commit()


def test_tc11_create_booking_reduces_inventory_on_exactly_those_nights(business):
    biz_id, _, off_id, _ = business
    view, replay = create(biz_id)
    assert replay is False
    assert view["status"] == "confirmed" and view["total"] == 2550 and view["currency"] == "AED"
    assert view["nights"] == 3 and view["payment"]["method"] == "pay_at_property"
    assert view["confirmation_code"].startswith("TST-")
    assert view["customer"]["email"] == "s***@example.com"
    assert booked(off_id) == {"2027-01-15": 1, "2027-01-16": 1, "2027-01-17": 1}
    with SessionLocal() as s:
        b = s.scalars(select(m.Booking).where(m.Booking.business_id == biz_id)).one()
        assert (b.channel, b.agent_name, b.total_amount_minor) == ("ai_agent", "Claude", 255000)


def test_tc12_price_changed_since_search_refuses_booking(business):
    biz_id, _, off_id, _ = business
    with SessionLocal() as s:
        s.execute(text("UPDATE rates SET amount_minor = 90000 WHERE offering_id = :o"), {"o": off_id})
        s.commit()
    with pytest.raises(AppError) as e:
        create(biz_id)
    assert e.value.code == "PRICE_CHANGED" and e.value.details["current_total"] == 2700
    assert count_bookings(biz_id) == 0 and booked(off_id) == {}


def test_tc13_availability_changed_since_search_refuses_booking():
    biz_id, _, off_id, _ = make_business(units=1)
    create(biz_id)
    with pytest.raises(AppError) as e:
        create(biz_id, customer={"name": "Other Guest", "email": "other@example.com"})
    assert e.value.code == "NO_AVAILABILITY"
    assert count_bookings(biz_id) == 1


def _race(biz_id, n):
    def attempt(i):
        try:
            create(biz_id, customer={"name": f"Guest {i}", "email": f"g{i}-{uuid.uuid4().hex[:6]}@example.com"})
            return "ok"
        except AppError as e:
            return e.code
    with ThreadPoolExecutor(max_workers=n) as pool:
        return list(pool.map(attempt, range(n)))


@pytest.mark.parametrize("units", [1, 3])
def test_tc14_tc15_concurrent_bookings_never_oversell(units):
    for _ in range(5):
        biz_id, _, off_id, _ = make_business(units=units)
        results = _race(biz_id, 20)
        assert results.count("ok") == units
        assert set(results) <= {"ok", "NO_AVAILABILITY"}
        assert set(booked(off_id).values()) == {units}


def test_tc16_identical_request_returns_same_booking(business):
    biz_id, _, off_id, _ = business
    first, r1 = create(biz_id)
    second, r2 = create(biz_id, special_requests="Late arrival")
    assert (r1, r2) == (False, True)
    assert first["confirmation_code"] == second["confirmation_code"]
    assert count_bookings(biz_id) == 1 and set(booked(off_id).values()) == {1}


def test_tc16_identical_requests_in_parallel_create_one_booking(business):
    biz_id, _, off_id, _ = business
    with ThreadPoolExecutor(max_workers=10) as pool:
        codes = list(pool.map(lambda _: create(biz_id)[0]["confirmation_code"], range(10)))
    assert len(set(codes)) == 1
    assert count_bookings(biz_id) == 1 and set(booked(off_id).values()) == {1}


def test_tc17_same_request_after_window_creates_new_booking(business):
    biz_id, _, _, _ = business
    first, _ = create(biz_id)
    later = booking.create_booking(biz_id, booking_input(), channel="ai_agent", agent_name="Claude",
                                   now=NOW + timedelta(seconds=601))
    assert later[1] is False and later[0]["confirmation_code"] != first["confirmation_code"]
    assert count_bookings(biz_id) == 2


def test_tc18_lookup_needs_code_and_matching_contact(business):
    biz_id, _, _, _ = business
    view, _ = create(biz_id)
    code = view["confirmation_code"]
    found = booking.get_booking(biz_id, code.lower().replace("-", " "), "Sara.Ahmed@example.com")
    assert found["confirmation_code"] == code
    errors = []
    for c, contact in ((code, "wrong@example.com"), ("TST-ZZZZZZ", "sara.ahmed@example.com")):
        with pytest.raises(AppError) as e:
            booking.get_booking(biz_id, c, contact)
        errors.append((e.value.code, e.value.message, e.value.details))
    assert errors[0] == errors[1] and errors[0][0] == "BOOKING_NOT_FOUND"


def test_tc05_validation_through_engine(business):
    biz_id, _, _, _ = business
    for over, code in (({"customer_confirmed": False}, "CONFIRMATION_REQUIRED"),
                       ({"party_size": 5}, "CAPACITY_EXCEEDED"),
                       ({"offering_id": "nope"}, "OFFERING_NOT_FOUND"),
                       ({"check_out": CHECK_IN}, "INVALID_DATES"),
                       ({"customer": {"name": "No Contact"}}, "VALIDATION_ERROR")):
        with pytest.raises(AppError) as e:
            create(biz_id, **over)
        assert e.value.code == code
    assert count_bookings(biz_id) == 0


def test_search_availability_reports_available_and_unavailable(business):
    biz_id, _, _, _ = business
    result = booking.search_availability(biz_id, CHECK_IN, CHECK_OUT, 4, now=NOW)
    assert result["nights"] == 3 and result["currency"] == "AED"
    assert result["available"][0]["offering_id"] == "family-room"
    assert result["available"][0]["total"] == 2550 and result["available"][0]["units_available"] == 3
    too_many = booking.search_availability(biz_id, CHECK_IN, CHECK_OUT, 5, now=NOW)
    assert too_many["available"] == [] and too_many["unavailable"][0]["reason"] == "CAPACITY_EXCEEDED"


def test_tc19_inventory_matches_confirmed_bookings():
    biz_id, _, off_id, _ = make_business(units=3)
    create(biz_id)
    create(biz_id, customer={"name": "Second Guest", "email": "second@example.com"}, check_in=CHECK_IN,
           check_out=CHECK_IN + timedelta(days=1), expected_total=850)
    with SessionLocal() as s:
        mismatches = s.execute(text("""
            SELECT a.stay_date FROM availability a
            WHERE a.offering_id = :o AND a.units_booked <> COALESCE((
                SELECT sum(b.quantity) FROM bookings b
                WHERE b.offering_id = a.offering_id AND b.status = 'confirmed'
                  AND b.check_in <= a.stay_date AND a.stay_date < b.check_out), 0)"""), {"o": off_id}).all()
    assert mismatches == []
