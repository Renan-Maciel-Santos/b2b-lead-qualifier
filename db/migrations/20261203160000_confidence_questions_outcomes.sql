-- migrate:up
-- ADR 0009, phase 2: score confidence, slots already asked, real outcomes and the leads:write scope.

-- Tenant provisioning step (idempotent)
CREATE OR REPLACE FUNCTION core.tenant_step_outcomes(p_schema text)
RETURNS void
LANGUAGE plpgsql
AS $$
BEGIN
    -- Share of point-awarding slots that were known when the lead was scored (0.00 to 1.00)
    EXECUTE format(
        'ALTER TABLE %I.scoring_results ADD COLUMN IF NOT EXISTS confidence NUMERIC(3, 2) NULL '
        'CHECK (confidence IS NULL OR confidence BETWEEN 0 AND 1)',
        p_schema
    );
    EXECUTE format(
        'ALTER TABLE %I.scoring_results ADD COLUMN IF NOT EXISTS unknown_fields TEXT[] NULL',
        p_schema
    );

    -- Slots the assistant already asked for, so a dodged optional question is not repeated
    EXECUTE format(
        'ALTER TABLE %I.conversation_states ADD COLUMN IF NOT EXISTS asked_slots TEXT[] '
        'NOT NULL DEFAULT ''{}''::text[]',
        p_schema
    );

    -- Real outcome of a scored lead; append-only, at most one per result
    EXECUTE format($ddl$
        CREATE TABLE IF NOT EXISTS %I.lead_outcomes (
            id UUID NOT NULL DEFAULT gen_random_uuid(),
            tenant_id UUID NOT NULL DEFAULT core.current_tenant_id(),
            scoring_result_id UUID NOT NULL,
            outcome VARCHAR(4) NOT NULL CHECK (outcome IN ('won', 'lost')),
            -- Short free text written by the sales team, never by the lead
            reason VARCHAR(200) NULL,
            recorded_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            PRIMARY KEY (tenant_id, id),
            UNIQUE (tenant_id, scoring_result_id),
            CONSTRAINT fk_tenant
                FOREIGN KEY (tenant_id)
                REFERENCES core.tenants (id)
                ON DELETE CASCADE,
            -- Composite FK: an outcome can only point to a result of the same tenant
            CONSTRAINT fk_scoring_result
                FOREIGN KEY (tenant_id, scoring_result_id)
                REFERENCES %I.scoring_results (tenant_id, id)
                ON DELETE RESTRICT
        )
    $ddl$, p_schema, p_schema);

    PERFORM core.secure_tenant_table(p_schema, 'lead_outcomes', 'SELECT, INSERT');
END;
$$;

REVOKE EXECUTE ON FUNCTION core.tenant_step_outcomes(text) FROM PUBLIC;

INSERT INTO core.tenant_schema_steps (step_order, function_name)
VALUES (50, 'tenant_step_outcomes')
ON CONFLICT (step_order) DO UPDATE SET function_name = EXCLUDED.function_name;

DO $$
DECLARE
    v_tenant record;
BEGIN
    FOR v_tenant IN SELECT schema_name FROM core.tenants LOOP
        PERFORM core.tenant_step_outcomes(v_tenant.schema_name);
    END LOOP;
END;
$$;

-- New scope to record outcomes; reading stays under leads:read
ALTER TABLE core.api_keys DROP CONSTRAINT IF EXISTS api_keys_scopes_check;
ALTER TABLE core.api_keys ADD CONSTRAINT api_keys_scopes_check
    CHECK (
        scopes <@ ARRAY['webhook:write', 'leads:read', 'leads:write']::text[]
        AND cardinality(scopes) > 0
    );

-- migrate:down

-- Keys that only had leads:write are revoked (not deleted, and not given another scope)
UPDATE core.api_keys
SET revoked_at = COALESCE(revoked_at, now()), scopes = ARRAY['leads:read']::text[]
WHERE scopes = ARRAY['leads:write']::text[];
UPDATE core.api_keys SET scopes = array_remove(scopes, 'leads:write');
ALTER TABLE core.api_keys DROP CONSTRAINT IF EXISTS api_keys_scopes_check;
ALTER TABLE core.api_keys ADD CONSTRAINT api_keys_scopes_check
    CHECK (scopes <@ ARRAY['webhook:write', 'leads:read']::text[] AND cardinality(scopes) > 0);

DELETE FROM core.tenant_schema_steps WHERE step_order = 50;

DO $$
DECLARE
    v_tenant record;
BEGIN
    FOR v_tenant IN SELECT schema_name FROM core.tenants LOOP
        EXECUTE format('DROP TABLE IF EXISTS %I.lead_outcomes', v_tenant.schema_name);
        EXECUTE format('ALTER TABLE %I.conversation_states DROP COLUMN IF EXISTS asked_slots', v_tenant.schema_name);
        EXECUTE format('ALTER TABLE %I.scoring_results DROP COLUMN IF EXISTS unknown_fields', v_tenant.schema_name);
        EXECUTE format('ALTER TABLE %I.scoring_results DROP COLUMN IF EXISTS confidence', v_tenant.schema_name);
    END LOOP;
END;
$$;

DROP FUNCTION IF EXISTS core.tenant_step_outcomes(text);
