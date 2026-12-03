"""Domain enumeration definitions for conversational state and scoring."""

from enum import StrEnum


class ConversationState(StrEnum):
    """Lifecycle states for conversational lead qualification."""

    INITIAL = "INITIAL"
    AWAITING_ROLE = "AWAITING_ROLE"
    AWAITING_REVENUE = "AWAITING_REVENUE"
    AWAITING_COMPANY_SIZE = "AWAITING_COMPANY_SIZE"
    AWAITING_SEGMENT = "AWAITING_SEGMENT"
    AWAITING_SERVICE_INTEREST = "AWAITING_SERVICE_INTEREST"
    AWAITING_MONTHLY_AD_SPEND = "AWAITING_MONTHLY_AD_SPEND"
    AWAITING_START_TIMEFRAME = "AWAITING_START_TIMEFRAME"
    QUALIFIED = "QUALIFIED"
    NOT_QUALIFIED = "NOT_QUALIFIED"
    DISQUALIFIED = "DISQUALIFIED"
    DUPLICATE_IGNORED = "DUPLICATE_IGNORED"


class RevenueTier(StrEnum):
    """Annual company revenue brackets for qualification scoring."""

    BELOW_500K = "below_500k"
    FROM_500K_TO_2M = "500k_to_2m"
    FROM_2M_TO_10M = "2m_to_10m"
    ABOVE_10M = "above_10m"


class CompanySize(StrEnum):
    """Company headcount brackets for qualification scoring."""

    SOLO = "solo"
    SMALL = "small_2_to_10"
    MEDIUM = "medium_11_to_50"
    LARGE = "large_51_to_200"
    ENTERPRISE = "enterprise_above_200"


class Segment(StrEnum):
    """Business segment of the lead's company, normalized to a closed set."""

    ECOMMERCE = "ecommerce"
    HEALTH = "saude"
    EDUCATION = "educacao"
    B2B_SERVICES = "servicos_b2b"
    REAL_ESTATE = "imobiliario"
    FOOD = "alimentacao"
    PHYSICAL_RETAIL = "varejo_fisico"
    INDUSTRY = "industria"
    OTHER = "outro"


class ServiceInterest(StrEnum):
    """Marketing service the lead is looking for."""

    PAID_TRAFFIC = "trafego_pago"
    SOCIAL_MEDIA = "social_media"
    SEO = "seo"
    WEBSITE = "site_landing"
    BRANDING = "branding"
    ONE_OFF = "pontual"


class StartTimeframe(StrEnum):
    """When the lead intends to start."""

    THIS_MONTH = "this_month"
    WITHIN_3_MONTHS = "within_3_months"
    LATER = "later"
    JUST_RESEARCHING = "just_researching"


class Tier(StrEnum):
    """Fit x intent quadrant of a scored lead (ADR 0009)."""

    A = "A"
    B = "B"
    C = "C"
    D = "D"
