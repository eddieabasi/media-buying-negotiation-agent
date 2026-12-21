import json
from pathlib import Path

from app.agent.constraints import counter_terms, evaluate_terms
from app.models.schemas import CampaignConstraints, OfferTerms

CAMPAIGN = CampaignConstraints.model_validate(
    json.loads(Path("tests/fixtures/campaign.json").read_text())
)


def _terms(**overrides) -> OfferTerms:
    payload = {
        "cpm": 28,
        "impressions": 400000,
        "flight_start": "2026-02-01",
        "flight_end": "2026-02-28",
        "quality_score": 88,
        "brand_safety": "premium",
        "inventory_type": "ctv",
        "geo": "US",
    }
    payload.update(overrides)
    return OfferTerms.model_validate(payload)


def test_qualifying_offer_has_no_violations():
    assert evaluate_terms(_terms(), CAMPAIGN) == []


def test_budget_and_cpm_violations():
    terms = _terms(cpm=42, impressions=500000)
    codes = {item.code for item in evaluate_terms(terms, CAMPAIGN)}
    assert codes == {"budget", "max_cpm"}


def test_brand_safety_and_geo_violations():
    terms = _terms(brand_safety="limited", geo="GB")
    codes = {item.code for item in evaluate_terms(terms, CAMPAIGN)}
    assert codes == {"brand_safety", "geo"}


def test_counter_terms_fit_budget_and_max_cpm():
    countered = counter_terms(_terms(cpm=42, impressions=500000), CAMPAIGN)
    assert countered is not None
    assert countered.cpm <= CAMPAIGN.max_cpm
    assert countered.estimated_cost <= CAMPAIGN.max_budget
    assert evaluate_terms(countered, CAMPAIGN) == []


def test_counter_terms_reject_unqualified_inventory():
    assert counter_terms(_terms(brand_safety="limited"), CAMPAIGN) is None
