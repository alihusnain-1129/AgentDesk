"""Human-friendly confirmation codes (BR-09)."""
import re
import secrets

ALPHABET = "23456789ABCDEFGHJKMNPQRSTUVWXYZ"  # no 0, 1, I, L, O


def generate(prefix: str) -> str:
    return prefix + "-" + "".join(secrets.choice(ALPHABET) for _ in range(6))


def normalize(code: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", code.upper())
