"""Deterministic demo seed and reset (UC-13, L1SPEC 17). No randomness: same day, same data."""
import time
from datetime import date, datetime, time as dtime, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import text

from app import models as m
from app.config import get_settings
from app.db import SessionLocal
from app.domain import codes
from app.services import catalog
from app.services.auth import hash_password

SEED_VERSION = "1.1.0"
SLUG = "sandstone-boutique-hotel"
TZ = "Asia/Dubai"
OFFERINGS = [  # slug, name, capacity, units, rate (minor), description, attributes
    ("deluxe-king", "Deluxe King", 2, 6, 65000,
     "A quiet room with one king bed, suited to couples and solo travellers.", {"bed": "1 king bed", "size_sqm": 28}),
    ("twin-room", "Twin Room", 2, 5, 60000,
     "Two single beds, suited to friends or colleagues travelling together.", {"bed": "2 single beds", "size_sqm": 26}),
    ("family-room", "Family Room", 4, 3, 85000,
     "One king bed and two single beds for up to four guests, with breakfast included.",
     {"bed": "1 king bed and 2 single beds", "size_sqm": 38, "inclusions": ["Breakfast included"]}),
    ("marina-suite", "Marina Suite", 3, 2, 140000,
     "A suite with a separate living area and a marina view for up to three guests, with breakfast included.",
     {"bed": "1 king bed and 1 sofa bed", "size_sqm": 52, "view": "Marina view", "inclusions": ["Breakfast included"]}),
]
POLICIES = [
    ("check_in", "Check-in", "Check-in is from 15:00.", {"time": "15:00"}),
    ("check_out", "Check-out", "Check-out is by 12:00.", {"time": "12:00"}),
    ("cancellation", "Cancellation", "Free cancellation up to 48 hours before check-in.", {"free_cancellation_hours": 48}),
    ("payment", "Payment", "Pay at the property. No prepayment is required.", {"method": "pay_at_property"}),
    ("parking", "Parking", "Free parking for hotel guests.", {"free": True}),
    ("children", "Children", "Children of all ages are welcome.", {"welcome": True}),
]
# Arabic agent-ready content (BR-21). Numbers, prices and times keep their digits. Needs a native review.
BUSINESS_AR = {
    "name": "فندق ساندستون بوتيك", "tagline": "إقامة بوتيكية على واجهة مرسى دبي البحرية",
    "description": "فندق ساندستون بوتيك فندق بوتيكي يضم 16 غرفة في مرسى دبي، على مسافة قصيرة سيرًا من ممشى المرسى "
                   "والشاطئ. تتوفر في كل غرفة خدمة الواي فاي المجانية وتكييف الهواء، ومواقف السيارات مجانية للضيوف.",
    "amenities": ["واي فاي مجاني", "مواقف سيارات مجانية", "تكييف هواء", "مكتب استقبال على مدار 24 ساعة"],
}
OFFERINGS_AR = {
    "deluxe-king": {"name": "غرفة ديلوكس كينغ", "bed": "سرير كينغ واحد",
                    "description": "غرفة هادئة بسرير كينغ واحد، مناسبة للأزواج والمسافرين المنفردين."},
    "twin-room": {"name": "غرفة توأم", "bed": "سريران مفردان",
                  "description": "سريران مفردان، مناسبة للأصدقاء أو الزملاء المسافرين معًا."},
    "family-room": {"name": "غرفة عائلية", "bed": "سرير كينغ واحد وسريران مفردان", "inclusions": ["وجبة الإفطار"],
                    "description": "سرير كينغ واحد وسريران مفردان لما يصل إلى 4 ضيوف، مع وجبة الإفطار."},
    "marina-suite": {"name": "جناح المرسى", "bed": "سرير كينغ واحد وسرير أريكة واحد", "view": "إطلالة على المرسى",
                     "inclusions": ["وجبة الإفطار"],
                     "description": "جناح بمنطقة جلوس منفصلة وإطلالة على المرسى لما يصل إلى 3 ضيوف، مع وجبة الإفطار."},
}
POLICIES_AR = {
    "check_in": {"title": "تسجيل الوصول", "summary": "تسجيل الوصول من الساعة 15:00."},
    "check_out": {"title": "تسجيل المغادرة", "summary": "تسجيل المغادرة حتى الساعة 12:00."},
    "cancellation": {"title": "الإلغاء", "summary": "إلغاء مجاني حتى 48 ساعة قبل تسجيل الوصول."},
    "payment": {"title": "الدفع", "summary": "الدفع في الفندق. لا يلزم دفع مسبق."},
    "parking": {"title": "مواقف السيارات", "summary": "مواقف سيارات مجانية لضيوف الفندق."},
    "children": {"title": "الأطفال", "summary": "نرحب بالأطفال من جميع الأعمار."},
}
# Second vertical (UC-14): an appointment business in the same account. No simulated history.
CLINIC_SLUG = "marina-smile-dental-clinic"
CLINIC = {"name": "Marina Smile Dental Clinic", "vertical": "clinic", "tagline": "Gentle dental care in Dubai Marina",
          "description": "Marina Smile Dental Clinic is a small dental practice in Dubai Marina offering check-ups, "
                         "cleaning and whitening by appointment.",
          "address_line1": "27 Harbour Street", "city": "Dubai Marina", "region": "Dubai", "country_code": "AE",
          "timezone": TZ, "currency": "AED", "email": "hello@marina-smile.example", "phone": "+97145550177"}
CLINIC_SERVICES = [  # name, minutes, rate (major units), description
    ("Check-up and cleaning", 60, 350, "A dental examination followed by a professional clean."),
    ("Teeth whitening", 60, 900, "An in-clinic whitening session."),
    ("Consultation", 30, 150, "A first visit to discuss a concern or a treatment plan."),
]
OFFERING_PATTERN = [0, 1, 0, 2, 1, 0, 3, 1]
AI_DAYS = {1, 2, 3, 4, 5, 7, 9, 12, 16, 21}
AI_AGENTS = ["Claude", "ChatGPT", "Claude"]
GUEST_NAMES = ["Amira Haddad", "Daniel Brooks", "Layla Mansour", "Omar Farouk", "Sofia Marin", "James Whitaker",
               "Noor Al-Sayed", "Priya Nair", "Lucas Meyer", "Hana Kobayashi", "Yusuf Demir", "Elena Rossi",
               "Khalid Rahman", "Maya Thompson", "Rashid Qureshi", "Chloe Bennett", "Samir Khoury",
               "Ingrid Larsen", "Mateo Alvarez", "Zainab Hussein"]
FUTURE = [  # offering index, start offset, nights, quantity, channel, created k days ago, sold-out block
    (3, 3, 3, 1, "ota", 6, False), (3, 3, 3, 1, "website", 4, False),
    (2, 8, 2, 1, "ota", 9, True), (2, 8, 2, 1, "ota", 5, True), (2, 8, 2, 1, "website", 2, True),
    (0, 1, 2, 1, "website", 3, False), (0, 2, 3, 1, "ota", 7, False), (1, 1, 1, 1, "ota", 1, False),
    (1, 6, 4, 1, "website", 8, False), (0, 15, 2, 2, "ota", 10, False), (3, 20, 2, 1, "website", 1, False),
    (2, 30, 3, 1, "ota", 12, False),
]
CRAWLERS = [("GPTBot", lambda k: 3 + k % 4), ("ClaudeBot", lambda k: 2 + k % 3),
            ("PerplexityBot", lambda k: 1 + k % 2), ("OAI-SearchBot", lambda k: k % 3),
            ("CCBot", lambda k: 2 if k % 5 == 0 else 0), ("Amazonbot", lambda k: 1 if k % 7 == 0 else 0)]
DEMO_FIXED = (date(2027, 1, 15), date(2027, 1, 18))
TABLES = ("audit_results, audits, agent_events, idempotency_keys, bookings, guests, availability, rates, "
          "offerings, business_policies, businesses, websites, account_members, accounts, rate_limit_counters")


def demo_stay(seed_date: date) -> tuple[date, date]:
    ci, co = DEMO_FIXED
    if seed_date <= ci and co - timedelta(days=1) <= seed_date + timedelta(days=59):
        return ci, co
    ci = seed_date + timedelta(days=14)
    while ci.weekday() != 4:  # first Friday on or after seed_date + 14
        ci += timedelta(days=1)
    return ci, ci + timedelta(days=3)


def demo_prompt(stay: tuple[date, date]) -> str:
    ci, co = stay
    return (f"Book a family room at Sandstone Boutique Hotel near Dubai Marina for {ci:%B} {ci.day}–{co.day} "
            "for 2 adults and 2 kids.")


def _local(day: date, minutes: int) -> datetime:
    return datetime.combine(day, dtime(0, 0), ZoneInfo(TZ)) + timedelta(minutes=minutes)


def seed_demo(now: datetime | None = None) -> dict:
    """Wipe business data and restore the demo state in one transaction."""
    settings = get_settings()
    if not settings.demo_mode:
        raise RuntimeError("Demo reset is disabled (DEMO_MODE is not true).")
    started = time.monotonic()
    now = now or datetime.now(timezone.utc)
    D = now.astimezone(ZoneInfo(TZ)).date()
    stay = demo_stay(D)
    protected = {stay[0] + timedelta(days=i) for i in range((stay[1] - stay[0]).days)}
    with SessionLocal() as s:
        s.execute(text(f"TRUNCATE {TABLES} RESTART IDENTITY CASCADE"))
        for email, name, password, admin in (
                ("owner@sandstone-hotel.example", "Hotel Owner", settings.seed_owner_password, False),
                ("admin@agentdesk.example", "AgentDesk Admin", settings.seed_admin_password, True)):
            user = s.query(m.User).filter_by(email=email).one_or_none() or m.User(email=email, name=name, password_hash="")
            user.password_hash, user.is_admin = hash_password(password), admin
            s.add(user)
        s.flush()
        owner = s.query(m.User).filter_by(email="owner@sandstone-hotel.example").one()
        account = m.Account(name="Sandstone Hospitality", type="business")
        s.add(account)
        s.flush()
        s.add(m.AccountMember(account_id=account.id, user_id=owner.id, role="owner"))
        site = m.Website(account_id=account.id, name="Sandstone Boutique Hotel website", is_hosted=True)
        s.add(site)
        s.flush()
        biz = m.Business(
            account_id=account.id, website_id=site.id, slug=SLUG, name="Sandstone Boutique Hotel",
            vertical="hotel", booking_mode="date_range", tagline="A boutique stay on the Dubai Marina waterfront",
            description="Sandstone Boutique Hotel is a 16-room boutique hotel in Dubai Marina, a short walk from "
                        "the marina promenade and the beach. Every room has free Wi-Fi and air conditioning, and "
                        "parking is free for guests.",
            email="reservations@sandstone-hotel.example", phone="+97145550142", address_line1="12 Sandstone Walk",
            city="Dubai Marina", region="Dubai", country_code="AE", timezone=TZ, currency="AED",
            languages=["en", "ar"], confirmation_prefix="SBH", is_demo=True, created_at=now,
            attributes={"amenities": ["Free Wi-Fi", "Free parking", "Air conditioning", "24-hour front desk"]},
            i18n={"ar": BUSINESS_AR})
        s.add(biz)
        s.flush()
        for i, (key, title, summary, value) in enumerate(POLICIES):
            s.add(m.BusinessPolicy(business_id=biz.id, policy_key=key, title=title, summary=summary, value=value,
                                   sort_order=i, i18n={"ar": POLICIES_AR[key]}))
        offs = []
        for i, (slug, name, cap, units, rate, desc, attrs) in enumerate(OFFERINGS):
            o = m.Offering(business_id=biz.id, slug=slug, name=name, description=desc, capacity=cap,
                           default_units=units, attributes=attrs, sort_order=i, i18n={"ar": OFFERINGS_AR[slug]})
            s.add(o)
            s.flush()
            s.add(m.Rate(offering_id=o.id, amount_minor=rate))
            offs.append(o)
            s.add_all([m.Availability(business_id=biz.id, offering_id=o.id, stay_date=D + timedelta(days=n),
                                      units_total=units) for n in range(60)])
        counter = {"n": 0}

        def add_booking(o_idx, check_in, nights, qty, channel, created, guest_name, email, party, agent=None):
            o, rate = offs[o_idx], OFFERINGS[o_idx][4]
            guest = m.Guest(business_id=biz.id, full_name=guest_name, email=email, created_at=created)
            s.add(guest)
            s.flush()
            counter["n"] += 1
            code = "SBH-" + "".join(codes.ALPHABET[(counter["n"] * 7919 // 31 ** p) % 31] for p in range(6))
            b = m.Booking(business_id=biz.id, offering_id=o.id, guest_id=guest.id, confirmation_code=code,
                          channel=channel, agent_name=agent, is_simulated=True, check_in=check_in,
                          check_out=check_in + timedelta(days=nights), party_size=party, quantity=qty,
                          currency="AED", total_amount_minor=nights * rate * qty, created_at=created,
                          price_breakdown=[{"date": (check_in + timedelta(days=x)).isoformat(), "amount_minor": rate}
                                           for x in range(nights)])
            s.add(b)
            s.flush()
            return b

        def add_event(kind, agent, at, **kw):
            s.add(m.AgentEvent(business_id=biz.id, event_type=kind, agent_name=agent, is_simulated=True,
                               occurred_at=at, **kw))

        i = j = n_tool = 0
        for k in range(30, 0, -1):  # historic bookings: stays that have already ended
            channels = ["ota"] + (["ota"] if k % 3 == 0 else []) + (["website"] if k % 2 == 0 else []) \
                + (["ai_agent"] if k in AI_DAYS else [])
            for channel in channels:
                o_idx = OFFERING_PATTERN[i % 8]
                lead = i % 2 if k - (i % 2) >= 1 else 0
                nights = min(1 + i % 3, k - lead)
                created = _local(D - timedelta(days=k), 8 * 60 + (i * 97) % 720)
                agent = AI_AGENTS[j % 3] if channel == "ai_agent" else None
                b = add_booking(o_idx, D - timedelta(days=k) + timedelta(days=lead), nights, 1, channel, created,
                                GUEST_NAMES[i % 20], f"guest{i + 1}@example.com", 1 + i % OFFERINGS[o_idx][2], agent)
                if channel == "ai_agent":
                    j += 1
                    for tool, minutes, bid in (("get_business_information", 3, None),
                                               ("search_availability", 2, None), ("create_booking", 0, b.id)):
                        add_event("tool_call", agent, created - timedelta(minutes=minutes), tool_name=tool,
                                  status="success", duration_ms=180 + 40 * (n_tool % 5), booking_id=bid)
                        n_tool += 1
                i += 1
        for n, (o_idx, start, nights, qty, channel, k, block) in enumerate(FUTURE):  # future fills and sold-out dates
            check_in = D + timedelta(days=start)
            if block and ({D + timedelta(days=8), D + timedelta(days=9)} & protected):
                check_in = stay[1]  # keep the demo stay bookable
            add_booking(o_idx, check_in, nights, qty, channel, _local(D - timedelta(days=k), 600 + n * 23),
                        f"Simulated Guest F{n + 1}", f"future{n + 1}@example.com", 2 * qty)
        for k in range(1, 31):  # simulated AI activity
            day = D - timedelta(days=k)
            if k <= 14 or k % 3 == 0:
                agent = ["ChatGPT", "Claude", "Perplexity"][k % 3]
                for tool, minute in (("get_business_information", 720), ("search_availability", 721)):
                    add_event("tool_call", agent, _local(day, minute), tool_name=tool, status="success",
                              duration_ms=180 + 40 * (n_tool % 5))
                    n_tool += 1
            for name, visits in CRAWLERS:
                total = visits(k)
                for v in range(total):
                    add_event("crawler_visit", name, _local(day, 30 + v * (1380 // total)), path=f"/sites/{SLUG}")
        s.flush()
        s.execute(text("""
            UPDATE availability a SET units_booked = COALESCE((
              SELECT sum(b.quantity) FROM bookings b WHERE b.offering_id = a.offering_id AND b.status = 'confirmed'
                AND b.check_in <= a.stay_date AND a.stay_date < b.check_out), 0)
            WHERE a.business_id = :b"""), {"b": biz.id})
        free = s.execute(text("SELECT min(units_total - units_booked) FROM availability WHERE offering_id = :o "
                              "AND stay_date >= :a AND stay_date < :z"),
                         {"o": offs[2].id, "a": stay[0], "z": stay[1]}).scalar()
        if free is None or free < 2:
            raise RuntimeError("Seed assertion failed: the demo stay is not bookable.")
        clinic = catalog.create_business(s, account.id, CLINIC)
        s.add(m.BusinessPolicy(business_id=clinic.id, policy_key="arrival", title="Arrival", sort_order=9,
                               summary="Please arrive 10 minutes before your appointment.", value={"minutes": 10}))
        for name, minutes, rate, desc in CLINIC_SERVICES:
            catalog.create_offering(s, clinic, {"name": name, "description": desc, "capacity": 1, "units": 1,
                                                "base_rate": rate, "duration_minutes": minutes}, D)
        counts = {t: s.execute(text(f"SELECT count(*) FROM {t}")).scalar()
                  for t in ("businesses", "offerings", "availability", "bookings", "agent_events")}
        s.commit()
    return {"seed_version": SEED_VERSION, "seed_date": D.isoformat(), "counts": counts,
            "demo_stay": {"offering_id": "family-room", "check_in": stay[0].isoformat(),
                          "check_out": stay[1].isoformat(), "total": 2550, "currency": "AED"},
            "demo_prompt": demo_prompt(stay), "duration_ms": int((time.monotonic() - started) * 1000)}
