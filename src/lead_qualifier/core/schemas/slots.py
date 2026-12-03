"""Pydantic schema definitions for LLM-extracted qualification slots."""

from pydantic import BaseModel, Field

from lead_qualifier.core.enums import (
    CompanySize,
    RevenueTier,
    Segment,
    ServiceInterest,
    StartTimeframe,
)


class LeadSlots(BaseModel):
    """Structured qualification slots extracted from conversation history."""

    name: str | None = Field(default=None, description="The lead's full name if provided.")
    role: str | None = Field(
        default=None,
        description="Job title or decision-making role (e.g. CEO, Diretor, Gerente, Estudante).",
    )
    revenue_tier: RevenueTier | None = Field(
        default=None,
        description="Normalized company annual revenue bracket.",
    )
    company_size: CompanySize | None = Field(
        default=None,
        description="Normalized company employee headcount bracket.",
    )
    segment: Segment | None = Field(
        default=None,
        description="Business segment of the lead's company, normalized to the enum.",
    )
    service_interest: ServiceInterest | None = Field(
        default=None,
        description="Marketing service the lead is looking for.",
    )
    monthly_ad_spend: int | None = Field(
        default=None,
        description=(
            "Monthly paid media investment in BRL (reais) the lead states today; 0 if they say "
            "they do not invest yet. Null if not mentioned."
        ),
    )
    start_timeframe: StartTimeframe | None = Field(
        default=None,
        description="When the lead wants to start working with an agency.",
    )
    has_trigger: bool | None = Field(
        default=None,
        description=(
            "True if the lead mentions a concrete reason for now (launch, seasonal date, leaving "
            "another agency). Null if not mentioned."
        ),
    )
    came_by_referral: bool | None = Field(
        default=None,
        description="True if the lead says someone referred them. Null if not mentioned.",
    )
    worked_with_agency_before: bool | None = Field(
        default=None,
        description="True or False only if the lead states it explicitly. Null if not mentioned.",
    )
    is_individual: bool | None = Field(
        default=None,
        description=(
            "True only if the request is clearly personal and not for a business (e.g. a "
            "birthday invitation). Null if not clear."
        ),
    )
