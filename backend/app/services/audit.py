"""Audit orchestration: fetch, render, check, score, store (L1SPEC 10)."""
import json
import logging
import uuid
from datetime import datetime, timezone
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup
from protego import Protego
from sqlalchemy import select

from app import models as m
from app.db import SessionLocal
from app.domain import audit_checks
from app.domain.crawlers import MAJOR_AI_ROBOTS_TOKENS
from app.domain.verticals import get_template
from app.errors import AppError
from app.services import render, safe_fetch
from app.services.snapshot import build_snapshot, facts_by_category, site_url

log = logging.getLogger(__name__)
SMALL = 512_000


def start_audit(session, biz: m.Business, url: str | None = None) -> m.Audit:
    own = site_url(biz.slug)
    target = (url or "").strip() or own
    safe_fetch.validate_url(target)
    audit = m.Audit(website_id=biz.website_id, business_id=biz.id, target_url=target,
                    is_own_site=target.rstrip("/") == own.rstrip("/"), status="queued",
                    agent_ready_enabled_at_run=biz.agent_ready_enabled, engine_version=audit_checks.ENGINE_VERSION)
    session.add(audit)
    session.commit()
    return audit


def _base(url: str) -> str:
    parts = urlsplit(url)
    path = parts.path or "/"
    if "." in path.rsplit("/", 1)[-1]:
        path = path.rsplit("/", 1)[0]
    return f"{parts.scheme}://{parts.netloc}{path.rstrip('/')}/"


def _ok_text(resp: dict) -> bool:
    ctype = resp["headers"].get("content-type", "")
    return resp["status"] == 200 and ("text/" in ctype or "json" in ctype) and not resp.get("truncated")


def _alternate(html: str, mime: str, page_url: str) -> str | None:
    soup = BeautifulSoup(html, "html.parser")
    for link in soup.find_all("link", href=True):
        rel = link.get("rel") or []
        rel = rel if isinstance(rel, list) else [rel]
        if "alternate" in rel and link.get("type") == mime and not link.get("hreflang"):
            return urljoin(page_url, link["href"])
    return None


def _probe_mcp(endpoint: str) -> dict:
    """List tools on an advertised MCP endpoint. Never calls a tool."""
    try:
        resp = safe_fetch.request("POST", endpoint, accept="application/json, text/event-stream", max_bytes=SMALL,
                                  json_body={"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}})
        tools = [t["name"] for t in json.loads(resp["text"])["result"]["tools"]]
        return {"endpoint": endpoint, "responds": True, "tools": tools}
    except Exception:  # noqa: BLE001
        return {"endpoint": endpoint, "responds": False, "tools": []}


def collect(target: str, expected_facts: dict | None, keywords: list[str]) -> tuple[dict, dict | None]:
    """Fetch everything the checks need. Returns (material, rendered)."""
    page = safe_fetch.get(target, accept="text/html")
    if page["status"] != 200 or "html" not in page["headers"].get("content-type", ""):
        raise AppError("URL_NOT_ALLOWED", "The page could not be fetched as an HTML page.",
                       {"status": page["status"]})
    html, base, origin = page["text"], _base(page["url"]), "{0.scheme}://{0.netloc}".format(urlsplit(page["url"]))
    nodes, parsed = audit_checks.parse_jsonld(html)

    md_url = _alternate(html, "text/markdown", page["url"])
    markdown = {"declared": bool(md_url), "url": md_url, "body": None}
    for candidate in ([md_url] if md_url else [urljoin(base, "index.md")]):
        resp = safe_fetch.get(candidate, accept="text/markdown", max_bytes=SMALL)
        if _ok_text(resp):
            markdown.update(url=candidate, body=resp["text"])

    llms = {"found": False, "url": None, "body": None}
    for candidate in dict.fromkeys([urljoin(base, "llms.txt"), origin + "/llms.txt"]):
        resp = safe_fetch.get(candidate, accept="text/plain", max_bytes=SMALL)
        if _ok_text(resp):
            llms = {"found": True, "url": candidate, "body": resp["text"]}
            break

    robots = safe_fetch.get(origin + "/robots.txt", accept="text/plain", max_bytes=SMALL)
    if robots["status"] == 200:
        rules = Protego.parse(robots["text"])
        allowed = {t: rules.can_fetch(target, t) for t in MAJOR_AI_ROBOTS_TOKENS}
    else:  # RFC 9309: missing file allows everything; an unreachable one blocks everything
        allowed = {t: robots["status"] is not None and 400 <= robots["status"] < 500 for t in MAJOR_AI_ROBOTS_TOKENS}

    agent_facts, endpoint = None, None
    json_url = _alternate(html, "application/json", page["url"])
    if json_url:
        resp = safe_fetch.get(json_url, accept="application/json", max_bytes=SMALL)
        try:
            data = json.loads(resp["text"]) if resp["status"] == 200 else {}
            if isinstance(data.get("facts"), list):
                agent_facts = [f["text"] for f in data["facts"]]
            endpoint = (data.get("booking") or {}).get("mcp_endpoint")
        except (ValueError, AttributeError, KeyError, TypeError):
            pass
    if endpoint is None:
        for node in nodes:
            target_url = (node.get("target") or {}).get("urlTemplate") if isinstance(node.get("target"), dict) else None
            if "ReserveAction" in str(node.get("@type")) and target_url and "/mcp" in target_url:
                endpoint = target_url
    mcp = _probe_mcp(endpoint) if endpoint else {"endpoint": None, "responds": False, "tools": []}

    rendered = render.render_page(page["url"])
    material = {
        "raw_text": audit_checks.extract_visible_text(html), "rendered_text": rendered["text"] if rendered else None,
        "jsonld_nodes": nodes, "jsonld_parsed": parsed, "markdown": markdown, "llms": llms,
        "robots_allowed": allowed, "robots_status": robots["status"], "mcp": mcp, "agent_facts": agent_facts,
        "expected_facts": expected_facts, "offering_keywords": keywords,
    }
    return material, rendered


def run_audit(audit_id: uuid.UUID) -> None:
    """Background task. Any failure is recorded on the audit; it never raises."""
    with SessionLocal() as s:
        audit = s.get(m.Audit, audit_id)
        biz = s.get(m.Business, audit.business_id)
        audit.status = "running"
        s.commit()
        try:
            expected = facts_by_category(build_snapshot(s, biz)) if audit.is_own_site else None
            material, rendered = collect(audit.target_url, expected, get_template(biz.vertical)["offering_keywords"])
            results = audit_checks.run_checks(material)
            for r in results:
                s.add(m.AuditResult(audit_id=audit.id, **r))
            audit.total_score = sum(r["score"] for r in results)
            audit.raw_text = material["raw_text"][:20000]
            audit.rendered_text = material["rendered_text"]
            audit.screenshot = rendered["screenshot"] if rendered else None
            audit.render_status = "ok" if rendered else "failed"
            audit.status = "completed"
        except AppError as e:
            s.rollback()
            audit = s.get(m.Audit, audit_id)
            audit.status, audit.error_message = "failed", e.message
        except Exception:  # noqa: BLE001
            log.exception("audit %s failed", audit_id)
            s.rollback()
            audit = s.get(m.Audit, audit_id)
            audit.status, audit.error_message = "failed", "The audit could not be completed."
        audit.completed_at = datetime.now(timezone.utc)
        s.commit()


def audit_view(audit: m.Audit, full: bool = False) -> dict:
    view = {"audit_id": str(audit.id), "target_url": audit.target_url, "is_own_site": audit.is_own_site,
            "status": audit.status, "agent_ready_enabled_at_run": audit.agent_ready_enabled_at_run,
            "engine_version": audit.engine_version, "total_score": audit.total_score,
            "render_status": audit.render_status, "error_message": audit.error_message,
            "created_at": audit.created_at.isoformat() if audit.created_at else None}
    if full:
        view["results"] = [{"check_id": r.check_id, "title": r.title, "status": r.status, "score": r.score,
                            "max_score": r.max_score, "summary": r.summary, "recommendation": r.recommendation,
                            "evidence": r.evidence} for r in audit.results]
        view["ai_view_text"], view["human_view_text"] = audit.raw_text, audit.rendered_text
    return view


def readiness(session, biz: m.Business) -> dict:
    def latest(enabled: bool | None):
        q = select(m.Audit).where(m.Audit.business_id == biz.id, m.Audit.is_own_site, m.Audit.status == "completed")
        if enabled is not None:
            q = q.where(m.Audit.agent_ready_enabled_at_run == enabled)
        return session.scalars(q.order_by(m.Audit.created_at.desc()).limit(1)).first()

    current, before, after = latest(None), latest(False), latest(True)
    checks = []
    for cid, spec in audit_checks.CHECKS.items():
        def cell(a):
            r = next((x for x in a.results if x.check_id == cid), None) if a else None
            return {"status": r.status, "score": r.score} if r else None
        checks.append({"check_id": cid, "title": spec["title"], "max_score": spec["weight"],
                       "before": cell(before), "after": cell(after)})
    return {"score": current.total_score if current else None,
            "audit_id": str(current.id) if current else None,
            "before": audit_view(before) if before else None, "after": audit_view(after) if after else None,
            "delta": after.total_score - before.total_score if before and after else None, "checks": checks}
