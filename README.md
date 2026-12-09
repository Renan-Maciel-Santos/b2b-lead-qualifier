# B2B Lead Qualifier

[![CI](https://github.com/Renan-Maciel-Santos/b2b-lead-qualifier/actions/workflows/ci.yml/badge.svg)](https://github.com/Renan-Maciel-Santos/b2b-lead-qualifier/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/Renan-Maciel-Santos/b2b-lead-qualifier)](https://github.com/Renan-Maciel-Santos/b2b-lead-qualifier/releases)
[![Python](https://img.shields.io/badge/python-3.12-blue)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.143.0+-009688)](https://fastapi.tiangolo.com/)
[![PostgreSQL](https://img.shields.io/badge/PostgreSQL-17%20%2B%20pgvector-336791)](https://github.com/pgvector/pgvector)
[![Docker Compose](https://img.shields.io/badge/Docker-Compose-2496ED)](https://www.docker.com/)
[![License](https://img.shields.io/badge/license-MIT-green)](LICENSE)

> Conversational lead qualification service built on FastAPI and PostgreSQL 17. Combines LLM-based slot extraction at the edge with deterministic Strategy-pattern scoring and PostgreSQL Row-Level Security.

---

## Demo

![B2B Lead Qualifier Demonstration](docs/images/demo.gif)

*To regenerate this GIF and `docs/images/dashboard_mobile.png`, run the demo script (`scripts/demo.sh` or `scripts/demo.ps1`) against an empty demo tenant, then run `uv run python scripts/record_demo_gif.py` with the API running.*

Run an automated end-to-end demonstration in which the demo tenant acts as a **marketing agency** scoring its own inbound leads, then inspect the results in the dashboard. Each lead is scored on two axes, **fit** (does this client suit the agency?) and **intent** (do they want to start now?), and ends in a tier with its own next step ([ADR 0009](docs/adr/0009-two-axis-scoring-with-tiers.md)):

1. **Tier A, call today:** e-commerce owner investing R$ 15k/month in ads, starting this month because of Black Friday (fit 90, intent 50).
2. **Tier B, nurture:** dental clinic director investing R$ 30k/month who is only researching (fit 100, intent 0).
3. **Tier C, smaller package:** referred manager with R$ 2k/month who wants to start now (fit 40, intent 50). The assistant asks one extra question, the segment, because a strong segment could still move the lead to tier A.
4. **Knockout:** a personal request (birthday artwork) ends the conversation in the first message.

### Quick Demo Run

With the API running (`uv run b2b-lead-qualifier run` or Docker Compose), run the demo script in PowerShell or Bash:

**PowerShell (Windows):**
```powershell
powershell -File scripts/demo.ps1
```

**Bash (Linux / macOS):**
```bash
bash scripts/demo.sh
```

The script evaluates scoring rules deterministically, records structured audit trails in PostgreSQL, and verifies the outcome via `GET /v1/leads`.

### Operator Dashboard

The real-time dashboard (`/dashboard`) visualizes evaluated leads using a strict light audit ledger aesthetic, scaling score tracks dynamically by `max_possible_score` with an explicit cutoff marker and itemized audit reasons:

**Desktop View:**
![Dashboard Desktop](docs/images/dashboard_desktop.png)

**Mobile View:**
![Dashboard Mobile](docs/images/dashboard_mobile.png)

**Scoring Rules Configuration (`/dashboard` → Regras de pontuação):**
Operators with the `rules:write` scope can inspect active and historical rule sets, adjust weights per role, segment, ad spend range or knockout criterion, and publish a new immutable version (`POST /v1/rule-sets`) without altering past lead scores:

![Dashboard Rules Configuration](docs/images/dashboard_rules_desktop.png)

For detailed coverage of all operational and error states (authentication prompt, invalid token, empty state), see [docs/ui-states.md](docs/ui-states.md).

---

## Architectural Philosophy

Many conversational AI implementations delegate critical business decisions directly to large language models. This pattern often causes non-deterministic scoring, hallucinations, compliance risks, and an inability to audit why a lead was accepted or rejected.

**B2B Lead Qualifier enforces a strict separation of concerns:**

1. **Probabilistic Edge (LLM as Slot Extractor):** The language model listens to conversational input and extracts structured attributes into strongly-typed Pydantic schemas (`LeadSlots`) using OpenAI Structured Outputs. The LLM never computes scores, determines qualification, or controls state transitions.
2. **Deterministic Core (Python Services & PostgreSQL):** Business rules, multi-turn state transitions, knockout evaluations, and point scoring run in pure Python services backed by ACID database transactions.
3. **Database-Enforced Multi-Tenancy:** Isolation is enforced at the database layer via PostgreSQL 17 Row-Level Security (`FORCE ROW LEVEL SECURITY`), composite foreign keys `(tenant_id, id)`, and unprivileged application connections without `BYPASSRLS`.

---

## System Architecture

```mermaid
sequenceDiagram
    autonumber
    actor Client as Webhook Client / WhatsApp
    participant Auth as FastAPI Dependency (require_scope)
    participant Pool as AsyncConnectionPool
    participant StateMachine as StateMachineService
    participant LLM as OpenAIAdapter (LLMAdapterPort)
    participant DB as PostgreSQL 17 (core & tenant schemas)

    Client->>Auth: POST /v1/conversations/turns (Bearer b2b_live_...)
    Note over Auth,DB: Authenticate SHA-256 key hash & verify 'webhook:write' scope
    Auth->>DB: core.resolve_tenant_by_api_key(key_hash)
    DB-->>Auth: TenantContext(tenant_id, schema, scopes={'webhook:write'})

    rect rgb(240, 245, 255)
    Note over Pool,StateMachine: Unit of Work 1 — Idempotency & Terminal Check
    Auth->>StateMachine: process_turn(TurnRequest)
    StateMachine->>Pool: Acquire connection via uow_factory()
    Pool->>DB: SET LOCAL app.current_tenant = tenant_id
    StateMachine->>DB: INSERT INTO processed_messages (message_id) ON CONFLICT DO NOTHING
    StateMachine->>DB: SELECT current_state FROM conversation_states (read-only)
    StateMachine->>Pool: Commit transaction & return connection to pool
    end

    rect rgb(255, 250, 240)
    Note over LLM: Unlocked Edge Extraction (Zero DB locks / No pooled connection held)
    StateMachine->>LLM: extract_slots(user_message)
    LLM-->>StateMachine: LeadSlots(role, revenue_tier, company_size)
    end

    rect rgb(240, 255, 245)
    Note over Pool,StateMachine: Unit of Work 2 — Scoring & State Transition
    StateMachine->>Pool: Acquire new connection via uow_factory()
    Pool->>DB: SET LOCAL app.current_tenant = tenant_id
    StateMachine->>DB: SELECT ... FROM conversation_states FOR UPDATE (Row Lock)
    Note over StateMachine: Merge slots, evaluate knockout rules, verify required_slots
    opt If Terminal State (Knockout / Qualified / Not Qualified)
        StateMachine->>DB: INSERT INTO scoring_results (Audit trail)
    end
    StateMachine->>DB: UPDATE conversation_states & mark message done in processed_messages
    StateMachine->>Pool: Commit transaction & return connection to pool
    end

    StateMachine-->>Auth: TurnResponse(reply_message, current_state, is_finished)
    Auth-->>Client: 200 OK TurnResponse
```

---

## Security Model

The system applies defense-in-depth across the API, database, and presentation layers:

### 1. API Key Authentication & Scoped Authorization
- Webhook and lead management endpoints require a Bearer token (`Authorization: Bearer b2b_live_<token>`).
- API keys are hashed using **SHA-256** prior to storage in `core.api_keys`. Raw keys are never stored in the database.
- Keys enforce granular scopes (`scopes text[]`):
  - `webhook:write`: Required to process conversation turns via `POST /v1/conversations/turns`.
  - `leads:read`: Required to inspect leads, rule sets and calibration via `GET /v1/leads`, `GET /v1/rule-sets`, `/dashboard` and `GET /v1/reports/calibration`.
  - `leads:write`: Required to record real outcomes via `POST /v1/leads/{id}/outcome`.
  - `rules:write`: Required to publish new immutable rule set versions via `POST /v1/rule-sets`.
- Routes validate authorization via a reusable dependency: `require_scope("webhook:write")`. Requests with missing or insufficient scopes fail closed with `403 Forbidden`.
- Endpoints use uniform paths, deriving tenant context and scopes entirely from the verified API key.

### 2. Multi-Tenancy via PostgreSQL Row-Level Security (RLS)
- Every tenant operates with dedicated schemas (`tenant_<slug>`) and tables configured with `FORCE ROW LEVEL SECURITY`.
- Application database connections use an unprivileged role (`app_user`) that does **not** have the `BYPASSRLS` permission.
- The active tenant is established per transaction (re-applied in each short Unit of Work via `SET LOCAL app.current_tenant = '<tenant_id>'`) inside an active transaction block. If the variable is unset or invalid, RLS policies fail closed and queries return zero rows.
- All tenant tables enforce composite foreign keys including `tenant_id` to guarantee cross-tenant referential integrity.

### 3. Dashboard Anti-XSS Protection
- The administrative dashboard uses **Jinja2 autoescape**, preventing reflected and stored XSS in the rendered HTML.
- Client-side DOM rendering is performed strictly via `document.createElement()` and `element.textContent`, eliminating `innerHTML` injection risks from untrusted lead input.

### 4. PII Protection & Structured Logging
- Phone numbers and identifying lead data are masked in application logs using the exact format produced by `mask_phone_number` (e.g. `+5511*****8888`).
- Logging outputs structured messages with lazy argument evaluation (`logger.info("...%s", value)`).

---

## Scoring Engine (Strategy Pattern)

Lead scoring evaluates extracted lead attributes against data-driven rules stored in `scoring_rule_sets`:

- **Knockout Rules (`KnockoutStrategy`):** Immediate disqualification on prohibited attributes (e.g., students, unsupported regions). Returns a typed `StrategyResult(is_knockout=True)` that halts evaluation early and terminates dialogue immediately (fail-early).
- **Exact Match Rules (`ExactMatchStrategy`):** Cumulative point allocation based on validated values (e.g., job role, revenue bracket).
- **List and Range Rules (`AnyOfStrategy`, `RangeStrategy`):** Points when a value is one of several (the agency's strong niches) or a number falls within inclusive bounds (monthly ad spend between R$ 5k and R$ 20k). Knockouts accept the same list and range forms.
- **Conditional Rules (`when`):** Any rule can apply only when other slots have given values, e.g. a minimum ad spend that only matters when the lead wants paid traffic management.
- **Two Axes and Tiers (ADR 0009):** Rules count towards `fit` (default) or `intent`. A rule set with a `scoring_config` caps each axis and maps the two scores to a tier: **A** (fit and intent: sales calls now), **B** (fit only: nurture), **C** (intent only: smaller offer), **D** (neither: polite close). Each tier has its own reviewed reply. Rule sets without `scoring_config` keep the single threshold.
- **Confidence:** Every result records the share of point-awarding slots that were known and which were not, so "weak lead" and "lead we know little about" are told apart.
- **Impact-Driven Questions:** With `"question_strategy": "impact"`, after the required slots the assistant asks an optional slot only if some answer could change the tier or knock the lead out, within `max_questions`, and never repeats a question. The choice is computed from the rules, not by the LLM.
- **Real Outcomes and Calibration:** `POST /v1/leads/{id}/outcome` records whether a scored lead became a client; `GET /v1/reports/calibration` returns win rates per tier and per rule against the overall rate, with counts and an `enough_data` flag (30+ outcomes).
- **Fail-Early Knockout vs. Complete Qualification (ADR 0005):** Knockout rules terminate the conversation immediately at any turn (`DISQUALIFIED`). Conversely, positive qualification (`QUALIFIED` or `NOT_QUALIFIED`) can only be decided after **all required slots** configured in `required_slots` have been collected. This prevents high-scoring attributes (like a CEO title) from prematurely bypassing checks on attributes not collected yet (like company size, or minimum revenue for tenants that require it).
- **Auditability:** Evaluation produces an immutable `ScoringResult(final_score, is_qualified, is_knocked_out, reasons)` stored in `scoring_results` only when a terminal state is reached, referencing the exact rule set version used.
- **Schema Validation:** Rule definitions and `scoring_config` loaded from database JSONB are strictly validated via Pydantic discriminated unions (`KnockoutRuleModel`, `ExactMatchRuleModel`, `AnyOfRuleModel`, `RangeRuleModel`), preventing runtime failures on malformed rules.

### Marketing Agency Rule Set (Demo Version 3, Active)

Required slots: `service_interest`, `monthly_ad_spend`, `start_timeframe`. Each axis is capped at 100; tier thresholds are fit 50 and intent 30. Optional questions by impact, up to 4 questions per conversation.

| Axis | Signal | Points / Action |
|---|---|---|
| Knockout | Personal request (`is_individual`) or role student/intern | **Immediate Disqualification** |
| Knockout | Monthly ad spend below R$ 1,000 **when** the service is paid traffic | **Immediate Disqualification** |
| Fit | Monthly ad spend R$ 1k–5k / R$ 5k–20k / R$ 20k+ | +10 / +25 / +35 |
| Fit | Segment: e-commerce, health or education / B2B services or real estate | +25 / +10 |
| Fit | Service: paid traffic, social media or SEO / website or branding | +20 / +5 |
| Fit | Role: CEO, director or partner / manager | +20 / +10 |
| Intent | Starting this month / within three months | +30 / +15 |
| Intent | Concrete trigger (launch, seasonal date, changing agency) | +20 |
| Intent | Came by referral | +20 |
| Intent | Worked with an agency before | +10 |

### Previous Demo Rule Sets (Versions 1 and 2, Inactive)

Kept in the seed so past scores stay explainable (rule sets are immutable, ADR 0006).

| Rule Type | Evaluated Field | Value / Condition | Points / Action |
|---|---|---|---|
| **Knockout** | `role` | `"estudante"` | **Immediate Disqualification** |
| **Knockout** | `role` | `"estagiario"` | **Immediate Disqualification** |
| **Knockout** | `revenue_tier` | `"below_500k"` | **Immediate Disqualification** |
| **Exact Match** | `role` | `"CEO"` | **+50 points** |
| **Exact Match** | `role` | `"Diretor"` | **+40 points** |
| **Exact Match** | `role` | `"Gerente"` | **+25 points** |
| **Exact Match** | `company_size` | `"enterprise_above_200"` | **+30 points** |
| **Exact Match** | `company_size` | `"large_51_to_200"` | **+20 points** |
| **Exact Match** | `company_size` | `"medium_11_to_50"` | **+10 points** |
| **Exact Match** | `revenue_tier` | `"2m_to_10m"` | **+35 points** (optional bonus) |
| **Exact Match** | `revenue_tier` | `"above_10m"` | **+50 points** (optional bonus) |

*Default qualification threshold: 50 points.*
*Version 2 required slots: `["role", "company_size"]` ([ADR 0008](docs/adr/0008-company-size-required-revenue-optional.md)).*
*Revenue is never asked for, because few leads disclose it in a first conversation. It still adds points when the lead volunteers it, and the `below_500k` knockout still applies.*
*Which slots are required is per-tenant configuration; a rule set may only require slots the assistant has a question for (`role`, `company_size`, `revenue_tier`, `service_interest`, `monthly_ad_spend`, `start_timeframe`, `segment`).*

---

## API Webhook Contract

### Ingestion Endpoint

```http
POST /v1/conversations/turns
Authorization: Bearer b2b_live_your_tenant_api_key
Content-Type: application/json
```

#### Turn 1: Lead provides job title (Role)

**Request Payload:**
```json
{
  "message_id": "wamid.HBgLMjU1NDk5OTk5ODg4OAA=",
  "phone_number": "+5511999998888",
  "user_message": "Olá! Sou CEO de uma empresa de tecnologia."
}
```

**Response Payload:**
```json
{
  "reply_message": "Entendido! E quantas pessoas trabalham na sua empresa hoje? Pode ser uma faixa: até 10, de 11 a 50, de 51 a 200 ou mais de 200.",
  "current_state": "AWAITING_COMPANY_SIZE",
  "is_finished": false
}
```

#### Turn 2: Lead provides company headcount (Company Size)

**Request Payload:**
```json
{
  "message_id": "wamid.HBgLMjU1NDk5OTk5ODg4OAE=",
  "phone_number": "+5511999998888",
  "user_message": "Somos 350 funcionários."
}
```

**Response Payload:**
```json
{
  "reply_message": "Excelente! Seu perfil se encaixa perfeitamente nas soluções da nossa plataforma. Um executivo de contas entrará em contato!",
  "current_state": "QUALIFIED",
  "is_finished": true
}
```

The example above uses a single-threshold rule set (version 2). With the agency rule set the assistant asks about the service, the monthly ad spend and the start date instead, and the final reply depends on the tier.

### Outcome and Calibration Endpoints

```http
POST /v1/leads/{scoring_result_id}/outcome
Authorization: Bearer b2b_live_key_with_leads_write
Content-Type: application/json

{"outcome": "won", "reason": "Signed the paid traffic plan"}
```

Returns `201` with the stored outcome, `404` if the result does not exist for the tenant, and `409` if an outcome was already recorded (outcomes are append-only). `GET /v1/reports/calibration` returns:

```json
{
  "overall": {"leads": 4, "with_outcome": 1, "won": 1, "win_rate": 1.0},
  "by_tier": [{"tier": "A", "leads": 1, "with_outcome": 1, "won": 1, "win_rate": 1.0}],
  "by_rule": [{"rule_type": "any_of", "field": "segment", "value": "ecommerce", "leads": 1, "with_outcome": 1, "won": 1, "win_rate": 1.0, "lift": 0.0}],
  "enough_data": false
}
```

#### Idempotency & Message Lifecycle
Duplicate webhook retries with the same `message_id` are tracked atomically in the tenant's `processed_messages` table across three distinct statuses:
- **`done`:** Successfully completed turns. Subsequent deliveries with the same `message_id` return `current_state: DUPLICATE_IGNORED` immediately, without re-executing LLM inference or scoring.
- **`processing`:** Active turns. Concurrent duplicate deliveries while a turn is in flight are ignored. If a worker process dies unexpectedly, messages stuck in `processing` are atomically reclaimed for retry once `idempotency_timeout` has elapsed (default 60 seconds).
- **`failed`:** Turns that encountered an upstream exception (such as an LLM provider outage causing a 503). On the next delivery of the same `message_id` (e.g. from a webhook retry), the message lock is immediately reclaimed (without waiting for the timeout window) and the turn is fully reprocessed.

---

## Quick Start (Local Development)

### Prerequisites
- [Python 3.12+](https://www.python.org/)
- [uv](https://docs.astral.sh/uv/) (Python package manager)
- [Docker & Docker Compose](https://www.docker.com/)

### 1. Install Dependencies
```bash
uv sync
```

### 2. Configure Environment
Copy the example environment file:
```bash
cp .env.example .env
```
Ensure database credentials and `ADMIN_DATABASE_URL` (used exclusively for key provisioning) are populated in `.env`.

**LLM Provider Options:**
- **OpenAI (Default):** Requires `OPENAI_API_KEY=sk-...`. If `LLM_PROVIDER=openai` and the API key is missing or unset, the application fails fast upon startup with an explicit configuration error.
- **Offline Demonstration Mode (`LLM_PROVIDER=fake`):** Set `LLM_PROVIDER=fake` in `.env` to run full conversational qualification turns completely offline using a deterministic, rule-based keyword extractor without OpenAI API costs.

### 3. Start Database & Run Migrations
```bash
# Start PostgreSQL 17 with pgvector
docker compose up -d postgres

# Apply database migrations via dbmate runner
docker compose run --rm migrator

# Seed demo tenant
docker compose exec -T postgres psql -U postgres -d b2b_lead_qualifier -f /db/seeds/demo.sql
```

> **Note**: Database migrations were consolidated into a single baseline migration (`20261017000000_baseline.sql`) prior to the first public release, providing a clean schema definition without transitional migration artifacts.

### 4. Generate a Tenant API Key
Use the administrative CLI to provision a secure API key for the demo tenant (Acme Corp UUID: `11111111-1111-1111-1111-111111111111`). The CLI connects via `ADMIN_DATABASE_URL` configured in `.env`:
```bash
uv run b2b-lead-qualifier create-key \
  --tenant 11111111-1111-1111-1111-111111111111 \
  --name "Local Development Key" \
  --scope webhook:write \
  --scope leads:read
```
The CLI outputs the plain-text key (e.g. `b2b_live_...`). Store it securely; the database retains only the SHA-256 hash.

### 5. Start the Application

**Standard CLI (Windows, Linux, macOS):**
```bash
uv run b2b-lead-qualifier run
```
*Note for Windows users:* The `run` CLI entrypoint automatically configures the `WindowsSelectorEventLoopPolicy` required by `psycopg` async mode. On Windows, launch the application via `uv run b2b-lead-qualifier run` or Docker.

**Direct Uvicorn Command (Linux / macOS only):**
```bash
uv run uvicorn lead_qualifier.api.main:app --reload --host 0.0.0.0 --port 8000
```

- **Interactive API Docs (Swagger UI):** [http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs)
- **Inspection Dashboard:** [http://127.0.0.1:8000/dashboard](http://127.0.0.1:8000/dashboard)
- **Healthcheck & Readiness:** [http://127.0.0.1:8000/health](http://127.0.0.1:8000/health)

### Alternative: Run Entire Stack via Docker Compose
To run PostgreSQL 17, migrations, and the FastAPI application in isolated containers with zero local Python/PostgreSQL setup:
```bash
docker compose up --build -d
```
All services start with verified health checks and automated migrations on any operating system.

---

## Testing & Quality Assurance

### Run Unit Tests (In-Memory)
Unit tests validate scoring strategies, schema models, and edge cases in milliseconds without database dependencies:
```bash
uv run pytest tests/unit/
```

### Run Integration Tests (Real PostgreSQL)
Integration tests run against a running PostgreSQL 17 container, validating RLS boundaries, composite foreign keys, and API key authentication.

The test suite reads configuration values from `.env` (created by copying `.env.example`). The following variables are required by integration tests:
- `DB_ADMIN_PASSWORD`: Superuser password required by test fixtures to provision and reset isolated tenant schemas.
- `ADMIN_DATABASE_URL`: Administrative database connection string used by CLI provisioning tests (when applicable).
- `LLM_PROVIDER=fake`: Ensures offline, deterministic test execution without external API dependencies (note: `tests/conftest.py` automatically defaults `LLM_PROVIDER` to `fake` if not explicitly set).

To run integration tests locally, ensure your PostgreSQL container is running and export the administrative credentials matching your `.env` (illustrated below using the default value from `.env.example`):
```bash
# Linux / macOS:
DB_ADMIN_PASSWORD="change-this-admin-password" uv run pytest tests/integration/

# Windows (PowerShell):
$env:DB_ADMIN_PASSWORD="change-this-admin-password"; uv run pytest tests/integration/
```

### Run Evaluation Harness
Benchmark LLM slot extraction accuracy against the synthetic golden dataset (`data/golden_dataset.json`):
```bash
uv run python -m tests.evaluation.harness
```

### Linting & Static Type Checking
```bash
# Run Ruff lint checks
uv run ruff check .

# Check code formatting
uv run ruff format --check .

# Run strict type checking
uv run mypy src tests
```

---

## Architectural Decision Records (ADRs)

Key architectural decisions are documented in [`docs/adr/`](docs/adr/):

- [ADR 0001: LLM Only at the Edge](docs/adr/0001-llm-only-at-the-edge.md) — Constraining probabilistic AI to slot extraction while keeping decision logic deterministic.
- [ADR 0002: Multi-Tenancy with Schema-per-Tenant and RLS](docs/adr/0002-multi-tenancy-with-schema-per-tenant-and-rls.md) — Defense-in-depth isolation via PostgreSQL 17 schemas, RLS, and composite foreign keys.
- [ADR 0003: API Key Authentication and Tenant Resolution](docs/adr/0003-api-key-authentication.md) — Centralized SHA-256 API key authentication decoupling tenant IDs from public URLs.
- [ADR 0004: Transaction Boundaries and LLM Calls](docs/adr/0004-transaction-boundaries-and-llm-calls.md) — Decoupled transaction boundaries, zero database locks during LLM inference, and transaction-scoped fail-closed tenant context.
- [ADR 0005: Fail-Early Knockouts and Complete Qualification](docs/adr/0005-fail-early-knockout-and-complete-qualification.md) — Terminating dialogue immediately on knockout while requiring complete slot collection before qualification.
- [ADR 0006: Rule Set Immutability via Database Trigger](docs/adr/0006-rule-set-immutability-via-database-trigger.md) — Enforcing immutable scoring rules and qualification thresholds at the database layer to ensure unalterable audit trails.
- [ADR 0007: Extractive RAG with Approved Answers](docs/adr/0007-extractive-rag-with-approved-answers.md) — Answering lead questions with tenant-approved text found by vector search, without the LLM ever writing customer-facing replies.
- [ADR 0008: Company Size as a Required Slot, Revenue as an Optional Bonus](docs/adr/0008-company-size-required-revenue-optional.md) — Qualifying leads without asking for revenue, and rejecting rule sets that require a slot the assistant cannot ask for.
- [ADR 0009: Two-Axis Scoring with Tiers, Confidence, Impact-Driven Questions and Outcomes](docs/adr/0009-two-axis-scoring-with-tiers.md) — Separating fit from intent, mapping them to actionable tiers, asking only questions that can change the decision, and recording real outcomes to calibrate the rules.

---

## How this was built

This project was built with AI coding agents under my direction, as a deliberate exercise in AI-assisted engineering where every decision stays with a human.

- **Design before code.** Each significant decision is recorded as an [ADR](docs/adr/) and approved before implementation. Coding agents implement against the ADR, one small pull request at a time.
- **Independent verification.** Agent reports are treated as claims, not evidence. Each pull request is reviewed with the help of a second model and verified independently: running the suite against PostgreSQL, running the demo, querying the resulting database state, and comparing extracted code against the code it replaced.
- **Rules learned from real failures.** [AGENTS.md](AGENTS.md) holds the process rules for the agents, and each one comes from a mistake caught in review.

Some of the issues that review caught:

- When an LLM inference call was initially placed inside the database transaction, database connections were held idle for seconds, threatening connection pool exhaustion under load. The fix became an explicit architectural boundary: [decoupled transaction boundaries and zero database locks during LLM calls](docs/adr/0004-transaction-boundaries-and-llm-calls.md).
- A subtle packaging omission in the Dockerfile installed third-party dependencies with `--no-install-project` but failed to install the application package itself into the virtual environment, leading to `ModuleNotFoundError` inside the container. An automated container smoke-test job was added to CI to verify package imports and endpoint readiness directly in Docker.
- To prevent historic lead scores from drifting if business rules changed, rule sets were made strictly immutable at the database engine level via a trigger ([ADR 0006](docs/adr/0006-rule-set-immutability-via-database-trigger.md)), ensuring explainable audit trails.
- High-scoring roles (such as a CEO title) risked prematurely bypassing subsequent knockout checks on uncollected attributes (like minimum revenue) if scored incrementally. The state machine was redesigned to require complete slot collection before qualification while terminating immediately on knockout ([ADR 0005](docs/adr/0005-fail-early-knockout-and-complete-qualification.md)).

---

## Known Limitations

- **No Native Rate Limiting:** The application does not enforce in-app rate limiting or brute-force throttling per tenant or IP. Rate limiting, DDoS mitigation, and traffic shaping must be enforced upstream by an API gateway or reverse proxy (e.g., Caddy, NGINX, Cloudflare).
- **No Automated Key Rotation or Expiration:** API keys stored in `core.api_keys` have neither automated TTL expiration nor self-service rotation schedules. Key lifecycle and revocation are managed manually via administrative CLI commands.
- **Unauthenticated Operator Dashboard Page:** The `/dashboard` endpoint serves a public HTML skeleton that contains zero lead data. The browser fetches lead data on-demand via `GET /v1/leads` requiring an operator key with `leads:read` scope; there is no user login session or Role-Based Access Control (RBAC).
- **Dashboard Key Storage in sessionStorage:** The dashboard operator key is stored client-side in `sessionStorage`; closing the browser tab clears the key.
- **Synchronous Ingestion Processing:** Webhook turns are processed within standard asynchronous request handlers without a persistent message broker (e.g., Redis Streams, RabbitMQ, Kafka). Under massive broadcast campaign spikes, upstream webhook throttling or queuing is recommended to prevent connection pool exhaustion.
- **LLM Provider Latency:** Turns requiring semantic slot extraction perform an outbound HTTP call to OpenAI (~1-2 seconds). While database connections and locks are explicitly released during this call, total turn latency is constrained by the external provider.
- **Calibration Is Descriptive:** The calibration report shows win rates; it does not change weights. A person reads it and publishes a new rule set version. An outcome cannot be corrected through the API once recorded (append-only); a wrong entry needs an administrative fix.
- **RAG Pipeline Prepared but Not Integrated:** PostgreSQL 17 with `pgvector` and HNSW indexing is configured in tenant schemas (`knowledge_base`), but vector retrieval is not currently wired into the conversational state machine turn loop.
- **PostgreSQL Catalog Scaling with Schema-per-Tenant:** Schema-per-tenant provides robust tenant isolation and simple retention management, but PostgreSQL catalogs experience performance degradation when scaling past several hundred schemas on a single instance.
- **CLI Key Provisioning Connection:** The administrative CLI requires administrative database access (`ADMIN_DATABASE_URL`) to insert into `core.api_keys` because the web application's unprivileged role (`app_user`) has `REVOKE ALL` on that table. In production, key provisioning should use a dedicated deployment/infrastructure role with least-privilege permissions on `core.api_keys`, rather than the database superuser.

---

## Changelog

See [CHANGELOG.md](CHANGELOG.md) for the notable changes in each release.

---

## License

This project is licensed under the terms of the [MIT License](LICENSE).
