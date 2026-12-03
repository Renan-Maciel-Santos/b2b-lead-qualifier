"""Repository for reading scored leads of the current tenant."""

from typing import Any

from psycopg import AsyncConnection
from psycopg.rows import dict_row


class LeadsRepository:
    """Read access to scoring results joined with the rule set version that produced them."""

    def __init__(self, conn: AsyncConnection) -> None:
        """Initialize the repository with a tenant-scoped connection.

        Args:
            conn: Connection inside a tenant transaction (RLS context already set).
        """
        self.conn = conn

    async def list_recent_results(self, limit: int = 100) -> list[dict[str, Any]]:
        """Return the most recent scoring results with their rule set configuration.

        Args:
            limit: Maximum number of results, newest first.

        Returns:
            list[dict[str, Any]]: Result rows with rules and scoring_config of the applied version.
        """
        async with self.conn.cursor(row_factory=dict_row) as cur:
            await cur.execute(
                """
                SELECT
                    sr.id,
                    sr.phone_number,
                    sr.final_score,
                    sr.is_qualified,
                    sr.audit_trail,
                    sr.created_at,
                    sr.tier,
                    sr.fit_score,
                    sr.intent_score,
                    sr.confidence,
                    sr.unknown_fields,
                    lo.outcome,
                    COALESCE(srs.qualification_threshold, 50) AS qualification_threshold,
                    COALESCE(srs.rules, '[]'::jsonb) AS rules,
                    srs.scoring_config
                FROM scoring_results sr
                LEFT JOIN scoring_rule_sets srs
                    ON srs.id = sr.rule_set_id AND srs.tenant_id = sr.tenant_id
                LEFT JOIN lead_outcomes lo
                    ON lo.scoring_result_id = sr.id AND lo.tenant_id = sr.tenant_id
                ORDER BY sr.created_at DESC
                LIMIT %s
                """,
                (limit,),
            )
            return await cur.fetchall()
