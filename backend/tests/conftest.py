"""Shared fixtures. Tests run against real PostgreSQL (TEST_DATABASE_URL); the database is never mocked."""
import os
import subprocess
import sys
import time
import uuid
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))
sys.path.insert(0, str(BACKEND / "mcp"))

TEST_URL = os.environ.get("TEST_DATABASE_URL", "postgresql+psycopg://agentdesk@localhost:54329/agentdesk_test")
os.environ["DATABASE_URL"] = TEST_URL
os.environ.setdefault("DEMO_MODE", "true")
os.environ.setdefault("APP_URL", "http://127.0.0.1:8765")
os.environ.setdefault("AUDIT_ALLOW_PRIVATE_HOSTS", "127.0.0.1:8765")
os.environ.setdefault("SEED_OWNER_PASSWORD", "owner-test-password")
os.environ.setdefault("SEED_ADMIN_PASSWORD", "admin-test-password")

import httpx  # noqa: E402
import pytest  # noqa: E402

from app import models as m  # noqa: E402
from app.db import Base, SessionLocal, engine  # noqa: E402

NOW = datetime(2026, 12, 22, 8, 0, tzinfo=timezone.utc)
TODAY = date(2026, 12, 22)
CHECK_IN, CHECK_OUT = date(2027, 1, 15), date(2027, 1, 18)


@pytest.fixture(scope="session", autouse=True)
def schema():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    yield


@pytest.fixture
def db():
    session = SessionLocal()
    yield session
    session.rollback()
    session.close()


def make_business(units=3, rate=85000, capacity=4, days=60, enabled=True, vertical="hotel", mode="date_range"):
    """Create an isolated account + website + business with one offering and availability."""
    tag = uuid.uuid4().hex[:8]
    with SessionLocal() as s:
        account = m.Account(name=f"Account {tag}")
        s.add(account)
        s.flush()
        site = m.Website(account_id=account.id, name=f"Site {tag}")
        s.add(site)
        s.flush()
        biz = m.Business(account_id=account.id, website_id=site.id, slug=f"test-{tag}", name=f"Test Hotel {tag}",
                         vertical=vertical, booking_mode=mode, description="A test hotel.",
                         email="info@test.example", phone="+97145550142", address_line1="1 Test Street",
                         city="Dubai Marina", region="Dubai", country_code="AE", timezone="Asia/Dubai",
                         currency="AED", languages=["en"], confirmation_prefix="TST", agent_ready_enabled=enabled)
        s.add(biz)
        s.flush()
        off = m.Offering(business_id=biz.id, slug="family-room", name="Family Room", description="Sleeps four.",
                         capacity=capacity, default_units=units, attributes={"inclusions": ["Breakfast included"]})
        s.add(off)
        s.flush()
        s.add(m.Rate(offering_id=off.id, amount_minor=rate))
        for i in range(days):
            s.add(m.Availability(business_id=biz.id, offering_id=off.id, stay_date=TODAY + timedelta(days=i),
                                 units_total=units))
        s.add(m.BusinessPolicy(business_id=biz.id, policy_key="check_in", title="Check-in",
                               summary="Check-in is from 15:00.", value={"time": "15:00"}, sort_order=1))
        s.add(m.BusinessPolicy(business_id=biz.id, policy_key="cancellation", title="Cancellation",
                               summary="Free cancellation up to 48 hours before check-in.",
                               value={"free_cancellation_hours": 48}, sort_order=2))
        s.commit()
        return biz.id, biz.slug, off.id, account.id


@pytest.fixture
def business():
    return make_business()


def booking_input(**over):
    data = dict(offering_id="family-room", check_in=CHECK_IN, check_out=CHECK_OUT, party_size=4, quantity=1,
                expected_total=2550, customer={"name": "Sara Ahmed", "email": "sara.ahmed@example.com"},
                customer_confirmed=True)
    data.update(over)
    return data


LIVE_BASE = "http://127.0.0.1:8765"


@pytest.fixture(scope="session")
def server():
    env = {**os.environ, "DATABASE_URL": os.environ["DATABASE_URL"], "APP_URL": LIVE_BASE, "DEMO_MODE": "true",
           "AUDIT_ALLOW_PRIVATE_HOSTS": "127.0.0.1:8765"}
    proc = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:asgi", "--port", "8765", "--log-level", "warning"],
                            cwd=BACKEND, env=env)
    try:
        for _ in range(60):
            try:
                if httpx.get(f"{LIVE_BASE}/health", timeout=2).status_code == 200:
                    break
            except httpx.HTTPError:
                time.sleep(0.5)
        else:
            pytest.fail("server did not start")
        yield
    finally:
        proc.terminate()
        proc.wait(timeout=15)




@pytest.fixture(scope="session")
def client():
    """One in-process client for the whole run: the MCP session manager can only be started once."""
    from starlette.testclient import TestClient

    from app.main import asgi
    with TestClient(asgi) as c:
        yield c
