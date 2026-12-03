"""Lead scoring engine executing composite qualification strategies."""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from lead_qualifier.core.enums import Tier
from lead_qualifier.core.logger import logger
from lead_qualifier.core.scoring.strategy import (
    DIMENSIONS,
    ScoringConfigModel,
    ScoringStrategy,
)


@dataclass(frozen=True)
class ScoringResult:
    """Comprehensive scoring evaluation outcome.

    Attributes:
        final_score: Accumulated qualification score (sum of both axes in two-axis mode).
        is_qualified: Whether sales should follow up (tiers A and C in two-axis mode).
        is_knocked_out: Whether an immediate knockout rule triggered disqualification.
        reasons: Chronological audit trail of structured rule evaluation objects.
        fit_score: Capped fit axis score, or None in single-threshold mode.
        intent_score: Capped intent axis score, or None in single-threshold mode.
        tier: Fit x intent quadrant, or None in single-threshold mode or on knockout.
        confidence: Share of point-awarding slots that are known (1.0 when no rule awards points).
        unknown_fields: Point-awarding slots still unknown, sorted by name.
    """

    final_score: int
    is_qualified: bool
    is_knocked_out: bool
    reasons: list[dict[str, Any]]
    fit_score: int | None = None
    intent_score: int | None = None
    tier: Tier | None = None
    confidence: float = 1.0
    unknown_fields: tuple[str, ...] = ()


def tier_for(fit_score: int, intent_score: int, config: ScoringConfigModel) -> Tier:
    """Map both axis scores to their quadrant (ADR 0009).

    Args:
        fit_score: Capped fit score.
        intent_score: Capped intent score.
        config: Two-axis configuration with the threshold of each axis.

    Returns:
        Tier: A (fit and intent), B (fit only), C (intent only) or D (neither).
    """
    high_fit = fit_score >= config.dimensions["fit"].threshold
    high_intent = intent_score >= config.dimensions["intent"].threshold
    if high_fit and high_intent:
        return Tier.A
    if high_fit:
        return Tier.B
    if high_intent:
        return Tier.C
    return Tier.D


class ScoringService:
    """Service evaluating lead attributes against a collection of configured scoring strategies."""

    def __init__(
        self,
        strategies: Sequence[ScoringStrategy],
        qualification_threshold: int = 50,
        scoring_config: ScoringConfigModel | None = None,
    ) -> None:
        """Initialize scoring service.

        Args:
            strategies: Ordered collection of scoring strategies to evaluate.
            qualification_threshold: Minimum total score in single-threshold mode.
            scoring_config: Optional two-axis configuration; when set, tiers replace the threshold.
        """
        self.strategies = strategies
        self.qualification_threshold = qualification_threshold
        self.scoring_config = scoring_config
        # Slots that can add points; unknown knockout-only slots do not make a score less certain
        self.signal_fields = frozenset(s.field for s in strategies if s.max_points > 0)

    def _coverage(self, lead_data: dict[str, Any]) -> tuple[float, tuple[str, ...]]:
        """Return the share of signal slots that are known and the names of the unknown ones."""
        if not self.signal_fields:
            return 1.0, ()
        unknown = tuple(sorted(f for f in self.signal_fields if lead_data.get(f) is None))
        known_share = 1 - len(unknown) / len(self.signal_fields)
        return round(known_share, 2), unknown

    def calculate_score(self, lead_data: dict[str, Any]) -> ScoringResult:
        """Evaluate lead data against active strategies and produce an audit trail.

        Halts evaluation immediately upon encountering a knockout rule without using sentinel scores.

        Args:
            lead_data: Key-value dictionary of extracted lead attributes.

        Returns:
            ScoringResult: Typed outcome with score, verdict, knockout flag, reasons and, in
            two-axis mode, both axis scores and the tier.
        """
        dimension_totals: dict[str, int] = dict.fromkeys(DIMENSIONS, 0)
        audit_trail: list[dict[str, Any]] = []
        is_knocked_out = False

        for strategy in self.strategies:
            res = strategy.evaluate(lead_data)

            if res.is_knockout:
                is_knocked_out = True
                if res.reason_detail is not None:
                    audit_trail.append(res.reason_detail)
                logger.warning(
                    "Lead met knockout criterion; halting rule evaluation early: %s", res.reason
                )
                break

            if res.points != 0:
                dimension_totals[strategy.dimension] += res.points
                if res.reason_detail is not None:
                    audit_trail.append(res.reason_detail)
                logger.info("Scoring rule applied: %s", res.reason)

        confidence, unknown_fields = self._coverage(lead_data)

        if self.scoring_config is None:
            total_score = sum(dimension_totals.values())
            return ScoringResult(
                final_score=total_score,
                is_qualified=not is_knocked_out and total_score >= self.qualification_threshold,
                is_knocked_out=is_knocked_out,
                reasons=audit_trail,
                confidence=confidence,
                unknown_fields=unknown_fields,
            )

        caps = self.scoring_config.dimensions
        fit_score = min(dimension_totals["fit"], caps["fit"].cap)
        intent_score = min(dimension_totals["intent"], caps["intent"].cap)
        tier = None if is_knocked_out else tier_for(fit_score, intent_score, self.scoring_config)
        return ScoringResult(
            final_score=fit_score + intent_score,
            is_qualified=tier in (Tier.A, Tier.C),
            is_knocked_out=is_knocked_out,
            reasons=audit_trail,
            fit_score=fit_score,
            intent_score=intent_score,
            tier=tier,
            confidence=confidence,
            unknown_fields=unknown_fields,
        )
