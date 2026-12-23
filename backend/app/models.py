"""SQLAlchemy models (L1SPEC section 6)."""
import uuid
from datetime import date, datetime

from sqlalchemy import (
    Boolean, CheckConstraint, Date, DateTime, ForeignKey, Index, Integer, LargeBinary, String, Text,
    UniqueConstraint, func, text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base


def _uuid() -> uuid.UUID:
    return uuid.uuid4()


class Timestamps:
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class Account(Base, Timestamps):
    __tablename__ = "accounts"
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    name: Mapped[str] = mapped_column(String(120))
    type: Mapped[str] = mapped_column(String(20), default="business")
    plan: Mapped[str] = mapped_column(String(20), default="free")  # reserved for subscriptions
    __table_args__ = (CheckConstraint("type IN ('business','agency')", name="accounts_type_ck"),)


class User(Base, Timestamps):
    __tablename__ = "users"
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    email: Mapped[str] = mapped_column(String(254), unique=True)
    name: Mapped[str] = mapped_column(String(120), default="")
    password_hash: Mapped[str] = mapped_column(String(255))
    is_admin: Mapped[bool] = mapped_column(Boolean, default=False)


class AccountMember(Base):
    __tablename__ = "account_members"
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    account_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"))
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    role: Mapped[str] = mapped_column(String(20), default="owner")
    __table_args__ = (
        UniqueConstraint("account_id", "user_id", name="account_members_uq"),
        CheckConstraint("role IN ('owner','member')", name="account_members_role_ck"),
    )


class Website(Base, Timestamps):
    __tablename__ = "websites"
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    account_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(120))
    url: Mapped[str | None] = mapped_column(Text, nullable=True)  # null = AgentDesk-hosted site
    is_hosted: Mapped[bool] = mapped_column(Boolean, default=True)


class Business(Base, Timestamps):
    __tablename__ = "businesses"
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    account_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), index=True)
    website_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("websites.id", ondelete="CASCADE"))
    slug: Mapped[str] = mapped_column(String(63), unique=True)
    name: Mapped[str] = mapped_column(String(120))
    vertical: Mapped[str] = mapped_column(String(20))
    booking_mode: Mapped[str] = mapped_column(String(20))
    tagline: Mapped[str | None] = mapped_column(Text, nullable=True)
    description: Mapped[str] = mapped_column(Text, default="")
    email: Mapped[str | None] = mapped_column(String(254), nullable=True)
    phone: Mapped[str | None] = mapped_column(String(32), nullable=True)
    address_line1: Mapped[str] = mapped_column(Text)
    city: Mapped[str] = mapped_column(String(120))
    region: Mapped[str | None] = mapped_column(String(120), nullable=True)
    country_code: Mapped[str] = mapped_column(String(2))
    timezone: Mapped[str] = mapped_column(String(64))
    currency: Mapped[str] = mapped_column(String(3))
    languages: Mapped[list[str]] = mapped_column(ARRAY(String), default=lambda: ["en"])
    confirmation_prefix: Mapped[str] = mapped_column(String(4))
    attributes: Mapped[dict] = mapped_column(JSONB, default=dict)
    i18n: Mapped[dict] = mapped_column(JSONB, default=dict)
    is_demo: Mapped[bool] = mapped_column(Boolean, default=False)
    # settings
    agent_ready_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    agent_ready_enabled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    commission_rate_bps: Mapped[int] = mapped_column(Integer, default=1800)
    max_stay_nights: Mapped[int] = mapped_column(Integer, default=30)

    offerings: Mapped[list["Offering"]] = relationship(back_populates="business", order_by="Offering.sort_order")
    policies: Mapped[list["BusinessPolicy"]] = relationship(order_by="BusinessPolicy.sort_order")

    __table_args__ = (
        CheckConstraint("vertical IN ('hotel','clinic','salon')", name="businesses_vertical_ck"),
        CheckConstraint("booking_mode IN ('date_range','time_slot')", name="businesses_mode_ck"),
        CheckConstraint("currency IN ('AED','USD','SAR')", name="businesses_currency_ck"),
        CheckConstraint("commission_rate_bps BETWEEN 0 AND 10000", name="businesses_commission_ck"),
        CheckConstraint("max_stay_nights BETWEEN 1 AND 365", name="businesses_max_stay_ck"),
        CheckConstraint("email IS NOT NULL OR phone IS NOT NULL", name="businesses_contact_ck"),
    )


class BusinessPolicy(Base, Timestamps):
    __tablename__ = "business_policies"
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    business_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("businesses.id", ondelete="CASCADE"))
    policy_key: Mapped[str] = mapped_column(String(40))
    title: Mapped[str] = mapped_column(String(60))
    summary: Mapped[str] = mapped_column(String(300))
    value: Mapped[dict] = mapped_column(JSONB, default=dict)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    i18n: Mapped[dict] = mapped_column(JSONB, default=dict)
    __table_args__ = (UniqueConstraint("business_id", "policy_key", name="business_policies_uq"),)


class Offering(Base, Timestamps):
    __tablename__ = "offerings"
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    business_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("businesses.id", ondelete="CASCADE"))
    slug: Mapped[str] = mapped_column(String(63))
    name: Mapped[str] = mapped_column(String(80))
    description: Mapped[str] = mapped_column(Text, default="")
    capacity: Mapped[int] = mapped_column(Integer)
    default_units: Mapped[int] = mapped_column(Integer)
    duration_minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    attributes: Mapped[dict] = mapped_column(JSONB, default=dict)
    i18n: Mapped[dict] = mapped_column(JSONB, default=dict)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)

    business: Mapped[Business] = relationship(back_populates="offerings")
    rates: Mapped[list["Rate"]] = relationship(cascade="all, delete-orphan")

    __table_args__ = (
        UniqueConstraint("business_id", "slug", name="offerings_slug_uq"),
        CheckConstraint("capacity >= 1", name="offerings_capacity_ck"),
        CheckConstraint("default_units >= 0", name="offerings_units_ck"),
    )


class Rate(Base, Timestamps):
    __tablename__ = "rates"
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    offering_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("offerings.id", ondelete="CASCADE"))
    amount_minor: Mapped[int] = mapped_column(Integer)
    valid_from: Mapped[date | None] = mapped_column(Date, nullable=True)
    valid_to: Mapped[date | None] = mapped_column(Date, nullable=True)
    priority: Mapped[int] = mapped_column(Integer, default=0)
    label: Mapped[str | None] = mapped_column(String(60), nullable=True)
    __table_args__ = (
        CheckConstraint("amount_minor >= 0", name="rates_amount_ck"),
        CheckConstraint("(valid_from IS NULL) = (valid_to IS NULL)", name="rates_range_ck"),
        Index("rates_base_uq", "offering_id", unique=True, postgresql_where=text("valid_from IS NULL")),
    )


class Availability(Base, Timestamps):
    __tablename__ = "availability"
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    business_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("businesses.id", ondelete="CASCADE"))
    offering_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("offerings.id", ondelete="CASCADE"))
    stay_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    slot_start: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    slot_end: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    units_total: Mapped[int] = mapped_column(Integer)
    units_booked: Mapped[int] = mapped_column(Integer, default=0)
    __table_args__ = (
        CheckConstraint("units_total >= 0 AND units_booked >= 0 AND units_booked <= units_total",
                        name="availability_units_ck"),
        CheckConstraint(
            "(stay_date IS NOT NULL AND slot_start IS NULL AND slot_end IS NULL) OR "
            "(stay_date IS NULL AND slot_start IS NOT NULL AND slot_end IS NOT NULL AND slot_end > slot_start)",
            name="availability_mode_ck"),
        Index("availability_date_uq", "offering_id", "stay_date", unique=True,
              postgresql_where=text("stay_date IS NOT NULL")),
        Index("availability_slot_uq", "offering_id", "slot_start", unique=True,
              postgresql_where=text("slot_start IS NOT NULL")),
        Index("availability_business_date_ix", "business_id", "stay_date"),
    )


class Guest(Base):
    __tablename__ = "guests"
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    business_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("businesses.id", ondelete="CASCADE"))
    full_name: Mapped[str] = mapped_column(String(120))
    email: Mapped[str | None] = mapped_column(String(254), nullable=True)
    phone: Mapped[str | None] = mapped_column(String(32), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    __table_args__ = (CheckConstraint("email IS NOT NULL OR phone IS NOT NULL", name="guests_contact_ck"),)


class Booking(Base):
    __tablename__ = "bookings"
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    business_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("businesses.id", ondelete="CASCADE"))
    offering_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("offerings.id", ondelete="RESTRICT"))
    guest_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("guests.id", ondelete="RESTRICT"))
    confirmation_code: Mapped[str] = mapped_column(String(16), unique=True)
    status: Mapped[str] = mapped_column(String(12), default="confirmed")
    channel: Mapped[str] = mapped_column(String(12))
    agent_name: Mapped[str | None] = mapped_column(String(60), nullable=True)
    is_simulated: Mapped[bool] = mapped_column(Boolean, default=False)
    booking_mode: Mapped[str] = mapped_column(String(20), default="date_range")
    check_in: Mapped[date | None] = mapped_column(Date, nullable=True)
    check_out: Mapped[date | None] = mapped_column(Date, nullable=True)
    slot_start: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    slot_end: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    party_size: Mapped[int] = mapped_column(Integer)
    quantity: Mapped[int] = mapped_column(Integer, default=1)
    currency: Mapped[str] = mapped_column(String(3))
    total_amount_minor: Mapped[int] = mapped_column(Integer)
    price_breakdown: Mapped[list] = mapped_column(JSONB, default=list)
    special_requests: Mapped[str | None] = mapped_column(String(500), nullable=True)
    payment_method: Mapped[str] = mapped_column(String(20), default="pay_at_property")
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    offering: Mapped[Offering] = relationship()
    guest: Mapped[Guest] = relationship()

    __table_args__ = (
        CheckConstraint("status IN ('confirmed','cancelled')", name="bookings_status_ck"),
        CheckConstraint("channel IN ('ai_agent','website','ota')", name="bookings_channel_ck"),
        CheckConstraint("payment_method = 'pay_at_property'", name="bookings_payment_ck"),
        CheckConstraint("channel <> 'ota' OR is_simulated", name="bookings_ota_simulated_ck"),
        CheckConstraint("channel = 'ai_agent' OR agent_name IS NULL", name="bookings_agent_ck"),
        CheckConstraint("party_size >= 1 AND quantity >= 1 AND total_amount_minor >= 0", name="bookings_numbers_ck"),
        CheckConstraint(
            "(booking_mode = 'date_range' AND check_in IS NOT NULL AND check_out > check_in "
            "AND slot_start IS NULL AND slot_end IS NULL) OR "
            "(booking_mode = 'time_slot' AND slot_start IS NOT NULL AND slot_end > slot_start "
            "AND check_in IS NULL AND check_out IS NULL)", name="bookings_mode_ck"),
        Index("bookings_business_created_ix", "business_id", "created_at"),
    )


class IdempotencyKey(Base):
    __tablename__ = "idempotency_keys"
    business_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("businesses.id", ondelete="CASCADE"), primary_key=True)
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    booking_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("bookings.id", ondelete="CASCADE", deferrable=True, initially="DEFERRED"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class AgentEvent(Base):
    __tablename__ = "agent_events"
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    business_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("businesses.id", ondelete="CASCADE"))
    event_type: Mapped[str] = mapped_column(String(20))
    agent_name: Mapped[str] = mapped_column(String(60))
    user_agent: Mapped[str | None] = mapped_column(String(512), nullable=True)
    path: Mapped[str | None] = mapped_column(Text, nullable=True)
    tool_name: Mapped[str | None] = mapped_column(String(64), nullable=True)
    status: Mapped[str | None] = mapped_column(String(10), nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(40), nullable=True)
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    request_summary: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    booking_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("bookings.id", ondelete="SET NULL"), nullable=True)
    is_simulated: Mapped[bool] = mapped_column(Boolean, default=False)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    __table_args__ = (
        CheckConstraint("event_type IN ('crawler_visit','tool_call')", name="agent_events_type_ck"),
        Index("agent_events_business_time_ix", "business_id", "occurred_at"),
    )


class Audit(Base):
    __tablename__ = "audits"
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    website_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("websites.id", ondelete="CASCADE"))
    business_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("businesses.id", ondelete="CASCADE"), nullable=True)
    target_url: Mapped[str] = mapped_column(Text)
    is_own_site: Mapped[bool] = mapped_column(Boolean, default=True)
    status: Mapped[str] = mapped_column(String(12), default="queued")
    agent_ready_enabled_at_run: Mapped[bool] = mapped_column(Boolean, default=False)
    engine_version: Mapped[str] = mapped_column(String(12))
    total_score: Mapped[int | None] = mapped_column(Integer, nullable=True)
    render_status: Mapped[str | None] = mapped_column(String(10), nullable=True)
    raw_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    rendered_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    screenshot: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True, deferred=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    results: Mapped[list["AuditResult"]] = relationship(order_by="AuditResult.check_id", cascade="all, delete-orphan")
    __table_args__ = (CheckConstraint("status IN ('queued','running','completed','failed')", name="audits_status_ck"),)


class AuditResult(Base):
    __tablename__ = "audit_results"
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    audit_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("audits.id", ondelete="CASCADE"))
    check_id: Mapped[str] = mapped_column(String(2))
    title: Mapped[str] = mapped_column(String(120))
    status: Mapped[str] = mapped_column(String(16))
    score: Mapped[int] = mapped_column(Integer)
    max_score: Mapped[int] = mapped_column(Integer)
    summary: Mapped[str] = mapped_column(Text)
    recommendation: Mapped[str | None] = mapped_column(Text, nullable=True)
    evidence: Mapped[dict] = mapped_column(JSONB, default=dict)
    __table_args__ = (UniqueConstraint("audit_id", "check_id", name="audit_results_uq"),)


class RateLimitCounter(Base):
    __tablename__ = "rate_limit_counters"
    key: Mapped[str] = mapped_column(String(200), primary_key=True)
    window_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True)
    count: Mapped[int] = mapped_column(Integer)
