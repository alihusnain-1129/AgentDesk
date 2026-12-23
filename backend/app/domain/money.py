"""Money: integer minor units inside the system, major-unit numbers in JSON."""
import math

from app.errors import AppError


MAX_MINOR = 2_000_000_000  # fits the integer columns


def to_minor(amount: float) -> int:
    if not math.isfinite(amount) or amount * 100 > MAX_MINOR:
        raise AppError("VALIDATION_ERROR", "The amount is not valid.")
    minor = round(amount * 100)
    if amount < 0 or abs(amount * 100 - minor) > 1e-6:
        raise AppError("VALIDATION_ERROR", "Amounts must be non-negative with at most two decimals.")
    return minor


def to_major(minor: int) -> float | int:
    return minor // 100 if minor % 100 == 0 else minor / 100


def format_money(minor: int, currency: str) -> str:
    whole, cents = divmod(minor, 100)
    text = f"{whole:,}" if cents == 0 else f"{whole:,}.{cents:02d}"
    return f"{currency} {text}"


def commission_saved_minor(total_minor: int, rate_bps: int, channel: str) -> int:
    """BR-14: booking total x commission rate, ai_agent bookings only, rounded half up."""
    if channel != "ai_agent":
        return 0
    return (total_minor * rate_bps + 5000) // 10000
