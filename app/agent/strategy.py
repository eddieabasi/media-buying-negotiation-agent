"""Gemini and mock strategy generation, with constraint guardrails."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Protocol

from app.agent.constraints import counter_terms, evaluate_terms
from app.config import Settings
from app.models.schemas import (
    CampaignConstraints,
    DecisionAction,
    NegotiationTurn,
    OfferTerms,
    StrategyDecision,
)

PROMPT_PATH = Path(__file__).resolve().parent.parent / "prompts" / "strategy.md"
MAX_HISTORY_TURNS = 4


class StrategyModel(Protocol):
    name: str

    async def decide(
        self,
        campaign: CampaignConstraints,
        offer: OfferTerms,
        history: list[NegotiationTurn],
    ) -> StrategyDecision: ...


class MockStrategyModel:
    """Deterministic strategy used by local runs and tests."""

    name = "mock-gemini"

    async def decide(
        self,
        campaign: CampaignConstraints,
        offer: OfferTerms,
        history: list[NegotiationTurn],
    ) -> StrategyDecision:
        violations = evaluate_terms(offer, campaign)
        turn_number = len(history) + 1
        if not violations and (
            offer.cpm <= campaign.target_cpm
            or (turn_number >= 2 and offer.cpm <= campaign.max_cpm)
        ):
            return StrategyDecision(
                action=DecisionAction.accept,
                rationale=(
                    f"Offer CPM {offer.cpm} and estimated cost {offer.estimated_cost} "
                    "fit the campaign constraints."
                ),
                model=self.name,
            )

        proposed = counter_terms(offer, campaign)
        if proposed is not None and turn_number < campaign.max_turns:
            return StrategyDecision(
                action=DecisionAction.counter,
                terms=proposed,
                rationale=(
                    f"Counter at CPM {proposed.cpm} for {proposed.impressions} impressions "
                    f"to stay within budget {campaign.max_budget} and max CPM {campaign.max_cpm}."
                ),
                violations=violations,
                model=self.name,
            )

        detail = "; ".join(item.detail for item in violations) or "no acceptable counter remains"
        return StrategyDecision(
            action=DecisionAction.walk_away,
            rationale=f"Walking away: {detail}.",
            violations=violations,
            model=self.name,
        )


class VertexStrategyModel:
    """Vertex AI Gemini strategy model."""

    name = "vertex-gemini"

    def __init__(self, settings: Settings) -> None:
        if not settings.google_cloud_project:
            raise ValueError("GOOGLE_CLOUD_PROJECT is required for Vertex Gemini")
        self._settings = settings
        self._prompt = PROMPT_PATH.read_text(encoding="utf-8")

    async def decide(
        self,
        campaign: CampaignConstraints,
        offer: OfferTerms,
        history: list[NegotiationTurn],
    ) -> StrategyDecision:
        from google import genai
        from google.genai import types

        client = genai.Client(
            vertexai=True,
            project=self._settings.google_cloud_project,
            location=self._settings.google_cloud_location,
        )
        response = await client.aio.models.generate_content(
            model=self._settings.gemini_model,
            contents=build_strategy_prompt(self._prompt, campaign, offer, history),
            config=types.GenerateContentConfig(
                temperature=0.2,
                response_mime_type="application/json",
            ),
        )
        payload = json.loads(response.text or "{}")
        action = DecisionAction(payload["action"])
        terms = OfferTerms.model_validate(payload["terms"]) if payload.get("terms") else None
        return StrategyDecision(
            action=action,
            terms=terms,
            rationale=str(payload.get("rationale") or "Model returned no rationale."),
            model=self.name,
        )


def build_strategy_prompt(
    instructions: str,
    campaign: CampaignConstraints,
    offer: OfferTerms,
    history: list[NegotiationTurn],
) -> str:
    recent = history[-MAX_HISTORY_TURNS:]
    history_payload = [
        {
            "turn_index": turn.turn_index,
            "inbound_type": turn.inbound.type.value,
            "inbound_terms": turn.inbound.terms.model_dump(mode="json") if turn.inbound.terms else None,
            "decision": turn.decision.action.value,
            "outbound_terms": (
                turn.outbound.terms.model_dump(mode="json")
                if turn.outbound and turn.outbound.terms
                else None
            ),
        }
        for turn in recent
    ]
    body = {
        "campaign": campaign.model_dump(mode="json"),
        "current_offer": offer.model_dump(mode="json"),
        "estimated_cost": offer.estimated_cost,
        "recent_turns": history_payload,
    }
    return instructions + "\n\nNegotiation context:\n" + json.dumps(body, indent=2)


def guard_decision(
    decision: StrategyDecision,
    campaign: CampaignConstraints,
    offer: OfferTerms,
    history: list[NegotiationTurn],
) -> StrategyDecision:
    """Keep the model from accepting or countering outside hard constraints."""
    violations = evaluate_terms(offer, campaign)
    turn_number = len(history) + 1

    if decision.action == DecisionAction.accept:
        if violations:
            fallback = counter_terms(offer, campaign)
            if fallback is not None and turn_number < campaign.max_turns:
                return StrategyDecision(
                    action=DecisionAction.counter,
                    terms=fallback,
                    rationale=(
                        "Model accept was blocked by campaign constraints. "
                        + "; ".join(item.detail for item in violations)
                    ),
                    violations=violations,
                    model=decision.model,
                )
            return StrategyDecision(
                action=DecisionAction.walk_away,
                rationale=(
                    "Model accept was blocked and no valid counter remains. "
                    + "; ".join(item.detail for item in violations)
                ),
                violations=violations,
                model=decision.model,
            )
        return decision.model_copy(update={"violations": []})

    if decision.action == DecisionAction.counter:
        proposed = decision.terms
        if proposed is None or evaluate_terms(proposed, campaign) or turn_number >= campaign.max_turns:
            fallback = counter_terms(offer, campaign)
            if fallback is None or turn_number >= campaign.max_turns:
                return StrategyDecision(
                    action=DecisionAction.walk_away,
                    rationale="No counter-offer stays inside the campaign constraints.",
                    violations=violations,
                    model=decision.model,
                )
            proposed = fallback
        return decision.model_copy(update={"terms": proposed, "violations": violations})

    return decision.model_copy(update={"violations": violations})


def build_strategy_model(settings: Settings) -> StrategyModel:
    if settings.gemini_provider == "vertex":
        return VertexStrategyModel(settings)
    return MockStrategyModel()
