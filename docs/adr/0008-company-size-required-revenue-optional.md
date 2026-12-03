# ADR 0008: Company Size as a Required Slot, Revenue as an Optional Bonus

## Status
Accepted

## Context
The demo tenant requires `role` and `revenue_tier` before a lead can be qualified, and the state machine only knows how to ask for those two slots. In practice, few B2B leads disclose company revenue in a first WhatsApp conversation: it is sensitive, often unknown to the person writing, and asking for it early makes the conversation feel like an audit. A rule set that blocks qualification on revenue therefore leaves many good leads stuck in `AWAITING_REVENUE`.

Company size (headcount) answers the same commercial question, "is this company big enough for us?", and leads answer it readily. `LeadSlots.company_size` and a scoring rule for it already exist, but nothing asks for it: it only scores when the lead volunteers it.

Two constraints from earlier decisions shape the change:

- **ADR 0001**: the LLM only extracts slots, so adding a question must not move any decision into the model.
- **ADR 0006**: rule sets are immutable, so the demo tenant gets a new rule set version instead of an edited one.

The state machine also maps the next missing slot to a question with an `if`/`elif` chain and a generic fallback (`"Por favor, informe seu {slot}."` with state `AWAITING_ROLE`). Any required slot other than `role` or `revenue_tier` falls into that fallback, which produces a broken question and a wrong state.

## Decision

1. **Askable slots are an explicit registry.** A single mapping from slot name to `(ConversationState, question)` defines which slots the assistant can ask for: `role`, `company_size` and `revenue_tier`. The state machine looks the next missing slot up in this registry; the `if`/`elif` chain and the generic fallback are removed.

2. **Rule sets can only require askable slots.** `RuleSetConfigModel` validates `required_slots` against the registry, so a rule set that requires a slot the assistant cannot ask for is rejected when it is parsed, instead of producing a broken conversation at runtime.

3. **New conversation state `AWAITING_COMPANY_SIZE`** with a question that offers headcount brackets the extractor can map to `CompanySize`.

4. **Extraction covers company size.** The OpenAI system prompt maps headcount mentions to the `CompanySize` enum, and the offline fake adapter recognizes headcount phrases, so demos and tests exercise the same path without a paid API.

5. **Demo tenant rule set version 2** (version 1 is deactivated, not edited):
   - Required slots: `role`, `company_size`.
   - Company size scores: `enterprise_above_200` +30, `large_51_to_200` +20, `medium_11_to_50` +10.
   - Revenue stays as an optional bonus: `2m_to_10m` +35, `above_10m` +50 when the lead volunteers it.
   - Knockouts are unchanged, including `revenue_tier = below_500k`: a knockout still applies whenever the value is known, because fail-early knockouts (ADR 0005) do not depend on a slot being required.
   - Threshold stays at 50.

The scoring engine, the strategies and the evaluation order do not change. Which slots are required remains per-tenant configuration: a tenant that does need revenue up front keeps `revenue_tier` in `required_slots`.

## Consequences
- **Positive**:
  - Leads can be qualified without disclosing revenue, which matches how first conversations actually go.
  - Revenue still raises the score when volunteered and still knocks a lead out when it is below the minimum.
  - A misconfigured rule set fails at parse time instead of sending a broken question.
  - The change is mostly configuration: the engine and existing tenant rule sets keep working unchanged.
- **Negative**:
  - Headcount is a weaker proxy for purchasing power than revenue in some sectors (for example, small high-revenue firms). Tenants for whom this matters should keep revenue required.
  - Adding a new askable slot requires a code change (registry entry, state and question). This is deliberate: every question the assistant can send is reviewed text.
