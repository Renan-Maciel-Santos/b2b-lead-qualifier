"""Routes for inspecting and publishing versioned tenant scoring rule sets."""

from typing import Annotated

from fastapi import APIRouter, Depends, status
from psycopg_pool import AsyncConnectionPool

from lead_qualifier.core.database import get_db_pool, tenant_transaction
from lead_qualifier.core.schemas.rule_sets import (
    CreateRuleSetRequest,
    RuleSetResponse,
    RuleSetsListResponse,
)
from lead_qualifier.core.tenant import TenantContext, require_scope
from lead_qualifier.repositories.rule_sets_repo import RuleSetsRepository
from lead_qualifier.services.rule_sets_service import RuleSetsService

router = APIRouter(tags=["Rule Sets"])


@router.get("/v1/rule-sets", response_model=RuleSetsListResponse)
async def list_rule_sets(
    pool: Annotated[AsyncConnectionPool, Depends(get_db_pool)],
    tenant_ctx: Annotated[TenantContext, Depends(require_scope("leads:read"))],
) -> RuleSetsListResponse:
    """List scoring rule set versions for the authenticated tenant, newest first.

    Args:
        pool: Injected shared application database pool.
        tenant_ctx: Injected immutable tenant security context.

    Returns:
        RuleSetsListResponse: All rule set versions and whether caller can publish updates.
    """
    async with tenant_transaction(pool, tenant_ctx) as conn:
        return await RuleSetsService(RuleSetsRepository(conn)).list_rule_sets(
            can_edit="rules:write" in tenant_ctx.scopes
        )


@router.post(
    "/v1/rule-sets",
    response_model=RuleSetResponse,
    status_code=status.HTTP_201_CREATED,
)
async def publish_rule_set(
    request: CreateRuleSetRequest,
    pool: Annotated[AsyncConnectionPool, Depends(get_db_pool)],
    tenant_ctx: Annotated[TenantContext, Depends(require_scope("rules:write"))],
) -> RuleSetResponse:
    """Publish a new active immutable scoring rule set version for the tenant.

    Args:
        request: Validated rule set definition.
        pool: Injected shared application database pool.
        tenant_ctx: Injected tenant context carrying the rules:write scope.

    Returns:
        RuleSetResponse: Newly published active version.
    """
    async with tenant_transaction(pool, tenant_ctx) as conn:
        return await RuleSetsService(RuleSetsRepository(conn)).publish_rule_set(request)
