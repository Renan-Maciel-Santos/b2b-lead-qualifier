"""Marketing agency rule set shared by unit and integration tests (mirrors demo version 3)."""

from typing import Any

AGENCY_RULES: list[dict[str, Any]] = [
    {"type": "knockout", "field": "is_individual", "value": True},
    {"type": "knockout", "field": "role", "values": ["estudante", "estagiario"]},
    {
        "type": "knockout",
        "field": "monthly_ad_spend",
        "max": 999,
        "when": {"service_interest": "trafego_pago"},
    },
    {"type": "range", "field": "monthly_ad_spend", "min": 1000, "max": 4999, "points": 10},
    {"type": "range", "field": "monthly_ad_spend", "min": 5000, "max": 19999, "points": 25},
    {"type": "range", "field": "monthly_ad_spend", "min": 20000, "points": 35},
    {
        "type": "any_of",
        "field": "segment",
        "values": ["ecommerce", "saude", "educacao"],
        "points": 25,
    },
    {"type": "any_of", "field": "segment", "values": ["servicos_b2b", "imobiliario"], "points": 10},
    {
        "type": "any_of",
        "field": "service_interest",
        "values": ["trafego_pago", "social_media", "seo"],
        "points": 20,
    },
    {
        "type": "any_of",
        "field": "service_interest",
        "values": ["site_landing", "branding"],
        "points": 5,
    },
    {"type": "any_of", "field": "role", "values": ["CEO", "Diretor", "Sócio"], "points": 20},
    {"type": "exact_match", "field": "role", "value": "Gerente", "points": 10},
    {
        "type": "exact_match",
        "field": "start_timeframe",
        "value": "this_month",
        "points": 30,
        "dimension": "intent",
    },
    {
        "type": "exact_match",
        "field": "start_timeframe",
        "value": "within_3_months",
        "points": 15,
        "dimension": "intent",
    },
    {
        "type": "exact_match",
        "field": "has_trigger",
        "value": True,
        "points": 20,
        "dimension": "intent",
    },
    {
        "type": "exact_match",
        "field": "came_by_referral",
        "value": True,
        "points": 20,
        "dimension": "intent",
    },
    {
        "type": "exact_match",
        "field": "worked_with_agency_before",
        "value": True,
        "points": 10,
        "dimension": "intent",
    },
]

AGENCY_REQUIRED_SLOTS: list[str] = ["service_interest", "monthly_ad_spend", "start_timeframe"]

AGENCY_SCORING_CONFIG: dict[str, Any] = {
    "dimensions": {
        "fit": {"cap": 100, "threshold": 50},
        "intent": {"cap": 100, "threshold": 30},
    },
    "question_strategy": "required_only",
    "max_questions": 4,
}


def agency_rule_set(**config_overrides: Any) -> dict[str, Any]:
    """Return the agency rule set as the repository would load it."""
    return {
        "id": "33333333-0000-0000-0000-000000000003",
        "rules": AGENCY_RULES,
        "required_slots": AGENCY_REQUIRED_SLOTS,
        "qualification_threshold": 50,
        "scoring_config": {**AGENCY_SCORING_CONFIG, **config_overrides},
    }
