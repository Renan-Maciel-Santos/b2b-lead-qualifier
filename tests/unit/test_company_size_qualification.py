"""Tests for company size as a required slot and revenue as an optional bonus (ADR 0008)."""

from typing import Any

import pytest
from pydantic import ValidationError

from lead_qualifier.core.enums import CompanySize, ConversationState
from lead_qualifier.core.messages import ASK_COMPANY_SIZE_REPLY
from lead_qualifier.core.schemas.conversation import TurnRequest, TurnResponse
from lead_qualifier.core.scoring.strategy import parse_rule_set_config
from lead_qualifier.core.slot_questions import ASKABLE_SLOTS
from lead_qualifier.integrations.llm.fake_adapter import (
    FakeDeterministicLLMAdapter,
    extract_company_size,
)
from lead_qualifier.services.state_machine import StateMachineService
from tests.fakes import FakeConversationRepository, make_fake_uow_factory

# Mirrors the demo tenant rule set version 2 in db/seeds/demo.sql
DEMO_RULE_SET_V2: dict[str, Any] = {
    "id": "22222222-0000-0000-0000-000000000002",
    "rules": [
        {"type": "knockout", "field": "role", "value": "estudante"},
        {"type": "knockout", "field": "role", "value": "estagiario"},
        {"type": "knockout", "field": "revenue_tier", "value": "below_500k"},
        {"type": "exact_match", "field": "role", "value": "CEO", "points": 50},
        {"type": "exact_match", "field": "role", "value": "Diretor", "points": 40},
        {"type": "exact_match", "field": "role", "value": "Gerente", "points": 25},
        {
            "type": "exact_match",
            "field": "company_size",
            "value": "enterprise_above_200",
            "points": 30,
        },
        {"type": "exact_match", "field": "company_size", "value": "large_51_to_200", "points": 20},
        {"type": "exact_match", "field": "company_size", "value": "medium_11_to_50", "points": 10},
        {"type": "exact_match", "field": "revenue_tier", "value": "2m_to_10m", "points": 35},
        {"type": "exact_match", "field": "revenue_tier", "value": "above_10m", "points": 50},
    ],
    "required_slots": ["role", "company_size"],
    "qualification_threshold": 50,
}


def _build_service() -> tuple[StateMachineService, FakeConversationRepository]:
    repo = FakeConversationRepository(active_rule_set=DEMO_RULE_SET_V2)
    service = StateMachineService(
        uow_factory=make_fake_uow_factory(repo),
        llm_adapter=FakeDeterministicLLMAdapter(),
        idempotency_timeout=60,
    )
    return service, repo


async def _send(
    service: StateMachineService, message_id: str, phone: str, text: str
) -> TurnResponse:
    return await service.process_turn(
        TurnRequest(message_id=message_id, phone_number=phone, user_message=text)
    )


def test_every_askable_slot_has_a_matching_awaiting_state() -> None:
    """Each registry entry must point to a waiting state, never to a terminal one."""
    for slot, question in ASKABLE_SLOTS.items():
        assert question.state.value.startswith("AWAITING_"), slot
        assert question.question


def test_rule_set_rejects_required_slot_without_a_question() -> None:
    """A rule set cannot require a slot the assistant has no question for."""
    rules = [{"type": "exact_match", "field": "role", "value": "CEO", "points": 50}]

    with pytest.raises(ValidationError) as exc_info:
        parse_rule_set_config({"rules": rules, "required_slots": ["role", "name"]})

    assert "no question" in str(exc_info.value)


@pytest.mark.asyncio
async def test_asks_company_size_after_role_instead_of_revenue() -> None:
    """With role and company size required, the second question is about headcount."""
    service, _ = _build_service()

    response = await _send(service, "m1", "+5511999994444", "Sou CEO de uma empresa de software.")

    assert response.current_state == ConversationState.AWAITING_COMPANY_SIZE
    assert response.reply_message == ASK_COMPANY_SIZE_REPLY
    assert response.is_finished is False


@pytest.mark.asyncio
async def test_qualifies_without_revenue() -> None:
    """Role and company size alone are enough to reach a final decision."""
    service, repo = _build_service()
    phone = "+5511999994444"

    await _send(service, "m1", phone, "Sou CEO de uma empresa de software.")
    response = await _send(service, "m2", phone, "Somos 350 funcionários.")

    assert response.current_state == ConversationState.QUALIFIED
    result = repo.scoring_results[-1]
    assert result["final_score"] == 80
    assert result["is_qualified"] is True
    assert {r["field"] for r in result["audit_trail"]} == {"role", "company_size"}


@pytest.mark.asyncio
async def test_volunteered_revenue_adds_bonus_points() -> None:
    """Revenue is never asked for, but it still scores when the lead mentions it."""
    service, repo = _build_service()
    phone = "+5511999995555"

    await _send(service, "m1", phone, "Sou gerente comercial.")
    response = await _send(service, "m2", phone, "Somos 40 pessoas e faturamos 5 milhões por ano.")

    assert response.current_state == ConversationState.QUALIFIED
    # Gerente (25) + medium company (10) + revenue 2m_to_10m (35)
    assert repo.scoring_results[-1]["final_score"] == 70


@pytest.mark.asyncio
async def test_low_score_without_revenue_is_not_qualified() -> None:
    """Without the revenue bonus, a manager at a mid-sized company stays below the cutoff."""
    service, repo = _build_service()
    phone = "+5511999996666"

    await _send(service, "m1", phone, "Sou gerente de projetos.")
    response = await _send(service, "m2", phone, "Somos uns 40 colaboradores.")

    assert response.current_state == ConversationState.NOT_QUALIFIED
    assert repo.scoring_results[-1]["final_score"] == 35


@pytest.mark.asyncio
async def test_volunteered_low_revenue_still_knocks_out() -> None:
    """A knockout applies whenever its value is known, even for a slot that is not required."""
    service, repo = _build_service()
    phone = "+5511999997777"

    response = await _send(service, "m1", phone, "Sou CEO, faturamos abaixo de 500 mil por ano.")

    assert response.current_state == ConversationState.DISQUALIFIED
    assert repo.scoring_results[-1]["is_qualified"] is False


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("somos 350 funcionários", CompanySize.ENTERPRISE),
        ("mais de 200 colaboradores", CompanySize.ENTERPRISE),
        ("uma equipe de 120 pessoas", CompanySize.LARGE),
        ("somos 40 pessoas", CompanySize.MEDIUM),
        ("de 11 a 50", CompanySize.MEDIUM),
        ("temos 8 funcionarios", CompanySize.SMALL),
        ("só eu mesmo", CompanySize.SOLO),
        ("isso eu não sei", None),
        ("sou ceo", None),
    ],
)
def test_fake_extractor_maps_headcount_to_company_size(
    text: str, expected: CompanySize | None
) -> None:
    """The offline extractor maps common headcount phrases to the right bracket."""
    size, _ = extract_company_size(text)
    assert size == expected


def test_headcount_is_not_read_as_revenue() -> None:
    """'mais de 100 funcionários' contains 'mais de 10' but must not become revenue above 10M."""
    _, remaining = extract_company_size("somos mais de 100 funcionários")
    assert "mais de 10" not in remaining
