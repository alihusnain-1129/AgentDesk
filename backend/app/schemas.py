"""Request models for the REST API. Unknown fields are rejected."""
import uuid
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool, model_validator


date_type = date  # `date` is also a field name below


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class NoNullRequired(Strict):
    """Optional-to-send fields that may not be set to null (they are NOT NULL in the database)."""
    _required: tuple = ()

    @model_validator(mode="after")
    def _no_nulls(self):
        for field in self._required:
            if field in self.model_fields_set and getattr(self, field) is None:
                raise ValueError(f"{field} cannot be null")
        return self


class BusinessUpdate(NoNullRequired):
    _required = ("name", "description")
    name: str | None = Field(None, min_length=1, max_length=120)
    tagline: str | None = Field(None, max_length=160)
    description: str | None = Field(None, max_length=2000)
    email: str | None = None
    phone: str | None = None


class OfferingUpdate(NoNullRequired):
    _required = ("name", "description", "capacity")
    name: str | None = Field(None, min_length=1, max_length=80)
    description: str | None = Field(None, max_length=1000)
    capacity: int | None = Field(None, ge=1, le=50)


class BaseRate(Strict):
    amount: float = Field(ge=0, le=1_000_000)


class AvailabilityUpdate(Strict):
    offering_id: str
    date_from: date
    date_to: date
    units_total: int = Field(ge=0, le=500)


class PolicyUpdate(Strict):
    title: str = Field(min_length=1, max_length=60)
    summary: str = Field(min_length=1, max_length=300)
    value: dict = {}


class SettingsUpdate(NoNullRequired):
    _required = ("commission_rate_bps", "max_stay_nights")
    commission_rate_bps: int | None = Field(None, ge=0, le=10000)
    max_stay_nights: int | None = Field(None, ge=1, le=365)


class WebsiteCreate(Strict):
    name: str = Field(min_length=2, max_length=120)
    vertical: Literal["hotel", "clinic", "salon"]
    tagline: str | None = Field(None, max_length=160)
    description: str = Field("", max_length=2000)
    address_line1: str = Field(min_length=1, max_length=200)
    city: str = Field(min_length=1, max_length=120)
    region: str | None = Field(None, max_length=120)
    country_code: str = Field(pattern=r"^[A-Z]{2}$")
    timezone: str = Field(min_length=1, max_length=64)
    currency: Literal["AED", "USD", "SAR"]
    email: str | None = None
    phone: str | None = None
    account_id: uuid.UUID | None = None


class OfferingCreate(Strict):
    name: str = Field(min_length=1, max_length=80)
    description: str = Field("", max_length=1000)
    capacity: int = Field(ge=1, le=50)
    units: int = Field(ge=0, le=500)
    base_rate: float = Field(ge=0, le=1_000_000)
    duration_minutes: int | None = Field(None, ge=5, le=480)


class AgentReady(Strict):
    enabled: bool


class AuditStart(Strict):
    url: str | None = Field(None, max_length=2048)


class Customer(Strict):
    name: str
    email: str | None = None
    phone: str | None = None


class SearchRequest(Strict):
    """Stays send check_in and check_out; appointments send date. The booking engine checks which applies."""
    check_in: date | None = None
    check_out: date | None = None
    date: date_type | None = None
    party_size: int = Field(ge=1, le=50)
    quantity: int = Field(1, ge=1, le=10)
    offering_id: str | None = None


class BookingRequest(Strict):
    offering_id: str
    check_in: date | None = None
    check_out: date | None = None
    slot_start: datetime | None = None
    party_size: int = Field(ge=1, le=50)
    quantity: int = Field(1, ge=1, le=10)
    expected_total: float = Field(ge=0)
    customer: Customer
    special_requests: str | None = Field(None, max_length=500)
    customer_confirmed: StrictBool  # only the JSON boolean; "yes" or 1 is refused (BR-16)


class Lookup(Strict):
    confirmation_code: str = Field(min_length=1, max_length=32)
    contact: str = Field(min_length=3, max_length=254)


class ChatRequest(Strict):
    business: str = Field(pattern=r"^[a-z0-9][a-z0-9-]{1,62}$")
    messages: list[dict] = Field(max_length=40)
