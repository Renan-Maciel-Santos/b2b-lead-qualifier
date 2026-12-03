"""Tests for range/any_of/conditional rules, two-axis scoring and tiers (ADR 0009, phase 1)."""

from typing import Any

import pytest
from pydantic import ValidationError

from lead_qualifier.core.enums import ConversationState, Tier
from lead_qualifier.core.messages import TIER_A_REPLY, TIER_B_REPLY, TIER_C_REPLY
from lead_qualifier.core.schemas.conversation import TurnRequest, TurnResponse
from lead_qualifier.core.scoring.strategy import (
    AnyOfStrategy,
    KnockoutStrategy,
    RangeStrategy,
    ScoringConfigModel,
    build_strategies_from_rules,
    calculate_max_possible_score,
    parse_rule_set_config,
    parse_scoring_config,
)
from lead_qualifier.integrations.llm.fake_adapter import FakeDeterministicLLMAdapter
from lead_qualifier.services.scoring_service import ScoringService, tier_for
from lead_qualifier.services.state_machine import StateMachineService
from tests.agency_rule_set import (
    AGENCY_REQUIRED_SLOTS,
    AGENCY_RULES,
    AGENCY_SCORING_CONFIG,
    agency_rule_set,
)
from tests.fakes import FakeConversationRepository, make_fake_uow_factory


def _agency_service() -> ScoringService:
    strategies, _ = parse_rule_set_config(
        {"rules": AGENCY_RULES, "required_slots": AGENCY_REQUIRED_SLOTS}
    )
    return ScoringService(strategies, scoring_config=parse_scoring_config(AGENCY_SCORING_CONFIG))


# --- Rule types -----------------------------------------------------------------------------


def test_any_of_awards_points_only_for_listed_values() -> None:
    rule = AnyOfStrategy(field="segment", values=["ecommerce", "saude"], points=25)
    assert rule.evaluate({"segment": "saude"}).points == 25
    assert rule.evaluate({"segment": "industria"}).points == 0
    assert rule.evaluate({}).points == 0


@pytest.mark.parametrize(
    ("value", "expected"),
    [(5000, 25), (19999, 25), (4999, 0), (20000, 0), (None, 0), (True, 0), ("15000", 0)],
)
def test_range_uses_inclusive_bounds_and_ignores_non_numbers(value: Any, expected: int) -> None:
    rule = RangeStrategy(field="monthly_ad_spend", points=25, minimum=5000, maximum=19999)
    assert rule.evaluate({"monthly_ad_spend": value}).points == expected


def test_when_condition_limits_where_a_rule_applies() -> None:
    knockout = KnockoutStrategy(
        field="monthly_ad_spend", maximum=999, when={"service_interest": "trafego_pago"}
    )
    assert knockout.evaluate(
        {"monthly_ad_spend": 500, "service_interest": "trafego_pago"}
    ).is_knockout
    # Same low budget, but the lead wants branding: the minimum ad spend does not apply
    assert not knockout.evaluate(
        {"monthly_ad_spend": 500, "service_interest": "branding"}
    ).is_knockout


def test_knockout_accepts_a_list_of_values() -> None:
    knockout = KnockoutStrategy(field="role", values=["estudante", "estagiario"])
    assert knockout.evaluate({"role": "estagiario"}).is_knockout
    assert not knockout.evaluate({"role": "CEO"}).is_knockout


@pytest.mark.parametrize(
    "rule",
    [
        {"type": "range", "field": "monthly_ad_spend", "points": 10},
        {"type": "range", "field": "monthly_ad_spend", "min": 10, "max": 5, "points": 10},
        {"type": "any_of", "field": "segment", "values": [], "points": 10},
        {"type": "knockout", "field": "role"},
        {"type": "knockout", "field": "role", "value": "estudante", "values": ["estagiario"]},
        {"type": "exact_match", "field": "role", "value": "CEO", "points": 5, "dimension": "mood"},
    ],
)
def test_malformed_rules_are_rejected(rule: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        build_strategies_from_rules([rule])


@pytest.mark.parametrize(
    "config",
    [
        {"dimensions": {"fit": {"cap": 100, "threshold": 50}}},
        {
            "dimensions": {
                "fit": {"cap": 50, "threshold": 60},
                "intent": {"cap": 100, "threshold": 30},
            }
        },
        {**AGENCY_SCORING_CONFIG, "question_strategy": "llm_decides"},
    ],
)
def test_malformed_scoring_config_is_rejected(config: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        parse_scoring_config(config)


def test_scoring_config_is_optional() -> None:
    assert parse_scoring_config(None) is None


# --- Two-axis scoring and tiers -------------------------------------------------------------


@pytest.mark.parametrize(
    ("fit", "intent", "tier"),
    [(50, 30, Tier.A), (90, 0, Tier.B), (40, 50, Tier.C), (40, 10, Tier.D)],
)
def test_tier_matrix(fit: int, intent: int, tier: Tier) -> None:
    config = ScoringConfigModel.model_validate(AGENCY_SCORING_CONFIG)
    assert tier_for(fit, intent, config) == tier


def test_each_axis_is_capped() -> None:
    config = parse_scoring_config(
        {
            "dimensions": {
                "fit": {"cap": 40, "threshold": 30},
                "intent": {"cap": 100, "threshold": 30},
            }
        }
    )
    strategies = build_strategies_from_rules(
        [
            {"type": "exact_match", "field": "role", "value": "CEO", "points": 30},
            {"type": "range", "field": "monthly_ad_spend", "min": 1000, "points": 30},
        ]
    )
    result = ScoringService(strategies, scoring_config=config).calculate_score(
        {"role": "CEO", "monthly_ad_spend": 5000}
    )
    assert result.fit_score == 40
    assert result.final_score == 40


def test_reasons_carry_their_dimension() -> None:
    result = _agency_service().calculate_score(
        {"service_interest": "trafego_pago", "start_timeframe": "this_month"}
    )
    dimensions = {reason["field"]: reason["dimension"] for reason in result.reasons}
    assert dimensions == {"service_interest": "fit", "start_timeframe": "intent"}


def test_knockout_has_no_tier() -> None:
    result = _agency_service().calculate_score({"is_individual": True, "monthly_ad_spend": 50000})
    assert result.is_knocked_out
    assert result.tier is None
    assert result.is_qualified is False


def test_single_threshold_rule_sets_are_unchanged() -> None:
    strategies = build_strategies_from_rules(
        [
            {"type": "exact_match", "field": "role", "value": "CEO", "points": 50},
            {
                "type": "exact_match",
                "field": "start_timeframe",
                "value": "this_month",
                "points": 30,
            },
        ]
    )
    result = ScoringService(strategies, qualification_threshold=60).calculate_score(
        {"role": "CEO", "start_timeframe": "this_month"}
    )
    assert result.final_score == 80
    assert result.is_qualified is True
    assert result.tier is None
    assert result.fit_score is None


def test_max_possible_score_respects_caps() -> None:
    # Fit rules sum to 35 + 25 + 20 + 20 = 100 (capped at 100); intent to 30 + 20 + 20 + 10 = 80
    assert calculate_max_possible_score(AGENCY_RULES, AGENCY_SCORING_CONFIG) == 180
    capped = {
        "dimensions": {"fit": {"cap": 60, "threshold": 50}, "intent": {"cap": 50, "threshold": 30}}
    }
    assert calculate_max_possible_score(AGENCY_RULES, capped) == 110


# --- Conversation, end to end with the offline extractor ------------------------------------


async def _talk(messages: list[str]) -> tuple[TurnResponse, FakeConversationRepository]:
    repo = FakeConversationRepository(active_rule_set=agency_rule_set())
    service = StateMachineService(
        uow_factory=make_fake_uow_factory(repo),
        llm_adapter=FakeDeterministicLLMAdapter(),
        idempotency_timeout=60,
    )
    response = TurnResponse(reply_message="", current_state="INITIAL", is_finished=False)
    for index, text in enumerate(messages):
        response = await service.process_turn(
            TurnRequest(message_id=f"m{index}", phone_number="+5511988887777", user_message=text)
        )
    return response, repo


@pytest.mark.asyncio
async def test_asks_required_agency_questions_in_order() -> None:
    response, _ = await _talk(["Oi, tudo bem?"])
    assert response.current_state == ConversationState.AWAITING_SERVICE_INTEREST

    response, _ = await _talk(["Oi! Quero gestão de anúncios para minha loja online."])
    assert response.current_state == ConversationState.AWAITING_MONTHLY_AD_SPEND

    response, _ = await _talk(
        [
            "Quero gestão de anúncios para minha loja online.",
            "Investimos uns 15 mil por mês em anúncios.",
        ]
    )
    assert response.current_state == ConversationState.AWAITING_START_TIMEFRAME


@pytest.mark.asyncio
async def test_tier_a_good_fit_and_ready_to_start() -> None:
    response, repo = await _talk(
        [
            "Oi! Sou dona de um e-commerce de cosméticos e quero gestão de anúncios.",
            "Investimos uns 15 mil por mês em anúncios.",
            "Queremos começar este mês, por causa da Black Friday.",
        ]
    )
    assert response.current_state == ConversationState.QUALIFIED
    assert response.reply_message == TIER_A_REPLY
    result = repo.scoring_results[-1]
    # fit: 25 spend + 25 segment + 20 service + 20 role; intent: 30 timeframe + 20 trigger
    assert (result["tier"], result["fit_score"], result["intent_score"]) == ("A", 90, 50)


@pytest.mark.asyncio
async def test_tier_b_good_fit_without_urgency_is_nurtured() -> None:
    response, repo = await _talk(
        [
            "Sou diretora de uma clínica odontológica, procuro alguém para as redes sociais.",
            "Hoje investimos R$ 30.000 por mês em mídia.",
            "Estamos só pesquisando por enquanto.",
        ]
    )
    assert response.current_state == ConversationState.NOT_QUALIFIED
    assert response.reply_message == TIER_B_REPLY
    assert repo.scoring_results[-1]["tier"] == "B"


@pytest.mark.asyncio
async def test_tier_c_urgent_lead_outside_the_standard_package() -> None:
    response, repo = await _talk(
        [
            "Sou gerente de uma pizzaria, preciso de tráfego pago. Fui indicado pelo Marcos.",
            "A gente investe uns 2 mil por mês em anúncios.",
            "Queremos começar agora.",
        ]
    )
    assert response.current_state == ConversationState.QUALIFIED
    assert response.reply_message == TIER_C_REPLY
    result = repo.scoring_results[-1]
    # fit: 10 spend + 20 service + 10 role = 40; intent: 30 timeframe + 20 referral = 50
    assert (result["tier"], result["fit_score"], result["intent_score"]) == ("C", 40, 50)


@pytest.mark.asyncio
async def test_personal_request_is_knocked_out_on_first_message() -> None:
    response, repo = await _talk(["Queria uma arte para o aniversário da minha filha."])
    assert response.current_state == ConversationState.DISQUALIFIED
    assert repo.scoring_results[-1]["tier"] is None


@pytest.mark.asyncio
async def test_paid_traffic_below_minimum_spend_is_knocked_out() -> None:
    response, _ = await _talk(
        [
            "Preciso de tráfego pago para minha loja de roupas.",
            "Investimos uns R$ 500 por mês em anúncios.",
        ]
    )
    assert response.current_state == ConversationState.DISQUALIFIED
