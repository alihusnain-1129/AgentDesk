"""Unit tests for pure domain functions (TDD.md TC-01 to TC-09)."""
import re
from datetime import date, datetime, timezone

import pytest

from app.domain import codes, contact, crawlers, fingerprint, money, pricing, stay_rules
from app.domain.audit_checks import CHECKS
from app.errors import AppError


def rate(amount, valid_from=None, valid_to=None, priority=0):
    return pricing.RateRow(amount_minor=amount, valid_from=valid_from, valid_to=valid_to, priority=priority)


def test_tc01_three_nights_at_850_total_2550():
    breakdown, total = pricing.price_stay([rate(85000)], date(2027, 1, 15), date(2027, 1, 18), 1)
    assert [b["amount_minor"] for b in breakdown] == [85000, 85000, 85000]
    assert total == 255000
    assert money.format_money(total, "AED") == "AED 2,550"


def test_tc02_override_applies_only_to_its_nights():
    rates = [rate(85000), rate(95000, date(2027, 1, 16), date(2027, 1, 16), priority=1)]
    breakdown, total = pricing.price_stay(rates, date(2027, 1, 15), date(2027, 1, 18), 1)
    assert [b["amount_minor"] for b in breakdown] == [85000, 95000, 85000]
    assert total == 265000


def test_tc02_missing_rate_is_never_free():
    with pytest.raises(AppError) as e:
        pricing.price_stay([], date(2027, 1, 15), date(2027, 1, 16), 1)
    assert e.value.code == "NO_AVAILABILITY"


def test_tc03_commission_saved_only_for_ai_agent():
    assert money.commission_saved_minor(255000, 1800, "ai_agent") == 45900
    assert money.commission_saved_minor(255000, 1800, "website") == 0
    assert money.commission_saved_minor(255000, 1800, "ota") == 0
    assert money.commission_saved_minor(25, 1800, "ai_agent") == 5  # 4.5 rounds half up


def test_tc04_today_uses_business_time_zone():
    now = datetime(2026, 12, 21, 21, 30, tzinfo=timezone.utc)  # 22 Dec 01:30 in Dubai
    assert stay_rules.today_in_tz("Asia/Dubai", now) == date(2026, 12, 22)
    with pytest.raises(AppError) as e:
        stay_rules.validate_stay(date(2026, 12, 21), date(2026, 12, 23), 30, "Asia/Dubai", now)
    assert e.value.code == "INVALID_DATES" and e.value.details["reason"] == "CHECK_IN_IN_PAST"
    assert stay_rules.validate_stay(date(2026, 12, 22), date(2026, 12, 23), 30, "Asia/Dubai", now) == 1


def test_tc05_stay_and_capacity_rules():
    now = datetime(2026, 12, 22, 8, 0, tzinfo=timezone.utc)
    d = date(2027, 1, 15)
    with pytest.raises(AppError) as e:
        stay_rules.validate_stay(d, d, 30, "Asia/Dubai", now)
    assert e.value.details["reason"] == "CHECK_OUT_NOT_AFTER_CHECK_IN"
    with pytest.raises(AppError) as e:
        stay_rules.validate_stay(d, date(2027, 2, 15), 30, "Asia/Dubai", now)
    assert e.value.details["reason"] == "STAY_TOO_LONG"
    assert stay_rules.validate_stay(d, date(2027, 2, 14), 30, "Asia/Dubai", now) == 30
    with pytest.raises(AppError) as e:
        stay_rules.check_capacity(5, 4, 1)
    assert e.value.code == "CAPACITY_EXCEEDED"
    stay_rules.check_capacity(4, 4, 1)


def test_tc06_confirmation_code_format_and_normalization():
    pattern = re.compile(r"^SBH-[2-9A-HJKMNP-Z]{6}$")
    assert all(pattern.match(codes.generate("SBH")) for _ in range(1000))
    assert codes.normalize("sbh 7k2m9q") == codes.normalize("SBH-7K2M9Q")


def _fp(**over):
    base = dict(business_id="b1", channel="ai_agent", offering_id="family-room", check_in="2027-01-15",
                check_out="2027-01-18", party_size=4, quantity=1, name="Sara Ahmed",
                email="sara@example.com", phone=None)
    base.update(over)
    return fingerprint.booking_fingerprint(**base)


def test_tc07_fingerprint():
    assert _fp() == _fp(name="  sara   AHMED ")
    assert _fp() != _fp(check_in="2027-01-16")
    assert _fp() != _fp(email="other@example.com")
    assert len(_fp()) == 64


def test_tc07_contact_normalization():
    c = contact.normalize_customer("  Sara   Ahmed ", " Sara@Example.COM ", "050 123 4567", "AE")
    assert c == ("Sara Ahmed", "sara@example.com", "+971501234567")
    with pytest.raises(AppError):
        contact.normalize_customer("Sara Ahmed", None, None, "AE")
    assert contact.mask_email("sara@example.com") == "s***@example.com"
    assert contact.mask_phone("+971501234567") == "+971*****4567"


def test_tc08_crawler_and_agent_identification():
    gpt = "Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko); compatible; GPTBot/1.4; +https://openai.com/gptbot"
    assert crawlers.identify_crawler(gpt) == ("GPTBot", "OpenAI")
    assert crawlers.identify_crawler("Mozilla/5.0 (compatible; PerplexityBot/1.0)")[0] == "PerplexityBot"
    assert crawlers.identify_crawler("something claudebot/1.0")[0] == "ClaudeBot"
    assert crawlers.identify_crawler("Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/131.0 Safari/537.36") is None
    assert crawlers.identify_crawler("Mozilla/5.0 (compatible; Googlebot/2.1)") is None
    assert crawlers.identify_agent("claude-ai", None) == "Claude"
    assert crawlers.identify_agent("openai-mcp", None) == "ChatGPT"
    assert crawlers.identify_agent(None, "Claude-User") == "Claude"
    assert crawlers.identify_agent(None, None) == "Unknown agent"


def test_tc09_audit_weights_sum_to_100():
    assert sum(c["weight"] for c in CHECKS.values()) == 100
    assert [c["weight"] for c in CHECKS.values()] == [16, 14, 12, 6, 10, 10, 20, 12]
    for c in CHECKS.values():
        assert sum(c["criteria"].values()) == c["weight"]
