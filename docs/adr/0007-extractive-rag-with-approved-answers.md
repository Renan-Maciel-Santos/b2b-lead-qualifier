# ADR 0007: Extractive RAG with Approved Answers

## Status
Accepted

## Context
Every tenant schema already provisions a `knowledge_base` table with `pgvector` embeddings, an HNSW cosine index and `FORCE ROW LEVEL SECURITY`, and `KnowledgeRepository` implements similarity search over it. Nothing calls that repository: the conversational turn loop only extracts qualification slots and replies with fixed templates. The README lists this as a known limitation ("RAG Pipeline Prepared but Not Integrated").

Leads do ask questions in the middle of qualification ("Do you integrate with our CRM?", "Do you serve companies in my sector?"). Today those questions are ignored: the system replies with the next qualification prompt as if nothing had been asked, which reads as a broken conversation.

The obvious fix, letting the LLM generate an answer from retrieved documents, collides with decisions already taken:

- **ADR 0001** keeps the LLM at the edge as a parser. The `llm-integration` rules state that the model does not produce final user-facing text unless that is an explicit, reviewed design choice, and that replies come from templates.
- A generated answer can invent prices, features or commitments on behalf of the tenant. In B2B sales that is a commercial and legal risk, and it cannot be audited after the fact the way scores can (ADR 0005, ADR 0006).
- Retrieved documents would be fed back into a prompt, opening an indirect prompt-injection path through tenant content.
- **ADR 0004** forbids calling a model while holding a transaction, a row lock or a pooled connection, so any retrieval step must fit the existing two-transaction turn.

## Decision
We integrate retrieval as **extractive RAG over tenant-approved answers**: the model helps *find* an answer, but never *writes* one. The text a lead receives is always text a human at the tenant wrote and approved.

1. **Knowledge entries are approved answers, not raw documents.**
   Each `knowledge_base` row is a short answer the tenant authored and reviewed (for example an FAQ entry), stored verbatim in `content`, with `title` holding the canonical question. Entries are loaded by an administrative CLI command (`ingest-knowledge --tenant <id> --file <path>`) that computes embeddings before opening a transaction and then inserts the rows through the same tenant-scoped unit of work as the API, so RLS applies to ingestion too. Re-ingesting identical content stays idempotent through the existing `(tenant_id, content_hash)` constraint.

2. **The LLM only detects the question.**
   `LeadSlots` gains an optional `lead_question` field: the question the lead asked in this message, or `null`. It is extracted in the same structured-output call as the other slots, so no extra model call is made for messages without a question. `lead_question` is never merged into the accumulated slots and never reaches the scoring engine.

3. **Embedding happens at the edge, outside any transaction.**
   A new `EmbeddingPort` (`embed(text) -> list[float]`) is injected like `LLMAdapterPort`. When `lead_question` is present, it is embedded right after extraction, still between unit of work 1 and unit of work 2 (ADR 0004). The OpenAI adapter uses `text-embedding-3-small` (1536 dimensions, matching the column). A deterministic fake embedder backs `LLM_PROVIDER=fake`, so tests and CI never call a paid API.

4. **Retrieval is a deterministic, tenant-scoped query inside unit of work 2.**
   The nearest entry is fetched with the existing HNSW index, always filtered by `embedding_model` (the filter becomes mandatory, so vectors from different models are never compared). An answer is used only if its cosine similarity is at or above `KNOWLEDGE_SIMILARITY_THRESHOLD` (setting, default `0.80`, calibrated with the evaluation set). Below the threshold, the system treats the question as unanswered instead of returning the closest guess.

5. **The reply is composed from templates.**
   - Answer found: the approved answer verbatim, followed by the reply the state machine would have sent anyway (next qualification question or terminal message).
   - Question detected but no answer above the threshold: a fixed template saying an account executive will follow up on the question, followed by the same state-machine reply.
   - No question: unchanged behavior.
   Retrieval never changes slots, scores, knockout evaluation or state transitions. Turns after a terminal state keep skipping extraction, as today.

6. **Every retrieval is audited, append-only.**
   A new tenant table `knowledge_retrievals` records, per turn with a detected question: `message_id`, the matched entry id (or `null`), similarity, `embedding_model`, threshold in effect, outcome (`answered`, `no_match`, `embedding_unavailable`) and a snapshot of the reply text sent. It follows the same tenant rules as every other table (composite `(tenant_id, id)` keys, `FORCE ROW LEVEL SECURITY`, `INSERT`/`SELECT` only for `app_user`). The snapshot keeps the record explainable even if the entry is later edited or removed. The question text itself is not stored, only its outcome, to avoid persisting more free-text personal data than needed.

7. **An embedding outage degrades the answer, not the qualification.**
   Qualification is the product; answering questions is auxiliary. If the embedding call fails, the turn still completes: the "account executive will follow up" template is used, the failure is logged with the provider error, and the retrieval is recorded with outcome `embedding_unavailable`. This is an explicit, audited degradation, not a silent empty result. Extraction failures keep their current behavior (message marked `failed`, 503, retry), because without extraction the turn cannot be processed at all.

## Alternatives Considered
- **Generative RAG (LLM writes the answer from retrieved chunks).** Rejected for now: it reverses ADR 0001, can fabricate commercial commitments, adds an indirect prompt-injection path, and the sent text could not be traced to an approved source. If it is ever needed, it would require its own ADR with grounding checks and human review of the prompt.
- **Remove `pgvector` and `KnowledgeRepository`.** Simpler, and honest about scope, but leaves lead questions unanswered, which is the actual gap in the conversation.
- **Keyword or full-text search (`tsvector`) instead of embeddings.** No extra provider call, but brittle against paraphrases and Portuguese/English mixing in WhatsApp messages. It remains a fallback option if embedding cost or latency becomes a problem.
- **Fail the whole turn when embedding fails.** Consistent with extraction, but it would block qualification because of an auxiliary feature and force the webhook retry to repeat a successful extraction.

## Consequences
- **Positive**:
  - Leads get answers to common questions without the model ever writing customer-facing text; every sent answer traces back to an approved entry and a stored retrieval record.
  - No indirect prompt injection through knowledge content: retrieved text is never sent to a model.
  - Scoring stays fully deterministic and unaffected (ADR 0001, ADR 0005).
  - The existing `pgvector` schema, HNSW index and repository become used code instead of dead code.
  - Tenant isolation for retrieval relies on the same RLS and per-transaction context as the rest of the system (ADR 0002, ADR 0004).
- **Negative & Trade-offs**:
  - Coverage is limited to what each tenant writes; questions outside the approved set get a hand-off template, not an answer.
  - One extra embedding call (roughly 100–300 ms) on turns that contain a question.
  - A new migration, tenant schema step and audit table, plus a CLI command to maintain.
  - The similarity threshold needs calibration per embedding model and must be re-evaluated whenever the model changes.

## Implementation Outline
Each step is a separate pull request, with integration tests against real PostgreSQL:

1. Migration: `knowledge_retrievals` tenant step, registered in `core.tenant_schema_steps` and reconciled for existing tenants; mandatory `embedding_model` filter in `KnowledgeRepository`; a test proving a tenant never retrieves another tenant's entries.
2. `EmbeddingPort` with OpenAI and deterministic fake adapters, settings for model and threshold, and contract tests.
3. `ingest-knowledge` CLI command and a demo FAQ seed file for the demo tenant.
4. `lead_question` in `LeadSlots` (OpenAI schema and fake keyword rule) and reply composition in the state machine, with the audit record.
5. Evaluation: question cases in the golden dataset, hit rate at the threshold for questions with an expected entry and correct `no_match` for off-topic ones; README, demo and known limitations updated.
