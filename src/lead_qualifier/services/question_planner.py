"""Chooses the next optional question by how much its answer could change the decision (ADR 0009)."""

from collections.abc import Collection, Sequence
from dataclasses import dataclass
from typing import Any

from lead_qualifier.core.scoring.strategy import (
    DIMENSIONS,
    KnockoutStrategy,
    ScoringConfigModel,
    ScoringStrategy,
)
from lead_qualifier.core.slot_questions import ASKABLE_SLOTS
from lead_qualifier.services.scoring_service import ScoringService, tier_for


@dataclass(frozen=True)
class QuestionImpact:
    """How much asking for one slot could change the outcome.

    Attributes:
        slot: Askable slot name.
        best_case_points: Largest number of points the answer could add across both axes.
        can_knock_out: Whether some answer would disqualify the lead.
        changes_tier: Whether the best-case answer moves the lead to another tier.
    """

    slot: str
    best_case_points: int
    can_knock_out: bool
    changes_tier: bool

    @property
    def is_worth_asking(self) -> bool:
        """A question is only worth a turn if its answer could change what happens to the lead."""
        return self.changes_tier or self.can_knock_out


class QuestionPlanner:
    """Deterministic planner for optional questions; the LLM never decides what to ask."""

    def __init__(
        self,
        strategies: Sequence[ScoringStrategy],
        scoring_config: ScoringConfigModel,
    ) -> None:
        """Initialize the planner.

        Args:
            strategies: Scoring strategies of the active rule set.
            scoring_config: Two-axis configuration with caps, thresholds and the question budget.
        """
        self.strategies = strategies
        self.scoring_config = scoring_config
        self.scoring = ScoringService(strategies, scoring_config=scoring_config)

    def impact_of(self, slot: str, lead_data: dict[str, Any]) -> QuestionImpact:
        """Estimate the effect of asking for a slot given what is already known.

        Args:
            slot: Askable slot that is still unknown.
            lead_data: Slots collected so far.

        Returns:
            QuestionImpact: Best-case points, knockout possibility and tier change.
        """
        current = self.scoring.calculate_score(lead_data)
        best_by_dimension: dict[str, int] = dict.fromkeys(DIMENSIONS, 0)
        can_knock_out = False

        for strategy in self.strategies:
            if strategy.field != slot or not _conditions_could_hold(strategy, lead_data):
                continue
            if isinstance(strategy, KnockoutStrategy):
                can_knock_out = True
            else:
                # Rules on one slot are alternatives: a single answer matches at most the best one
                best_by_dimension[strategy.dimension] = max(
                    best_by_dimension[strategy.dimension], strategy.max_points
                )

        caps = self.scoring_config.dimensions
        best_fit = min((current.fit_score or 0) + best_by_dimension["fit"], caps["fit"].cap)
        best_intent = min(
            (current.intent_score or 0) + best_by_dimension["intent"], caps["intent"].cap
        )
        best_tier = tier_for(best_fit, best_intent, self.scoring_config)
        return QuestionImpact(
            slot=slot,
            best_case_points=sum(best_by_dimension.values()),
            can_knock_out=can_knock_out,
            changes_tier=current.tier is not None and best_tier != current.tier,
        )

    def next_question(
        self,
        lead_data: dict[str, Any],
        asked_slots: Collection[str],
    ) -> str | None:
        """Return the optional slot to ask next, or None when no question could change the outcome.

        Args:
            lead_data: Slots collected so far (required slots already complete).
            asked_slots: Slots the assistant has already asked for in this conversation.

        Returns:
            str | None: Slot name, or None to finish the conversation now.
        """
        if len(asked_slots) >= self.scoring_config.max_questions:
            return None

        referenced = {strategy.field for strategy in self.strategies}
        candidates = [
            self.impact_of(slot, lead_data)
            for slot in ASKABLE_SLOTS
            if slot in referenced and slot not in asked_slots and lead_data.get(slot) is None
        ]
        worth_asking = [impact for impact in candidates if impact.is_worth_asking]
        if not worth_asking:
            return None
        # Largest possible swing first; registry order breaks ties so the choice is reproducible
        best = max(worth_asking, key=lambda impact: (impact.best_case_points, impact.can_knock_out))
        return best.slot


def _conditions_could_hold(strategy: ScoringStrategy, lead_data: dict[str, Any]) -> bool:
    """A rule can still apply if each of its conditions is either unknown or already satisfied."""
    for slot, expected in (strategy.when or {}).items():
        value = lead_data.get(slot)
        if value is not None and value != expected:
            return False
    return True
