"""Payload schemas for reading and publishing versioned scoring rule sets."""

from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from lead_qualifier.core.schemas.slots import LeadSlots
from lead_qualifier.core.scoring.strategy import DIMENSIONS, Dimension
from lead_qualifier.core.slot_questions import ASKABLE_SLOTS

VALID_SLOT_FIELDS: frozenset[str] = frozenset(LeadSlots.model_fields.keys())


def _validate_slot_name(slot: str) -> str:
    """Reject unknown slot names so typos fail at publish time rather than silently matching nothing."""
    if slot not in VALID_SLOT_FIELDS:
        raise ValueError(
            f"Field '{slot}' is not a valid LeadSlots field. Valid fields: {sorted(VALID_SLOT_FIELDS)}"
        )
    return slot


def _validate_when(when: dict[str, Any] | None) -> dict[str, Any] | None:
    """Validate optional conditional slot filters."""
    if when is None:
        return None
    if not when:
        raise ValueError("when condition must not be empty when provided.")
    for key in when:
        _validate_slot_name(key)
    return when


class _StrictRuleBase(BaseModel):
    """Base model for API-submitted rules with strict extra-field rejection."""

    model_config = ConfigDict(extra="forbid")

    field: str = Field(..., min_length=1, max_length=64)
    when: dict[str, Any] | None = None

    @field_validator("field")
    @classmethod
    def check_field(cls, value: str) -> str:
        """Ensure the rule targets a known slot."""
        return _validate_slot_name(value)

    @field_validator("when")
    @classmethod
    def check_when(cls, value: dict[str, Any] | None) -> dict[str, Any] | None:
        """Ensure every conditional key is a known slot."""
        return _validate_when(value)


class StrictKnockoutRule(_StrictRuleBase):
    """Strict input model for a knockout rule."""

    type: Literal["knockout"]
    value: Any = None
    values: list[Any] | None = Field(default=None, min_length=1, max_length=50)
    min: float | None = None
    max: float | None = None

    @model_validator(mode="before")
    @classmethod
    def require_one_matcher(cls, data: Any) -> Any:
        """Require exactly one matcher: value, values, or numeric min/max bounds."""
        if isinstance(data, dict):
            forms = [
                "value" in data and data.get("value") is not None,
                data.get("values") is not None,
                data.get("min") is not None or data.get("max") is not None,
            ]
            if sum(forms) != 1:
                raise ValueError("knockout rules need exactly one of: value, values, or min/max.")
        return data

    @model_validator(mode="after")
    def require_valid_bounds(self) -> "StrictKnockoutRule":
        """Reject inverted numeric bounds and empty string matchers."""
        if self.min is not None and self.max is not None and self.min > self.max:
            raise ValueError("knockout range needs min <= max.")
        if self.value == "":
            raise ValueError("knockout value must not be empty.")
        if self.values is not None and any(v is None or v == "" for v in self.values):
            raise ValueError("knockout values must not contain empty items.")
        return self


class StrictExactMatchRule(_StrictRuleBase):
    """Strict input model for an exact-match scoring rule."""

    type: Literal["exact_match"]
    value: Any
    points: int = Field(..., gt=0, le=1000)
    dimension: Dimension = "fit"

    @model_validator(mode="after")
    def require_non_null_value(self) -> "StrictExactMatchRule":
        """Reject null values that would never match an extracted slot."""
        if self.value is None or self.value == "":
            raise ValueError("exact_match rule value must not be empty.")
        return self


class StrictAnyOfRule(_StrictRuleBase):
    """Strict input model for a list-matching scoring rule."""

    type: Literal["any_of"]
    values: list[Any] = Field(..., min_length=1, max_length=50)
    points: int = Field(..., gt=0, le=1000)
    dimension: Dimension = "fit"

    @field_validator("values")
    @classmethod
    def check_values_non_empty(cls, values: list[Any]) -> list[Any]:
        """Reject null or empty string items inside any_of lists."""
        if any(v is None or v == "" for v in values):
            raise ValueError("any_of values must not contain empty items.")
        return values


class StrictRangeRule(_StrictRuleBase):
    """Strict input model for a numeric-range scoring rule."""

    type: Literal["range"]
    min: float | None = None
    max: float | None = None
    points: int = Field(..., gt=0, le=1000)
    dimension: Dimension = "fit"

    @model_validator(mode="after")
    def require_valid_bounds(self) -> "StrictRangeRule":
        """Require at least one bound and a non-inverted interval."""
        if self.min is None and self.max is None:
            raise ValueError("range rules need min, max, or both.")
        if self.min is not None and self.max is not None and self.min > self.max:
            raise ValueError("range rules need min <= max.")
        return self


StrictRuleInput = Annotated[
    StrictKnockoutRule | StrictExactMatchRule | StrictAnyOfRule | StrictRangeRule,
    Field(discriminator="type"),
]


class StrictDimensionConfig(BaseModel):
    """Cap and threshold for a single scoring axis."""

    model_config = ConfigDict(extra="forbid")

    cap: int = Field(..., gt=0, le=10000)
    threshold: int = Field(..., ge=0, le=10000)

    @model_validator(mode="after")
    def threshold_reachable(self) -> "StrictDimensionConfig":
        """Reject thresholds that exceed the axis cap."""
        if self.threshold > self.cap:
            raise ValueError("threshold cannot exceed cap.")
        return self


class StrictScoringConfig(BaseModel):
    """Optional two-axis configuration (ADR 0009) with strict extra-field rejection."""

    model_config = ConfigDict(extra="forbid")

    dimensions: dict[Dimension, StrictDimensionConfig]
    question_strategy: Literal["required_only", "impact"] = "required_only"
    max_questions: int = Field(default=4, ge=1, le=10)

    @field_validator("dimensions")
    @classmethod
    def both_dimensions(
        cls, value: dict[Dimension, StrictDimensionConfig]
    ) -> dict[Dimension, StrictDimensionConfig]:
        """Require both fit and intent axes."""
        if set(value) != set(DIMENSIONS):
            raise ValueError("dimensions must define exactly 'fit' and 'intent'.")
        return value


class CreateRuleSetRequest(BaseModel):
    """Payload to publish a new immutable scoring rule set version."""

    model_config = ConfigDict(extra="forbid")

    rules: list[StrictRuleInput] = Field(..., min_length=1, max_length=100)
    required_slots: list[str] = Field(..., min_length=1, max_length=10)
    qualification_threshold: int = Field(default=50, ge=0, le=10000)
    scoring_config: StrictScoringConfig | None = None

    @field_validator("required_slots")
    @classmethod
    def check_required_slots(cls, value: list[str]) -> list[str]:
        """Ensure required slots are unique and askable by the assistant (ADR 0008)."""
        if len(value) != len(set(value)):
            raise ValueError("required_slots must not contain duplicate fields.")
        for slot in value:
            _validate_slot_name(slot)
            if slot not in ASKABLE_SLOTS:
                raise ValueError(
                    f"Slot '{slot}' cannot be required because the assistant has no question for it. "
                    f"Askable slots: {sorted(ASKABLE_SLOTS)}"
                )
        return value


class RuleSetResponse(BaseModel):
    """Stored scoring rule set version."""

    id: str
    version: int
    rules: list[dict[str, Any]]
    required_slots: list[str]
    qualification_threshold: int
    scoring_config: dict[str, Any] | None
    is_active: bool
    created_at: str


class RuleSetsListResponse(BaseModel):
    """List of tenant scoring rule set versions plus caller capability metadata."""

    rule_sets: list[RuleSetResponse]
    active_version: int | None
    can_edit: bool
    askable_slots: list[str]
