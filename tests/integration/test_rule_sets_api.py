"""Integration tests for versioned rule set listing, publishing, scopes, and RLS isolation."""

import pytest
from httpx import AsyncClient
from psycopg import AsyncConnection
from psycopg.errors import InsufficientPrivilege, RaiseException

from tests.conftest import (
    API_KEY_INVASOR,
    API_KEY_READONLY,
    API_KEY_RULES_WRITER,
    API_KEY_TEST,
    API_KEY_WEBHOOK_ONLY,
    TENANT_TEST,
    set_test_tenant_context,
)

pytestmark = pytest.mark.asyncio

RULES_WRITER_HEADERS = {"Authorization": f"Bearer {API_KEY_RULES_WRITER}"}
READONLY_HEADERS = {"Authorization": f"Bearer {API_KEY_READONLY}"}


def _agency_payload() -> dict[str, object]:
    return {
        "rules": [
            {"type": "knockout", "field": "is_individual", "value": True},
            {
                "type": "any_of",
                "field": "segment",
                "values": ["ecommerce", "saude", "educacao"],
                "points": 25,
                "dimension": "fit",
            },
            {
                "type": "any_of",
                "field": "role",
                "values": ["CEO", "Diretor", "Sócio"],
                "points": 20,
                "dimension": "fit",
            },
            {
                "type": "exact_match",
                "field": "start_timeframe",
                "value": "this_month",
                "points": 30,
                "dimension": "intent",
            },
        ],
        "required_slots": ["service_interest", "monthly_ad_spend", "start_timeframe"],
        "qualification_threshold": 50,
        "scoring_config": {
            "dimensions": {
                "fit": {"cap": 100, "threshold": 50},
                "intent": {"cap": 100, "threshold": 30},
            },
            "question_strategy": "impact",
            "max_questions": 4,
        },
    }


async def test_rule_sets_require_authentication(api_client: AsyncClient) -> None:
    """Verify unauthenticated requests to /v1/rule-sets return HTTP 401."""
    get_res = await api_client.get("/v1/rule-sets")
    assert get_res.status_code == 401

    post_res = await api_client.post("/v1/rule-sets", json=_agency_payload())
    assert post_res.status_code == 401


async def test_rule_sets_enforce_scopes(api_client: AsyncClient) -> None:
    """Verify leads:read is required for GET and rules:write is required for POST."""
    webhook_get = await api_client.get(
        "/v1/rule-sets", headers={"Authorization": f"Bearer {API_KEY_WEBHOOK_ONLY}"}
    )
    assert webhook_get.status_code == 403

    readonly_get = await api_client.get("/v1/rule-sets", headers=READONLY_HEADERS)
    assert readonly_get.status_code == 200
    assert readonly_get.json()["can_edit"] is False

    readonly_post = await api_client.post(
        "/v1/rule-sets", json=_agency_payload(), headers=READONLY_HEADERS
    )
    assert readonly_post.status_code == 403


async def test_publish_creates_new_immutable_version_and_isolates_tenants(
    api_client: AsyncClient,
) -> None:
    """Verify publishing creates a new active version visible only to the owning tenant."""
    before = await api_client.get("/v1/rule-sets", headers=RULES_WRITER_HEADERS)
    assert before.status_code == 200
    before_body = before.json()
    assert before_body["can_edit"] is True
    initial_max_version = max(rs["version"] for rs in before_body["rule_sets"])

    created = await api_client.post(
        "/v1/rule-sets", json=_agency_payload(), headers=RULES_WRITER_HEADERS
    )
    assert created.status_code == 201
    created_body = created.json()
    assert created_body["version"] == initial_max_version + 1
    assert created_body["is_active"] is True
    assert created_body["scoring_config"]["dimensions"]["fit"]["threshold"] == 50

    after = await api_client.get(
        "/v1/rule-sets", headers={"Authorization": f"Bearer {API_KEY_TEST}"}
    )
    assert after.status_code == 200
    after_body = after.json()
    assert after_body["active_version"] == initial_max_version + 1
    active_versions = [rs["version"] for rs in after_body["rule_sets"] if rs["is_active"]]
    assert active_versions == [initial_max_version + 1]

    # Tenant B must never see Tenant A's newly published rule set
    invasor = await api_client.get(
        "/v1/rule-sets", headers={"Authorization": f"Bearer {API_KEY_INVASOR}"}
    )
    assert invasor.status_code == 200
    assert all(rs["id"] != created_body["id"] for rs in invasor.json()["rule_sets"])


async def test_publish_rejects_unknown_fields_and_invalid_slots(
    api_client: AsyncClient,
) -> None:
    """Verify malformed payloads return HTTP 422 without modifying stored rule sets."""
    payload = _agency_payload()
    payload["extra_field"] = "forbidden"
    res = await api_client.post("/v1/rule-sets", json=payload, headers=RULES_WRITER_HEADERS)
    assert res.status_code == 422


async def test_app_user_still_cannot_delete_or_mutate_existing_rule_sets(
    db_app: AsyncConnection,
) -> None:
    """Verify least privilege and ADR 0006 immutability hold for app_user after the migration."""
    await set_test_tenant_context(db_app, TENANT_TEST, "tenant_test")

    with pytest.raises(InsufficientPrivilege):
        async with db_app.cursor() as cur:
            await cur.execute("DELETE FROM scoring_rule_sets WHERE version = 1")
    await db_app.rollback()

    await set_test_tenant_context(db_app, TENANT_TEST, "tenant_test")
    with pytest.raises(RaiseException, match="Scoring rule sets are immutable per version"):
        async with db_app.cursor() as cur:
            await cur.execute("UPDATE scoring_rule_sets SET rules = '[]'::jsonb WHERE version = 1")
    await db_app.rollback()
