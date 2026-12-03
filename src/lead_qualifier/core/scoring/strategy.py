"""Scoring strategies implementing pluggable qualification logic (Strategy Pattern)."""

from abc import ABC, abstractmethod
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field, TypeAdapter, field_validator, model_validator

from lead_qualifier.core.schemas.slots import LeadSlots
from lead_qualifier.core.slot_questions import ASKABLE_SLOTS

Dimension = Literal["fit", "intent"]
DIMENSIONS: tuple[Dimension, ...] = ("fit", "intent")


class ScoringReasonModel(BaseModel):
    """Structured breakdown of an individual rule evaluation justification."""

    rule_type: Literal["exact_match", "any_of", "range", "knockout"]
    field: str
    value: Any
    points: int
    # Absent in results recorded before ADR 0009; treated as "fit" by readers
    dimension: Dimension | None = None


@dataclass(frozen=True)
class StrategyResult:
    """Outcome of an individual scoring strategy evaluation.

    Attributes:
        points: Integer delta to add to the cumulative lead score.
        reason: Explanation of the evaluation decision for the audit trail.
        is_knockout: Flag indicating whether this rule immediately disqualifies the lead.
        reason_detail: Structured dictionary with {rule_type, field, value, points, dimension} or None.
    """

    points: int = 0
    reason: str = ""
    is_knockout: bool = False
    reason_detail: dict[str, Any] | None = None


def _conditions_met(lead_data: Mapping[str, Any], when: Mapping[str, Any] | None) -> bool:
    """Return True when every condition slot equals its expected value (or no condition is set)."""
    if not when:
        return True
    return all(lead_data.get(slot) == expected for slot, expected in when.items())


def _as_number(value: Any) -> float | None:
    """Convert a slot value to a number for range comparisons, ignoring booleans and text."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return float(value)


def _within(value: Any, minimum: float | None, maximum: float | None) -> bool:
    """Check inclusive numeric bounds; unknown or non-numeric values never match."""
    number = _as_number(value)
    if number is None:
        return False
    if minimum is not None and number < minimum:
        return False
    return not (maximum is not None and number > maximum)


class ScoringStrategy(ABC):
    """Abstract base class for all lead qualification scoring rules."""

    field: str
    dimension: Dimension = "fit"
    when: Mapping[str, Any] | None = None

    @abstractmethod
    def evaluate(self, lead_data: dict[str, Any]) -> StrategyResult:
        """Evaluate lead attributes and return a structured evaluation result.

        Args:
            lead_data: Key-value dictionary of extracted lead properties.

        Returns:
            StrategyResult: Score points, explanation, and knockout indicator.
        """

    @property
    def max_points(self) -> int:
        """Largest number of points this rule can award (0 for knockouts)."""
        return 0

    def condition_fields(self) -> set[str]:
        """Slots this rule reads, including the slots in its `when` condition."""
        return {self.field, *(self.when or {}).keys()}

    def _awarded(self, rule_type: str, value: Any, points: int) -> StrategyResult:
        return StrategyResult(
            points=points,
            reason=f"Awarded {points} pts ({self.dimension}): '{self.field}' equals '{value}'"
            if rule_type == "exact_match"
            else f"Awarded {points} pts ({self.dimension}): '{self.field}' value '{value}' matched {rule_type}",
            is_knockout=False,
            reason_detail={
                "rule_type": rule_type,
                "field": self.field,
                "value": value,
                "points": points,
                "dimension": self.dimension,
            },
        )


class KnockoutStrategy(ScoringStrategy):
    """Disqualifying strategy marking the lead as knocked out on restricted values."""

    def __init__(
        self,
        field: str,
        knockout_value: Any = None,
        *,
        values: list[Any] | None = None,
        minimum: float | None = None,
        maximum: float | None = None,
        when: Mapping[str, Any] | None = None,
    ) -> None:
        """Initialize the knockout rule.

        Exactly one matching form is used: a single value, a list of values, or numeric bounds.

        Args:
            field: Name of the lead slot/attribute to inspect.
            knockout_value: Prohibited value triggering immediate disqualification.
            values: Any of these values triggers disqualification.
            minimum: Inclusive lower bound of the prohibited numeric range.
            maximum: Inclusive upper bound of the prohibited numeric range.
            when: Optional slot conditions that must hold for the knockout to apply.
        """
        self.field = field
        self.knockout_value = knockout_value
        self.values = values
        self.minimum = minimum
        self.maximum = maximum
        self.when = when

    def _matches(self, value: Any) -> bool:
        if value is None:
            return False
        if self.values is not None:
            return value in self.values
        if self.minimum is not None or self.maximum is not None:
            return _within(value, self.minimum, self.maximum)
        return bool(value == self.knockout_value)

    def evaluate(self, lead_data: dict[str, Any]) -> StrategyResult:
        """Check whether the lead property matches the knockout criterion."""
        value = lead_data.get(self.field)
        if not _conditions_met(lead_data, self.when) or not self._matches(value):
            return StrategyResult()
        return StrategyResult(
            points=0,
            reason=f"Disqualified: '{self.field}' matches restricted value '{value}'",
            is_knockout=True,
            reason_detail={
                "rule_type": "knockout",
                "field": self.field,
                "value": value,
                "points": 0,
                "dimension": None,
            },
        )


class ExactMatchStrategy(ScoringStrategy):
    """Strategy awarding points when a lead attribute matches a target value."""

    def __init__(
        self,
        field: str,
        target_value: Any,
        points: int,
        *,
        dimension: Dimension = "fit",
        when: Mapping[str, Any] | None = None,
    ) -> None:
        """Initialize exact match rule.

        Args:
            field: Name of the lead slot/attribute to inspect.
            target_value: Desired target value.
            points: Score awarded when the value matches.
            dimension: Axis the points count towards (ADR 0009).
            when: Optional slot conditions that must hold for the rule to apply.
        """
        self.field = field
        self.target_value = target_value
        self.points = points
        self.dimension = dimension
        self.when = when

    @property
    def max_points(self) -> int:
        """Points awarded on a match."""
        return self.points

    def evaluate(self, lead_data: dict[str, Any]) -> StrategyResult:
        """Evaluate equality against target value and award points on match."""
        value = lead_data.get(self.field)
        if value is None or value != self.target_value or not _conditions_met(lead_data, self.when):
            return StrategyResult()
        return self._awarded("exact_match", self.target_value, self.points)


class AnyOfStrategy(ScoringStrategy):
    """Strategy awarding points when a lead attribute is one of several accepted values."""

    def __init__(
        self,
        field: str,
        values: list[Any],
        points: int,
        *,
        dimension: Dimension = "fit",
        when: Mapping[str, Any] | None = None,
    ) -> None:
        """Initialize the list rule.

        Args:
            field: Name of the lead slot/attribute to inspect.
            values: Accepted values.
            points: Score awarded when the value is in the list.
            dimension: Axis the points count towards (ADR 0009).
            when: Optional slot conditions that must hold for the rule to apply.
        """
        self.field = field
        self.values = values
        self.points = points
        self.dimension = dimension
        self.when = when

    @property
    def max_points(self) -> int:
        """Points awarded on a match."""
        return self.points

    def evaluate(self, lead_data: dict[str, Any]) -> StrategyResult:
        """Award points when the value is one of the accepted values."""
        value = lead_data.get(self.field)
        if value is None or value not in self.values or not _conditions_met(lead_data, self.when):
            return StrategyResult()
        return self._awarded("any_of", value, self.points)


class RangeStrategy(ScoringStrategy):
    """Strategy awarding points when a numeric lead attribute falls within inclusive bounds."""

    def __init__(
        self,
        field: str,
        points: int,
        *,
        minimum: float | None = None,
        maximum: float | None = None,
        dimension: Dimension = "fit",
        when: Mapping[str, Any] | None = None,
    ) -> None:
        """Initialize the range rule.

        Args:
            field: Name of the numeric lead slot to inspect.
            points: Score awarded when the value is within bounds.
            minimum: Inclusive lower bound, or None for no lower bound.
            maximum: Inclusive upper bound, or None for no upper bound.
            dimension: Axis the points count towards (ADR 0009).
            when: Optional slot conditions that must hold for the rule to apply.
        """
        self.field = field
        self.points = points
        self.minimum = minimum
        self.maximum = maximum
        self.dimension = dimension
        self.when = when

    @property
    def max_points(self) -> int:
        """Points awarded on a match."""
        return self.points

    def evaluate(self, lead_data: dict[str, Any]) -> StrategyResult:
        """Award points when the numeric value is within the configured bounds."""
        value = lead_data.get(self.field)
        if not _within(value, self.minimum, self.maximum) or not _conditions_met(
            lead_data, self.when
        ):
            return StrategyResult()
        return self._awarded("range", value, self.points)


class _RuleBase(BaseModel):
    """Fields shared by every rule definition."""

    field: str
    when: dict[str, Any] | None = None


class KnockoutRuleModel(_RuleBase):
    """Schema definition for a knockout scoring rule."""

    type: Literal["knockout"]
    value: Any = None
    values: list[Any] | None = None
    min: float | None = None
    max: float | None = None

    @model_validator(mode="before")
    @classmethod
    def require_one_matcher(cls, data: Any) -> Any:
        """Require exactly one matching form so a knockout never silently matches nothing."""
        if isinstance(data, dict):
            forms = [
                "value" in data,
                data.get("values") is not None,
                data.get("min") is not None or data.get("max") is not None,
            ]
            if sum(forms) != 1:
                raise ValueError("knockout rules need exactly one of: value, values, or min/max.")
        return data


class ExactMatchRuleModel(_RuleBase):
    """Schema definition for an exact match scoring rule."""

    type: Literal["exact_match"]
    value: Any
    points: int
    dimension: Dimension = "fit"


class AnyOfRuleModel(_RuleBase):
    """Schema definition for a rule matching any value in a list."""

    type: Literal["any_of"]
    values: list[Any] = Field(min_length=1)
    points: int
    dimension: Dimension = "fit"


class RangeRuleModel(_RuleBase):
    """Schema definition for a rule matching a numeric range with inclusive bounds."""

    type: Literal["range"]
    min: float | None = None
    max: float | None = None
    points: int
    dimension: Dimension = "fit"

    @model_validator(mode="after")
    def require_valid_bounds(self) -> "RangeRuleModel":
        """Require at least one bound and a non-inverted interval."""
        if self.min is None and self.max is None:
            raise ValueError("range rules need min, max, or both.")
        if self.min is not None and self.max is not None and self.min > self.max:
            raise ValueError("range rules need min <= max.")
        return self


RuleConfig = Annotated[
    KnockoutRuleModel | ExactMatchRuleModel | AnyOfRuleModel | RangeRuleModel,
    Field(discriminator="type"),
]


class DimensionConfigModel(BaseModel):
    """Cap and threshold of one scoring axis."""

    cap: int = Field(gt=0)
    threshold: int = Field(ge=0)

    @model_validator(mode="after")
    def threshold_reachable(self) -> "DimensionConfigModel":
        """Reject thresholds that the cap makes impossible to reach."""
        if self.threshold > self.cap:
            raise ValueError("threshold cannot exceed cap.")
        return self


class ScoringConfigModel(BaseModel):
    """Optional two-axis configuration of a rule set (ADR 0009)."""

    dimensions: dict[Dimension, DimensionConfigModel]
    question_strategy: Literal["required_only", "impact"] = "required_only"
    max_questions: int = Field(default=4, ge=1, le=10)

    @field_validator("dimensions")
    @classmethod
    def both_dimensions(
        cls, v: dict[Dimension, DimensionConfigModel]
    ) -> dict[Dimension, DimensionConfigModel]:
        """Require both axes, because tiers are a fit x intent matrix."""
        if set(v) != set(DIMENSIONS):
            raise ValueError("dimensions must define exactly 'fit' and 'intent'.")
        return v


class RuleSetConfigModel(BaseModel):
    """Configuration model for scoring rule sets with mandatory required_slots."""

    rules: list[RuleConfig]
    required_slots: list[str]

    @field_validator("required_slots")
    @classmethod
    def validate_required_slots(cls, v: list[str]) -> list[str]:
        """Validate a non-empty, duplicate-free list of slots the assistant can ask for.

        A required slot the assistant cannot ask for would leave the conversation without a
        question to send, so it is rejected here rather than at runtime (ADR 0008).
        """
        if not v:
            raise ValueError("required_slots must be a non-empty list.")
        if len(v) != len(set(v)):
            raise ValueError("required_slots must not contain duplicate fields.")
        valid_fields = set(LeadSlots.model_fields.keys())
        for slot in v:
            if slot not in valid_fields:
                raise ValueError(
                    f"Slot '{slot}' is not a valid field in LeadSlots. Valid fields: {sorted(valid_fields)}"
                )
            if slot not in ASKABLE_SLOTS:
                raise ValueError(
                    f"Slot '{slot}' cannot be required because the assistant has no question for it. "
                    f"Askable slots: {sorted(ASKABLE_SLOTS)}"
                )
        return v


def _normalize_rule(raw: dict[str, Any]) -> dict[str, Any]:
    """Accept legacy keys (knockout_value, target_value) as aliases of value."""
    entry = dict(raw)
    # Check explicit key presence to prevent false-negative bugs when value is falsy (0, False, "")
    if "value" not in entry:
        if "knockout_value" in entry:
            entry["value"] = entry.pop("knockout_value")
        elif "target_value" in entry:
            entry["value"] = entry.pop("target_value")
    return entry


def _to_strategy(rule: Any) -> ScoringStrategy:
    """Instantiate the evaluator for a validated rule model."""
    if isinstance(rule, KnockoutRuleModel):
        return KnockoutStrategy(
            field=rule.field,
            knockout_value=rule.value,
            values=rule.values,
            minimum=rule.min,
            maximum=rule.max,
            when=rule.when,
        )
    if isinstance(rule, ExactMatchRuleModel):
        return ExactMatchStrategy(
            field=rule.field,
            target_value=rule.value,
            points=rule.points,
            dimension=rule.dimension,
            when=rule.when,
        )
    if isinstance(rule, AnyOfRuleModel):
        return AnyOfStrategy(
            field=rule.field,
            values=rule.values,
            points=rule.points,
            dimension=rule.dimension,
            when=rule.when,
        )
    if isinstance(rule, RangeRuleModel):
        return RangeStrategy(
            field=rule.field,
            points=rule.points,
            minimum=rule.min,
            maximum=rule.max,
            dimension=rule.dimension,
            when=rule.when,
        )
    raise TypeError(f"Unsupported rule model: {type(rule).__name__}")


def _normalize_rules(raw_rules: Any) -> list[dict[str, Any]]:
    if not isinstance(raw_rules, list):
        return []
    return [_normalize_rule(raw) for raw in raw_rules if isinstance(raw, dict)]


def parse_rule_set_config(
    raw_config: list[dict[str, Any]] | dict[str, Any],
    required_slots: list[str] | None = None,
) -> tuple[list[ScoringStrategy], list[str]]:
    """Parse, validate, and extract scoring strategies and mandatory required slots.

    Args:
        raw_config: Dict with 'rules' and 'required_slots', or list of rules.
        required_slots: Optional list of mandatory slots if not present in raw_config.

    Returns:
        tuple[list[ScoringStrategy], list[str]]: Validated strategies and ordered required slots.

    Raises:
        pydantic.ValidationError: If rule definitions or required_slots are malformed or missing.
    """
    if isinstance(raw_config, dict):
        raw_rules = raw_config.get("rules", [])
        raw_required_slots = (
            required_slots if required_slots is not None else raw_config.get("required_slots")
        )
    else:
        raw_rules = raw_config
        raw_required_slots = required_slots

    validated = RuleSetConfigModel(
        rules=_normalize_rules(raw_rules),  # type: ignore[arg-type]
        required_slots=raw_required_slots,  # type: ignore[arg-type]
    )
    return [_to_strategy(rule) for rule in validated.rules], validated.required_slots


def parse_scoring_config(raw: Any) -> ScoringConfigModel | None:
    """Validate the optional two-axis configuration of a rule set.

    Args:
        raw: JSONB value of scoring_rule_sets.scoring_config, or None.

    Returns:
        ScoringConfigModel | None: Parsed configuration, or None for single-threshold rule sets.

    Raises:
        pydantic.ValidationError: If the configuration is present but malformed.
    """
    if raw is None:
        return None
    return ScoringConfigModel.model_validate(raw)


def build_strategies_from_rules(
    rules: list[dict[str, Any]] | dict[str, Any],
) -> list[ScoringStrategy]:
    """Dynamically instantiate and strictly validate scoring strategies from JSON specifications.

    Uses Pydantic discriminated union validation to reject unknown rule types or invalid payloads.

    Args:
        rules: List or dict of rule definitions loaded from the database JSONB column.

    Returns:
        list[ScoringStrategy]: Instantiated rule evaluators.

    Raises:
        pydantic.ValidationError: If any rule specification is malformed or uses an unknown type.
    """
    raw_rules = rules.get("rules", []) if isinstance(rules, dict) else rules
    rule_adapter: TypeAdapter[RuleConfig] = TypeAdapter(RuleConfig)
    return [_to_strategy(rule_adapter.validate_python(r)) for r in _normalize_rules(raw_rules)]


def calculate_max_possible_score(
    rules: list[dict[str, Any]],
    scoring_config: Mapping[str, Any] | None = None,
) -> int:
    """Compute the highest attainable score.

    The best value of each field counts once per dimension. With a two-axis configuration, each
    dimension is limited by its cap.

    Args:
        rules: List of rule configuration dictionaries from the scoring rule set.
        scoring_config: Optional two-axis configuration (ADR 0009).

    Returns:
        int: Maximum possible score.
    """
    field_maxes: dict[tuple[str, str], int] = {}
    for r in rules:
        points = int(r.get("points", 0))
        if points <= 0:
            continue
        key = (str(r.get("dimension", "fit")), str(r.get("field", "")))
        field_maxes[key] = max(field_maxes.get(key, 0), points)

    if not scoring_config:
        return sum(field_maxes.values())

    dimensions = scoring_config.get("dimensions", {})
    total = 0
    for dimension in DIMENSIONS:
        raw_sum = sum(v for (dim, _), v in field_maxes.items() if dim == dimension)
        cap = int(dimensions.get(dimension, {}).get("cap", raw_sum))
        total += min(raw_sum, cap)
    return total
