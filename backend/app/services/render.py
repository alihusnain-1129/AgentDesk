"""Render a page in headless Chromium for the audit's 'what humans see' view. One render at a time."""
import logging
import threading

from app.errors import AppError
from app.services import safe_fetch

log = logging.getLogger(__name__)
_lock = threading.Lock()
MAX_REQUESTS = 80


def render_page(url: str) -> dict | None:
    """Return {'text', 'screenshot'} or None if the page could not be rendered."""
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        return None
    budget = {"requests": 0}

    def guard(route):
        """Fulfil every request through safe_fetch, so the browser itself never connects anywhere.
        That applies the same address checks, pinning and redirect validation to sub-requests and
        to redirects, which Playwright would otherwise follow without asking."""
        req = route.request
        budget["requests"] += 1
        if (req.method != "GET" or not req.url.startswith(("http://", "https://"))
                or req.resource_type in ("media", "font", "websocket") or budget["requests"] > MAX_REQUESTS):
            return route.abort()
        try:
            resp = safe_fetch.get(req.url, accept=req.headers.get("accept", "*/*"), max_bytes=3_000_000)
        except AppError:
            return route.abort()
        if resp["status"] is None:
            return route.abort()
        return route.fulfill(status=resp["status"], body=resp["content"],
                             headers={"content-type": resp["headers"].get("content-type", "application/octet-stream")})

    with _lock:
        try:
            with sync_playwright() as p:
                browser = p.chromium.launch(headless=True)
                try:
                    context = browser.new_context(viewport={"width": 1280, "height": 1600},
                                                  service_workers="block", accept_downloads=False)
                    context.route("**/*", guard)
                    context.route_web_socket("**/*", lambda ws: ws.close())
                    page = context.new_page()
                    try:
                        page.goto(url, wait_until="load", timeout=15000)
                        page.wait_for_load_state("networkidle", timeout=5000)
                    except Exception:  # noqa: BLE001 - keep whatever loaded
                        log.warning("render: page did not settle for %s", url)
                    text = page.evaluate("() => document.body ? document.body.innerText : ''")
                    shot = page.screenshot(type="jpeg", quality=60)
                    return {"text": text[:20000], "screenshot": shot}
                finally:
                    browser.close()
        except Exception:  # noqa: BLE001
            log.exception("render failed for %s", url)
            return None
