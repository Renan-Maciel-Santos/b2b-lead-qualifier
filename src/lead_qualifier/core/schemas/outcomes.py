"""Payload schemas for recording real lead outcomes and reading calibration (ADR 0009)."""

from typing import Literal

from pydantic import BaseModel, Field

Outcome = Literal["won", "lost"]


class OutcomeRequest(BaseModel):
    """Outcome of a scored lead, sent by the sales team or its CRM integration."""

    outcome: Outcome = Field(..., description="'won' if the lead became a client, else 'lost'.")
    reason: str | None = Field(
        default=None,
        max_length=200,
        description="Optional short note from the sales team (never the lead's own words).",
    )


class OutcomeResponse(BaseModel):
    """Stored outcome."""

    scoring_result_id: str
    outcome: Outcome
    reason: str | None
    recorded_at: str


class RateRow(BaseModel):
    """Win rate of a group of leads; counts are returned so small samples are not over-read."""

    leads: int
    with_outcome: int
    won: int
    win_rate: float | None = Field(description="won / with_outcome, or None without outcomes.")


class TierRow(RateRow):
    """Win rate of one tier (None for single-threshold results and knockouts)."""

    tier: str | None


class RuleRow(RateRow):
    """Win rate of leads where one rule fired, compared with the overall win rate."""

    rule_type: str
    field: str
    value: str
    lift: float | None = Field(
        description="Rule win rate minus overall win rate, in percentage points."
    )


class CalibrationReport(BaseModel):
    """Evidence for adjusting rule weights."""

    overall: RateRow
    by_tier: list[TierRow]
    by_rule: list[RuleRow]
    enough_data: bool = Field(
        description="True from 30 recorded outcomes; below that, rates are only indicative."
    )
