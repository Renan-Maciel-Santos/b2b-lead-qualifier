"""Unit tests for rule set schemas, validation, and service publishing logic."""

from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
from pydantic import ValidationError

from lead_qualifier.core.schemas.rule_sets import CreateRuleSetRequest
from lead_qualifier.services.rule_sets_service import RuleSetsService


class FakeRuleSetsRepository:
    """In-memory fake repository matching RuleSetsRepository's interface."""

    def __init__(self, initial: list[dict[str, Any]] | None = None) -> None:
        self.rows: list[dict[str, Any]] = list(initial or [])

    async def list_rule_sets(self) -> list[dict[str, Any]]:
        return sorted(self.rows, key=lambda r: int(r["version"]), reverse=True)

    async def publish_rule_set(
        self,
        rules: list[dict[str, Any]],
        required_slots: list[str],
        qualification_threshold: int,
        scoring_config: dict[str, Any] | None,
    ) -> dict[str, Any]:
        for row in self.rows:
            row["is_active"] = False
        next_version = max((int(r["version"]) for r in self.rows), default=0) + 1
        created = {
            "id": uuid4(),
            "version": next_version,
            "rules": rules,
            "required_slots": required_slots,
            "qualification_threshold": qualification_threshold,
            "scoring_config": scoring_config,
            "is_active": True,
            "created_at": datetime(2026, 12, 9, 12, 0, tzinfo=UTC),
        }
        self.rows.append(created)
        return created


def _valid_payload() -> dict[str, Any]:
    return {
        "rules": [
            {"type": "knockout", "field": "is_individual", "value": True},
            {
                "type": "any_of",
                "field": "segment",
                "values": ["ecommerce", "saude"],
                "points": 25,
                "dimension": "fit",
            },
            {
                "type": "exact_match",
                "field": "role",
                "value": "CEO",
                "points": 20,
                "dimension": "fit",
            },
            {
                "type": "range",
                "field": "monthly_ad_spend",
                "min": 5000,
                "max": 19999,
                "points": 25,
                "dimension": "fit",
            },
            {
                "type": "exact_match",
                "field": "start_timeframe",
                "value": "this_month",
                "points": 30,
                "dimension": "intent",
            },
        ],
        "required_slots": ["service_interest", "monthly_ad_spend", "start_timeframe"],
        "qualification_threshold": 50,
        "scoring_config": {
            "dimensions": {
                "fit": {"cap": 100, "threshold": 50},
                "intent": {"cap": 100, "threshold": 30},
            },
            "question_strategy": "impact",
            "max_questions": 4,
        },
    }


@pytest.mark.asyncio
async def test_service_publishes_sequential_immutable_versions() -> None:
    """Verify publishing increments version, activates the new one, and deactivates the old one."""
    repo = FakeRuleSetsRepository()
    service = RuleSetsService(repo)  # type: ignore[arg-type]

    first = await service.publish_rule_set(CreateRuleSetRequest.model_validate(_valid_payload()))
    assert first.version == 1
    assert first.is_active is True

    second_payload = _valid_payload()
    second_payload["rules"].append(
        {
            "type": "exact_match",
            "field": "came_by_referral",
            "value": True,
            "points": 20,
            "dimension": "intent",
        }
    )
    second = await service.publish_rule_set(CreateRuleSetRequest.model_validate(second_payload))
    assert second.version == 2
    assert second.is_active is True

    listing = await service.list_rule_sets(can_edit=True)
    assert listing.active_version == 2
    assert listing.can_edit is True
    assert [rs.version for rs in listing.rule_sets] == [2, 1]
    assert listing.rule_sets[0].is_active is True
    assert listing.rule_sets[1].is_active is False


def test_request_rejects_unknown_extra_fields() -> None:
    """Verify extra='forbid' rejects unexpected top-level and nested rule keys."""
    payload = _valid_payload()
    payload["unexpected_key"] = "malicious"
    with pytest.raises(ValidationError):
        CreateRuleSetRequest.model_validate(payload)

    nested_payload = _valid_payload()
    nested_payload["rules"][1]["extra_rule_key"] = 123
    with pytest.raises(ValidationError):
        CreateRuleSetRequest.model_validate(nested_payload)


def test_request_rejects_unknown_slot_and_unaskable_required_slot() -> None:
    """Verify unknown rule fields and unaskable required slots are rejected."""
    bad_field = _valid_payload()
    bad_field["rules"][1]["field"] = "non_existent_slot"
    with pytest.raises(ValidationError, match="not a valid LeadSlots field"):
        CreateRuleSetRequest.model_validate(bad_field)

    unaskable = _valid_payload()
    unaskable["required_slots"] = ["came_by_referral"]
    with pytest.raises(ValidationError, match="cannot be required"):
        CreateRuleSetRequest.model_validate(unaskable)


def test_request_rejects_inverted_range_and_unreachable_threshold() -> None:
    """Verify inverted numeric ranges and thresholds above axis cap fail validation."""
    inverted = _valid_payload()
    inverted["rules"][3] = {
        "type": "range",
        "field": "monthly_ad_spend",
        "min": 20000,
        "max": 5000,
        "points": 25,
        "dimension": "fit",
    }
    with pytest.raises(ValidationError, match="min <= max"):
        CreateRuleSetRequest.model_validate(inverted)

    bad_threshold = _valid_payload()
    bad_threshold["scoring_config"]["dimensions"]["fit"] = {"cap": 50, "threshold": 80}
    with pytest.raises(ValidationError, match="threshold cannot exceed cap"):
        CreateRuleSetRequest.model_validate(bad_threshold)


def test_dashboard_template_has_no_innerhtml_and_preserves_leads_tbody() -> None:
    """Verify dashboard.html obeys anti-XSS rules and keeps the empty leads table skeleton."""
    template = Path("src/lead_qualifier/templates/dashboard.html").read_text(encoding="utf-8")
    assert "innerHTML" not in template
    assert '<tbody id="leadsTableBody">\n                    </tbody>' in template
    assert "rulesView" in template
    assert "/v1/rule-sets" in template
