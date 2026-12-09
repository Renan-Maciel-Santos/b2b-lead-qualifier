"""Repository for listing and publishing versioned scoring rule sets."""

import json
from typing import Any

from psycopg import AsyncConnection
from psycopg.rows import dict_row


class RuleSetsRepository:
    """Tenant-scoped access to scoring_rule_sets respecting ADR 0006 immutability."""

    def __init__(self, conn: AsyncConnection) -> None:
        """Initialize the repository with a tenant-scoped connection.

        Args:
            conn: Connection inside a tenant transaction (RLS context already set).
        """
        self.conn = conn

    async def list_rule_sets(self) -> list[dict[str, Any]]:
        """Return all scoring rule set versions for the tenant, newest first.

        Returns:
            list[dict[str, Any]]: Stored rule set rows.
        """
        async with self.conn.cursor(row_factory=dict_row) as cur:
            await cur.execute(
                """
                SELECT
                    id,
                    version,
                    rules,
                    required_slots,
                    qualification_threshold,
                    scoring_config,
                    is_active,
                    created_at
                FROM scoring_rule_sets
                ORDER BY version DESC
                """
            )
            return await cur.fetchall()

    async def publish_rule_set(
        self,
        rules: list[dict[str, Any]],
        required_slots: list[str],
        qualification_threshold: int,
        scoring_config: dict[str, Any] | None,
    ) -> dict[str, Any]:
        """Deactivate the previous active version and insert a new active immutable version.

        Locks existing rows for the tenant so concurrent publications compute sequential
        version numbers without colliding on the (tenant_id, version) unique constraint.

        Args:
            rules: Validated JSON-serializable rule definitions.
            required_slots: Ordered required slot names.
            qualification_threshold: Single-axis fallback threshold.
            scoring_config: Optional two-axis configuration dictionary.

        Returns:
            dict[str, Any]: Newly inserted rule set row.
        """
        async with self.conn.cursor(row_factory=dict_row) as cur:
            # Lock existing versions for this tenant to serialize concurrent publications
            await cur.execute(
                """
                SELECT version
                FROM scoring_rule_sets
                ORDER BY version DESC
                FOR UPDATE
                """
            )
            existing = await cur.fetchall()
            next_version = (int(existing[0]["version"]) if existing else 0) + 1

            # ADR 0006 trigger allows toggling is_active while blocking edits to rule data
            await cur.execute(
                """
                UPDATE scoring_rule_sets
                SET is_active = false
                WHERE is_active = true
                """
            )

            await cur.execute(
                """
                INSERT INTO scoring_rule_sets (
                    version,
                    rules,
                    required_slots,
                    qualification_threshold,
                    scoring_config,
                    is_active
                )
                VALUES (%s, %s::jsonb, %s, %s, %s::jsonb, true)
                RETURNING
                    id,
                    version,
                    rules,
                    required_slots,
                    qualification_threshold,
                    scoring_config,
                    is_active,
                    created_at
                """,
                (
                    next_version,
                    json.dumps(rules),
                    required_slots,
                    qualification_threshold,
                    json.dumps(scoring_config) if scoring_config is not None else None,
                ),
            )
            row = await cur.fetchone()
            if row is None:
                raise RuntimeError("Failed to persist new scoring rule set version.")
            return row
