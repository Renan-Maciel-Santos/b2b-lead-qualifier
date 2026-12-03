-- migrate:up
-- ADR 0009, phase 1: optional two-axis configuration per rule set, and tier plus axis scores per result.
-- Every new column is nullable, so rule sets and results created before this migration keep their meaning.

-- Tenant provisioning step: adds the two-axis columns to a tenant schema (idempotent)
CREATE OR REPLACE FUNCTION core.tenant_step_two_axis_scoring(p_schema text)
RETURNS void
LANGUAGE plpgsql
AS $$
BEGIN
    -- Two-axis configuration (dimensions with cap and threshold); NULL keeps single-threshold scoring
    EXECUTE format(
        'ALTER TABLE %I.scoring_rule_sets ADD COLUMN IF NOT EXISTS scoring_config JSONB NULL '
        'CHECK (scoring_config IS NULL OR jsonb_typeof(scoring_config) = ''object'')',
        p_schema
    );

    -- Quadrant of the lead; NULL for single-threshold rule sets and knockouts
    EXECUTE format(
        'ALTER TABLE %I.scoring_results ADD COLUMN IF NOT EXISTS tier CHAR(1) NULL '
        'CHECK (tier IS NULL OR tier IN (''A'', ''B'', ''C'', ''D''))',
        p_schema
    );
    EXECUTE format(
        'ALTER TABLE %I.scoring_results ADD COLUMN IF NOT EXISTS fit_score INT NULL',
        p_schema
    );
    EXECUTE format(
        'ALTER TABLE %I.scoring_results ADD COLUMN IF NOT EXISTS intent_score INT NULL',
        p_schema
    );
END;
$$;

REVOKE EXECUTE ON FUNCTION core.tenant_step_two_axis_scoring(text) FROM PUBLIC;

INSERT INTO core.tenant_schema_steps (step_order, function_name)
VALUES (40, 'tenant_step_two_axis_scoring')
ON CONFLICT (step_order) DO UPDATE SET function_name = EXCLUDED.function_name;

-- The scoring configuration is part of the rule set version, so it is immutable too (ADR 0006)
CREATE OR REPLACE FUNCTION core.enforce_rule_set_immutability()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    IF (OLD.rules IS DISTINCT FROM NEW.rules OR
        OLD.required_slots IS DISTINCT FROM NEW.required_slots OR
        OLD.qualification_threshold IS DISTINCT FROM NEW.qualification_threshold OR
        OLD.scoring_config IS DISTINCT FROM NEW.scoring_config OR
        OLD.version IS DISTINCT FROM NEW.version OR
        OLD.tenant_id IS DISTINCT FROM NEW.tenant_id) THEN
        RAISE EXCEPTION 'Scoring rule sets are immutable per version. Field updates to rules, required_slots, qualification_threshold, scoring_config, version, or tenant_id are prohibited. Insert a new version instead.';
    END IF;
    RETURN NEW;
END;
$$;

DO $$
DECLARE
    v_tenant record;
BEGIN
    FOR v_tenant IN SELECT schema_name FROM core.tenants LOOP
        PERFORM core.tenant_step_two_axis_scoring(v_tenant.schema_name);
    END LOOP;
END;
$$;

-- migrate:down

DELETE FROM core.tenant_schema_steps WHERE step_order = 40;

CREATE OR REPLACE FUNCTION core.enforce_rule_set_immutability()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    IF (OLD.rules IS DISTINCT FROM NEW.rules OR
        OLD.required_slots IS DISTINCT FROM NEW.required_slots OR
        OLD.qualification_threshold IS DISTINCT FROM NEW.qualification_threshold OR
        OLD.version IS DISTINCT FROM NEW.version OR
        OLD.tenant_id IS DISTINCT FROM NEW.tenant_id) THEN
        RAISE EXCEPTION 'Scoring rule sets are immutable per version. Field updates to rules, required_slots, qualification_threshold, version, or tenant_id are prohibited. Insert a new version instead.';
    END IF;
    RETURN NEW;
END;
$$;

DO $$
DECLARE
    v_tenant record;
BEGIN
    FOR v_tenant IN SELECT schema_name FROM core.tenants LOOP
        EXECUTE format('ALTER TABLE %I.scoring_results DROP COLUMN IF EXISTS intent_score', v_tenant.schema_name);
        EXECUTE format('ALTER TABLE %I.scoring_results DROP COLUMN IF EXISTS fit_score', v_tenant.schema_name);
        EXECUTE format('ALTER TABLE %I.scoring_results DROP COLUMN IF EXISTS tier', v_tenant.schema_name);
        EXECUTE format('ALTER TABLE %I.scoring_rule_sets DROP COLUMN IF EXISTS scoring_config', v_tenant.schema_name);
    END LOOP;
END;
$$;

DROP FUNCTION IF EXISTS core.tenant_step_two_axis_scoring(text);
