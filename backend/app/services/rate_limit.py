"""Fixed-window rate limiting in PostgreSQL (BR-19). A broken limiter never blocks a request."""
import logging

from sqlalchemy import text

from app.db import SessionLocal

log = logging.getLogger(__name__)
_WINDOW = "to_timestamp(floor(extract(epoch FROM now()) / :w) * :w)"


def consume(key: str, limit: int, window_seconds: int) -> bool:
    """Count one call; return True when it is within the limit."""
    try:
        with SessionLocal() as s:
            count = s.execute(text(
                f"INSERT INTO rate_limit_counters (key, window_start, count) VALUES (:k, {_WINDOW}, 1) "
                "ON CONFLICT (key, window_start) DO UPDATE SET count = rate_limit_counters.count + 1 "
                "RETURNING count"), {"k": key, "w": window_seconds}).scalar()
            if count == 1 and hash(key) % 50 == 0:  # occasional clean-up of finished windows
                s.execute(text("DELETE FROM rate_limit_counters WHERE window_start < now() - interval '1 hour'"))
            s.commit()
            return count <= limit
    except Exception:  # noqa: BLE001
        log.exception("rate limiter failed; allowing request")
        return True


def current_count(key: str, window_seconds: int) -> int:
    try:
        with SessionLocal() as s:
            return s.execute(text(
                f"SELECT count FROM rate_limit_counters WHERE key = :k AND window_start = {_WINDOW}"),
                {"k": key, "w": window_seconds}).scalar() or 0
    except Exception:  # noqa: BLE001
        return 0
