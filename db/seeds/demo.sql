-- Development seed: do not run in production.
-- Usage: docker compose exec -T postgres psql -v ON_ERROR_STOP=1 -U postgres -d b2b_lead_qualifier -f /db/seeds/demo.sql

-- Provision demo tenant (Acme Corp) with dedicated schema
SELECT core.provision_tenant(
    '11111111-1111-1111-1111-111111111111',
    'Acme Corp (Demo)',
    'tenant_demo'
);

-- Version 1 (historical): role and revenue required. Kept so past scores stay explainable,
-- but inactive. Rule sets are immutable (ADR 0006), so changes always become a new version.
INSERT INTO tenant_demo.scoring_rule_sets (tenant_id, version, rules, required_slots, qualification_threshold, is_active)
VALUES (
    '11111111-1111-1111-1111-111111111111',
    1,
    '[
        {"type": "knockout", "field": "role", "value": "estudante"},
        {"type": "knockout", "field": "role", "value": "estagiario"},
        {"type": "knockout", "field": "revenue_tier", "value": "below_500k"},
        {"type": "exact_match", "field": "role", "value": "CEO", "points": 50},
        {"type": "exact_match", "field": "role", "value": "Diretor", "points": 40},
        {"type": "exact_match", "field": "role", "value": "Gerente", "points": 25},
        {"type": "exact_match", "field": "revenue_tier", "value": "2m_to_10m", "points": 35},
        {"type": "exact_match", "field": "revenue_tier", "value": "above_10m", "points": 50},
        {"type": "exact_match", "field": "company_size", "value": "enterprise_above_200", "points": 30}
    ]'::jsonb,
    ARRAY['role', 'revenue_tier']::text[],
    50,
    false
)
ON CONFLICT (tenant_id, version) DO UPDATE SET
    is_active = EXCLUDED.is_active;

-- Version 2 (historical): role and company size required, revenue is an optional bonus (ADR 0008).
-- The revenue knockout stays: it applies whenever the lead volunteers a revenue below the minimum.
INSERT INTO tenant_demo.scoring_rule_sets (tenant_id, version, rules, required_slots, qualification_threshold, is_active)
VALUES (
    '11111111-1111-1111-1111-111111111111',
    2,
    '[
        {"type": "knockout", "field": "role", "value": "estudante"},
        {"type": "knockout", "field": "role", "value": "estagiario"},
        {"type": "knockout", "field": "revenue_tier", "value": "below_500k"},
        {"type": "exact_match", "field": "role", "value": "CEO", "points": 50},
        {"type": "exact_match", "field": "role", "value": "Diretor", "points": 40},
        {"type": "exact_match", "field": "role", "value": "Gerente", "points": 25},
        {"type": "exact_match", "field": "company_size", "value": "enterprise_above_200", "points": 30},
        {"type": "exact_match", "field": "company_size", "value": "large_51_to_200", "points": 20},
        {"type": "exact_match", "field": "company_size", "value": "medium_11_to_50", "points": 10},
        {"type": "exact_match", "field": "revenue_tier", "value": "2m_to_10m", "points": 35},
        {"type": "exact_match", "field": "revenue_tier", "value": "above_10m", "points": 50}
    ]'::jsonb,
    ARRAY['role', 'company_size']::text[],
    50,
    false
)
ON CONFLICT (tenant_id, version) DO UPDATE SET
    is_active = EXCLUDED.is_active;

-- Version 3 (active): marketing agency scoring with fit x intent tiers (ADR 0009).
-- Fit: ad spend, segment, service and role. Intent: timeframe, trigger, referral, previous agency.
-- Optional questions are asked only when the answer could change the tier ("impact").
INSERT INTO tenant_demo.scoring_rule_sets (
    tenant_id, version, rules, required_slots, qualification_threshold, scoring_config, is_active
)
VALUES (
    '11111111-1111-1111-1111-111111111111',
    3,
    '[
        {"type": "knockout", "field": "is_individual", "value": true},
        {"type": "knockout", "field": "role", "values": ["estudante", "estagiario"]},
        {"type": "knockout", "field": "monthly_ad_spend", "max": 999, "when": {"service_interest": "trafego_pago"}},
        {"type": "range", "field": "monthly_ad_spend", "min": 1000, "max": 4999, "points": 10},
        {"type": "range", "field": "monthly_ad_spend", "min": 5000, "max": 19999, "points": 25},
        {"type": "range", "field": "monthly_ad_spend", "min": 20000, "points": 35},
        {"type": "any_of", "field": "segment", "values": ["ecommerce", "saude", "educacao"], "points": 25},
        {"type": "any_of", "field": "segment", "values": ["servicos_b2b", "imobiliario"], "points": 10},
        {"type": "any_of", "field": "service_interest", "values": ["trafego_pago", "social_media", "seo"], "points": 20},
        {"type": "any_of", "field": "service_interest", "values": ["site_landing", "branding"], "points": 5},
        {"type": "any_of", "field": "role", "values": ["CEO", "Diretor", "Sócio"], "points": 20},
        {"type": "exact_match", "field": "role", "value": "Gerente", "points": 10},
        {"type": "exact_match", "field": "start_timeframe", "value": "this_month", "points": 30, "dimension": "intent"},
        {"type": "exact_match", "field": "start_timeframe", "value": "within_3_months", "points": 15, "dimension": "intent"},
        {"type": "exact_match", "field": "has_trigger", "value": true, "points": 20, "dimension": "intent"},
        {"type": "exact_match", "field": "came_by_referral", "value": true, "points": 20, "dimension": "intent"},
        {"type": "exact_match", "field": "worked_with_agency_before", "value": true, "points": 10, "dimension": "intent"}
    ]'::jsonb,
    ARRAY['service_interest', 'monthly_ad_spend', 'start_timeframe']::text[],
    50,
    '{"dimensions": {"fit": {"cap": 100, "threshold": 50}, "intent": {"cap": 100, "threshold": 30}}, "question_strategy": "impact", "max_questions": 4}'::jsonb,
    true
)
ON CONFLICT (tenant_id, version) DO UPDATE SET
    is_active = EXCLUDED.is_active;

-- Demo API key (raw: b2b_live_demo_acme_111111111111111111111111)
INSERT INTO core.api_keys (tenant_id, key_hash, name, scopes)
VALUES (
    '11111111-1111-1111-1111-111111111111',
    'c48f33e192081d5ac00cfb904661389f1ca84c35360ba4d21a003f8dd23aa72c',
    'Acme Demo Default Key',
    ARRAY['webhook:write', 'leads:read', 'leads:write', 'rules:write']::text[]
)
ON CONFLICT (key_hash) DO UPDATE SET scopes = EXCLUDED.scopes;
