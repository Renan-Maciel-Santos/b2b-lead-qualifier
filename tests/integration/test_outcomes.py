"""Integration tests for recording outcomes, calibration and asked slots (ADR 0009, phase 2)."""

import uuid

import pytest
from httpx import AsyncClient
from psycopg import AsyncConnection

from tests.conftest import API_KEY_INVASOR, API_KEY_OUTCOMES, API_KEY_READONLY, API_KEY_TEST
from tests.integration.test_two_axis_flow import (
    _activate_agency_rule_set,
    _random_phone,
    _send,
)

pytestmark = pytest.mark.asyncio

OUTCOMES_HEADERS = {"Authorization": f"Bearer {API_KEY_OUTCOMES}"}


async def _scored_lead(api_client: AsyncClient, db_admin: AsyncConnection) -> dict[str, object]:
    """Run a complete tier A conversation and return its lead record."""
    await _activate_agency_rule_set(db_admin)
    phone = _random_phone()
    await _send(api_client, phone, "Sou dona de um e-commerce e quero gestão de anúncios.")
    await _send(api_client, phone, "Investimos uns 15 mil por mês em anúncios.")
    await _send(api_client, phone, "Queremos começar este mês.")
    leads = await api_client.get("/v1/leads", headers={"Authorization": f"Bearer {API_KEY_TEST}"})
    lead: dict[str, object] = next(
        item for item in leads.json()["leads"] if item["phone_number"] == phone
    )
    return lead


async def test_lead_listing_reports_confidence_and_unknown_fields(
    api_client: AsyncClient, db_admin: AsyncConnection
) -> None:
    lead = await _scored_lead(api_client, db_admin)
    # role, segment, service, spend and timeframe known out of 8 point-awarding slots
    assert lead["confidence"] == 0.62
    assert lead["unknown_fields"] == [
        "came_by_referral",
        "has_trigger",
        "worked_with_agency_before",
    ]
    assert lead["outcome"] is None


async def test_outcome_is_recorded_once(api_client: AsyncClient, db_admin: AsyncConnection) -> None:
    lead = await _scored_lead(api_client, db_admin)
    url = f"/v1/leads/{lead['id']}/outcome"

    created = await api_client.post(
        url, json={"outcome": "won", "reason": "  Fechou o plano anual  "}, headers=OUTCOMES_HEADERS
    )
    assert created.status_code == 201
    assert created.json()["outcome"] == "won"
    assert created.json()["reason"] == "Fechou o plano anual"

    again = await api_client.post(url, json={"outcome": "lost"}, headers=OUTCOMES_HEADERS)
    assert again.status_code == 409

    leads = await api_client.get("/v1/leads", headers=OUTCOMES_HEADERS)
    stored = next(item for item in leads.json()["leads"] if item["id"] == lead["id"])
    assert stored["outcome"] == "won"


async def test_recording_outcomes_requires_leads_write(
    api_client: AsyncClient, db_admin: AsyncConnection
) -> None:
    lead = await _scored_lead(api_client, db_admin)
    response = await api_client.post(
        f"/v1/leads/{lead['id']}/outcome",
        json={"outcome": "won"},
        headers={"Authorization": f"Bearer {API_KEY_READONLY}"},
    )
    assert response.status_code == 403


async def test_unknown_or_foreign_result_is_not_found(
    api_client: AsyncClient, db_admin: AsyncConnection
) -> None:
    missing = await api_client.post(
        f"/v1/leads/{uuid.uuid4()}/outcome", json={"outcome": "won"}, headers=OUTCOMES_HEADERS
    )
    assert missing.status_code == 404

    lead = await _scored_lead(api_client, db_admin)
    invasor_leads = await api_client.get(
        "/v1/leads", headers={"Authorization": f"Bearer {API_KEY_INVASOR}"}
    )
    assert all(item["id"] != lead["id"] for item in invasor_leads.json()["leads"])


async def test_outcome_payload_is_validated(
    api_client: AsyncClient, db_admin: AsyncConnection
) -> None:
    lead = await _scored_lead(api_client, db_admin)
    url = f"/v1/leads/{lead['id']}/outcome"
    bad_outcome = await api_client.post(url, json={"outcome": "maybe"}, headers=OUTCOMES_HEADERS)
    long_reason = await api_client.post(
        url, json={"outcome": "lost", "reason": "x" * 201}, headers=OUTCOMES_HEADERS
    )
    assert bad_outcome.status_code == 422
    assert long_reason.status_code == 422


async def test_calibration_report_counts_outcomes_by_tier_and_rule(
    api_client: AsyncClient, db_admin: AsyncConnection
) -> None:
    lead = await _scored_lead(api_client, db_admin)
    await api_client.post(
        f"/v1/leads/{lead['id']}/outcome", json={"outcome": "won"}, headers=OUTCOMES_HEADERS
    )

    report = await api_client.get("/v1/reports/calibration", headers=OUTCOMES_HEADERS)
    assert report.status_code == 200
    body = report.json()
    tier_a = next(row for row in body["by_tier"] if row["tier"] == "A")
    assert tier_a["won"] >= 1
    assert tier_a["with_outcome"] >= 1
    segment_rule = next(
        row for row in body["by_rule"] if row["field"] == "segment" and row["value"] == "ecommerce"
    )
    assert segment_rule["won"] >= 1
    assert body["overall"]["with_outcome"] >= 1
    assert isinstance(body["enough_data"], bool)


async def test_asked_slots_are_persisted(
    api_client: AsyncClient, db_admin: AsyncConnection
) -> None:
    await _activate_agency_rule_set(db_admin)
    phone = _random_phone()
    await _send(api_client, phone, "Oi, tudo bem?")
    await _send(api_client, phone, "Quero gestão de anúncios.")

    async with db_admin.cursor() as cur:
        await cur.execute(
            "SELECT asked_slots FROM tenant_test.conversation_states WHERE phone_number = %s",
            (phone,),
        )
        row = await cur.fetchone()
    assert row is not None
    assert row[0] == ["service_interest", "monthly_ad_spend"]
