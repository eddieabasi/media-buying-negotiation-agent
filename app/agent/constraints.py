"""Hard campaign constraints applied before and after model strategy."""

from __future__ import annotations

from app.models.schemas import (
    BRAND_SAFETY_RANK,
    CampaignConstraints,
    ConstraintViolation,
    OfferTerms,
)


def evaluate_terms(terms: OfferTerms, campaign: CampaignConstraints) -> list[ConstraintViolation]:
    violations: list[ConstraintViolation] = []

    if terms.estimated_cost > campaign.max_budget:
        violations.append(
            ConstraintViolation(
                code="budget",
                detail=(
                    f"estimated cost {terms.estimated_cost} exceeds budget {campaign.max_budget}"
                ),
            )
        )
    if terms.cpm > campaign.max_cpm:
        violations.append(
            ConstraintViolation(
                code="max_cpm",
                detail=f"CPM {terms.cpm} exceeds max CPM {campaign.max_cpm}",
            )
        )
    if terms.quality_score < campaign.min_quality_score:
        violations.append(
            ConstraintViolation(
                code="quality",
                detail=(
                    f"quality score {terms.quality_score} is below minimum "
                    f"{campaign.min_quality_score}"
                ),
            )
        )
    if BRAND_SAFETY_RANK[terms.brand_safety] < BRAND_SAFETY_RANK[campaign.min_brand_safety]:
        violations.append(
            ConstraintViolation(
                code="brand_safety",
                detail=(
                    f"brand safety {terms.brand_safety.value} is below required "
                    f"{campaign.min_brand_safety.value}"
                ),
            )
        )
    allowed_types = {item.lower() for item in campaign.allowed_inventory_types}
    if terms.inventory_type.lower() not in allowed_types:
        violations.append(
            ConstraintViolation(
                code="inventory_type",
                detail=f"inventory type {terms.inventory_type} is outside the campaign",
            )
        )
    allowed_geos = {item.upper() for item in campaign.allowed_geos}
    if terms.geo.upper() not in allowed_geos:
        violations.append(
            ConstraintViolation(
                code="geo",
                detail=f"geo {terms.geo} is outside the campaign",
            )
        )
    if terms.flight_end < campaign.flight_start or terms.flight_start > campaign.flight_end:
        violations.append(
            ConstraintViolation(
                code="flight",
                detail="offer flight does not overlap the campaign flight",
            )
        )
    return violations


def flights_overlap(terms: OfferTerms, campaign: CampaignConstraints) -> bool:
    return not (terms.flight_end < campaign.flight_start or terms.flight_start > campaign.flight_end)


def counter_terms(terms: OfferTerms, campaign: CampaignConstraints) -> OfferTerms | None:
    """Build a counter-offer that stays inside hard constraints when possible."""
    if terms.quality_score < campaign.min_quality_score:
        return None
    if BRAND_SAFETY_RANK[terms.brand_safety] < BRAND_SAFETY_RANK[campaign.min_brand_safety]:
        return None
    if terms.inventory_type.lower() not in {item.lower() for item in campaign.allowed_inventory_types}:
        return None
    if terms.geo.upper() not in {item.upper() for item in campaign.allowed_geos}:
        return None
    if not flights_overlap(terms, campaign):
        return None

    target_cpm = min(campaign.target_cpm, campaign.max_cpm)
    proposed_cpm = min(terms.cpm, campaign.max_cpm)
    if proposed_cpm > target_cpm:
        proposed_cpm = round((proposed_cpm + target_cpm) / 2, 2)
    proposed_cpm = min(proposed_cpm, campaign.max_cpm)

    max_impressions = int(campaign.max_budget * 1000 / proposed_cpm)
    proposed_impressions = min(terms.impressions, max_impressions)
    if proposed_impressions <= 0:
        return None

    flight_start = max(terms.flight_start, campaign.flight_start)
    flight_end = min(terms.flight_end, campaign.flight_end)
    countered = terms.model_copy(
        update={
            "cpm": proposed_cpm,
            "impressions": proposed_impressions,
            "flight_start": flight_start,
            "flight_end": flight_end,
        }
    )
    if evaluate_terms(countered, campaign):
        return None
    return countered
