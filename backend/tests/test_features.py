"""Should/Could features of L1SPEC: nearest alternatives, website booking page, time-slot vertical,
adding a website, Arabic agent-ready content (TDD.md TC-43 to TC-52)."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import select, text

from app import models as m
from app.db import SessionLocal
from app.errors import AppError
from app.services import analytics, booking, content, seed
from app.services.snapshot import build_snapshot
from tests.conftest import CHECK_IN, CHECK_OUT, NOW, booking_input, make_business
from tests.test_api_mcp import MCP_HEADERS, call, login

DUBAI = ZoneInfo("Asia/Dubai")
DAY = date(2027, 1, 15)
NINE = datetime(2027, 1, 15, 9, 0, tzinfo=DUBAI)


def make_clinic(units=1, rate=35000, hours=(9, 10, 11)):
    """A time_slot business with one 60-minute service and slots on DAY."""
    biz_id, slug, off_id, account_id = make_business(vertical="clinic", mode="time_slot", days=0, capacity=1)
    with SessionLocal() as s:
        off = s.get(m.Offering, off_id)
        off.slug, off.name, off.duration_minutes, off.attributes = "check-up", "Check-up and cleaning", 60, {}
        s.execute(text("UPDATE rates SET amount_minor = :r WHERE offering_id = :o"), {"r": rate, "o": off_id})
        for h in hours:
            start = datetime(DAY.year, DAY.month, DAY.day, h, 0, tzinfo=DUBAI)
            s.add(m.Availability(business_id=biz_id, offering_id=off_id, slot_start=start,
                                 slot_end=start + timedelta(hours=1), units_total=units))
        s.commit()
    return biz_id, slug, off_id, account_id


def slot_input(**over):
    data = dict(offering_id="check-up", slot_start="2027-01-15T09:00", party_size=1, expected_total=350,
                customer={"name": "Sara Ahmed", "email": "sara.ahmed@example.com"}, customer_confirmed=True)
    data.update(over)
    return data


def slot_units(off_id):
    with SessionLocal() as s:
        return dict(s.execute(select(m.Availability.slot_start, m.Availability.units_booked).where(
            m.Availability.offering_id == off_id)).all())


# ---- TC-43: nearest alternatives ----
def test_tc43_sold_out_search_offers_the_nearest_bookable_dates():
    biz_id, _, _, _ = make_business(units=1)
    assert booking.search_availability(biz_id, CHECK_IN, CHECK_OUT, 4, now=NOW)["alternatives"] == []
    booking.create_booking(biz_id, booking_input(), channel="website", now=NOW)
    found = booking.search_availability(biz_id, CHECK_IN, CHECK_OUT, 4, now=NOW)
    assert found["available"] == [] and found["unavailable"][0]["reason"] == "SOLD_OUT"
    assert [(a["check_in"], a["check_out"]) for a in found["alternatives"]] == [
        ("2027-01-12", "2027-01-15"), ("2027-01-18", "2027-01-21"), ("2027-01-11", "2027-01-14")]
    first = found["alternatives"][0]
    assert first["offering_id"] == "family-room" and first["total"] == 2550 and "alternatives" in found["message"]
    view, _ = booking.create_booking(biz_id, booking_input(check_in=first["check_in"], check_out=first["check_out"],
                                                           expected_total=first["total"]), channel="website", now=NOW)
    assert view["status"] == "confirmed"


def test_tc43_alternatives_never_start_in_the_past_or_exceed_capacity():
    biz_id, _, _, _ = make_business(units=1)
    today, tomorrow = NOW.date(), NOW.date() + timedelta(days=1)
    booking.create_booking(biz_id, booking_input(check_in=today, check_out=tomorrow, expected_total=850),
                           channel="website", now=NOW)
    found = booking.search_availability(biz_id, today, tomorrow, 2, now=NOW)
    assert found["alternatives"] and all(a["check_in"] > today.isoformat() for a in found["alternatives"])
    assert booking.search_availability(biz_id, today, tomorrow, 9, now=NOW)["alternatives"] == []


# ---- TC-44: website booking page ----
def test_tc44_website_has_a_booking_page_linked_from_the_home_page(client, business):
    _, slug, _, _ = business
    assert f'href="/sites/{slug}/book"' in client.get(f"/sites/{slug}").text
    page = client.get(f"/sites/{slug}/book")
    assert page.status_code == 200 and "Test Hotel" in page.text and "Check availability" in page.text
    assert client.get("/sites/no-such-business/book").status_code == 404
    snap = client.get(f"/api/public/businesses/{slug}").json()
    assert snap["booking"]["website_booking_url"].endswith(f"/sites/{slug}/book")


def test_tc44_public_search_returns_alternatives_and_books_as_website(client):
    biz_id, slug, _, _ = make_business(units=1)
    stay = {"check_in": "2027-01-15", "check_out": "2027-01-18", "party_size": 2}
    body = {**stay, "offering_id": "family-room", "expected_total": 2550, "customer_confirmed": True,
            "customer": {"name": "Web Guest", "phone": "+971 50 555 0101"}}
    assert client.post(f"/api/public/businesses/{slug}/bookings", json=body).status_code == 201
    found = client.post(f"/api/public/businesses/{slug}/availability/search", json=stay).json()
    assert found["available"] == [] and len(found["alternatives"]) == 3


# ---- TC-45 to TC-47: time-slot vertical ----
def test_tc45_slot_search_lists_free_slots_with_price():
    biz_id, _, _, _ = make_clinic()
    found = booking.search_availability(biz_id, party_size=1, date=DAY, now=NOW)
    assert found["date"] == "2027-01-15" and "check_in" not in found
    service = found["available"][0]
    assert (service["offering_id"], service["total"], service["duration_minutes"]) == ("check-up", 350, 60)
    assert [s["slot_start"] for s in service["slots"]] == [
        "2027-01-15T09:00+04:00", "2027-01-15T10:00+04:00", "2027-01-15T11:00+04:00"]
    empty = booking.search_availability(biz_id, party_size=1, date=DAY - timedelta(days=1), now=NOW)
    assert empty["available"] == [] and empty["unavailable"][0]["reason"] == "NOT_PUBLISHED"
    assert empty["alternatives"][0]["date"] == "2027-01-15"
    with pytest.raises(AppError) as past:
        booking.search_availability(biz_id, party_size=1, date=NOW.date() - timedelta(days=1), now=NOW)
    assert past.value.code == "INVALID_DATES"


def test_tc46_slot_booking_takes_one_slot_and_is_idempotent():
    biz_id, _, off_id, _ = make_clinic()
    view, replay = booking.create_booking(biz_id, slot_input(), channel="ai_agent", agent_name="Claude", now=NOW)
    assert replay is False and view["status"] == "confirmed" and view["total"] == 350
    assert view["slot_start"] == "2027-01-15T09:00+04:00" and view["slot_end"] == "2027-01-15T10:00+04:00"
    assert "check_in" not in view and view["confirmation_code"].startswith("TST-")
    assert slot_units(off_id) == {NINE: 1, NINE + timedelta(hours=1): 0, NINE + timedelta(hours=2): 0}
    again, replay = booking.create_booking(biz_id, slot_input(slot_start="2027-01-15T05:00:00Z"),
                                           channel="ai_agent", agent_name="Claude", now=NOW)
    assert replay is True and again["confirmation_code"] == view["confirmation_code"]
    with pytest.raises(AppError) as taken:
        booking.create_booking(biz_id, slot_input(customer={"name": "Omar Farouk", "email": "omar@example.com"}),
                               channel="website", now=NOW)
    assert taken.value.code == "NO_AVAILABILITY"
    assert booking.get_booking(biz_id, view["confirmation_code"], "sara.ahmed@example.com")["slot_start"] == view["slot_start"]
    with SessionLocal() as s:
        row = analytics.bookings_list(s, s.get(m.Business, biz_id))[0]
        assert row["slot_start"] == view["slot_start"] and row["check_in"] is None
        booking_id = s.scalar(select(m.Booking.id).where(m.Booking.business_id == biz_id))
    assert booking.cancel_booking_as_owner(biz_id, booking_id, now=NOW)["status"] == "cancelled"
    assert set(slot_units(off_id).values()) == {0}


@pytest.mark.parametrize("change, code", [
    ({"slot_start": "2027-01-15T14:00"}, "NO_AVAILABILITY"),      # no such slot
    ({"slot_start": "2026-12-01T09:00"}, "INVALID_DATES"),        # in the past
    ({"slot_start": None}, "VALIDATION_ERROR"),                   # appointment business needs slot_start
    ({"slot_start": "tomorrow"}, "VALIDATION_ERROR"),
    ({"expected_total": 300}, "PRICE_CHANGED"),
    ({"party_size": 2}, "CAPACITY_EXCEEDED"),
    ({"customer_confirmed": False}, "CONFIRMATION_REQUIRED"),
])
def test_tc46_slot_booking_rules(change, code):
    biz_id, _, off_id, _ = make_clinic()
    with pytest.raises(AppError) as err:
        booking.create_booking(biz_id, slot_input(**change), channel="website", now=NOW)
    assert err.value.code == code and set(slot_units(off_id).values()) == {0}


def test_tc46_booking_mode_decides_which_fields_are_required(business):
    biz_id, _, _, _ = business
    with pytest.raises(AppError) as err:
        booking.create_booking(biz_id, slot_input(offering_id="family-room"), channel="website", now=NOW)
    assert err.value.code == "VALIDATION_ERROR" and "check_in" in err.value.message
    with pytest.raises(AppError) as err:
        booking.search_availability(biz_id, party_size=2, date=DAY, now=NOW)
    assert err.value.code == "VALIDATION_ERROR"


def test_tc47_concurrent_bookings_of_one_slot_never_oversell():
    biz_id, _, off_id, _ = make_clinic(hours=(9,))

    def attempt(i):
        try:
            booking.create_booking(biz_id, slot_input(customer={"name": f"Guest {i}", "email": f"g{i}@example.com"}),
                                   channel="website", now=NOW)
            return "ok"
        except AppError as e:
            return e.code
    with ThreadPoolExecutor(max_workers=20) as pool:
        results = list(pool.map(attempt, range(20)))
    assert results.count("ok") == 1 and set(results) == {"ok", "NO_AVAILABILITY"}
    assert slot_units(off_id) == {NINE: 1}


def test_tc48_appointment_business_through_mcp_and_public_files(client):
    biz_id, slug, _, _ = make_clinic()
    _, info = call(client, slug, "get_business_information", {})
    assert info["booking"]["mode"] == "time_slot" and info["offerings"][0]["price_text"] == "AED 350 per appointment"
    assert info["offerings"][0]["duration_minutes"] == 60
    _, found = call(client, slug, "search_availability", {"date": "2027-01-15", "party_size": 1})
    slot = found["available"][0]["slots"][0]["slot_start"]
    result, booked = call(client, slug, "create_booking", {
        "offering_id": "check-up", "slot_start": slot, "party_size": 1, "expected_total": 350,
        "customer": {"name": "Sara Ahmed", "email": "sara.ahmed@example.com"}, "customer_confirmed": True})
    assert booked["booking"]["slot_start"] == slot and booked["booking"]["confirmation_code"] in result["content"][0]["text"]
    _, err = call(client, slug, "search_availability", {"check_in": "2027-01-15", "check_out": "2027-01-18", "party_size": 1})
    assert err["code"] == "VALIDATION_ERROR" and "date" in err["message"]
    md = client.get(f"/sites/{slug}/index.md").text
    assert "## Services and rates" in md and "Duration: 60 minutes" in md
    with SessionLocal() as s:
        snap = build_snapshot(s, s.get(m.Business, biz_id))
    ld = content.render_json_ld(snap, {"business": "Dentist", "offering": "Service"})
    assert "containsPlace" not in ld and ld["makesOffer"][0]["itemOffered"]["@type"] == "Service"
    assert ld["makesOffer"][0]["priceSpecification"]["price"] == 350
    assert all(f["text"] in md for f in snap["facts"])
    page = client.get(f"/sites/{slug}").text
    assert "Services and rates" in page and "Rooms and rates" not in page
    assert client.get(f"/sites/{slug}/book").status_code == 200


def test_tc48_tool_schemas_serve_both_booking_modes(client, business):
    _, slug, _, _ = business
    r = client.post(f"/mcp/{slug}", headers=MCP_HEADERS, json={"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}})
    tools = {t["name"]: t["inputSchema"] for t in r.json()["result"]["tools"]}
    assert {"check_in", "check_out", "date"} <= set(tools["search_availability"]["properties"])
    assert {"check_in", "check_out", "slot_start"} <= set(tools["create_booking"]["properties"])
    _, err = call(client, slug, "search_availability", {"party_size": 2})
    assert err["code"] == "VALIDATION_ERROR" and "check_in" in err["message"]


def test_tc49_seed_adds_a_bookable_clinic_without_changing_hotel_figures():
    seed.seed_demo(NOW)
    with SessionLocal() as s:
        clinic = s.scalar(select(m.Business).where(m.Business.slug == seed.CLINIC_SLUG))
        hotel = s.scalar(select(m.Business).where(m.Business.slug == seed.SLUG))
        assert (clinic.vertical, clinic.booking_mode, clinic.is_demo, clinic.account_id) == (
            "clinic", "time_slot", False, hotel.account_id)
        assert analytics.summary(s, hotel, "all")["bookings"]["total"] == {"count": 77, "revenue": 120950}
        assert analytics.summary(s, clinic, "all")["bookings"]["total"]["count"] == 0
        clinic_id = clinic.id
    tomorrow = NOW.astimezone(DUBAI).date() + timedelta(days=1)
    found = booking.search_availability(clinic_id, party_size=1, date=tomorrow, now=NOW)
    assert len(found["available"]) == 3
    first = found["available"][0]
    view, _ = booking.create_booking(clinic_id, {
        "offering_id": first["offering_id"], "slot_start": first["slots"][0]["slot_start"], "party_size": 1,
        "expected_total": first["total"], "customer": {"name": "Sara Ahmed", "email": "sara.ahmed@example.com"},
        "customer_confirmed": True}, channel="ai_agent", agent_name="Claude", now=NOW)
    assert view["confirmation_code"].startswith("MSD-")


# ---- TC-50: add a website ----
NEW_SITE = {"name": "Palm Dental Studio", "vertical": "clinic", "address_line1": "5 Palm Road", "city": "Dubai",
            "country_code": "AE", "timezone": "Asia/Dubai", "currency": "AED", "email": "Hello@Palm-Dental.example"}


def test_tc50_owner_adds_a_website_and_an_offering_and_can_publish(client, business):
    _, _, _, account_id = business
    _, _, _, other_account = make_business()
    assert client.post("/api/websites", json=NEW_SITE).status_code in (401, 403)
    csrf = login(client, account_id)
    assert client.post("/api/websites", json=NEW_SITE).status_code == 403            # no CSRF token
    r = client.post("/api/websites", json=NEW_SITE, headers=csrf)
    assert r.status_code == 201, r.text
    created = r.json()["business"]
    slug = created["slug"]
    assert slug.startswith("palm-dental-studio") and created["booking_mode"] == "time_slot"
    assert created["email"] == "hello@palm-dental.example"
    assert slug in [b["slug"] for b in client.get("/api/me").json()["businesses"]]
    second = client.post("/api/websites", json=NEW_SITE, headers=csrf).json()["business"]["slug"]
    assert second != slug and second.startswith("palm-dental-studio")
    with SessionLocal() as s:
        biz = s.scalar(select(m.Business).where(m.Business.slug == slug))
        assert biz.account_id == account_id and biz.agent_ready_enabled is False and len(biz.confirmation_prefix) == 3
        assert s.get(m.Website, biz.website_id).is_hosted is True
    assert client.get(f"/sites/{slug}").status_code == 200
    # nothing to sell yet, so it cannot be switched on
    assert client.put(f"/api/businesses/{slug}/agent-ready", json={"enabled": True}, headers=csrf).status_code == 409
    r = client.post(f"/api/businesses/{slug}/offerings", headers=csrf, json={
        "name": "Check-up & cleaning", "capacity": 1, "units": 1, "base_rate": 350, "duration_minutes": 60})
    assert r.status_code == 201, r.text
    assert r.json()["offering"]["offering_id"] == "check-up-cleaning" and r.json()["offering"]["base_rate"] == 350
    assert client.put(f"/api/businesses/{slug}/agent-ready", json={"enabled": True}, headers=csrf).status_code == 200
    tomorrow = datetime.now(DUBAI).date() + timedelta(days=1)
    found = client.post(f"/api/public/businesses/{slug}/availability/search",
                        json={"date": tomorrow.isoformat(), "party_size": 1}).json()
    assert len(found["available"][0]["slots"]) == 8                                    # 09:00-17:00, 60 minutes
    calendar = client.get(f"/api/businesses/{slug}/availability").json()["offerings"][0]["days"]
    assert calendar[1] == {"date": tomorrow.isoformat(), "units_total": 8, "units_booked": 0, "units_free": 8, "rate": 350}
    # another account cannot see or change it
    other = login(client, other_account)
    assert client.get(f"/api/businesses/{slug}").status_code == 404
    assert client.post(f"/api/businesses/{slug}/offerings", headers=other, json={
        "name": "X", "capacity": 1, "units": 1, "base_rate": 1}).status_code == 404


def test_tc50_new_hotel_offering_is_bookable_for_sixty_nights(client, business):
    _, _, _, account_id = business
    csrf = login(client, account_id)
    slug = client.post("/api/websites", headers=csrf, json={
        **NEW_SITE, "name": "Creek View Hotel", "vertical": "hotel"}).json()["business"]["slug"]
    r = client.post(f"/api/businesses/{slug}/offerings", headers=csrf,
                    json={"name": "Double Room", "capacity": 2, "units": 4, "base_rate": 500})
    assert r.status_code == 201
    dup = client.post(f"/api/businesses/{slug}/offerings", headers=csrf,
                      json={"name": "Double Room", "capacity": 2, "units": 4, "base_rate": 500})
    assert dup.json()["offering"]["offering_id"] == "double-room-2"
    today = datetime.now(DUBAI).date()
    stay = {"check_in": (today + timedelta(days=57)).isoformat(), "check_out": (today + timedelta(days=60)).isoformat(),
            "party_size": 2, "offering_id": "double-room"}
    found = client.post(f"/api/public/businesses/{slug}/availability/search", json=stay).json()
    assert found["available"][0]["total"] == 1500 and found["available"][0]["units_available"] == 4


@pytest.mark.parametrize("change", [
    {"timezone": "Mars/Olympus"}, {"currency": "EUR"}, {"vertical": "bakery"}, {"country_code": "UAE"},
    {"name": ""}, {"email": None}, {"email": "not-an-email"}, {"slug": "chosen-by-caller"}])
def test_tc50_add_website_validation(client, business, change):
    csrf = login(client, business[3])
    body = {k: v for k, v in {**NEW_SITE, **change}.items() if v is not None}
    assert client.post("/api/websites", json=body, headers=csrf).status_code == 400


# ---- TC-51, TC-52: Arabic agent-ready content ----
def test_tc51_arabic_markdown_translates_text_but_never_numbers_or_identifiers(client):
    seed.seed_demo(NOW)
    with SessionLocal() as s:
        biz = s.scalar(select(m.Business).where(m.Business.slug == seed.SLUG))
        biz.agent_ready_enabled = True
        s.commit()
        en, ar = build_snapshot(s, biz), build_snapshot(s, biz, "ar")
    assert ar["language"] == "ar"
    by_id = {o["offering_id"]: o for o in ar["offerings"]}
    assert set(by_id) == {o["offering_id"] for o in en["offerings"]}
    family = by_id["family-room"]
    assert family["name"] == "غرفة عائلية"
    assert (family["price"]["amount"], family["price"]["formatted"]) == (850, "AED 850")
    assert family["price_text"].startswith("AED 850 ") and "night" not in family["price_text"]
    assert "4" in family["capacity_text"] and "guests" not in family["capacity_text"]
    assert all(p["summary"] != e["summary"] for p, e in zip(ar["policies"], en["policies"]))
    md = client.get(f"/sites/{seed.SLUG}/index.ar.md").text
    for kept in ("AED 850", "AED 1,400", "`family-room`", "15:00", "12:00", "48", "+971 4 555 0142",
                 "reservations@sandstone-hotel.example", "/mcp/sandstone-boutique-hotel", "search_availability"):
        assert kept in md
    for english in ("Check-in is from 15:00.", "Family Room", "Free cancellation", "per night", "Time zone",
                    "Maximum stay", "Breakfast included", "Generated by AgentDesk"):
        assert english not in md
    assert all(f["text"] in md for f in ar["facts"])
    assert client.get(f"/sites/{seed.SLUG}/index.ar.md").headers["content-language"] == "ar"
    result, info = call(client, seed.SLUG, "get_business_information", {"language": "ar"})
    assert info["offerings"][2]["name"] == "غرفة عائلية" and info["labels"]["unit_singular"] != "night"
    # English stays English
    assert "Family Room" in client.get(f"/sites/{seed.SLUG}/index.md").text


def test_tc52_editing_english_text_drops_the_stale_translation(client):
    seed.seed_demo(NOW)
    with SessionLocal() as s:
        biz = s.scalar(select(m.Business).where(m.Business.slug == seed.SLUG))
        biz.agent_ready_enabled = True
        account_id = biz.account_id
        s.commit()
    csrf = login(client, account_id)
    base = f"/api/businesses/{seed.SLUG}"
    before = client.get(f"/sites/{seed.SLUG}/index.ar.md").text
    assert "Check-in is from 14:00." not in before
    r = client.put(f"{base}/policies/check_in", headers=csrf,
                   json={"title": "Check-in", "summary": "Check-in is from 14:00.", "value": {"time": "14:00"}})
    assert r.status_code == 200
    assert client.patch(f"{base}/offerings/family-room", headers=csrf, json={"name": "Family Suite"}).status_code == 200
    assert client.patch(base, headers=csrf, json={"tagline": "A new tagline"}).status_code == 200
    after = client.get(f"/sites/{seed.SLUG}/index.ar.md").text
    assert "Check-in is from 14:00." in after and "15:00" not in after
    assert "Family Suite" in after and "غرفة عائلية" not in after and "A new tagline" in after
    # untouched fields keep their translation; saving the same text again changes nothing
    assert "غرفة ديلوكس كينغ" in after
    client.patch(f"{base}/offerings/deluxe-king", headers=csrf, json={"name": "Deluxe King"})
    assert "غرفة ديلوكس كينغ" in client.get(f"/sites/{seed.SLUG}/index.ar.md").text
