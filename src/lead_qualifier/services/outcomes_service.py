"""Records real outcomes and turns them into a calibration report (ADR 0009)."""

from typing import Any
from uuid import UUID

from lead_qualifier.core.schemas.outcomes import (
    CalibrationReport,
    OutcomeRequest,
    OutcomeResponse,
    RateRow,
    RuleRow,
    TierRow,
)
from lead_qualifier.repositories.outcomes_repo import OutcomesRepository

# Below this many outcomes, win rates are too noisy to justify changing weights
MIN_OUTCOMES_FOR_CALIBRATION = 30


def _rate(won: int, with_outcome: int) -> float | None:
    return round(won / with_outcome, 3) if with_outcome else None


def _rate_fields(row: dict[str, Any]) -> dict[str, Any]:
    leads, with_outcome, won = int(row["leads"]), int(row["with_outcome"]), int(row["won"])
    return {
        "leads": leads,
        "with_outcome": with_outcome,
        "won": won,
        "win_rate": _rate(won, with_outcome),
    }


class OutcomesService:
    """Business rules for outcomes and calibration; persistence stays in the repository."""

    def __init__(self, repo: OutcomesRepository) -> None:
        """Initialize the service.

        Args:
            repo: Tenant-scoped outcomes repository.
        """
        self.repo = repo

    async def record(self, scoring_result_id: UUID, request: OutcomeRequest) -> OutcomeResponse:
        """Record the real outcome of a scored lead.

        Args:
            scoring_result_id: Scoring result the outcome refers to.
            request: Outcome and optional note.

        Returns:
            OutcomeResponse: Stored outcome.
        """
        reason = request.reason.strip() if request.reason else None
        row = await self.repo.record_outcome(scoring_result_id, request.outcome, reason or None)
        return OutcomeResponse(
            scoring_result_id=str(row["scoring_result_id"]),
            outcome=row["outcome"],
            reason=row["reason"],
            recorded_at=row["recorded_at"].isoformat(),
        )

    async def calibration(self) -> CalibrationReport:
        """Build win rates per tier and per rule, with the overall rate as the baseline.

        Returns:
            CalibrationReport: Counts and rates; `enough_data` tells whether to act on them.
        """
        tier_rows = await self.repo.counts_by_tier()
        rule_rows = await self.repo.counts_by_rule()

        overall_counts = {
            key: sum(int(row[key]) for row in tier_rows) for key in ("leads", "with_outcome", "won")
        }
        overall = RateRow(**_rate_fields(overall_counts))

        by_rule: list[RuleRow] = []
        for row in rule_rows:
            fields = _rate_fields(row)
            lift = (
                round((fields["win_rate"] - overall.win_rate) * 100, 1)
                if fields["win_rate"] is not None and overall.win_rate is not None
                else None
            )
            by_rule.append(
                RuleRow(
                    rule_type=str(row["rule_type"]),
                    field=str(row["field"]),
                    value=str(row["value"]),
                    lift=lift,
                    **fields,
                )
            )

        return CalibrationReport(
            overall=overall,
            by_tier=[TierRow(tier=row["tier"], **_rate_fields(row)) for row in tier_rows],
            by_rule=by_rule,
            enough_data=overall.with_outcome >= MIN_OUTCOMES_FOR_CALIBRATION,
        )
