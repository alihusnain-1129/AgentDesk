"""Seed, analytics and snapshot (TDD.md TC-20, TC-25, TC-26, TC-27)."""
from sqlalchemy import select, text

from app import models as m
from app.db import SessionLocal
from app.services import analytics, booking, content, seed
from app.services.snapshot import build_snapshot
from tests.conftest import NOW, booking_input, make_business


def _demo(s):
    return s.scalar(select(m.Business).where(m.Business.slug == seed.SLUG))


def test_tc27_seed_gives_golden_aggregates_and_is_repeatable():
    for _ in range(2):
        result = seed.seed_demo(NOW)
        assert result["duration_ms"] < 60_000
        assert result["demo_stay"] == {"offering_id": "family-room", "check_in": "2027-01-15",
                                       "check_out": "2027-01-18", "total": 2550, "currency": "AED"}
        with SessionLocal() as s:
            biz = _demo(s)
            assert biz.agent_ready_enabled is False
            data = analytics.summary(s, biz, "all")
            assert data["bookings"]["total"] == {"count": 77, "revenue": 120950}
            assert data["bookings"]["by_channel"] == {"ai_agent": {"count": 10, "revenue": 19350},
                                                      "website": {"count": 20, "revenue": 31750},
                                                      "ota": {"count": 47, "revenue": 69850}}
            assert data["ai"]["commission_saved"] == 3483
            assert data["agent_activity"]["crawler_visits"] == 316
            assert data["agent_activity"]["tool_calls"] == 70
            sold = s.execute(text(
                "SELECT o.slug, count(*) FROM availability a JOIN offerings o ON o.id = a.offering_id "
                "WHERE a.units_booked = a.units_total AND a.business_id = :b GROUP BY o.slug"), {"b": biz.id}).all()
            assert dict(sold) == {"marina-suite": 3, "family-room": 2}
            biz_id = biz.id
        # the demo stay is bookable, and adds exactly AED 2,550 and AED 459
        view, _ = booking.create_booking(biz_id, booking_input(), channel="ai_agent", agent_name="Claude", now=NOW)
        assert view["total"] == 2550 and view["confirmation_code"].startswith("SBH-")
        with SessionLocal() as s:
            after = analytics.summary(s, _demo(s), "all")
            assert after["ai"]["revenue"] == 21900 and after["ai"]["commission_saved"] == 3942
            assert after["bookings"]["total"]["count"] == 78


def test_tc25_analytics_reconcile_with_rows(business):
    biz_id, _, _, _ = business
    booking.create_booking(biz_id, booking_input(), channel="ai_agent", agent_name="Claude", now=NOW)
    booking.create_booking(biz_id, booking_input(customer={"name": "Web Guest", "email": "w@example.com"}),
                           channel="website", now=NOW)
    with SessionLocal() as s:
        biz = s.get(m.Business, biz_id)
        data = analytics.summary(s, biz, "all")
        rows = analytics.bookings_list(s, biz)
        assert sum(c["count"] for c in data["bookings"]["by_channel"].values()) == data["bookings"]["total"]["count"] == 2
        assert sum(c["revenue"] for c in data["bookings"]["by_channel"].values()) == data["bookings"]["total"]["revenue"] == 5100
        assert data["ai"]["commission_saved"] == sum(r["commission_saved"] for r in rows) == 459
        assert data["bookings"]["by_channel"]["ota"] == {"count": 0, "revenue": 0}


def test_tc26_commission_rate_change_recalculates(business):
    biz_id, _, _, _ = business
    booking.create_booking(biz_id, booking_input(), channel="ai_agent", agent_name="Claude", now=NOW)
    with SessionLocal() as s:
        biz = s.get(m.Business, biz_id)
        assert analytics.summary(s, biz, "all")["ai"]["commission_saved"] == 459
        biz.commission_rate_bps = 2000
        s.commit()
        data = analytics.summary(s, biz, "all")
        assert data["ai"]["commission_saved"] == 510 and data["ai"]["revenue"] == 2550


def test_tc20_price_change_reaches_every_rendering(business):
    biz_id, _, off_id, _ = business
    with SessionLocal() as s:
        biz = s.get(m.Business, biz_id)
        before = build_snapshot(s, biz)
        assert "AED 850" in content.render_markdown(before)
        s.execute(text("UPDATE rates SET amount_minor = 90000 WHERE offering_id = :o"), {"o": off_id})
        s.commit()
        after = build_snapshot(s, biz)
        md = content.render_markdown(after)
        jsonld = content.render_json_ld(after, {"business": "Hotel", "offering": ["HotelRoom", "Product"]})
        assert "AED 900" in md and "AED 850" not in md
        assert jsonld["containsPlace"][0]["offers"]["priceSpecification"]["price"] == 900
        assert after["offerings"][0]["price"]["formatted"] == "AED 900"
        assert after["content_version"] != before["content_version"]
        assert all(f["text"] in md for f in after["facts"])  # TC-21, markdown half
