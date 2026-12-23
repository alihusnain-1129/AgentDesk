"""Guest contact normalization and masking (BR-05, BR-17, BR-18)."""
import re

import phonenumbers

from app.errors import AppError

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def normalize_email(email: str | None) -> str | None:
    if not email or not email.strip():
        return None
    value = email.strip().lower()
    if not EMAIL_RE.match(value) or len(value) > 254:
        raise AppError("VALIDATION_ERROR", "The email address is not valid.")
    return value


def normalize_phone(phone: str | None, country_code: str) -> str | None:
    if not phone or not phone.strip():
        return None
    try:
        parsed = phonenumbers.parse(phone, country_code)
    except phonenumbers.NumberParseException:
        parsed = None
    if parsed is None or not phonenumbers.is_possible_number(parsed):
        raise AppError("VALIDATION_ERROR", "The phone number is not valid. Include the country code.")
    return phonenumbers.format_number(parsed, phonenumbers.PhoneNumberFormat.E164)


def normalize_customer(name: str, email: str | None, phone: str | None, country_code: str):
    clean_name = re.sub(r"[\x00-\x1f]", "", re.sub(r"\s+", " ", name or "")).strip()
    if not 2 <= len(clean_name) <= 120:
        raise AppError("VALIDATION_ERROR", "The customer name must be between 2 and 120 characters.")
    e, p = normalize_email(email), normalize_phone(phone, country_code)
    if not e and not p:
        raise AppError("VALIDATION_ERROR", "Provide the customer's email address or phone number.")
    return clean_name, e, p


def format_phone(e164: str | None) -> str | None:
    if not e164:
        return None
    try:
        return phonenumbers.format_number(phonenumbers.parse(e164), phonenumbers.PhoneNumberFormat.INTERNATIONAL)
    except phonenumbers.NumberParseException:
        return e164


def mask_email(email: str | None) -> str | None:
    if not email:
        return None
    local, _, domain = email.partition("@")
    return f"{local[:1]}***@{domain}"


def mask_phone(phone: str | None) -> str | None:
    if not phone:
        return None
    return phone[:4] + "*" * max(len(phone) - 8, 0) + phone[-4:]
