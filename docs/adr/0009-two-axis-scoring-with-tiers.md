# ADR 0009: Two-Axis Scoring with Tiers, Confidence, Impact-Driven Questions and Outcomes

## Status
Accepted

## Context
The scoring engine adds exact-match points into one total and compares it with one threshold. That works for a demo, but it does not match how a B2B services business, such as a marketing agency, actually decides what to do with a lead:

1. **One number hides two questions.** "Does this client fit us?" (fit) and "do they want to buy now?" (intent) lead to different actions. A great-fit lead with no urgency should be nurtured, not called today; an urgent lead that does not fit the standard package may still be revenue with a smaller offer. A single total collapses both into "qualified or not".
2. **Exact match is too narrow.** Real criteria are ranges (monthly ad spend between R$ 5k and R$ 20k), lists (any of the agency's strong niches) and conditions (a minimum ad spend only matters when the lead wants paid traffic management).
3. **Unknown is scored as zero.** A slot the lead never mentioned contributes the same 0 points as a bad answer, so the score cannot tell "weak lead" from "lead we know little about".
4. **Questions follow a fixed list.** On WhatsApp a lead tolerates three or four questions. The next question should be the one that can still change the decision, not the next item in a list.
5. **Weights are guesses forever.** Nothing records whether a scored lead became a client, so the rules cannot be checked against reality.

ADR 0001 (LLM only at the edge), ADR 0005 (fail-early knockouts, qualification only after required slots) and ADR 0006 (immutable rule sets) stay in force.

## Decision

### Phase 1: richer rules, two axes and tiers

1. **New rule types and conditions** (validated by Pydantic discriminated unions, like the existing ones):
   - `any_of`: points when the value is in a list.
   - `range`: points when a numeric value is within inclusive `min` and/or `max` bounds.
   - `knockout` also accepts `values` (list) or `min`/`max` bounds, in addition to `value`.
   - Every rule accepts an optional `when` object: the rule only applies when each listed slot equals the given value (for example, the minimum ad spend knockout applies only `when: {"service_interest": "trafego_pago"}`).
   - Every scoring rule accepts `dimension`: `fit` (default, so existing rule sets keep their meaning) or `intent`.

2. **Optional `scoring_config` per rule set** (new immutable JSONB column, covered by the ADR 0006 trigger). When it is absent, scoring keeps the current single-threshold behavior, so existing rule sets and tenants are unaffected. When present it defines, per dimension, a `cap` (a single strong signal cannot carry the whole axis) and a `threshold`.

3. **Tiers instead of one cutoff.** With `scoring_config`, the result is a tier:

   | | Intent at or above threshold | Intent below threshold |
   |---|---|---|
   | **Fit at or above threshold** | **A**: sales contacts the lead now | **B**: nurture |
   | **Fit below threshold** | **C**: offer a smaller package | **D**: polite close |

   Tiers A and C end in `QUALIFIED` (a person from sales follows up), B and D in `NOT_QUALIFIED`; knockouts still end in `DISQUALIFIED`. Each tier has its own reviewed reply text. `scoring_results` stores the tier and both axis scores; `final_score` remains the sum of both axes for compatibility.

4. **Agency slots.** `LeadSlots` gains `segment`, `service_interest`, `monthly_ad_spend`, `start_timeframe`, `has_trigger`, `came_by_referral`, `worked_with_agency_before` and `is_individual`. Categorical slots are enums, so the LLM normalizes free text into a closed set (ADR 0001). `segment`, `service_interest`, `monthly_ad_spend` and `start_timeframe` join the askable slot registry (ADR 0008); the yes/no signals are only extracted when the lead mentions them, because asking "were you referred?" reads like a form.

### Phase 2: confidence, impact-driven questions and outcomes

5. **Unknown is not zero.** Each evaluation reports which slots referenced by the rule set are known and which are not, and a `confidence` (known / referenced). It is stored with the result and shown next to the score.

6. **Next question by impact.** With `"question_strategy": "impact"`, once the required slots are collected the assistant may ask optional askable slots, up to `max_questions` questions in the whole conversation. It asks only a slot whose answer could still change the outcome: the tier under the best-case answer differs from the current tier, or the slot has a knockout rule. Among those, it picks the slot with the largest possible point swing. Each optional slot is asked at most once (tracked in `conversation_states.asked_slots`); a dodged optional question is not repeated. Required slots keep the ADR 0005 behavior. The choice is computed from the rule set, never by the LLM.

7. **Real outcomes.** A new append-only tenant table `lead_outcomes` records, once per scoring result, whether the lead became a client (`won`/`lost`) and an optional short reason. It is written through `POST /v1/leads/{result_id}/outcome`, which requires a new API key scope `leads:write`. `GET /v1/reports/calibration` (scope `leads:read`) returns the win rate per tier and, per rule that fired, the win rate of leads that matched it against the overall win rate, so weights can be adjusted with evidence. No machine learning is introduced: with a few hundred outcomes, a person adjusts the rules and publishes a new rule set version.

## Alternatives Considered
- **Keep one total and add more rules.** Simpler, but it keeps mixing fit and timing, which is the core problem.
- **Let the LLM pick the next question.** More flexible, but non-deterministic and hard to test; the question order would become one more thing that cannot be audited.
- **Train a model on outcomes now.** There is no outcome data yet. Recording outcomes first is the prerequisite for any later model.
- **Ask every optional slot.** Simple, but it lengthens the conversation with questions that cannot change the decision.

## Consequences
- **Positive**:
  - Each lead ends with an action (call now, nurture, smaller offer, close) instead of a yes/no.
  - Existing rule sets keep working unchanged: every new field is optional and defaults to the old behavior.
  - Every decision is still explainable: reasons now carry their dimension, and results carry tier, axis scores and confidence.
  - Outcomes make the rules testable against reality.
- **Negative**:
  - Rule sets are more expressive and therefore easier to misconfigure; validation at parse time is the guard.
  - The impact strategy adds turns to some conversations, bounded by `max_questions`.
  - Calibration figures are noisy with few outcomes; the report returns counts next to rates so they are not over-read.
