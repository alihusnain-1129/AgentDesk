"""Shared dependencies: session user, the business access guard and CSRF protection."""
import hmac
import secrets
import uuid

from fastapi import Depends, Request

from app import models as m
from app.db import SessionLocal, get_db
from app.errors import AppError
from app.services import auth


def current_user(request: Request, db=Depends(get_db)) -> m.User:
    user_id = request.session.get("user_id")
    user = db.get(m.User, uuid.UUID(user_id)) if user_id else None
    if user is None:
        raise AppError("UNAUTHENTICATED", "Sign in to continue.")
    return user


def csrf_token(request: Request) -> str:
    if "csrf" not in request.session:
        request.session["csrf"] = secrets.token_urlsafe(24)
    return request.session["csrf"]


def csrf_protect(request: Request) -> None:
    """Every state-changing dashboard request must carry the session's CSRF token."""
    if request.method in ("GET", "HEAD", "OPTIONS"):
        return
    supplied = request.headers.get("x-csrf-token", "")
    if not hmac.compare_digest(supplied, request.session.get("csrf", "\x00")):
        raise AppError("FORBIDDEN", "Invalid or missing CSRF token.")


def require_business(slug: str, user: m.User = Depends(current_user), db=Depends(get_db),
                     _: None = Depends(csrf_protect)) -> m.Business:
    """The single authorization rule: membership of the business's account, or admin."""
    biz = auth.business_for_user(db, user, slug)
    if biz is None:
        raise AppError("NOT_FOUND", "Business not found.")
    return biz


def require_admin(user: m.User = Depends(current_user), _: None = Depends(csrf_protect)) -> m.User:
    if not user.is_admin:
        raise AppError("FORBIDDEN", "Administrator access is required.")
    return user


def public_business(slug: str) -> m.Business:
    """Loaded in its own short session and detached, so anonymous traffic never holds a pooled
    connection while a service opens another one."""
    with SessionLocal() as s:
        biz = s.query(m.Business).filter_by(slug=slug).one_or_none()
        if biz is None:
            raise AppError("NOT_FOUND", "Business not found.")
        s.expunge(biz)
        return biz
