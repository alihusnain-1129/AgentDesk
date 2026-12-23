"""Server-rendered pages: the demo website, agent-ready files and the dashboard shell."""
import hashlib
import json
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, BackgroundTasks, Depends, Form, Request
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse, Response
from fastapi.templating import Jinja2Templates
from sqlalchemy import text

from app import models as m
from app.api.deps import csrf_token, public_business
from app.config import FRONTEND_DIR, get_settings
from app.db import get_db
from app.domain.stay_rules import today_in_tz
from app.domain.verticals import get_template
from app.errors import AppError
from app.services import auth, content, events, rate_limit
from app.services.snapshot import build_snapshot

router = APIRouter()
templates = Jinja2Templates(directory=str(FRONTEND_DIR / "templates"))


def _user(request: Request, db) -> m.User | None:
    uid = request.session.get("user_id")
    return db.get(m.User, uuid.UUID(uid)) if uid else None


def _page(request: Request, db, template: str, slug: str | None = None, **ctx):
    user = _user(request, db)
    if user is None:
        return RedirectResponse("/login", status_code=303)
    biz = None
    if slug is not None:
        biz = auth.business_for_user(db, user, slug)
        if biz is None:
            return HTMLResponse("Not found", status_code=404)
    return templates.TemplateResponse(request, template, {
        "user": user, "biz": biz, "slug": slug, "csrf": csrf_token(request),
        "demo_mode": get_settings().demo_mode, **ctx})


# ---- operations ----
@router.get("/health")
def health(db=Depends(get_db)):
    try:
        db.execute(text("SELECT 1"))
        return {"status": "ok", "database": "ok", "version": get_settings().app_version}
    except Exception:  # noqa: BLE001
        return JSONResponse({"status": "degraded", "database": "unreachable"}, status_code=503)


@router.get("/robots.txt", response_class=PlainTextResponse)
def robots():
    return "User-agent: *\nAllow: /\nDisallow: /api/\nDisallow: /dashboard\n"


@router.get("/", response_class=HTMLResponse)
def index(request: Request, db=Depends(get_db)):
    sites = db.query(m.Business).order_by(m.Business.name).all()
    return templates.TemplateResponse(request, "index.html", {"sites": sites})


# ---- authentication ----
@router.get("/login", response_class=HTMLResponse)
def login_page(request: Request):
    return templates.TemplateResponse(request, "login.html", {"error": None})


@router.post("/login")
def login(request: Request, email: str = Form(""), password: str = Form(""), db=Depends(get_db)):
    client = request.client.host if request.client else "unknown"
    fail_key = f"login-fail:{client}:{email.strip().lower()[:200]}"
    if rate_limit.current_count(fail_key, 900) >= 10:  # only failures count, per address and email
        return templates.TemplateResponse(request, "login.html", {
            "error": "Too many attempts. Try again in a few minutes."}, status_code=429)
    user = auth.verify_login(db, email, password)
    if user is None:
        rate_limit.consume(fail_key, 10, 900)
        return templates.TemplateResponse(request, "login.html", {"error": "Email or password is incorrect."},
                                          status_code=401)
    request.session.clear()
    request.session["user_id"] = str(user.id)
    return RedirectResponse("/dashboard", status_code=303)


@router.post("/logout")
def logout(request: Request):
    request.session.clear()
    return RedirectResponse("/login", status_code=303)


# ---- dashboard ----
@router.get("/dashboard", response_class=HTMLResponse)
def websites(request: Request, db=Depends(get_db)):
    return _page(request, db, "dashboard/websites.html")


@router.get("/dashboard/admin/demo", response_class=HTMLResponse)
def demo_admin(request: Request, db=Depends(get_db)):
    return _page(request, db, "dashboard/demo.html")


@router.get("/demo/chat", response_class=HTMLResponse)
def chat_page(request: Request, db=Depends(get_db)):
    return _page(request, db, "dashboard/chat.html")


PAGES = {"": "overview", "bookings": "bookings", "audit": "audit", "business": "business",
         "agent-ready": "agent_ready", "settings": "settings"}


@router.get("/dashboard/{slug}", response_class=HTMLResponse)
def overview(slug: str, request: Request, db=Depends(get_db)):
    return _page(request, db, "dashboard/overview.html", slug, active="overview")


@router.get("/dashboard/{slug}/audit/{audit_id}", response_class=HTMLResponse)
def audit_result(slug: str, audit_id: uuid.UUID, request: Request, db=Depends(get_db)):
    # typed as UUID: the value is placed inside inline JavaScript in the template
    return _page(request, db, "dashboard/audit_result.html", slug, active="audit", audit_id=str(audit_id))


@router.get("/dashboard/{slug}/{page}", response_class=HTMLResponse)
def dashboard_page(slug: str, page: str, request: Request, db=Depends(get_db)):
    if page not in PAGES:
        return HTMLResponse("Not found", status_code=404)
    return _page(request, db, f"dashboard/{PAGES[page]}.html", slug, active=PAGES[page])


# ---- demo website and agent-ready files ----
def _track(tasks: BackgroundTasks, request: Request, biz: m.Business):
    """Runs after the response is sent, so the response can never depend on the user agent (BR-03)."""
    tasks.add_task(events.record_crawler_visit, biz.id, request.headers.get("user-agent"), request.url.path[:300])


def _published(biz: m.Business):
    if not biz.agent_ready_enabled:
        raise AppError("NOT_FOUND", "Not found.")


def _file(request: Request, body: str, media_type: str, language: str = "en") -> Response:
    etag = '"' + hashlib.sha256(body.encode()).hexdigest()[:16] + '"'
    headers = {"ETag": etag, "Cache-Control": "public, max-age=0, must-revalidate",
               "Access-Control-Allow-Origin": "*", "Content-Language": language}
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=304, headers=headers)
    return Response(body, media_type=media_type, headers=headers)


@router.get("/sites/{slug}", response_class=HTMLResponse)
def site(request: Request, tasks: BackgroundTasks, biz: m.Business = Depends(public_business), db=Depends(get_db)):
    snap = build_snapshot(db, biz)
    json_ld = content.json_ld_script(content.render_json_ld(snap, get_template(biz.vertical)["schema_org"])) \
        if biz.agent_ready_enabled else None
    _track(tasks, request, biz)
    return templates.TemplateResponse(request, "site/home.html", {"snap": snap, "json_ld": json_ld})


@router.get("/sites/{slug}/book", response_class=HTMLResponse)
def site_booking(request: Request, tasks: BackgroundTasks, biz: m.Business = Depends(public_business), db=Depends(get_db)):
    """Website booking (UC-10). The page books through the public API, so the same engine and rules apply."""
    _track(tasks, request, biz)
    return templates.TemplateResponse(request, "site/book.html", {
        "snap": build_snapshot(db, biz), "today": today_in_tz(biz.timezone, datetime.now(timezone.utc)).isoformat()})


@router.get("/sites/{slug}/llms.txt")
def llms_txt(request: Request, tasks: BackgroundTasks, biz: m.Business = Depends(public_business), db=Depends(get_db)):
    _published(biz)
    _track(tasks, request, biz)
    return _file(request, content.render_llms_txt(build_snapshot(db, biz)), "text/plain; charset=utf-8")


@router.get("/sites/{slug}/index.md")
def index_md(request: Request, tasks: BackgroundTasks, biz: m.Business = Depends(public_business), db=Depends(get_db)):
    _published(biz)
    _track(tasks, request, biz)
    return _file(request, content.render_markdown(build_snapshot(db, biz)), "text/markdown; charset=utf-8")


@router.get("/sites/{slug}/index.ar.md")
def index_ar_md(request: Request, tasks: BackgroundTasks, biz: m.Business = Depends(public_business), db=Depends(get_db)):
    _published(biz)
    if "ar" not in biz.languages:
        raise AppError("NOT_FOUND", "Not found.")
    _track(tasks, request, biz)
    return _file(request, content.render_markdown(build_snapshot(db, biz, "ar")), "text/markdown; charset=utf-8", "ar")


@router.get("/sites/{slug}/agent.json")
def agent_json(request: Request, tasks: BackgroundTasks, biz: m.Business = Depends(public_business), db=Depends(get_db)):
    _published(biz)
    _track(tasks, request, biz)
    snap = build_snapshot(db, biz)
    snap.pop("generated_at")
    return _file(request, json.dumps(snap, ensure_ascii=False, indent=2), "application/json; charset=utf-8")
