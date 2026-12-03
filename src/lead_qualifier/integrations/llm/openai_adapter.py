"""OpenAI LLM adapter for structured entity and slot extraction."""

from openai import AsyncOpenAI, OpenAIError

from lead_qualifier.core.exceptions import LLMExtractionError
from lead_qualifier.core.logger import logger
from lead_qualifier.core.schemas.slots import LeadSlots
from lead_qualifier.core.settings import Settings


class OpenAIAdapter:
    """Adapter wrapping OpenAI Structured Outputs API for deterministic entity parsing."""

    def __init__(
        self,
        api_key: str | None = None,
        model: str = "gpt-4o-mini",
        timeout: float = 30.0,
        max_retries: int = 2,
    ) -> None:
        """Initialize the asynchronous OpenAI client.

        Args:
            api_key: Optional API key override. If not provided, loaded from Settings.
            model: OpenAI model identifier (defaults to gpt-4o-mini).
            timeout: Request timeout in seconds.
            max_retries: Maximum automatic retries for transient HTTP errors.
        """
        settings = Settings()
        key = api_key or (
            settings.openai_api_key.get_secret_value() if settings.openai_api_key else None
        )
        self.client = AsyncOpenAI(api_key=key, timeout=timeout, max_retries=max_retries)
        self.model = model

    async def extract_slots(self, conversation_history: str) -> LeadSlots:
        """Extract structured qualification slots from conversation text using Pydantic schema parsing.

        Args:
            conversation_history: Complete transcript or text payload from the user.

        Returns:
            LeadSlots: Populated Pydantic model with extracted entities, or empty model on failure.
        """
        try:
            logger.info("Requesting structured slot extraction from OpenAI.")
            response = await self.client.beta.chat.completions.parse(
                model=self.model,
                messages=[
                    {
                        "role": "system",
                        "content": (
                            "You are a professional B2B lead qualification assistant. "
                            "Analyze the conversation rigorously and extract factual qualification slots. "
                            "Map user revenue mentions (e.g., 'faturamos 5 milhões por ano', 'abaixo de 500k', '10M+') "
                            "strictly to the normalized revenue_tier enum values: "
                            "'below_500k', '500k_to_2m', '2m_to_10m', or 'above_10m'. "
                            "Map employee headcount mentions (e.g., 'somos 350 funcionários', "
                            "'uma equipe de 8 pessoas', 'mais de 200 colaboradores') strictly to the "
                            "normalized company_size enum values: 'solo' (1 person), 'small_2_to_10', "
                            "'medium_11_to_50', 'large_51_to_200', or 'enterprise_above_200'. "
                            "For marketing agency leads, map the business to the segment enum, the "
                            "requested service to service_interest (only when the lead asks for it), "
                            "and when they want to start to start_timeframe. "
                            "Set monthly_ad_spend to the monthly paid media budget in reais as an "
                            "integer only when the lead states an amount; use 0 only when the lead "
                            "explicitly says they do not invest in ads yet, and leave it null in "
                            "every other case. "
                            "Normalize role to exactly one of these spellings, whatever gender or "
                            "capitalization the lead uses: 'CEO', 'Diretor', 'Sócio' (owner, founder "
                            "or partner, e.g. 'dono', 'dona', 'fundadora', 'sócia'), 'Gerente', "
                            "'estudante', 'estagiario'; for any other role, keep the lead's own title. "
                            "Set the boolean signals (has_trigger, came_by_referral, "
                            "worked_with_agency_before, is_individual) only when the lead states them. "
                            "Never fill a slot with a default such as 0 or false when the lead did not "
                            "mention it; leave it null. "
                            "If a slot is not explicitly mentioned by the lead, leave it null."
                        ),
                    },
                    {
                        "role": "user",
                        "content": conversation_history,
                    },
                ],
                response_format=LeadSlots,
                temperature=0.0,
            )

            extracted_data = response.choices[0].message.parsed
            if extracted_data is None:
                return LeadSlots()

            logger.info("Slots extracted successfully: %s", extracted_data.model_dump())
            return extracted_data

        except OpenAIError as e:
            logger.error("Critical error during OpenAI slot extraction: %s", e, exc_info=True)
            raise LLMExtractionError("Failed to extract slots from LLM provider") from e
