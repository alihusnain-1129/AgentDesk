"""The single read model of a business's public facts (BR-01). Every public surface renders from it."""
import hashlib
import json
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import select

from app import models as m
from app.config import get_settings
from app.domain import contact, money
from app.domain.verticals import capacity_text, get_template, labels as vertical_labels

COUNTRIES = {"AE": "United Arab Emirates", "US": "United States", "SA": "Saudi Arabia"}
DETAIL_LABELS = {"bed": "Bed", "size": "Size", "view": "View"}
DETAIL_LABELS_AR = {"bed": "السرير", "size": "المساحة", "view": "الإطلالة"}
PAYMENT_NOTE = {"en": "Pay at the property. No prepayment is required.",
                "ar": "الدفع في مقر المنشأة. لا يلزم دفع مسبق."}


def site_url(slug: str) -> str:
    return f"{get_settings().app_url.rstrip('/')}/sites/{slug}"


def mcp_url(slug: str) -> str:
    return f"{get_settings().app_url.rstrip('/')}/mcp/{slug}"


def _tr(row, field: str, language: str):
    """English is the base; other languages fall back to it field by field."""
    return (row.i18n or {}).get(language, {}).get(field) or getattr(row, field)


def _tr_attr(row, key: str, language: str):
    """Same rule for values kept in `attributes` (lists such as inclusions, or short texts such as the bed)."""
    return (row.i18n or {}).get(language, {}).get(key) or (row.attributes or {}).get(key)


def build_snapshot(session, biz: m.Business, language: str = "en", as_published: bool = False) -> dict:
    if language not in (biz.languages or ["en"]):
        language = "en"
    tpl = get_template(biz.vertical)
    labels = vertical_labels(biz.vertical, language)
    unit = labels["unit_singular"]
    per = "لكل" if language == "ar" else "per"
    offerings = session.scalars(select(m.Offering).where(
        m.Offering.business_id == biz.id, m.Offering.is_active).order_by(m.Offering.sort_order, m.Offering.name)).all()
    policies = session.scalars(select(m.BusinessPolicy).where(
        m.BusinessPolicy.business_id == biz.id).order_by(m.BusinessPolicy.sort_order)).all()
    country = COUNTRIES.get(biz.country_code, biz.country_code)
    address = ", ".join(p for p in (biz.address_line1, biz.city, biz.region, country) if p)
    offs, lowest = [], None
    for o in offerings:
        base = next((r for r in o.rates if r.valid_from is None), None)
        if base is None:
            continue
        lowest = base.amount_minor if lowest is None else min(lowest, base.amount_minor)
        attrs = o.attributes or {}
        details = {}
        if attrs.get("bed"):
            details["bed"] = _tr_attr(o, "bed", language)
        if attrs.get("size_sqm"):
            details["size"] = f"{attrs['size_sqm']} m²"
        if attrs.get("view"):
            details["view"] = _tr_attr(o, "view", language)
        offs.append({
            "offering_id": o.slug, "name": _tr(o, "name", language), "description": _tr(o, "description", language),
            "capacity": o.capacity, "capacity_text": capacity_text(biz.vertical, o.capacity, language),
            "price": {"amount": money.to_major(base.amount_minor), "currency": biz.currency, "unit": unit,
                      "formatted": money.format_money(base.amount_minor, biz.currency)},
            "price_text": f"{money.format_money(base.amount_minor, biz.currency)} {per} {unit}",
            "inclusions": _tr_attr(o, "inclusions", language) or [],
            "amenities": _tr_attr(o, "amenities", language) or [],
            "details": details, "duration_minutes": o.duration_minutes})
    enabled = biz.agent_ready_enabled or as_published  # as_published: owner preview
    base_url = site_url(biz.slug)
    places = ", ".join(p for p in (biz.city, biz.region, country) if p)
    price_from = money.format_money(lowest, biz.currency) if lowest is not None else None
    if language == "ar":
        summary = f"{tpl['noun_ar']} في {places}. {labels['offering_plural']}: {len(offs)}" + (
            f"، ابتداءً من {price_from} {per} {unit}." if price_from else ".")
    else:
        summary = f"{tpl['noun']} in {places}. {len(offs)} {labels['offering_plural']}" + (
            f" from {price_from} per {unit}." if price_from else ".")
    snap = {
        "schema_version": "1.0", "language": language,
        "business": {
            "slug": biz.slug, "name": _tr(biz, "name", language), "vertical": biz.vertical,
            "booking_mode": biz.booking_mode, "tagline": _tr(biz, "tagline", language),
            "description": _tr(biz, "description", language),
            "summary": summary,
            "address": {"line1": biz.address_line1, "city": biz.city, "region": biz.region,
                        "country_code": biz.country_code, "country_name": country, "formatted": address},
            "contact": {"phone": biz.phone, "phone_display": contact.format_phone(biz.phone), "email": biz.email},
            "timezone": biz.timezone,
            "utc_offset": (lambda z: z[:3] + ":" + z[3:5])(datetime.now(ZoneInfo(biz.timezone)).strftime("%z")),
            "currency": biz.currency, "languages": biz.languages,
            "amenities": _tr_attr(biz, "amenities", language) or [],
        },
        "labels": labels,
        "offerings": offs,
        "policies": [{"key": p.policy_key, "title": _tr(p, "title", language),
                      "summary": _tr(p, "summary", language), "value": p.value} for p in policies],
        "booking": {"mode": biz.booking_mode, "payment_method": "pay_at_property",
                    "payment_note": PAYMENT_NOTE.get(language, PAYMENT_NOTE["en"]),
                    "max_stay_nights": biz.max_stay_nights, "agent_booking_enabled": enabled,
                    "mcp_endpoint": mcp_url(biz.slug) if enabled else None,
                    "website_booking_url": f"{base_url}/book"},
        "links": {"website": base_url,
                  "llms_txt": f"{base_url}/llms.txt" if enabled else None,
                  "markdown": f"{base_url}/index.md" if enabled else None,
                  "markdown_ar": f"{base_url}/index.ar.md" if enabled and "ar" in biz.languages else None,
                  "json": f"{base_url}/agent.json" if enabled else None},
    }
    versioned = {k: snap[k] for k in ("business", "labels", "offerings", "policies", "language")}
    snap["content_version"] = hashlib.sha256(
        json.dumps(versioned, sort_keys=True, default=str).encode()).hexdigest()[:16]
    snap["generated_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    snap["facts"] = derive_facts(snap)
    return snap


def derive_facts(snap: dict) -> list[dict]:
    """Exact strings every surface must print verbatim; the audit's parity check compares them (BR-02)."""
    facts = []

    def add(fid, category, label, text):
        if text:
            facts.append({"id": fid, "category": category, "label": label, "text": text})

    for o in snap["offerings"]:
        oid = o["offering_id"]
        add(f"offering.{oid}.name", "offerings", "Name", o["name"])
        add(f"offering.{oid}.price", "prices", f"{o['name']} price", o["price"]["formatted"])
        add(f"offering.{oid}.capacity", "details", f"{o['name']} capacity", o["capacity_text"])
        for i, inc in enumerate(o["inclusions"]):
            add(f"offering.{oid}.inclusion.{i}", "details", f"{o['name']} inclusion", inc)
    c = snap["business"]["contact"]
    add("contact.phone", "contact", "Phone", c["phone_display"])
    add("contact.email", "contact", "Email", c["email"])
    add("address", "details", "Address", snap["business"]["address"]["formatted"])
    for p in snap["policies"]:
        add(f"policy.{p['key']}", "policies", p["title"], p["summary"])
    return facts


def facts_by_category(snap: dict) -> dict:
    out: dict = {}
    for f in snap["facts"]:
        out.setdefault(f["category"], []).append(f["text"])
    return out
