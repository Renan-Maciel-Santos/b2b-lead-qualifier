"""Registry of slots the assistant can ask for, with the state and question used for each."""

from dataclasses import dataclass

from lead_qualifier.core.enums import ConversationState
from lead_qualifier.core.messages import (
    ASK_COMPANY_SIZE_REPLY,
    ASK_MONTHLY_AD_SPEND_REPLY,
    ASK_REVENUE_REPLY,
    ASK_ROLE_REPLY,
    ASK_SEGMENT_REPLY,
    ASK_SERVICE_INTEREST_REPLY,
    ASK_START_TIMEFRAME_REPLY,
)


@dataclass(frozen=True)
class SlotQuestion:
    """Conversation state and reviewed question text used to collect one slot.

    Attributes:
        state: State the conversation enters while waiting for the slot.
        question: Reply sent to the lead to ask for the slot.
    """

    state: ConversationState
    question: str


# Every question the assistant can send is reviewed text, so a rule set may only require
# slots listed here (ADR 0008). Adding an askable slot is a deliberate code change.
ASKABLE_SLOTS: dict[str, SlotQuestion] = {
    "role": SlotQuestion(ConversationState.AWAITING_ROLE, ASK_ROLE_REPLY),
    "company_size": SlotQuestion(ConversationState.AWAITING_COMPANY_SIZE, ASK_COMPANY_SIZE_REPLY),
    "revenue_tier": SlotQuestion(ConversationState.AWAITING_REVENUE, ASK_REVENUE_REPLY),
    "service_interest": SlotQuestion(
        ConversationState.AWAITING_SERVICE_INTEREST, ASK_SERVICE_INTEREST_REPLY
    ),
    "monthly_ad_spend": SlotQuestion(
        ConversationState.AWAITING_MONTHLY_AD_SPEND, ASK_MONTHLY_AD_SPEND_REPLY
    ),
    "start_timeframe": SlotQuestion(
        ConversationState.AWAITING_START_TIMEFRAME, ASK_START_TIMEFRAME_REPLY
    ),
    "segment": SlotQuestion(ConversationState.AWAITING_SEGMENT, ASK_SEGMENT_REPLY),
}
