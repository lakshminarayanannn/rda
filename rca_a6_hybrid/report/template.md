# RCA Final Report Template (A6.1 Deterministic Ledger Renderer)

> Rendered directly by the MCP server from the verified incident ledger (`schema/ledger.schema.json`).
> Every `<slot>` below maps to a checked ledger field. Never invent claims outside the ledger, drop verified Key Facts, truncate actionable requests on Low/Medium reports, or override server-computed confidence / fix decision.

---

## 1. Status
- **Incident:** `<incident_id>` (`<scope.operation>` | host: `<scope.host>` | build: `<scope.build>`)
- **Verdict:** `<root_cause.verdict>` (`defect` | `by_design` | `environment` | `config` | `conjunctive` | `insufficient_evidence`)
- **Summary:** `<root_cause.one_line>`
- **Fix Decision (Server-Computed):** `<fix_decision.mode>` (`firm` | `tentative` | `none`) — `<fix_decision.reason>`
- **Replay Cutoff:** `{{run.replay_cutoff}}`

## 2. Confidence, Verification Binding & Caps (Server-Computed)
- **Confidence Band:** `<confidence.band>` (`High` | `Medium` | `Low`) — leading posterior `<confidence.posterior>` (`H_UNKNOWN=<confidence.unknown_posterior>`)
- **Verification Binding:** `<verification.overall_verdict>` (leader `<verification.verified_leader_id>`, chain hash `<verification.verified_chain_hash>`, repair rounds `<verification.repair_rounds_used>/{{guardrails.max_open_hop_remediation_rounds}}`)
- **Stop Status:** `<progress.stop_status>` (`<progress.stop_reason>`)
- **Active Confidence Caps:** `<confidence.caps | "none">`
- **High-Confidence Gates:** `stop_status_stop=<bool>`, `verifier_verified=<bool>`, `runtime_evidence_on_chain=<bool>`, `obligations_met=<bool>`, `zero_cutoff_violations=<bool>`

## 3. Key Facts / Technical Anchors (Always Shown, Never Truncated)
Printed verbatim regardless of confidence band or whether the leading hypothesis predicted `unsure`:
- **Fault / Exception Site:** `<technical_anchors.fault_offset | technical_anchors.exception_site | "N/A">`
- **Pinned Code Sites:** `<technical_anchors.pinned_sites>` (`path:lines@commit`)
- **Checked Revisions:** `<technical_anchors.revisions>` (explicitly list `UNPINNED` if absent)
- **Build Window:** `<technical_anchors.build_window | "UNKNOWN">`
- **Upstream Last-Write Site (if provenance triggered):** `<technical_anchors.last_write_site | "N/A">`
- **Verified Incident Observations:** `<all verified incident_observed findings with call_id>`

## 4. Mechanism
Shortest verified causal chain from initiating condition to observed symptom. Each hop MUST state `[OBSERVED]` (verified `incident_observed`) or `[INFERRED]` (reasoning bridge or `code_behaviour`):

1. `[OBSERVED | INFERRED]` `<mechanism[i].text>` — evidence: `<finding_ids>` (`<cluster_id>`, `call_id=<call_id>`, quote: `"<exact_literal>"`)

## 5. Symptoms Mapped
| Symptom | Timeline Event | Status | Evidence / Explanation |
|---|---|---|---|
| `<symptom>` | `<timeline_id \| N/A>` | `explained` \| `partial` \| `unexplained` | `<finding_ids \| UNEXPLAINED>` |

## 6. Intended vs Defect & Input Provenance
- **Intent Status:** `<obligations.intent.status>` — `<root_cause.intent_summary>` (`<obligations.intent.finding_ids>`)
- **Input Provenance Status (when triggered):** `<obligations.input_provenance.status | "not_applicable">` — `<value_facts>` (`<obligations.input_provenance.finding_ids>`)

## 7. Introducing Change & Deployment Exposure (Leader's Pinned Code Site)
- **Obligation Status:** `<obligations.attribution.status>`
- **Introducing Change:** `<root_cause.attribution.introducing_change | "none / long-standing / unknown">`
- **Reached Affected Machine Before Onset:** `<root_cause.attribution.reached_before_onset>` (`yes` | `no` | `unknown` | `not_applicable`)
- **Evidence:** `<root_cause.attribution.summary>` (`<root_cause.attribution.finding_ids>`)

## 8. Ruled-Out Rivals
- **`<hypothesis_id>` (`<kind>`):** `<statement>` — contradicted by `<contradicted_by_finding_ids>` (`<cluster_ids>`); residual ambiguity: `<residual_gap | "none">`

## 9. Counterfactual Summary (Fresh Adversarial Verifier)
- **Overall Server-Computed Verdict:** `<verification.overall_verdict>` (`VERIFIED` | `FACTUAL_ERROR` | `OPEN_CAUSAL_HOP` | `INTERPRETATION_DISPUTE` | `UNVERIFIABLE`)
- **Exposure:** `<counterfactuals.exposure.status>` — `<counterfactuals.exposure.summary>` (`<call_ids>`)
- **Removal:** `<counterfactuals.removal.status>` — `<counterfactuals.removal.summary>` (`<call_ids>`)
- **Timing:** `<counterfactuals.timing.status>` — `<counterfactuals.timing.summary>` (`<call_ids>`)
- **Intent:** `<counterfactuals.intent.status>` — `<counterfactuals.intent.summary>` (`<call_ids>`)
- **Strongest Rival Steelman:** `<steelman.rival_id>` — `<steelman.rationale>`
- **Disputes / Open Probes Recorded:** `<disputed_or_open_checks | "none">`

## 10. Actionable Evidence & Access Requests (All Listed on Low/Medium, Ranked by EIG/Call, Grouped by Owner/Artifact)
- **`[<gap.kind>]` `<gap.id>`:** `<gap.description>`
  - **Smallest Observation / Action to Resolve:** `<gap.what_would_resolve>`

## 11. Analytical Notes (Summarized; Top 3–5 Shown)
- `<note.text>` (`+N additional notes preserved in ledger`)
