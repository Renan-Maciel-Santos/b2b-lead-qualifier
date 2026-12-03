"""Dashboard router providing lead monitoring endpoints and HTML view rendering."""

from pathlib import Path
from typing import Annotated, Any

import jinja2
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import HTMLResponse
from psycopg_pool import AsyncConnectionPool

from lead_qualifier.core.database import get_db_pool, tenant_transaction
from lead_qualifier.core.tenant import TenantContext, require_scope
from lead_qualifier.repositories.leads_repo import LeadsRepository
from lead_qualifier.services.leads_service import LeadsService

router = APIRouter(tags=["Dashboard"])

# Resolve template directory path using pathlib relative to this module
template_dir = Path(__file__).resolve().parent.parent.parent / "templates"
jinja_env = jinja2.Environment(
    loader=jinja2.FileSystemLoader(str(template_dir)),
    autoescape=True,
)


@router.get("/v1/leads")
async def get_leads(
    pool: Annotated[AsyncConnectionPool, Depends(get_db_pool)],
    tenant_ctx: Annotated[TenantContext, Depends(require_scope("leads:read"))],
) -> dict[str, Any]:
    """Retrieve the most recent lead qualification scores for the authenticated tenant.

    Args:
        pool: Injected shared application database pool.
        tenant_ctx: Injected immutable tenant security context.

    Returns:
        dict: Evaluated lead records with structured reasons, score breakdown, tier and thresholds.
    """
    async with tenant_transaction(pool, tenant_ctx) as conn:
        leads = await LeadsService(LeadsRepository(conn)).list_leads()
    return {"leads": leads}


@router.get("/dashboard", response_class=HTMLResponse)
def render_dashboard() -> str:
    """Render the dashboard HTML interface with strict Jinja2 autoescape enabled.

    Returns:
        HTMLResponse: Rendered HTML page with client-side key authentication.

    Raises:
        HTTPException: If template file is missing.
    """
    try:
        template = jinja_env.get_template("dashboard.html")
        return str(template.render())
    except jinja2.TemplateNotFound as err:
        raise HTTPException(
            status_code=404,
            detail="Dashboard template file not found.",
        ) from err
