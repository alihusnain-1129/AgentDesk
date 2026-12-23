"""Guarded HTTP client for the audit (SSRF protection, L1SPEC 14).

Only public http(s) URLs on default ports are fetched; every resolved address must be public; the
connection goes to the address that was checked; redirects are re-validated; time and size are bounded.
"""
import ipaddress
import socket
import time
from urllib.parse import urljoin, urlsplit

import httpx

from app.config import get_settings
from app.errors import AppError

USER_AGENT = "AgentDeskAudit/1.0"
TIMEOUT = httpx.Timeout(10.0, connect=5.0)
MAX_REDIRECTS = 5
DEADLINE_SECONDS = 20  # whole fetch, including redirects and a slow-dripping body


def _refuse(reason: str):
    raise AppError("URL_NOT_ALLOWED", f"This address cannot be audited: {reason}.", {"reason": reason})


def _exempt(netloc: str) -> bool:
    allowed = [h.strip().lower() for h in get_settings().audit_allow_private_hosts.split(",") if h.strip()]
    return netloc.lower() in allowed


def validate_url(url: str) -> tuple[str, str | None]:
    """Return (url, pinned_ip). pinned_ip is None only for development hosts on the allow-list."""
    if not url or len(url) > 2048:
        _refuse("the URL is missing or too long")
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        _refuse("only http and https URLs are supported")
    if parts.username or parts.password:
        _refuse("URLs with credentials are not allowed")
    if _exempt(parts.netloc):
        return url, None
    if parts.port not in (None, 80, 443):
        _refuse("only the default ports are allowed")
    host = parts.hostname.lower()
    if host == "localhost" or host.endswith((".localhost", ".local", ".internal")) or "." not in host:
        _refuse("the host is not publicly reachable")
    try:
        infos = socket.getaddrinfo(host, parts.port or (443 if parts.scheme == "https" else 80), type=socket.SOCK_STREAM)
    except socket.gaierror:
        _refuse("the host name does not resolve")
    addresses = {info[4][0] for info in infos}
    for raw in addresses:
        ip = ipaddress.ip_address(raw)
        mapped = getattr(ip, "ipv4_mapped", None)
        if not (mapped or ip).is_global:
            _refuse("the host resolves to a private or reserved address")
    return url, sorted(addresses, key=lambda a: ":" in a)[0]


def request(method: str, url: str, *, accept: str = "*/*", max_bytes: int = 2_000_000, json_body=None) -> dict:
    """Fetch with every hop validated. Returns {status, headers, text, url, truncated}."""
    started = time.monotonic()
    for _ in range(MAX_REDIRECTS + 1):
        url, pinned = validate_url(url)
        parts = urlsplit(url)
        headers = {"User-Agent": USER_AGENT, "Accept": accept}
        target, extensions = url, {}
        if pinned:  # connect to the checked address; keep the real host for TLS and virtual hosting
            host = f"[{pinned}]" if ":" in pinned else pinned
            port = f":{parts.port}" if parts.port else ""
            target = f"{parts.scheme}://{host}{port}{parts.path or '/'}" + (f"?{parts.query}" if parts.query else "")
            headers["Host"] = parts.netloc
            extensions = {"sni_hostname": parts.hostname}
        try:
            with httpx.Client(timeout=TIMEOUT, follow_redirects=False) as client:
                with client.stream(method, target, headers=headers, json=json_body, extensions=extensions) as r:
                    if r.status_code in (301, 302, 303, 307, 308) and r.headers.get("location"):
                        nxt = urljoin(url, r.headers["location"])
                        if parts.scheme == "https" and nxt.startswith("http://"):
                            _refuse("redirect from https to http")
                        url = nxt
                        continue
                    chunks, size = [], 0
                    for chunk in r.iter_bytes():
                        chunks.append(chunk)
                        size += len(chunk)
                        if size > max_bytes or time.monotonic() - started > DEADLINE_SECONDS:
                            break
                    body = b"".join(chunks)[:max_bytes]
                    return {"status": r.status_code, "headers": dict(r.headers), "url": url, "content": body,
                            "text": body.decode(r.encoding or "utf-8", "replace"), "truncated": size > max_bytes}
        except httpx.HTTPError as e:
            return {"status": None, "headers": {}, "url": url, "text": "", "content": b"", "truncated": False,
                    "error": type(e).__name__}
    _refuse("too many redirects")


def get(url: str, **kw) -> dict:
    return request("GET", url, **kw)
