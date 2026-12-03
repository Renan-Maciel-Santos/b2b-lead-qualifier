"""Routes for recording real lead outcomes and reading the calibration report (ADR 0009)."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from psycopg_pool import AsyncConnectionPool

from lead_qualifier.core.database import get_db_pool, tenant_transaction
from lead_qualifier.core.exceptions import (
    OutcomeAlreadyRecordedError,
    ScoringResultNotFoundError,
)
from lead_qualifier.core.schemas.outcomes import (
    CalibrationReport,
    OutcomeRequest,
    OutcomeResponse,
)
from lead_qualifier.core.tenant import TenantContext, require_scope
from lead_qualifier.repositories.outcomes_repo import OutcomesRepository
from lead_qualifier.services.outcomes_service import OutcomesService

router = APIRouter(tags=["Outcomes"])


@router.post(
    "/v1/leads/{scoring_result_id}/outcome",
    response_model=OutcomeResponse,
    status_code=status.HTTP_201_CREATED,
)
async def record_outcome(
    scoring_result_id: UUID,
    request: OutcomeRequest,
    pool: Annotated[AsyncConnectionPool, Depends(get_db_pool)],
    tenant_ctx: Annotated[TenantContext, Depends(require_scope("leads:write"))],
) -> OutcomeResponse:
    """Record whether a scored lead became a client.

    Args:
        scoring_result_id: Scoring result ID as returned by GET /v1/leads.
        request: Outcome and optional note.
        pool: Injected database pool.
        tenant_ctx: Tenant context of a key with the leads:write scope.

    Returns:
        OutcomeResponse: Stored outcome.

    Raises:
        HTTPException: 404 if the result does not exist for the tenant, 409 if already recorded.
    """
    try:
        async with tenant_transaction(pool, tenant_ctx) as conn:
            return await OutcomesService(OutcomesRepository(conn)).record(
                scoring_result_id, request
            )
    except ScoringResultNotFoundError as err:
        raise HTTPException(status_code=404, detail="Scoring result not found.") from err
    except OutcomeAlreadyRecordedError as err:
        raise HTTPException(
            status_code=409, detail="Outcome already recorded for this scoring result."
        ) from err


@router.get("/v1/reports/calibration", response_model=CalibrationReport)
async def calibration_report(
    pool: Annotated[AsyncConnectionPool, Depends(get_db_pool)],
    tenant_ctx: Annotated[TenantContext, Depends(require_scope("leads:read"))],
) -> CalibrationReport:
    """Return win rates per tier and per rule so weights can be adjusted with evidence.

    Args:
        pool: Injected database pool.
        tenant_ctx: Tenant context of a key with the leads:read scope.

    Returns:
        CalibrationReport: Counts, rates and whether there is enough data to act on them.
    """
    async with tenant_transaction(pool, tenant_ctx) as conn:
        return await OutcomesService(OutcomesRepository(conn)).calibration()
