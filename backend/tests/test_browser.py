"""User journeys in a real browser against a live server (dashboard forms, buttons and error handling)."""
import re
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import httpx
import pytest
from playwright.sync_api import expect, sync_playwright

from app.services import seed
from tests.conftest import LIVE_BASE as BASE

SLUG = seed.SLUG
DASH = f"{BASE}/dashboard/{SLUG}"


@pytest.fixture(scope="module")
def page(server):
    seed.seed_demo()
    with sync_playwright() as p:
        browser = p.chromium.launch()
        pg = browser.new_page()
        pg.errors = []
        pg.on("pageerror", lambda e: pg.errors.append(str(e)))
        pg.on("dialog", lambda d: d.accept())
        yield pg
        browser.close()


def sign_in(page, email, password):
    page.goto(f"{BASE}/login")
    page.fill("input[name=email]", email)
    page.fill("input[name=password]", password)
    page.click("button")


def test_journeys(page):
    # sign-in: wrong password shows a message, right password reaches the dashboard
    sign_in(page, "owner@sandstone-hotel.example", "wrong-password")
    expect(page.get_by_role("alert")).to_have_text("Email or password is incorrect.")
    sign_in(page, "owner@sandstone-hotel.example", "owner-test-password")
    page.wait_for_url("**/dashboard")
    page.get_by_role("link", name="Sandstone Boutique Hotel").click()
    expect(page.get_by_text("Commission saved", exact=True)).to_be_visible()
    expect(page.get_by_text("AED 3,483").first).to_be_visible()

    # business data: change the Family Room rate; the public website shows it at once
    page.goto(f"{DASH}/business")
    row = page.locator("form", has_text="Family Room")
    row.locator("input[type=number]").fill("900")
    row.get_by_role("button", name="Save rate").click()
    expect(page.get_by_role("status")).to_have_text("Family Room rate saved.")
    page.goto(f"{BASE}/sites/{SLUG}")
    expect(page.get_by_text("AED 900 per night").first).to_be_visible()

    # a rejected change shows the server's message
    page.goto(f"{DASH}/business")
    page.locator("form", has_text="Profile").locator("input[type=email]").fill("")
    page.locator("form", has_text="Profile").locator("input").nth(3).fill("")
    page.get_by_role("button", name="Save profile").click()
    expect(page.get_by_role("alert")).to_contain_text("at least one contact")

    # agent-ready: enable, files go public, the follow-up audit shows its result
    assert httpx.get(f"{BASE}/sites/{SLUG}/llms.txt").status_code == 404
    page.goto(f"{DASH}/agent-ready")
    expect(page.get_by_text("AgentDesk is off").first).to_be_visible()
    page.get_by_role("button", name="Enable AgentDesk").click()
    expect(page.get_by_text("AgentDesk is on").first).to_be_visible()
    assert httpx.get(f"{BASE}/sites/{SLUG}/llms.txt").status_code == 200
    page.get_by_role("button", name="llms.txt").click()
    expect(page.locator("pre")).to_contain_text("# Sandstone Boutique Hotel")
    page.get_by_role("link", name="See the result").click()
    expect(page.get_by_text("92", exact=True).first).to_be_visible(timeout=90_000)
    expect(page.get_by_text("What AI sees (no JavaScript)").first).to_be_visible()
    page.get_by_role("button", name="C7 · An agent can make a booking").click()
    expect(page.get_by_text("20 / 20").first).to_be_visible()

    # audit page: comparison needs both sides, so only "after" is filled here
    page.goto(f"{DASH}/audit")
    expect(page.get_by_text("After AgentDesk").first).to_be_visible()

    # settings: a new commission rate changes the dashboard figure
    page.goto(f"{DASH}/settings")
    page.locator("input[type=number]").first.fill("20")
    page.get_by_role("button", name="Save settings").click()
    expect(page.get_by_role("status")).to_have_text("Settings saved.")
    page.goto(DASH)
    expect(page.get_by_text("AED 3,870").first).to_be_visible()      # 19,350 x 20 %

    # bookings table loads and filters
    page.goto(f"{DASH}/bookings")
    page.select_option("select", "ai_agent")
    expect(page.get_by_text("10 bookings").first).to_be_visible()

    # an owner cannot reset; an admin can
    page.goto(f"{BASE}/dashboard/admin/demo")
    expect(page.get_by_role("alert")).to_contain_text("Administrator access is required")
    page.get_by_role("button", name="Sign out").click()
    page.wait_for_url("**/login")
    page.goto(DASH)
    page.wait_for_url("**/login")                                 # signed out: dashboard is closed
    sign_in(page, "admin@agentdesk.example", "admin-test-password")
    page.goto(f"{BASE}/dashboard/admin/demo")
    page.get_by_role("button", name="Reset demo data").click()
    expect(page.get_by_text("Reset complete").first).to_be_visible(timeout=30_000)
    assert httpx.get(f"{BASE}/sites/{SLUG}/llms.txt").status_code == 404   # reset turned AgentDesk off again

    assert page.errors == []


def test_website_booking_page_for_stays_and_appointments(page):
    """TC-44 and TC-48 in a browser: a visitor books a stay, then an appointment, on a phone-sized screen."""
    seed.seed_demo()
    page.set_viewport_size({"width": 390, "height": 800})
    page.goto(f"{BASE}/sites/{SLUG}")
    page.get_by_role("link", name="Book now").click()
    page.get_by_label("Check-in").fill("2027-01-15")
    page.get_by_label("Check-out").fill("2027-01-18")
    page.get_by_label("Number of guests").fill("4")
    page.get_by_role("button", name="Check availability").click()
    page.get_by_role("button", name="Choose Family Room").click()
    expect(page.get_by_text("Family Room · 2027-01-15 → 2027-01-18 · AED 2,550")).to_be_visible()
    page.get_by_label("Full name").fill("Sara Ahmed")
    page.get_by_label("Email").fill("sara.ahmed@example.com")
    page.get_by_role("checkbox").check()
    page.get_by_role("button", name="Confirm booking").click()
    expect(page.get_by_text("Booking confirmed")).to_be_visible()
    expect(page.locator("p.font-mono")).to_have_text(re.compile(r"^SBH-[2-9A-Z]{6}$"))
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")      # NFR-06

    tomorrow = (datetime.now(ZoneInfo(seed.TZ)).date() + timedelta(days=1)).isoformat()
    page.goto(f"{BASE}/sites/{seed.CLINIC_SLUG}/book")
    page.get_by_label("Date").fill(tomorrow)
    page.get_by_label("Number of patients").fill("1")
    page.get_by_role("button", name="Check availability").click()
    page.get_by_role("button", name="Check-up and cleaning at 09:00").click()
    page.get_by_label("Full name").fill("Omar Farouk")
    page.get_by_label("Phone").fill("+971 50 555 0101")
    page.get_by_role("checkbox").check()
    page.get_by_role("button", name="Confirm booking").click()
    expect(page.locator("p.font-mono")).to_have_text(re.compile(r"^MSD-[2-9A-Z]{6}$"))
    # that time is gone for the next visitor
    page.goto(f"{BASE}/sites/{seed.CLINIC_SLUG}/book")
    page.get_by_label("Date").fill(tomorrow)
    page.get_by_role("button", name="Check availability").click()
    expect(page.get_by_role("button", name="Check-up and cleaning at 10:00")).to_be_visible()
    expect(page.get_by_role("button", name="Check-up and cleaning at 09:00")).to_have_count(0)
    page.set_viewport_size({"width": 1280, "height": 800})
    assert page.errors == []


def test_owner_adds_a_website_and_an_offering(page):
    """TC-50 in a browser."""
    page.goto(f"{BASE}/login")
    if "/login" not in page.url:
        page.get_by_role("button", name="Sign out").click()
    sign_in(page, "owner@sandstone-hotel.example", "owner-test-password")
    page.wait_for_url("**/dashboard")
    expect(page.get_by_role("link", name="Marina Smile Dental Clinic")).to_be_visible()
    page.get_by_role("button", name="Add website").click()
    page.get_by_label("Business name").fill("Creek View Hotel")
    page.get_by_label("Street address").fill("3 Creek Road")
    page.get_by_label("City").fill("Dubai")
    page.get_by_role("button", name="Create website").click()
    expect(page.get_by_role("alert")).to_contain_text("at least one contact")     # the server's message is shown
    page.get_by_label("Contact email").fill("stay@creek-view.example")
    page.get_by_role("button", name="Create website").click()
    page.wait_for_url("**/dashboard/creek-view-hotel/business")
    expect(page.get_by_text("No offerings yet.")).to_be_visible()
    page.get_by_label("New offering").fill("Double Room")
    page.get_by_label("Price (AED)").fill("500")
    page.get_by_role("button", name="Add offering").click()
    expect(page.get_by_role("status")).to_have_text("Offering added.")
    page.goto(f"{BASE}/sites/creek-view-hotel")
    expect(page.get_by_text("AED 500 per night").first).to_be_visible()
    assert page.errors == []
