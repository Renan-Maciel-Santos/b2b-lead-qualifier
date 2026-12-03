"""Service shaping scored leads for the leads API and dashboard."""

from typing import Any

from pydantic import ValidationError

from lead_qualifier.core.scoring.strategy import ScoringReasonModel, calculate_max_possible_score
from lead_qualifier.repositories.leads_repo import LeadsRepository


def _validated_reasons(raw_reasons: Any) -> list[dict[str, Any]]:
    """Keep only well-formed reasons; legacy string reasons become neutral entries."""
    reasons: list[dict[str, Any]] = []
    if not isinstance(raw_reasons, list):
        return reasons
    for item in raw_reasons:
        if isinstance(item, dict):
            try:
                reasons.append(ScoringReasonModel.model_validate(item).model_dump())
            except ValidationError:
                continue
        elif isinstance(item, str):
            reasons.append(
                {
                    "rule_type": "exact_match",
                    "field": "legacy",
                    "value": item,
                    "points": 0,
                    "dimension": None,
                }
            )
    return reasons


def _axis_targets(scoring_config: Any) -> dict[str, dict[str, int]] | None:
    """Expose the cap and threshold of each axis so the dashboard can draw both bars."""
    if not isinstance(scoring_config, dict):
        return None
    dimensions = scoring_config.get("dimensions")
    if not isinstance(dimensions, dict):
        return None
    return {
        name: {"cap": int(values["cap"]), "threshold": int(values["threshold"])}
        for name, values in dimensions.items()
        if isinstance(values, dict) and "cap" in values and "threshold" in values
    }


class LeadsService:
    """Builds the leads listing from stored scoring results."""

    def __init__(self, repo: LeadsRepository) -> None:
        """Initialize the service.

        Args:
            repo: Tenant-scoped leads repository.
        """
        self.repo = repo

    async def list_leads(self, limit: int = 100) -> list[dict[str, Any]]:
        """Return recent scored leads with validated reasons and score targets.

        Args:
            limit: Maximum number of leads, newest first.

        Returns:
            list[dict[str, Any]]: Serializable lead records.
        """
        leads = await self.repo.list_recent_results(limit)
        for lead in leads:
            rules = lead.pop("rules", [])
            scoring_config = lead.pop("scoring_config", None)
            lead["max_possible_score"] = calculate_max_possible_score(
                rules if isinstance(rules, list) else [],
                scoring_config if isinstance(scoring_config, dict) else None,
            )
            lead["axes"] = _axis_targets(scoring_config)
            lead["reasons"] = _validated_reasons(lead.pop("audit_trail", []))
            lead["id"] = str(lead["id"])
            if lead.get("confidence") is not None:
                lead["confidence"] = float(lead["confidence"])
            lead["unknown_fields"] = list(lead.get("unknown_fields") or [])
            if hasattr(lead["created_at"], "isoformat"):
                lead["created_at"] = lead["created_at"].isoformat()
        return leads
