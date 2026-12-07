# RCA Final Report Template (Deterministic Ledger Renderer)

> Rendered directly by the MCP server from the verified incident ledger (`schema/ledger.schema.json`).
> Every `<slot>` below maps to a checked ledger field. Never invent claims outside the ledger or override server-computed confidence.

---

## 1. Status
- **Incident:** `<incident_id>` (`<scope.operation>` | host: `<scope.host>` | build: `<scope.build>`)
- **Verdict:** `<root_cause.verdict>` (`defect` | `by_design` | `environment` | `config` | `conjunctive` | `insufficient_evidence`)
- **Summary:** `<root_cause.one_line>`
- **Replay Cutoff:** `{{run.replay_cutoff}}`

## 2. Confidence & Caps (Server-Computed)
- **Confidence Band:** `<confidence.band>` (`High` | `Medium` | `Low`) — leading posterior `<confidence.posterior>`
- **Stop Status:** `<progress.stop_status>` (`<progress.stop_reason>`)
- **Active Confidence Caps:** `<confidence.caps | "none">`
- **High-Confidence Gates:** `stop_status_stop=<bool>`, `verifier_verified=<bool>`, `runtime_evidence_on_chain=<bool>`, `obligations_met=<bool>`, `zero_cutoff_violations=<bool>`

## 3. Mechanism
Shortest verified causal chain from initiating condition to observed symptom. Each hop MUST state `[OBSERVED]` (verified `incident_observed`) or `[INFERRED]` (reasoning bridge or `code_behaviour`):

1. `[OBSERVED | INFERRED]` `<mechanism[i].text>` — evidence: `<finding_ids>` (`<cluster_id>`, `call_id=<call_id>`, quote: `"<exact_literal>"`)

## 4. Symptoms Mapped
| Symptom | Timeline Event | Status | Evidence / Explanation |
|---|---|---|---|
| `<symptom>` | `<timeline_id \| N/A>` | `explained` \| `partial` \| `unexplained` | `<finding_ids \| UNEXPLAINED>` |

## 5. Intended vs Defect
- **Obligation Status:** `<obligations.intent.status>`
- **Assessment:** `<root_cause.intent_summary>`
- **Evidence:** `<obligations.intent.finding_ids>` (handler/fallback, log level, comments/tests/docs, and user-visible completion or deadline outcome)

## 6. Introducing Change & Deployment Exposure
- **Obligation Status:** `<obligations.attribution.status>`
- **Introducing Change:** `<root_cause.attribution.introducing_change | "none / long-standing / unknown">`
- **Reached Affected Machine Before Onset:** `<root_cause.attribution.reached_before_onset>` (`yes` | `no` | `unknown` | `not_applicable`)
- **Evidence:** `<root_cause.attribution.summary>` (`<root_cause.attribution.finding_ids>`)

## 7. Ruled-Out Rivals
- **`<hypothesis_id>` (`<kind>`):** `<statement>` — contradicted by `<contradicted_by_finding_ids>` (`<cluster_ids>`); residual ambiguity: `<residual_gap | "none">`

## 8. Counterfactual Summary (Fresh Adversarial Verifier)
- **Overall Verifier Verdict:** `<verifier.overall_verdict>` (`VERIFIED` | `FACTUAL_ERROR` | `INTERPRETATION_DISPUTE` | `UNVERIFIABLE`)
- **Exposure:** `<counterfactuals.exposure.status>` — `<counterfactuals.exposure.summary>` (`<call_ids>`)
- **Removal:** `<counterfactuals.removal.status>` — `<counterfactuals.removal.summary>` (`<call_ids>`)
- **Timing:** `<counterfactuals.timing.status>` — `<counterfactuals.timing.summary>` (`<call_ids>`)
- **Intent:** `<counterfactuals.intent.status>` — `<counterfactuals.intent.summary>` (`<call_ids>`)
- **Strongest Rival Steelman:** `<steelman.rival_id>` — `<steelman.rationale>`
- **Disputes Recorded:** `<disputed_checks | "none">`

## 9. Gaps & What Would Raise Confidence
- **`<gap.id>` (`<gap.kind>`):** `<gap.description>`
  - **Impact:** `<gap.impact>`
  - **Smallest Observation to Resolve / Raise Confidence:** `<gap.what_would_resolve>`
