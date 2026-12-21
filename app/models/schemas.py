"""Request, offer, and session schemas for the negotiation agent."""

from __future__ import annotations

from datetime import date, datetime, timezone
from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator


class BrandSafety(str, Enum):
    premium = "premium"
    standard = "standard"
    limited = "limited"


BRAND_SAFETY_RANK = {
    BrandSafety.limited: 1,
    BrandSafety.standard: 2,
    BrandSafety.premium: 3,
}


class MessageType(str, Enum):
    offer = "offer"
    counter_offer = "counter_offer"
    accept = "accept"
    reject = "reject"
    walk_away = "walk_away"


class DecisionAction(str, Enum):
    accept = "accept"
    counter = "counter"
    walk_away = "walk_away"


class SessionStatus(str, Enum):
    open = "open"
    countered = "countered"
    accepted = "accepted"
    walked_away = "walked_away"
    rejected = "rejected"


TERMINAL_STATUSES = {
    SessionStatus.accepted,
    SessionStatus.walked_away,
    SessionStatus.rejected,
}


class PerformanceNote(BaseModel):
    inventory_type: str
    geo: str
    observed_cpm: float = Field(gt=0)
    outcome: str


class OfferTerms(BaseModel):
    cpm: float = Field(gt=0)
    impressions: int = Field(gt=0)
    flight_start: date
    flight_end: date
    quality_score: float = Field(ge=0, le=100)
    brand_safety: BrandSafety
    inventory_type: str
    geo: str
    currency: str = "USD"

    @field_validator("inventory_type", "geo", "currency")
    @classmethod
    def normalize_token(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("must not be empty")
        return cleaned

    @model_validator(mode="after")
    def flight_order(self) -> OfferTerms:
        if self.flight_end < self.flight_start:
            raise ValueError("flight_end must be on or after flight_start")
        return self

    @property
    def estimated_cost(self) -> float:
        return round(self.cpm * self.impressions / 1000, 2)


class CampaignConstraints(BaseModel):
    campaign_id: str
    goal: str
    max_budget: float = Field(gt=0)
    target_cpm: float = Field(gt=0)
    max_cpm: float = Field(gt=0)
    min_quality_score: float = Field(ge=0, le=100)
    min_brand_safety: BrandSafety = BrandSafety.standard
    allowed_inventory_types: list[str] = Field(min_length=1)
    allowed_geos: list[str] = Field(min_length=1)
    flight_start: date
    flight_end: date
    max_turns: int = Field(default=6, ge=1, le=20)
    performance_history: list[PerformanceNote] = Field(default_factory=list)

    @field_validator("allowed_inventory_types", "allowed_geos")
    @classmethod
    def normalize_list(cls, values: list[str]) -> list[str]:
        cleaned = [item.strip() for item in values if item.strip()]
        if not cleaned:
            raise ValueError("must contain at least one value")
        return cleaned

    @model_validator(mode="after")
    def validate_campaign(self) -> CampaignConstraints:
        if self.flight_end < self.flight_start:
            raise ValueError("flight_end must be on or after flight_start")
        if self.target_cpm > self.max_cpm:
            raise ValueError("target_cpm must be less than or equal to max_cpm")
        return self


class NegotiationMessage(BaseModel):
    message_id: str
    session_id: str | None = None
    type: MessageType
    from_agent: str
    to_agent: str = "media-buying-negotiation-agent"
    terms: OfferTerms | None = None
    rationale: str = ""
    signature: str | None = None
    created_at: datetime | None = None

    @model_validator(mode="after")
    def terms_required_for_priced_messages(self) -> NegotiationMessage:
        if self.type in {MessageType.offer, MessageType.counter_offer} and self.terms is None:
            raise ValueError("terms are required for offer and counter_offer messages")
        return self


class NegotiateRequest(BaseModel):
    idempotency_key: str | None = None
    campaign: CampaignConstraints | None = None
    message: NegotiationMessage


class ConstraintViolation(BaseModel):
    code: str
    detail: str


class StrategyDecision(BaseModel):
    action: DecisionAction
    terms: OfferTerms | None = None
    rationale: str
    violations: list[ConstraintViolation] = Field(default_factory=list)
    model: str


class NegotiationTurn(BaseModel):
    turn_index: int
    inbound: NegotiationMessage
    decision: StrategyDecision
    outbound: NegotiationMessage | None = None
    created_at: datetime


class NegotiationSession(BaseModel):
    session_id: str
    status: SessionStatus
    campaign: CampaignConstraints
    turns: list[NegotiationTurn] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime
    outcome: str | None = None


class NegotiateResponse(BaseModel):
    session_id: str
    status: SessionStatus
    decision: DecisionAction
    rationale: str
    response: NegotiationMessage
    violations: list[ConstraintViolation] = Field(default_factory=list)
    model: str
    replayed: bool = False


class HealthResponse(BaseModel):
    status: Literal["ok"]
    store: str
    gemini: str
    pubsub: str


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def message_signing_payload(message: NegotiationMessage) -> dict[str, Any]:
    """Canonical fields covered by the offer signature."""
    payload = message.model_dump(mode="json", exclude={"signature"})
    return payload
