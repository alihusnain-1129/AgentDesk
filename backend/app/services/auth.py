"""Authentication helpers: Argon2 password hashes and the access rule for businesses."""
from argon2 import PasswordHasher
from argon2.exceptions import Argon2Error
from sqlalchemy import select

from app import models as m

_hasher = PasswordHasher()


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_login(session, email: str, password: str) -> m.User | None:
    user = session.scalar(select(m.User).where(m.User.email == (email or "").strip().lower()))
    try:
        if user and _hasher.verify(user.password_hash, password or ""):
            return user
    except Argon2Error:
        pass
    return None


def accessible_businesses(session, user: m.User) -> list[m.Business]:
    q = select(m.Business).order_by(m.Business.name)
    if not user.is_admin:
        q = q.where(m.Business.account_id.in_(
            select(m.AccountMember.account_id).where(m.AccountMember.user_id == user.id)))
    return list(session.scalars(q))


def business_for_user(session, user: m.User, slug: str) -> m.Business | None:
    """A user may access a business only through an account membership, or as admin."""
    return next((b for b in accessible_businesses(session, user) if b.slug == slug), None)
