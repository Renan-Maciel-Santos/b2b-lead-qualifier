"""Tests for score confidence and impact-driven optional questions (ADR 0009, phase 2)."""

from typing import Any

import pytest

from lead_qualifier.core.enums import ConversationState
from lead_qualifier.core.messages import ASK_SEGMENT_REPLY, TIER_A_REPLY
from lead_qualifier.core.schemas.conversation import TurnRequest, TurnResponse
from lead_qualifier.core.scoring.strategy import parse_rule_set_config, parse_scoring_config
from lead_qualifier.integrations.llm.fake_adapter import FakeDeterministicLLMAdapter
from lead_qualifier.services.question_planner import QuestionPlanner
from lead_qualifier.services.scoring_service import ScoringService
from lead_qualifier.services.state_machine import StateMachineService
from tests.agency_rule_set import (
    AGENCY_REQUIRED_SLOTS,
    AGENCY_RULES,
    AGENCY_SCORING_CONFIG,
    agency_rule_set,
)
from tests.fakes import FakeConversationRepository, make_fake_uow_factory


def _planner(**config_overrides: Any) -> QuestionPlanner:
    strategies, _ = parse_rule_set_config(
        {"rules": AGENCY_RULES, "required_slots": AGENCY_REQUIRED_SLOTS}
    )
    config = parse_scoring_config(
        {**AGENCY_SCORING_CONFIG, "question_strategy": "impact", **config_overrides}
    )
    assert config is not None
    return QuestionPlanner(strategies, config)


# Gerente, paid traffic, R$ 15k, starting this month: fit 25 + 20 + 10 = 55 -> tier A already
TIER_A_WITHOUT_SEGMENT: dict[str, Any] = {
    "role": "Gerente",
    "service_interest": "trafego_pago",
    "monthly_ad_spend": 15000,
    "start_timeframe": "this_month",
}

# Same lead but R$ 2k: fit 10 + 20 + 10 = 40 -> tier C; a strong segment (+25) would make it A
TIER_C_SEGMENT_DECIDES: dict[str, Any] = {**TIER_A_WITHOUT_SEGMENT, "monthly_ad_spend": 2000}


def test_confidence_counts_only_slots_that_award_points() -> None:
    strategies, _ = parse_rule_set_config(
        {"rules": AGENCY_RULES, "required_slots": AGENCY_REQUIRED_SLOTS}
    )
    service = ScoringService(strategies, scoring_config=parse_scoring_config(AGENCY_SCORING_CONFIG))
    result = service.calculate_score(TIER_A_WITHOUT_SEGMENT)

    # 8 point-awarding slots, 4 known; is_individual only knocks out, so it is not counted
    assert result.confidence == 0.5
    assert "is_individual" not in result.unknown_fields
    assert result.unknown_fields == (
        "came_by_referral",
        "has_trigger",
        "segment",
        "worked_with_agency_before",
    )


def test_no_question_when_no_answer_could_change_the_tier() -> None:
    # Tier A with fit 55: a strong segment adds points but the lead stays in A
    assert _planner().next_question(TIER_A_WITHOUT_SEGMENT, asked_slots=[]) is None


def test_asks_the_slot_that_could_move_the_lead_to_another_tier() -> None:
    impact = _planner().impact_of("segment", TIER_C_SEGMENT_DECIDES)
    assert impact.changes_tier
    assert impact.best_case_points == 25
    assert _planner().next_question(TIER_C_SEGMENT_DECIDES, asked_slots=[]) == "segment"


def test_a_question_is_never_repeated() -> None:
    assert _planner().next_question(TIER_C_SEGMENT_DECIDES, asked_slots=["segment"]) is None


def test_question_budget_is_respected() -> None:
    asked = ["service_interest", "monthly_ad_spend", "start_timeframe"]
    assert _planner(max_questions=3).next_question(TIER_C_SEGMENT_DECIDES, asked) is None
    assert _planner(max_questions=4).next_question(TIER_C_SEGMENT_DECIDES, asked) == "segment"


def test_knockout_slots_are_worth_asking_even_without_points() -> None:
    planner = _planner()
    impact = planner.impact_of("monthly_ad_spend", {"service_interest": "trafego_pago"})
    assert impact.can_knock_out
    assert impact.is_worth_asking


def test_conditional_rules_that_cannot_apply_are_ignored() -> None:
    # The minimum ad spend knockout only applies to paid traffic, and this lead wants branding
    impact = _planner().impact_of("monthly_ad_spend", {"service_interest": "branding"})
    assert not impact.can_knock_out


async def _talk(
    messages: list[str], **config: Any
) -> tuple[TurnResponse, FakeConversationRepository]:
    repo = FakeConversationRepository(active_rule_set=agency_rule_set(**config))
    service = StateMachineService(
        uow_factory=make_fake_uow_factory(repo),
        llm_adapter=FakeDeterministicLLMAdapter(),
        idempotency_timeout=60,
    )
    response = TurnResponse(reply_message="", current_state="INITIAL", is_finished=False)
    for index, text in enumerate(messages):
        response = await service.process_turn(
            TurnRequest(message_id=f"q{index}", phone_number="+5511977776666", user_message=text)
        )
    return response, repo


TIER_C_CONVERSATION = [
    "Sou gerente, preciso de tráfego pago.",
    "A gente investe uns 2 mil por mês em anúncios.",
    "Queremos começar agora.",
]


@pytest.mark.asyncio
async def test_impact_strategy_asks_segment_before_finishing() -> None:
    response, repo = await _talk(TIER_C_CONVERSATION, question_strategy="impact")
    assert response.current_state == ConversationState.AWAITING_SEGMENT
    assert response.reply_message == ASK_SEGMENT_REPLY
    assert repo.scoring_results == []
    assert repo.asked_slots["+5511977776666"][-1] == "segment"


@pytest.mark.asyncio
async def test_answer_to_impact_question_changes_the_tier() -> None:
    response, repo = await _talk(
        [*TIER_C_CONVERSATION, "Temos uma loja online de cosméticos."], question_strategy="impact"
    )
    assert response.reply_message == TIER_A_REPLY
    assert repo.scoring_results[-1]["tier"] == "A"


@pytest.mark.asyncio
async def test_dodged_impact_question_is_not_repeated() -> None:
    response, repo = await _talk(
        [*TIER_C_CONVERSATION, "Prefiro não dizer agora."], question_strategy="impact"
    )
    assert response.is_finished
    assert repo.scoring_results[-1]["tier"] == "C"


@pytest.mark.asyncio
async def test_required_only_strategy_finishes_without_optional_questions() -> None:
    response, repo = await _talk(TIER_C_CONVERSATION)
    assert response.is_finished
    assert repo.scoring_results[-1]["tier"] == "C"
    assert repo.scoring_results[-1]["confidence"] == 0.5
