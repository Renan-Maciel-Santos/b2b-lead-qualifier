# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.3.0] - 2026-12-22

### Added

- **Versioned scoring rule sets API.** Added `GET /v1/rule-sets` (`leads:read`) and `POST /v1/rule-sets` (`rules:write`) to list active and historical rule sets and publish new immutable versions atomically with `SELECT ... FOR UPDATE` under tenant RLS ([#21](https://github.com/Renan-Maciel-Santos/b2b-lead-qualifier/pull/21)).
- **`rules:write` API key scope and migration.** Migration `20261209120000_rule_sets_api_permissions.sql` adds the `rules:write` scope and grants `app_user` `SELECT, INSERT, UPDATE` (no `DELETE`) on `scoring_rule_sets`, while the ADR 0006 database trigger still blocks mutating any field other than `is_active`.
- **Scoring rules configuration tab in `/dashboard`.** Operators can inspect active and historical rule versions, adjust Fit × Intent thresholds and required slots, edit weights per role, segment, ad spend range or knockout rule, and publish a new immutable version without altering historical scores, rendered strictly via DOM APIs (zero `innerHTML`).
- **Dashboard rules screenshots.** Added `docs/images/dashboard_rules_desktop.png` and `docs/images/dashboard_rules_mobile.png`.

## [0.2.0] - 2026-12-03

### Added

- **Two-axis scoring with tiers.** Rules count towards fit or intent; rule sets with a `scoring_config` cap each axis and map both scores to tiers A–D, each with its own reply. New `any_of` and `range` rules, list and range knockouts, and `when` conditions on any rule ([ADR 0009](docs/adr/0009-two-axis-scoring-with-tiers.md)).
- **Marketing agency slots.** Segment, service, monthly ad spend, start timeframe and yes/no signals (trigger, referral, previous agency, personal request), with questions for the first four and offline extraction for demos and tests.
- **Confidence and impact-driven questions.** Results store the share of known point-awarding slots; with `question_strategy: impact`, optional questions are asked only when the answer could change the tier, within `max_questions`, never twice.
- **Outcomes and calibration.** `POST /v1/leads/{id}/outcome` (new `leads:write` scope) and `GET /v1/reports/calibration` with win rates per tier and per rule.
- **Demo rule set version 3** for a marketing agency, a four-lead demo, and dashboard bars for fit and intent with tier, confidence and outcome.
- **Company size as a required slot.** The assistant can now ask how many people work at the lead's company, through a new `AWAITING_COMPANY_SIZE` state, and the extractors (OpenAI and the offline fake) map headcount mentions to `CompanySize` ([ADR 0008](docs/adr/0008-company-size-required-revenue-optional.md)).
- **Demo rule set version 2.** Requires role and company size; revenue is no longer asked for but still adds points when volunteered, and its knockout still applies. Version 1 stays in the seed, inactive.
- **Docker smoke test in CI.** A CI job builds the image, starts the full Docker Compose stack, waits for `/health` and checks that the application package is installed and importable in the container, so a Dockerfile that cannot run the API fails the build instead of going unnoticed ([#11](https://github.com/Renan-Maciel-Santos/b2b-lead-qualifier/issues/11)). The expected version is read from `pyproject.toml`, so a version bump needs no workflow change, and the job stops at that step if the version cannot be read ([#14](https://github.com/Renan-Maciel-Santos/b2b-lead-qualifier/pull/14)).

### Changed

- **Leads listing goes through a service and repository.** The leads router no longer runs SQL directly.
- **Askable slots are an explicit registry.** The state machine looks up the question for the next missing slot instead of using an `if`/`elif` chain with a generic fallback, and rule sets that require a slot the assistant cannot ask for are rejected when parsed.

### Fixed

- Assistant replies are written with Portuguese accents.
- The offline extractor no longer reads a headcount such as "mais de 100 funcionários" as revenue above 10M.
- The OpenAI extractor no longer fills monthly ad spend with 0 when the lead did not mention it, which knocked out paid traffic leads, and maps roles such as "diretora" or "dona" to the spellings used by the rules.
- The demo GIF recorder matches the two-axis dashboard, captures the mobile screenshot, and keeps design colors exact in the GIF.

## [0.1.0] - 2026-10-30

First release: a conversational B2B lead qualification service in which an LLM only extracts structured data from free text, while scoring, qualification and tenant isolation are enforced by deterministic Python and PostgreSQL.

### Added

- **LLM at the edge only.** The LLM extracts typed qualification slots from each message; extraction failures are propagated instead of being turned into empty slots, and the provider configuration fails fast at startup ([ADR 0001](docs/adr/0001-llm-only-at-the-edge.md)).
- **Multi-tenancy enforced by the database.** Each tenant has its own schema, every tenant table uses `FORCE ROW LEVEL SECURITY`, the application connects as an unprivileged role without `BYPASSRLS`, and the tenant is set per transaction with `SET LOCAL`, so a missing tenant context returns no rows ([ADR 0002](docs/adr/0002-multi-tenancy-with-schema-per-tenant-and-rls.md)).
- **API key authentication with scopes.** Keys are stored only as SHA-256 hashes, resolve the tenant on their own (no tenant in URLs), carry scopes (`webhook:write`, `leads:read`) checked per route, and are provisioned by a CLI command ([ADR 0003](docs/adr/0003-api-key-authentication.md)).
- **Multi-turn conversations.** Conversation state with row locking and status-aware idempotency; the LLM call runs outside the database transaction, so the lock and the pooled connection are not held while waiting for the model, and messages stuck after a timeout are reprocessed ([ADR 0004](docs/adr/0004-transaction-boundaries-and-llm-calls.md)).
- **Deterministic scoring engine.** Strategy-pattern scoring with typed results, fail-early knockout rules, qualification only after every required slot is collected, and structured reasons for each score ([ADR 0005](docs/adr/0005-fail-early-knockout-and-complete-qualification.md)).
- **Immutable rule sets.** A database trigger prevents changing a scoring rule set after it is in use, so past scores remain explainable ([ADR 0006](docs/adr/0006-rule-set-immutability-via-database-trigger.md)).
- **Leads API and dashboard.** A scoped leads API and an analytical dashboard that shows each lead's score, maximum score and the reasons behind it.
- **Evaluation and demo.** A synthetic golden dataset for evaluating extraction, demo scripts, dashboard screenshots and a recorded demo.
- **Quality gates.** Pre-commit with ruff and mypy in strict mode, GitHub Actions CI, and unit and integration tests against real PostgreSQL, including tests that prove tenant context never leaks across pooled connections.

### Security

- Least privilege for API keys: the application role can only verify keys through a `SECURITY DEFINER` function, not read the keys table.
- The dashboard relies on Jinja2 autoescaping and renders untrusted lead data only through `textContent`; a test fails if `innerHTML` appears in the template.
- Phone numbers are masked in logs.

[Unreleased]: https://github.com/Renan-Maciel-Santos/b2b-lead-qualifier/compare/v0.3.0...HEAD
[0.3.0]: https://github.com/Renan-Maciel-Santos/b2b-lead-qualifier/compare/v0.2.0...v0.3.0
[0.2.0]: https://github.com/Renan-Maciel-Santos/b2b-lead-qualifier/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/Renan-Maciel-Santos/b2b-lead-qualifier/releases/tag/v0.1.0
