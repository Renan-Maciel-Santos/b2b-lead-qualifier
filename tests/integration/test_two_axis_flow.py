"""Integration tests for two-axis scoring persisted in PostgreSQL and exposed by the leads API."""

import json
import random
import uuid

import pytest
from httpx import AsyncClient
from psycopg import AsyncConnection
from psycopg.errors import RaiseException

from tests.agency_rule_set import AGENCY_REQUIRED_SLOTS, AGENCY_RULES, AGENCY_SCORING_CONFIG
from tests.conftest import API_KEY_TEST, TENANT_TEST

pytestmark = pytest.mark.asyncio

AGENCY_VERSION = 90


async def _activate_agency_rule_set(db_admin: AsyncConnection) -> None:
    """Make the agency rule set the active version of the test tenant (reset by the fixtures)."""
    async with db_admin.cursor() as cur:
        await cur.execute(
            "UPDATE tenant_test.scoring_rule_sets SET is_active = false WHERE tenant_id = %s",
            (TENANT_TEST,),
        )
        await cur.execute(
            """
            INSERT INTO tenant_test.scoring_rule_sets (
                tenant_id, version, rules, required_slots, qualification_threshold,
                scoring_config, is_active
            ) VALUES (%s, %s, %s::jsonb, %s, 50, %s::jsonb, true)
            ON CONFLICT (tenant_id, version) DO UPDATE SET is_active = true
            """,
            (
                TENANT_TEST,
                AGENCY_VERSION,
                json.dumps(AGENCY_RULES),
                AGENCY_REQUIRED_SLOTS,
                json.dumps(AGENCY_SCORING_CONFIG),
            ),
        )
    await db_admin.commit()


def _random_phone() -> str:
    return "+5511" + "".join(random.choices("0123456789", k=9))


async def _send(api_client: AsyncClient, phone: str, text: str) -> dict[str, object]:
    response = await api_client.post(
        "/v1/conversations/turns",
        json={"message_id": f"msg_{uuid.uuid4()}", "phone_number": phone, "user_message": text},
        headers={"Authorization": f"Bearer {API_KEY_TEST}"},
    )
    assert response.status_code == 200
    body: dict[str, object] = response.json()
    return body


async def test_tier_and_axis_scores_are_persisted_and_listed(
    api_client: AsyncClient, db_admin: AsyncConnection
) -> None:
    await _activate_agency_rule_set(db_admin)
    phone = _random_phone()

    await _send(api_client, phone, "Sou dona de um e-commerce e quero gestão de anúncios.")
    await _send(api_client, phone, "Investimos uns 15 mil por mês em anúncios.")
    final = await _send(api_client, phone, "Queremos começar este mês, por causa da Black Friday.")
    assert final["current_state"] == "QUALIFIED"

    leads = await api_client.get("/v1/leads", headers={"Authorization": f"Bearer {API_KEY_TEST}"})
    lead = next(item for item in leads.json()["leads"] if item["phone_number"] == phone)
    assert (lead["tier"], lead["fit_score"], lead["intent_score"]) == ("A", 90, 50)
    assert lead["axes"] == {
        "fit": {"cap": 100, "threshold": 50},
        "intent": {"cap": 100, "threshold": 30},
    }
    assert lead["max_possible_score"] == 180
    assert {reason["dimension"] for reason in lead["reasons"]} == {"fit", "intent"}


async def test_scoring_config_is_immutable(db_admin: AsyncConnection) -> None:
    await _activate_agency_rule_set(db_admin)
    with pytest.raises(RaiseException):
        async with db_admin.cursor() as cur:
            await cur.execute(
                """
                UPDATE tenant_test.scoring_rule_sets
                SET scoring_config = '{"dimensions": {}}'::jsonb
                WHERE tenant_id = %s AND version = %s
                """,
                (TENANT_TEST, AGENCY_VERSION),
            )
    await db_admin.rollback()
