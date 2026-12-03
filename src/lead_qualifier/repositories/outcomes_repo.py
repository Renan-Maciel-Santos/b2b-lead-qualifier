"""Repository for real lead outcomes and the counts behind the calibration report."""

from typing import Any
from uuid import UUID

from psycopg import AsyncConnection
from psycopg.errors import ForeignKeyViolation, UniqueViolation
from psycopg.rows import dict_row

from lead_qualifier.core.exceptions import (
    OutcomeAlreadyRecordedError,
    ScoringResultNotFoundError,
)


class OutcomesRepository:
    """Append-only access to lead_outcomes in the current tenant schema."""

    def __init__(self, conn: AsyncConnection) -> None:
        """Initialize the repository with a tenant-scoped connection.

        Args:
            conn: Connection inside a tenant transaction (RLS context already set).
        """
        self.conn = conn

    async def record_outcome(
        self,
        scoring_result_id: UUID,
        outcome: str,
        reason: str | None,
    ) -> dict[str, Any]:
        """Insert the outcome of a scoring result.

        Args:
            scoring_result_id: Result the outcome refers to.
            outcome: 'won' or 'lost'.
            reason: Optional short note.

        Returns:
            dict[str, Any]: Stored row.

        Raises:
            ScoringResultNotFoundError: If the result does not exist for this tenant.
            OutcomeAlreadyRecordedError: If the result already has an outcome.
        """
        async with self.conn.cursor(row_factory=dict_row) as cur:
            # The composite FK (tenant_id, scoring_result_id) rejects results of other tenants
            # exactly like missing ones, so both surface as "not found"
            try:
                await cur.execute(
                    """
                    INSERT INTO lead_outcomes (scoring_result_id, outcome, reason)
                    VALUES (%s, %s, %s)
                    RETURNING scoring_result_id, outcome, reason, recorded_at
                    """,
                    (scoring_result_id, outcome, reason),
                )
            except ForeignKeyViolation as err:
                raise ScoringResultNotFoundError(str(scoring_result_id)) from err
            except UniqueViolation as err:
                raise OutcomeAlreadyRecordedError(str(scoring_result_id)) from err
            row = await cur.fetchone()
            if row is None:
                raise ScoringResultNotFoundError(str(scoring_result_id))
            return row

    async def counts_by_tier(self) -> list[dict[str, Any]]:
        """Return lead, outcome and win counts per tier."""
        async with self.conn.cursor(row_factory=dict_row) as cur:
            await cur.execute(
                """
                SELECT
                    sr.tier,
                    count(*) AS leads,
                    count(lo.id) AS with_outcome,
                    count(*) FILTER (WHERE lo.outcome = 'won') AS won
                FROM scoring_results sr
                LEFT JOIN lead_outcomes lo
                    ON lo.scoring_result_id = sr.id AND lo.tenant_id = sr.tenant_id
                GROUP BY sr.tier
                ORDER BY sr.tier NULLS LAST
                """
            )
            return await cur.fetchall()

    async def counts_by_rule(self) -> list[dict[str, Any]]:
        """Return lead, outcome and win counts per rule that fired, across all rule set versions."""
        async with self.conn.cursor(row_factory=dict_row) as cur:
            await cur.execute(
                """
                SELECT
                    fired ->> 'rule_type' AS rule_type,
                    fired ->> 'field' AS field,
                    fired ->> 'value' AS value,
                    count(*) AS leads,
                    count(lo.id) AS with_outcome,
                    count(*) FILTER (WHERE lo.outcome = 'won') AS won
                FROM scoring_results sr
                CROSS JOIN LATERAL jsonb_array_elements(sr.audit_trail) AS fired
                LEFT JOIN lead_outcomes lo
                    ON lo.scoring_result_id = sr.id AND lo.tenant_id = sr.tenant_id
                WHERE jsonb_typeof(fired) = 'object'
                GROUP BY 1, 2, 3
                ORDER BY 2, 3
                """
            )
            return await cur.fetchall()
