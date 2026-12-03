"""Keyword heuristics for marketing agency slots used by the offline fake extractor.

These rules only stand in for the LLM in demos and tests (LLM_PROVIDER=fake). They favor
predictable behavior over coverage: when a phrase is ambiguous, the slot stays None.
"""

import re

from lead_qualifier.core.enums import Segment, ServiceInterest, StartTimeframe

# Ordered so that more specific phrases win (an online clothing store is e-commerce, not retail)
SEGMENT_KEYWORDS: tuple[tuple[Segment, tuple[str, ...]], ...] = (
    (
        Segment.ECOMMERCE,
        ("e-commerce", "ecommerce", "loja virtual", "loja online", "vendemos online"),
    ),
    (Segment.HEALTH, ("clínica", "clinica", "consultório", "consultorio", "odonto", "saúde")),
    (Segment.EDUCATION, ("escola", "curso", "faculdade", "educação", "educacao")),
    (Segment.REAL_ESTATE, ("imobiliária", "imobiliaria", "imóveis", "imoveis")),
    (Segment.FOOD, ("restaurante", "pizzaria", "hamburgueria", "padaria", "lanchonete")),
    (Segment.INDUSTRY, ("indústria", "industria", "fábrica", "fabrica")),
    (Segment.B2B_SERVICES, ("consultoria", "software", "saas", "b2b")),
    (Segment.PHYSICAL_RETAIL, ("loja de roupas", "loja física", "loja fisica", "loja de bairro")),
)

SERVICE_KEYWORDS: tuple[tuple[ServiceInterest, tuple[str, ...]], ...] = (
    (ServiceInterest.ONE_OFF, ("uma arte", "um convite", "post avulso", "um post", "um flyer")),
    (ServiceInterest.PAID_TRAFFIC, ("anúncio", "anuncio", "tráfego", "trafego", " ads")),
    (ServiceInterest.SOCIAL_MEDIA, ("redes sociais", "instagram", "social media")),
    (ServiceInterest.SEO, ("seo", "google orgânico", "google organico")),
    (ServiceInterest.WEBSITE, ("site", "landing")),
    (ServiceInterest.BRANDING, ("logo", "identidade visual", "branding", "marca nova")),
)

# A service is only read from messages that express a need, so "we invest in ads" is not a request
SERVICE_INTENT_WORDS = ("quero", "queria", "preciso", "procuro", "busco", "gostaria", "gestão de")

TIMEFRAME_KEYWORDS: tuple[tuple[StartTimeframe, tuple[str, ...]], ...] = (
    (StartTimeframe.JUST_RESEARCHING, ("pesquisando", "cotando", "só orçamento", "sem pressa")),
    (StartTimeframe.LATER, ("ano que vem", "segundo semestre", "mais para frente")),
    (
        StartTimeframe.WITHIN_3_MONTHS,
        (
            "próximos meses",
            "proximos meses",
            "3 meses",
            "três meses",
            "tres meses",
            "próximo mês",
            "proximo mes",
            "trimestre",
        ),
    ),
    (
        StartTimeframe.THIS_MONTH,
        (
            "este mês",
            "este mes",
            "esse mês",
            "esse mes",
            "agora",
            "imediat",
            "o quanto antes",
            "urgente",
            "semana que vem",
        ),
    ),
)

TRIGGER_WORDS = (
    "lançamento",
    "lancamento",
    "lançar",
    "black friday",
    "natal",
    "dia das mães",
    "dia das maes",
    "trocar de agência",
    "trocar de agencia",
    "agência atual",
    "agencia atual",
)
REFERRAL_WORDS = ("indicação", "indicacao", "indicou", "indicado", "indicada", "me recomendou")
AGENCY_BEFORE_WORDS = (
    "agência anterior",
    "agencia anterior",
    "agência atual",
    "agencia atual",
    "outra agência",
    "outra agencia",
    "já trabalhamos com",
    "ja trabalhamos com",
)
NO_AGENCY_BEFORE_WORDS = ("nunca trabalhamos com agência", "primeira vez com agência")
INDIVIDUAL_WORDS = (
    "aniversário",
    "aniversario",
    "casamento",
    "chá de bebê",
    "minha filha",
    "meu filho",
)

NO_SPEND_PATTERN = re.compile(
    r"(não|nao|ainda não|ainda nao) (invisto|investimos|anuncio|anunciamos)"
)
SPEND_CONTEXT_PATTERN = re.compile(r"invest|anúnci|anunci|mídia|midia|tráfego|trafego|ads")
SPEND_AMOUNT_PATTERN = re.compile(
    r"(?:r\$\s*)?(?P<number>\d+(?:[.,]\d+)?)\s*(?P<unit>mil\b|k\b)?(?:\s*reais)?"
)


def _first_match[T](text: str, table: tuple[tuple[T, tuple[str, ...]], ...]) -> T | None:
    for value, keywords in table:
        if any(keyword in text for keyword in keywords):
            return value
    return None


def extract_segment(text: str) -> Segment | None:
    """Return the first segment whose keywords appear in the lowercase text."""
    return _first_match(text, SEGMENT_KEYWORDS)


def extract_service_interest(text: str) -> ServiceInterest | None:
    """Return the requested service, only when the message expresses a need."""
    if not any(word in text for word in SERVICE_INTENT_WORDS):
        return None
    return _first_match(text, SERVICE_KEYWORDS)


def extract_start_timeframe(text: str) -> StartTimeframe | None:
    """Return when the lead wants to start; researching phrases win over urgency words."""
    return _first_match(text, TIMEFRAME_KEYWORDS)


def extract_monthly_ad_spend(text: str) -> tuple[int | None, str]:
    """Extract the monthly ad spend in BRL and remove the amount from the text.

    Args:
        text: Lowercase user message.

    Returns:
        tuple[int | None, str]: Amount in reais (0 for "we don't invest yet"), or None when the
        message has no ad spend context, plus the text without the amount so revenue heuristics
        cannot read "15 mil" as revenue.
    """
    if NO_SPEND_PATTERN.search(text):
        return 0, text
    if not SPEND_CONTEXT_PATTERN.search(text):
        return None, text
    for match in SPEND_AMOUNT_PATTERN.finditer(text):
        raw_number = match.group("number")
        unit = match.group("unit")
        if unit:
            amount = float(raw_number.replace(",", ".")) * 1000
        else:
            # "R$ 2.000" uses a dot as thousands separator in Brazilian Portuguese
            amount = float(raw_number.replace(".", "").replace(",", "."))
        if amount < 100:
            # Small bare numbers are counts or dates, not a monthly budget
            continue
        remaining = text[: match.start()] + " " + text[match.end() :]
        return int(amount), remaining
    return None, text


def _flag(text: str, positive: tuple[str, ...], negative: tuple[str, ...] = ()) -> bool | None:
    if any(word in text for word in negative):
        return False
    if any(word in text for word in positive):
        return True
    return None


def extract_flags(text: str) -> dict[str, bool | None]:
    """Extract the yes/no agency signals; each stays None unless the lead mentions it."""
    return {
        "has_trigger": _flag(text, TRIGGER_WORDS),
        "came_by_referral": _flag(text, REFERRAL_WORDS),
        "worked_with_agency_before": _flag(text, AGENCY_BEFORE_WORDS, NO_AGENCY_BEFORE_WORDS),
        "is_individual": _flag(text, INDIVIDUAL_WORDS),
    }
