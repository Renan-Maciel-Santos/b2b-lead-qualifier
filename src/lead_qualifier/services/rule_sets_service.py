"""Business logic for listing and publishing versioned scoring rule sets."""

from typing import Any

from lead_qualifier.core.schemas.rule_sets import (
    CreateRuleSetRequest,
    RuleSetResponse,
    RuleSetsListResponse,
    StrictRuleInput,
)
from lead_qualifier.core.scoring.strategy import parse_rule_set_config, parse_scoring_config
from lead_qualifier.core.slot_questions import ASKABLE_SLOTS
from lead_qualifier.repositories.rule_sets_repo import RuleSetsRepository


def _serialize_rule(rule: StrictRuleInput) -> dict[str, Any]:
    """Dump a validated rule model to clean JSONB matching the scoring engine format."""
    data = rule.model_dump(exclude_none=True)
    # Keep default dimension omitted only for knockout (which has no dimension field)
    return data


def _to_response(row: dict[str, Any]) -> RuleSetResponse:
    """Convert a database row into the API response schema."""
    return RuleSetResponse(
        id=str(row["id"]),
        version=int(row["version"]),
        rules=list(row["rules"]) if row["rules"] else [],
        required_slots=list(row["required_slots"]) if row["required_slots"] else [],
        qualification_threshold=int(row["qualification_threshold"]),
        scoring_config=dict(row["scoring_config"]) if row["scoring_config"] is not None else None,
        is_active=bool(row["is_active"]),
        created_at=row["created_at"].isoformat(),
    )


class RuleSetsService:
    """Orchestrates validation and immutable publication of tenant scoring rule sets."""

    def __init__(self, repo: RuleSetsRepository) -> None:
        """Initialize the service with a tenant-scoped repository.

        Args:
            repo: Tenant-scoped rule sets repository.
        """
        self.repo = repo

    async def list_rule_sets(self, *, can_edit: bool) -> RuleSetsListResponse:
        """Return all rule set versions of the tenant and active version metadata.

        Args:
            can_edit: Whether the caller's API key carries the rules:write scope.

        Returns:
            RuleSetsListResponse: Ordered versions (newest first) and capability metadata.
        """
        rows = await self.repo.list_rule_sets()
        items = [_to_response(row) for row in rows]
        active = next((item.version for item in items if item.is_active), None)
        return RuleSetsListResponse(
            rule_sets=items,
            active_version=active,
            can_edit=can_edit,
            askable_slots=list(ASKABLE_SLOTS.keys()),
        )

    async def publish_rule_set(self, request: CreateRuleSetRequest) -> RuleSetResponse:
        """Validate rules against the scoring engine and publish a new active version.

        Args:
            request: Validated payload defining rules, required slots, and thresholds.

        Returns:
            RuleSetResponse: The newly published active rule set version.
        """
        serialized_rules = [_serialize_rule(rule) for rule in request.rules]
        serialized_config = (
            request.scoring_config.model_dump() if request.scoring_config is not None else None
        )

        # Verify full compatibility with the runtime scoring engine before persisting
        parse_rule_set_config(serialized_rules, request.required_slots)
        parse_scoring_config(serialized_config)

        row = await self.repo.publish_rule_set(
            rules=serialized_rules,
            required_slots=list(request.required_slots),
            qualification_threshold=request.qualification_threshold,
            scoring_config=serialized_config,
        )
        return _to_response(row)
