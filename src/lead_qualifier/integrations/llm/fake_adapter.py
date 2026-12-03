"""Deterministic rule-based fake LLM adapter for local development and offline demonstrations."""

import re

from lead_qualifier.core.enums import CompanySize, RevenueTier
from lead_qualifier.core.logger import logger
from lead_qualifier.core.schemas.slots import LeadSlots
from lead_qualifier.integrations.llm.fake_agency_heuristics import (
    extract_flags,
    extract_monthly_ad_spend,
    extract_segment,
    extract_service_interest,
    extract_start_timeframe,
)

# Headcount mention such as "350 funcionarios", "mais de 200 pessoas" or "uns 40 colaboradores"
HEADCOUNT_PATTERN = re.compile(
    r"(?P<prefix>mais de|acima de)?\s*(?P<count>\d[\d.]*)\s*"
    r"(?P<unit>funcion[aá]rios|pessoas|colaboradores|empregados)"
)


# Bracket answers that mirror the options offered in the company size question
BRACKET_PHRASES: dict[str, CompanySize] = {
    "mais de 200": CompanySize.ENTERPRISE,
    "de 51 a 200": CompanySize.LARGE,
    "de 11 a 50": CompanySize.MEDIUM,
    "ate 10": CompanySize.SMALL,
    "até 10": CompanySize.SMALL,
}

SOLO_PATTERN = re.compile(r"\b(trabalho sozinh[oa]|s[oó] eu)\b")


def _company_size_from_headcount(headcount: int) -> CompanySize:
    """Map an employee count to its normalized company size bracket."""
    if headcount <= 1:
        return CompanySize.SOLO
    if headcount <= 10:
        return CompanySize.SMALL
    if headcount <= 50:
        return CompanySize.MEDIUM
    if headcount <= 200:
        return CompanySize.LARGE
    return CompanySize.ENTERPRISE


def extract_company_size(text: str) -> tuple[CompanySize | None, str]:
    """Extract a company size bracket from lowercase text.

    Args:
        text: Lowercase user message.

    Returns:
        tuple[CompanySize | None, str]: The bracket, or None if no headcount is mentioned, and the
        text with the headcount mention removed so revenue heuristics cannot misread it
        (for example, "mais de 100 funcionarios" must not match the revenue phrase "mais de 10").
    """
    match = HEADCOUNT_PATTERN.search(text)
    if match is None:
        for phrase, size in BRACKET_PHRASES.items():
            if phrase in text:
                return size, text.replace(phrase, " ", 1)
        if SOLO_PATTERN.search(text):
            return CompanySize.SOLO, text
        return None, text

    headcount = int(match.group("count").replace(".", ""))
    # "mais de 200" means at least 201, which moves the lead into the next bracket
    if match.group("prefix"):
        headcount += 1
    remaining_text = text[: match.start()] + " " + text[match.end() :]
    return _company_size_from_headcount(headcount), remaining_text


class FakeDeterministicLLMAdapter:
    """Deterministic keyword-based slot extractor for offline demonstration without external API costs."""

    async def extract_slots(self, conversation_history: str) -> LeadSlots:
        """Extract lead qualification slots deterministically using keyword heuristics.

        Args:
            conversation_history: Text payload from user turn.

        Returns:
            LeadSlots: Populated qualification slots according to matched domain keywords.
        """
        text = conversation_history.lower()
        company_size, text = extract_company_size(text)
        monthly_ad_spend, text = extract_monthly_ad_spend(text)
        role: str | None = None
        revenue_tier: RevenueTier | None = None

        # Role extraction keywords
        if "estudante" in text:
            role = "estudante"
        elif "estagiario" in text or "estagiário" in text:
            role = "estagiario"
        elif "ceo" in text:
            role = "CEO"
        elif "diretor" in text or "diretora" in text:
            role = "Diretor"
        elif "gerente" in text:
            role = "Gerente"
        elif re.search(r"\b(dono|dona|sócio|sócia|socio|socia|fundador|fundadora)\b", text):
            role = "Sócio"

        # Revenue tier extraction keywords
        if "abaixo de 500" in text or "menos de 500" in text or "< 500" in text:
            revenue_tier = RevenueTier.BELOW_500K
        elif (
            "acima de 10" in text
            or "mais de 10" in text
            or "> 10" in text
            or re.search(r"\b(1[1-9]|[2-9]\d)\s*(milh[oõ]es|m\b)", text)
        ):
            revenue_tier = RevenueTier.ABOVE_10M
        elif (
            "5 milh" in text
            or "2 milh" in text
            or "3 milh" in text
            or "4 milh" in text
            or "6 milh" in text
            or "7 milh" in text
            or "8 milh" in text
            or "9 milh" in text
            or "10 milh" in text
            or re.search(r"\b([2-9]|10)\s*(milh[oõ]es|m\b)", text)
        ):
            revenue_tier = RevenueTier.FROM_2M_TO_10M
        elif (
            "500k" in text
            or "500 mil" in text
            or "1 milh" in text
            or "1.5 milh" in text
            or "1m" in text
        ):
            revenue_tier = RevenueTier.FROM_500K_TO_2M

        flags = extract_flags(text)
        slots = LeadSlots(
            role=role,
            revenue_tier=revenue_tier,
            company_size=company_size,
            segment=extract_segment(text),
            service_interest=extract_service_interest(text),
            monthly_ad_spend=monthly_ad_spend,
            start_timeframe=extract_start_timeframe(text),
            has_trigger=flags["has_trigger"],
            came_by_referral=flags["came_by_referral"],
            worked_with_agency_before=flags["worked_with_agency_before"],
            is_individual=flags["is_individual"],
        )
        logger.info(
            "FakeDeterministicLLMAdapter extracted: %s",
            slots.model_dump(exclude_none=True),
        )
        return slots
