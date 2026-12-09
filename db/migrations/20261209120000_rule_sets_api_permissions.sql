-- migrate:up
-- Enable versioned rule set publishing through the API while keeping ADR 0006 immutability intact.
-- app_user receives INSERT and UPDATE on scoring_rule_sets (no DELETE), and the existing
-- trg_enforce_rule_set_immutability trigger guarantees UPDATE can only toggle is_active.

CREATE OR REPLACE FUNCTION core.tenant_step_rule_sets_write(p_schema text)
RETURNS void
LANGUAGE plpgsql
AS $$
BEGIN
    PERFORM core.secure_tenant_table(p_schema, 'scoring_rule_sets', 'SELECT, INSERT, UPDATE');
END;
$$;

REVOKE EXECUTE ON FUNCTION core.tenant_step_rule_sets_write(text) FROM PUBLIC;

INSERT INTO core.tenant_schema_steps (step_order, function_name)
VALUES (60, 'tenant_step_rule_sets_write')
ON CONFLICT (step_order) DO UPDATE SET function_name = EXCLUDED.function_name;

DO $$
DECLARE
    v_tenant record;
BEGIN
    FOR v_tenant IN SELECT schema_name FROM core.tenants LOOP
        PERFORM core.tenant_step_rule_sets_write(v_tenant.schema_name);
    END LOOP;
END;
$$;

-- New scope required to publish new rule set versions; reading remains under leads:read
ALTER TABLE core.api_keys DROP CONSTRAINT IF EXISTS api_keys_scopes_check;
ALTER TABLE core.api_keys ADD CONSTRAINT api_keys_scopes_check
    CHECK (
        scopes <@ ARRAY['webhook:write', 'leads:read', 'leads:write', 'rules:write']::text[]
        AND cardinality(scopes) > 0
    );

-- migrate:down

-- Keys that only had rules:write are revoked rather than silently granted another scope
UPDATE core.api_keys
SET revoked_at = COALESCE(revoked_at, now()), scopes = ARRAY['leads:read']::text[]
WHERE scopes = ARRAY['rules:write']::text[];
UPDATE core.api_keys SET scopes = array_remove(scopes, 'rules:write');
ALTER TABLE core.api_keys DROP CONSTRAINT IF EXISTS api_keys_scopes_check;
ALTER TABLE core.api_keys ADD CONSTRAINT api_keys_scopes_check
    CHECK (
        scopes <@ ARRAY['webhook:write', 'leads:read', 'leads:write']::text[]
        AND cardinality(scopes) > 0
    );

DELETE FROM core.tenant_schema_steps WHERE step_order = 60;

DO $$
DECLARE
    v_tenant record;
BEGIN
    FOR v_tenant IN SELECT schema_name FROM core.tenants LOOP
        PERFORM core.secure_tenant_table(v_tenant.schema_name, 'scoring_rule_sets', 'SELECT');
    END LOOP;
END;
$$;

DROP FUNCTION IF EXISTS core.tenant_step_rule_sets_write(text);
