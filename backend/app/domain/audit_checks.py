"""The eight AI-readiness checks (L1SPEC section 10). Pure functions: no network, no database."""
import json
import re
import unicodedata

from bs4 import BeautifulSoup

from app.domain.crawlers import MAJOR_AI_ROBOTS_TOKENS

ENGINE_VERSION = "1.0.0"

CHECKS = {
    "C1": {"title": "Key content is visible without JavaScript", "weight": 16,
           "criteria": {"offerings": 4, "prices": 4, "contact": 4, "policies": 4}},
    "C2": {"title": "Structured data is present and valid", "weight": 14,
           "criteria": {"parses": 4, "business": 5, "priced_offer": 5}},
    "C3": {"title": "A machine-readable version is available and linked", "weight": 12,
           "criteria": {"declared": 4, "retrievable": 4, "substantive": 4}},
    "C4": {"title": "An llms.txt file exists", "weight": 6, "criteria": {"exists": 3, "well_formed": 3}},
    "C5": {"title": "robots.txt does not block major AI crawlers", "weight": 10,
           "criteria": {t: 1 for t in MAJOR_AI_ROBOTS_TOKENS}},
    "C6": {"title": "Prices and policies are stated in text", "weight": 10, "criteria": {"prices": 5, "policies": 5}},
    "C7": {"title": "An agent can make a booking", "weight": 20,
           "criteria": {"advertised": 6, "responds": 7, "booking_tool": 7}},
    "C8": {"title": "The agent version matches the human site", "weight": 12, "criteria": {"parity": 12}},
}
CATEGORY_LABELS = {"offerings": "offerings", "prices": "prices", "contact": "contact details", "policies": "policies"}
BUSINESS_TYPES = {"LocalBusiness", "Hotel", "LodgingBusiness", "Resort", "Hostel", "BedAndBreakfast", "Dentist",
                  "MedicalClinic", "HealthAndBeautyBusiness", "HairSalon", "BeautySalon", "Restaurant"}
PRICE_RE = re.compile(r"(AED|USD|SAR|EUR|GBP|\$|€|£)\s?\d[\d,]*(\.\d{1,2})?", re.I)
POLICY_GROUPS = [r"check[\s-]?in", r"check[\s-]?out", r"cancel", r"payment|deposit", r"parking", r"children|pets"]


def normalize(text: str) -> str:
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", text or "")).strip().lower()


def extract_visible_text(html: str) -> str:
    soup = BeautifulSoup(html or "", "html.parser")
    for tag in soup(["script", "style", "noscript", "template", "svg", "head"]):
        tag.decompose()
    body = soup.body or soup
    return re.sub(r"\n\s*\n+", "\n", body.get_text("\n", strip=True))


def parse_jsonld(html: str) -> tuple[list[dict], int]:
    """Return (flattened nodes, number of blocks that parsed)."""
    soup = BeautifulSoup(html or "", "html.parser")
    nodes, parsed = [], 0

    def walk(obj):
        if isinstance(obj, list):
            for item in obj:
                walk(item)
        elif isinstance(obj, dict):
            nodes.append(obj)
            for value in obj.values():
                walk(value)

    for tag in soup.find_all("script", attrs={"type": "application/ld+json"}):
        try:
            data = json.loads(tag.string or tag.get_text() or "")
        except (ValueError, TypeError):
            continue
        parsed += 1
        walk(data)
    return nodes, parsed


def _types(node: dict) -> set[str]:
    t = node.get("@type")
    return set(t) if isinstance(t, list) else ({t} if isinstance(t, str) else set())


def _result(check_id, score, summary, recommendation, evidence, status=None):
    weight = CHECKS[check_id]["weight"]
    if status is None:
        status = "pass" if score == weight else "fail" if score == 0 else "partial"
    return {"check_id": check_id, "title": CHECKS[check_id]["title"], "status": status, "score": score,
            "max_score": weight, "summary": summary,
            "recommendation": None if status == "pass" else recommendation, "evidence": evidence}


def _category_presence(text: str, expected: dict, categories: list[str]) -> dict:
    """Known-facts mode: a category is present when >= 75% of its facts appear in the text."""
    haystack = normalize(text)
    out = {}
    for cat in categories:
        facts = expected.get(cat, [])
        found = [f for f in facts if normalize(f) in haystack]
        out[cat] = {"found": len(found), "total": len(facts), "missing": [f for f in facts if f not in found],
                    "present": bool(facts) and len(found) / len(facts) >= 0.75}
    return out


def _heuristic_presence(text: str, categories: list[str], keywords: list[str]) -> dict:
    low = (text or "").lower()
    rules = {
        "prices": bool(PRICE_RE.search(text or "")),
        "contact": bool(re.search(r"[\w.+-]+@[\w-]+\.[\w.-]+", low) or re.search(r"\+?\d[\d\s().-]{7,}\d", low)),
        "policies": sum(bool(re.search(g, low)) for g in POLICY_GROUPS) >= 2,
        "offerings": sum(low.count(k) for k in keywords) >= 2,
    }
    return {c: {"found": int(rules[c]), "total": 1, "missing": [], "present": rules[c]} for c in categories}


def _presence(text, m, categories):
    if m.get("expected_facts") is not None:
        return _category_presence(text, m["expected_facts"], categories), "known_facts"
    return _heuristic_presence(text, categories, m.get("offering_keywords", [])), "heuristic"


def check_c1(m):
    cats = ["offerings", "prices", "contact", "policies"]
    presence, method = _presence(m["raw_text"], m, cats)
    score = sum(4 for c in cats if presence[c]["present"])
    missing = [CATEGORY_LABELS[c] for c in cats if not presence[c]["present"]]
    summary = ("An AI crawler that does not run JavaScript can read all your key content." if not missing else
               f"An AI crawler that does not run JavaScript cannot read your {', '.join(missing)}.")
    return _result("C1", score, summary,
                   "AgentDesk publishes all of this in a version that needs no JavaScript and links it from your "
                   f"site. To close the gap on the page itself, render {', '.join(missing)} on the server.",
                   {"method": method, "criteria": presence})


def check_c2(m):
    nodes, parsed = m["jsonld_nodes"], m["jsonld_parsed"]
    has_context = any("schema.org" in str(n.get("@context", "")) for n in nodes)
    c_parses = parsed > 0 and has_context

    def is_business(n):
        addr = n.get("address") if isinstance(n.get("address"), dict) else {}
        return (_types(n) & BUSINESS_TYPES and n.get("name") and addr.get("addressLocality")
                and addr.get("addressCountry") and (n.get("telephone") or n.get("email")))

    def is_priced(n):
        if "Offer" not in _types(n):
            return False
        spec = n.get("priceSpecification") if isinstance(n.get("priceSpecification"), dict) else {}
        price = n.get("price", spec.get("price"))
        currency = n.get("priceCurrency", spec.get("priceCurrency"))
        try:
            float(price)
        except (TypeError, ValueError):
            return False
        return isinstance(currency, str) and len(currency) == 3

    c_business = c_parses and any(is_business(n) for n in nodes)
    c_offer = c_parses and any(is_priced(n) for n in nodes)
    score = 4 * c_parses + 5 * bool(c_business) + 5 * bool(c_offer)
    summary = ("Your page has valid structured data for your business and priced offers." if score == 14 else
               "Your page has no structured data, so AI agents must guess your details from the layout."
               if score == 0 else "Your structured data is incomplete.")
    return _result("C2", score, summary,
                   "AgentDesk adds schema.org structured data for your business, offerings, prices and policies, "
                   "generated from your business data.",
                   {"criteria": {"parses": bool(c_parses), "business": bool(c_business), "priced_offer": bool(c_offer)}})


def check_c3(m):
    md = m["markdown"]
    body = md.get("body") or ""
    lines = [ln for ln in body.splitlines() if ln.strip()]
    declared, retrievable = bool(md.get("declared")), bool(body)
    substantive = bool(lines and lines[0].startswith("# ") and any(ln.startswith("## ") for ln in lines)
                       and len(body) >= 500)
    score = 4 * declared + 4 * retrievable + 4 * substantive
    summary = ("A markdown version of your page is linked and readable." if score == 12 else
               "Your site offers no machine-readable version, so agents must extract your details from HTML."
               if score == 0 else "A machine-readable version exists but is not fully linked or complete.")
    return _result("C3", score, summary,
                   "AgentDesk publishes a markdown version of your business information and links it from your page.",
                   {"url": md.get("url"),
                    "criteria": {"declared": declared, "retrievable": retrievable, "substantive": substantive}})


def check_c4(m):
    body = m["llms"].get("body") or ""
    lines = [ln for ln in body.splitlines() if ln.strip()]
    exists = bool(m["llms"].get("found"))
    well_formed = exists and bool(lines and lines[0].startswith("# ") and re.search(r"\[[^\]]+\]\([^)]+\)", body))
    score = 3 * exists + 3 * well_formed
    return _result("C4", score,
                   "Your site has an llms.txt file." if exists else "Your site has no llms.txt file.",
                   "AgentDesk generates an llms.txt that points to your business information and booking endpoint.",
                   {"url": m["llms"].get("url"), "criteria": {"exists": exists, "well_formed": bool(well_formed)}})


def check_c5(m):
    allowed = m["robots_allowed"]  # token -> bool
    blocked = [t for t in MAJOR_AI_ROBOTS_TOKENS if not allowed.get(t, False)]
    score = len(MAJOR_AI_ROBOTS_TOKENS) - len(blocked)
    summary = ("Your robots.txt allows the major AI crawlers." if not blocked else
               f"Your robots.txt blocks {len(blocked)} AI crawlers: {', '.join(blocked)}.")
    return _result("C5", score, summary, "Remove or narrow the robots.txt rules that block these crawlers.",
                   {"blocked": blocked, "robots_status": m.get("robots_status")})


def check_c6(m):
    if m.get("rendered_text") is None:
        return _result("C6", 0, "The page could not be rendered, so this check was not evaluated.",
                       "Run the audit again.", {}, status="not_evaluated")
    presence, method = _presence(m["rendered_text"], m, ["prices", "policies"])
    score = 5 * presence["prices"]["present"] + 5 * presence["policies"]["present"]
    missing = [CATEGORY_LABELS[c] for c in ("prices", "policies") if not presence[c]["present"]]
    summary = ("Your prices and policies appear as text on the page." if not missing else
               f"Your {' and '.join(missing)} do not appear as text on the page. They may be inside an image "
               "or an embedded widget, where AI agents cannot read them.")
    return _result("C6", score, summary,
                   "AgentDesk states your prices and policies as plain text in the agent-ready version.",
                   {"method": method, "criteria": presence})


def check_c7(m):
    mcp = m["mcp"]
    advertised, responds = bool(mcp.get("endpoint")), bool(mcp.get("responds"))
    tools = mcp.get("tools") or []
    booking_tool = any(t == "create_booking" or re.search(r"(book|reserve|reservation)", t, re.I) for t in tools)
    score = 6 * advertised + 7 * responds + 7 * booking_tool
    summary = ("AI agents can book with you directly." if score == 20 else
               "AI agents cannot book with you directly, so they send customers to booking platforms that "
               "charge commission, or to competitors.")
    return _result("C7", score, summary,
                   "AgentDesk publishes a secure booking interface (an MCP server) that any AI assistant can use "
                   "to check availability and book with you directly.",
                   {"endpoint": mcp.get("endpoint"), "tools": tools,
                    "criteria": {"advertised": advertised, "responds": responds, "booking_tool": booking_tool}})


def check_c8(m):
    facts = m.get("agent_facts")
    if facts is None:
        return _result("C8", 0, "There is no agent version to compare with your site.",
                       "AgentDesk generates the agent version from the same data as your website, so the two "
                       "cannot drift apart.", {"compared": 0})
    if m.get("rendered_text") is None:
        return _result("C8", 0, "The page could not be rendered, so this check was not evaluated.",
                       "Run the audit again.", {}, status="not_evaluated")
    haystack = normalize(m["rendered_text"])
    missing = [f for f in facts if normalize(f) not in haystack]
    ratio = 1 - len(missing) / len(facts) if facts else 0
    score = 12 if facts and not missing else 6 if ratio >= 0.9 else 0
    summary = ("The agent version states the same facts as your site." if score == 12 else
               f"The agent version states {len(missing)} facts that are not on your site: {', '.join(missing[:5])}.")
    return _result("C8", score, summary,
                   "AgentDesk generates the agent version from the same data as your website, so the two cannot "
                   "drift apart.", {"compared": len(facts), "missing": missing})


def run_checks(material: dict) -> list[dict]:
    return [f(material) for f in (check_c1, check_c2, check_c3, check_c4, check_c5, check_c6, check_c7, check_c8)]
