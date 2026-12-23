"""Rate selection and stay pricing (L1SPEC section 9)."""
from dataclasses import dataclass
from datetime import date, timedelta

from app.errors import AppError


@dataclass
class RateRow:
    amount_minor: int
    valid_from: date | None = None
    valid_to: date | None = None
    priority: int = 0


def each_night(check_in: date, check_out: date) -> list[date]:
    return [check_in + timedelta(days=i) for i in range((check_out - check_in).days)]


def nightly_rate(rates: list, night: date) -> int | None:
    candidates = [r for r in rates if r.valid_from is None or r.valid_from <= night <= r.valid_to]
    if not candidates:
        return None
    best = max(candidates, key=lambda r: (r.priority, r.valid_from is not None, r.valid_from or date.min))
    return best.amount_minor


def price_stay(rates: list, check_in: date, check_out: date, quantity: int) -> tuple[list[dict], int]:
    breakdown = []
    for night in each_night(check_in, check_out):
        amount = nightly_rate(rates, night)
        if amount is None:
            raise AppError("NO_AVAILABILITY", "No rate is published for part of this stay.",
                           {"reason": "NO_RATE", "unavailable_dates": [night.isoformat()]})
        breakdown.append({"date": night.isoformat(), "amount_minor": amount})
    return breakdown, sum(b["amount_minor"] for b in breakdown) * quantity
