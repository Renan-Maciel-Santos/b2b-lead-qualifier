"""Conversational state machine service orchestrating dialogue, LLM extraction, and scoring."""

from contextlib import AbstractAsyncContextManager
from typing import Any

from lead_qualifier.core.enums import ConversationState, Tier
from lead_qualifier.core.exceptions import ActiveRuleSetNotFoundError
from lead_qualifier.core.logger import logger
from lead_qualifier.core.masking import mask_phone_number
from lead_qualifier.core.messages import (
    CONVERSATION_FINISHED_REPLY,
    DISQUALIFIED_REPLY,
    NOT_QUALIFIED_REPLY,
    QUALIFIED_REPLY,
    TIER_A_REPLY,
    TIER_B_REPLY,
    TIER_C_REPLY,
    TIER_D_REPLY,
)
from lead_qualifier.core.schemas.conversation import TurnRequest, TurnResponse
from lead_qualifier.core.scoring.strategy import parse_rule_set_config, parse_scoring_config
from lead_qualifier.core.slot_questions import ASKABLE_SLOTS
from lead_qualifier.domain.ports import LLMAdapterPort, UnitOfWorkFactory
from lead_qualifier.repositories.conversation_repo import ConversationRepository
from lead_qualifier.services.question_planner import QuestionPlanner
from lead_qualifier.services.scoring_service import ScoringResult, ScoringService

# Reviewed reply and terminal state for each quadrant (ADR 0009)
TIER_OUTCOMES: dict[Tier, tuple[ConversationState, str]] = {
    Tier.A: (ConversationState.QUALIFIED, TIER_A_REPLY),
    Tier.B: (ConversationState.NOT_QUALIFIED, TIER_B_REPLY),
    Tier.C: (ConversationState.QUALIFIED, TIER_C_REPLY),
    Tier.D: (ConversationState.NOT_QUALIFIED, TIER_D_REPLY),
}


def final_state_and_reply(result: ScoringResult) -> tuple[ConversationState, str]:
    """Choose the terminal state and reply for a lead whose required slots are complete.

    Args:
        result: Scoring outcome of the complete lead data.

    Returns:
        tuple[ConversationState, str]: Terminal state and the reviewed reply to send.
    """
    if result.tier is not None:
        return TIER_OUTCOMES[result.tier]
    if result.is_qualified:
        return ConversationState.QUALIFIED, QUALIFIED_REPLY
    return ConversationState.NOT_QUALIFIED, NOT_QUALIFIED_REPLY


class StateMachineService:
    """Orchestrates dialogue turns by coordinating slot extraction, state transitions, and scoring."""

    def __init__(
        self,
        uow_factory: UnitOfWorkFactory,
        llm_adapter: LLMAdapterPort,
        idempotency_timeout: int,
    ) -> None:
        """Initialize state machine service with required dependencies.

        Args:
            uow_factory: Factory returning a tenant-scoped unit of work context manager.
            llm_adapter: Adapter implementing slot extraction protocol.
            idempotency_timeout: Timeout in seconds for reclaiming stalled in-progress messages.
        """
        self.uow_factory = uow_factory
        self.llm_adapter = llm_adapter
        self.idempotency_timeout = idempotency_timeout

    def _uow(self) -> AbstractAsyncContextManager[ConversationRepository]:
        """Provide a tenant-scoped unit of work yielding a ConversationRepository."""
        return self.uow_factory()

    async def _resolve_scoring_engine(
        self,
        repo: ConversationRepository,
    ) -> tuple[ScoringService, str, list[str]]:
        """Resolve the scoring engine, rule set ID, and required slot dependencies.

        Args:
            repo: Active repository instance within the current unit of work.

        Raises:
            ActiveRuleSetNotFoundError: If no active rule set is configured for the tenant.

        Returns:
            tuple[ScoringService, str, list[str]]: Engine, rule set ID, and mandatory slots.
        """
        rule_set = await repo.get_active_scoring_rule_set()
        if rule_set is None:
            logger.error("No active scoring_rule_set configured for tenant in database.")
            raise ActiveRuleSetNotFoundError("No active scoring rule set found for tenant.")

        strategies, required_slots = parse_rule_set_config(rule_set)
        threshold = int(rule_set.get("qualification_threshold", 50))
        scoring_config = parse_scoring_config(rule_set.get("scoring_config"))
        return (
            ScoringService(
                strategies,
                qualification_threshold=threshold,
                scoring_config=scoring_config,
            ),
            str(rule_set["id"]),
            required_slots,
        )

    @staticmethod
    def _optional_question(
        scoring_engine: ScoringService,
        lead_data: dict[str, Any],
        asked_slots: list[str],
    ) -> str | None:
        """Return an optional slot worth asking, or None when the rule set does not plan questions."""
        config = scoring_engine.scoring_config
        if config is None or config.question_strategy != "impact":
            return None
        return QuestionPlanner(scoring_engine.strategies, config).next_question(
            lead_data, asked_slots
        )

    @staticmethod
    async def _save_result(
        repo: ConversationRepository,
        phone_number: str,
        rule_set_id: str,
        result: ScoringResult,
    ) -> None:
        """Persist the immutable scoring result of a conversation that reached a terminal state."""
        await repo.save_scoring_result(
            phone_number=phone_number,
            rule_set_id=rule_set_id,
            final_score=result.final_score,
            is_qualified=result.is_qualified,
            audit_trail=result.reasons,
            tier=result.tier.value if result.tier else None,
            fit_score=result.fit_score,
            intent_score=result.intent_score,
            confidence=result.confidence,
            unknown_fields=list(result.unknown_fields),
        )

    async def process_turn(self, request: TurnRequest) -> TurnResponse:
        """Process an inbound conversation turn with decoupled transaction boundaries.

        Execution lifecycle:
        1. Unit of work 1: Atomic idempotency registration and terminal state check in a short transaction.
        2. Unbounded LLM semantic slot extraction strictly outside of database locks or checked-out connections.
        3. Unit of work 2: Second short transaction exclusively locking conversation state via
           SELECT ... FOR UPDATE, merging slots, evaluating deterministic scoring, persisting state &
           audit trail, and marking message done.

        Args:
            request: Inbound turn payload containing message ID and user message.

        Returns:
            TurnResponse: System reply message, conversation state, and completion flag.
        """
        logger.info(
            "Processing turn for lead %s (Msg ID: %s)",
            mask_phone_number(request.phone_number),
            request.message_id,
        )

        # Unit of Work 1: Idempotency registration and terminal state pre-check
        async with self._uow() as repo:
            acquired = await repo.acquire_message_lock(
                request.message_id,
                timeout_seconds=self.idempotency_timeout,
            )
            if not acquired:
                logger.warning(
                    "Message %s discarded due to atomic idempotency check.",
                    request.message_id,
                )
                return TurnResponse(
                    reply_message="",
                    current_state=ConversationState.DUPLICATE_IGNORED,
                    is_finished=False,
                )

            # Check if lead conversation is already in a terminal state
            prev_state, _ = await repo.get_conversation_state_read_only(request.phone_number)
            if prev_state in (
                ConversationState.QUALIFIED,
                ConversationState.NOT_QUALIFIED,
                ConversationState.DISQUALIFIED,
            ):
                logger.info(
                    "Lead %s is in terminal state %s; skipping LLM extraction and scoring.",
                    mask_phone_number(request.phone_number),
                    prev_state,
                )
                await repo.mark_message_done(request.message_id)
                return TurnResponse(
                    reply_message=CONVERSATION_FINISHED_REPLY,
                    current_state=ConversationState(prev_state),
                    is_finished=True,
                )

        # Unit of Work 1 completed and connection returned to pool before calling LLM
        # Step 2: Extract semantic slots outside any active transaction or checked-out connection
        try:
            slots = await self.llm_adapter.extract_slots(request.user_message)
            new_slots = slots.model_dump(exclude_none=True)

            # Unit of Work 2: Lock conversation state, merge slots, score, persist, mark done
            async with self._uow() as repo:
                locked_state, accumulated_slots = await repo.get_or_create_conversation_state(
                    request.phone_number
                )

                # Re-verify terminal state under lock in case another turn finished concurrently
                if locked_state in (
                    ConversationState.QUALIFIED,
                    ConversationState.NOT_QUALIFIED,
                    ConversationState.DISQUALIFIED,
                ):
                    logger.info(
                        "Lead %s reached terminal state %s concurrently; skipping re-evaluation.",
                        mask_phone_number(request.phone_number),
                        locked_state,
                    )
                    await repo.mark_message_done(request.message_id)
                    return TurnResponse(
                        reply_message=CONVERSATION_FINISHED_REPLY,
                        current_state=ConversationState(locked_state),
                        is_finished=True,
                    )

                # Accumulate and merge newly extracted slots over previous turn history
                lead_data: dict[str, Any] = {**accumulated_slots, **new_slots}

                scoring_engine, rule_set_id, required_slots = await self._resolve_scoring_engine(
                    repo
                )
                score_result = scoring_engine.calculate_score(lead_data)

                def _is_slot_filled(slot_name: str, data: dict[str, Any]) -> bool:
                    val = data.get(slot_name)
                    return val is not None and val != ""

                missing_slots = [s for s in required_slots if not _is_slot_filled(s, lead_data)]
                asked_slots = await repo.get_asked_slots(request.phone_number)

                # Required slots first (ADR 0005); then optional questions only if they could
                # still change the outcome (ADR 0009)
                next_slot: str | None = None
                if not score_result.is_knocked_out:
                    next_slot = (
                        missing_slots[0]
                        if missing_slots
                        else self._optional_question(scoring_engine, lead_data, asked_slots)
                    )

                if score_result.is_knocked_out:
                    logger.warning(
                        "Lead %s disqualified immediately via knockout rule.",
                        mask_phone_number(request.phone_number),
                    )
                    new_state = ConversationState.DISQUALIFIED
                    reply = DISQUALIFIED_REPLY
                    is_finished = True
                    await self._save_result(repo, request.phone_number, rule_set_id, score_result)

                elif next_slot is None:
                    logger.info(
                        "Lead %s completed qualification with score %s.",
                        mask_phone_number(request.phone_number),
                        score_result.final_score,
                    )
                    new_state, reply = final_state_and_reply(score_result)
                    is_finished = True
                    await self._save_result(repo, request.phone_number, rule_set_id, score_result)

                else:
                    # Rule set parsing guarantees every required slot is askable (ADR 0008), and
                    # the planner only proposes askable slots
                    slot_question = ASKABLE_SLOTS[next_slot]
                    new_state = slot_question.state
                    reply = slot_question.question
                    is_finished = False
                    if next_slot not in asked_slots:
                        asked_slots.append(next_slot)
                    # Do not save scoring_result until a final terminal state is reached

                # Persist updated state, merged accumulated slots and the questions asked so far
                await repo.save_conversation_state(
                    phone_number=request.phone_number,
                    current_state=new_state.value,
                    accumulated_slots=lead_data,
                    asked_slots=asked_slots,
                )
                await repo.mark_message_done(request.message_id)

                logger.info(
                    "Turn finished for lead %s. Next state: %s, Score: %d",
                    mask_phone_number(request.phone_number),
                    new_state,
                    score_result.final_score,
                )
                return TurnResponse(
                    reply_message=reply,
                    current_state=new_state,
                    is_finished=is_finished,
                )

        except Exception as exc:
            logger.error(
                "Error processing turn for message %s: %s",
                request.message_id,
                exc,
                exc_info=True,
            )
            # Reclaim / mark message as failed for retry in a dedicated unit of work
            try:
                async with self._uow() as repo:
                    await repo.mark_message_failed(request.message_id)
            except Exception as mark_err:
                logger.warning(
                    "Failed to record message %s failure status: %s",
                    request.message_id,
                    mark_err,
                )
            raise
