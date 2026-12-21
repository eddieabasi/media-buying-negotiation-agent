import json
from pathlib import Path

import pytest

from app.agent.strategy import MockStrategyModel, guard_decision
from app.models.schemas import (
    CampaignConstraints,
    DecisionAction,
    OfferTerms,
    StrategyDecision,
)

CAMPAIGN = CampaignConstraints.model_validate(
    json.loads(Path("tests/fixtures/campaign.json").read_text())
)


def _offer(**overrides) -> OfferTerms:
    payload = {
        "cpm": 42,
        "impressions": 500000,
        "flight_start": "2026-02-01",
        "flight_end": "2026-02-28",
        "quality_score": 88,
        "brand_safety": "premium",
        "inventory_type": "ctv",
        "geo": "US",
    }
    payload.update(overrides)
    return OfferTerms.model_validate(payload)


@pytest.mark.asyncio
async def test_mock_strategy_counters_an_opening_offer_outside_constraints():
    decision = await MockStrategyModel().decide(CAMPAIGN, _offer(), [])
    assert decision.action == DecisionAction.counter
    assert decision.terms is not None
    assert decision.terms.cpm <= CAMPAIGN.max_cpm
    assert decision.terms.estimated_cost <= CAMPAIGN.max_budget


@pytest.mark.asyncio
async def test_mock_strategy_accepts_a_later_offer_inside_constraints():
    history = [object()]
    decision = await MockStrategyModel().decide(
        CAMPAIGN,
        _offer(cpm=32, impressions=450000),
        history,  # type: ignore[arg-type]
    )
    assert decision.action == DecisionAction.accept


@pytest.mark.asyncio
async def test_mock_strategy_walks_away_from_unsafe_inventory():
    decision = await MockStrategyModel().decide(
        CAMPAIGN,
        _offer(brand_safety="limited", cpm=28, impressions=200000),
        [],
    )
    assert decision.action == DecisionAction.walk_away


def test_guardrail_blocks_accept_outside_constraints():
    guarded = guard_decision(
        StrategyDecision(
            action=DecisionAction.accept,
            rationale="model wanted to accept",
            model="vertex-gemini",
        ),
        CAMPAIGN,
        _offer(),
        [],
    )
    assert guarded.action == DecisionAction.counter
    assert guarded.terms is not None
    assert guarded.terms.estimated_cost <= CAMPAIGN.max_budget
