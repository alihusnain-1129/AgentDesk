"""Idempotency fingerprint (BR-08): the content that makes two booking requests 'the same'."""
import hashlib
import json
import re


def booking_fingerprint(*, business_id, channel, offering_id, check_in, check_out, party_size, quantity,
                        name, email, phone) -> str:
    canonical = json.dumps({
        "business_id": str(business_id), "channel": channel, "offering_id": offering_id,
        "check_in": str(check_in), "check_out": str(check_out), "party_size": party_size, "quantity": quantity,
        "name": re.sub(r"\s+", " ", name).strip().lower(), "email": email, "phone": phone,
    }, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()
