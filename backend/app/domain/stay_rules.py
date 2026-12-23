"""Date and capacity rules (BR-12, BR-13). 'Today' is the business's local date."""
from datetime import date, datetime
from zoneinfo import ZoneInfo

from app.errors import AppError


def today_in_tz(tz: str, now: datetime) -> date:
    return now.astimezone(ZoneInfo(tz)).date()


def validate_stay(check_in: date, check_out: date, max_stay_nights: int, tz: str, now: datetime) -> int:
    today = today_in_tz(tz, now)
    details = {"today": today.isoformat(), "max_stay_nights": max_stay_nights}
    if check_in < today:
        raise AppError("INVALID_DATES",
                       f"The check-in date {check_in} is in the past. Today at the business is {today}. "
                       "Ask the customer for a check-in date of today or later.",
                       {**details, "reason": "CHECK_IN_IN_PAST"})
    if check_out <= check_in:
        raise AppError("INVALID_DATES", "The check-out date must be after the check-in date.",
                       {**details, "reason": "CHECK_OUT_NOT_AFTER_CHECK_IN"})
    nights = (check_out - check_in).days
    if nights > max_stay_nights:
        raise AppError("INVALID_DATES", f"The longest stay that can be booked is {max_stay_nights} nights.",
                       {**details, "reason": "STAY_TOO_LONG"})
    return nights


def check_capacity(party_size: int, capacity: int, quantity: int) -> None:
    if party_size > capacity * quantity:
        raise AppError("CAPACITY_EXCEEDED",
                       f"This option holds at most {capacity * quantity} people for the quantity requested.",
                       {"capacity": capacity, "party_size": party_size, "quantity": quantity})
