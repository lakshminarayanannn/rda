---
name: by-design-intent
description: Determines whether alarming behavior is a designed, handled, or recoverable path (H0) versus a defect using pinned source code, intent markers, and user-visible outcomes. Load before calling any behavior a defect and to satisfy the intent obligation.
---
# Technique: By-Design Intent Check

## When to Use
- Before concluding `verdict: defect` on any incident.
- Whenever logs contain alarming warnings, retry exhaustion, fallbacks, or non-fatal errors.
- To satisfy the mandatory `intent` obligation and test the `H0` non-defect rival.

## Procedure
1. **Inspect the Pinned Code Site (Serial `symbol_bundle`, `code_probes_batched: {{batch.code_probes_batched}}`):**
   - Check for explicit handling after the alarming event: retry loop, circuit breaker, fallback route, graceful degradation, or intentional rejection.
   - Check intent markers: log level (`WARN`/`INFO` vs `ERROR`/`FATAL`), inline comments (`expected`, `benign`, `capacity`, `by design`), unit/integration tests asserting this behavior, runbooks, and metric/alert suppression.
2. **Check User-Visible Outcome (`incident_observed`):**
   - Look for downstream completion, fallback success, or deadline impact on the **same operation/request ID**.
   - **Critical nuance:** A handled or retried path is STILL user-impacting if retries caused the operation to breach a user-visible timeout or deadline.
3. **Record Structured State:**
   - Update `behaviour_model` with `intended: yes | no | unclear`.
   - Submit the code-marker probe (`evidence_class: code_behaviour`, `satisfies: [intent]`) and the outcome probe (`evidence_class: incident_observed`) under distinct `cluster_id` values so code intent and runtime outcome score independently.

## Decision Criteria
- **`intended: yes` (By-Design / Handled):** Handler or fallback exists at the pinned commit AND intent markers confirm expected behavior AND user-visible outcome succeeded within deadline.
- **`intended: no` (Defect):** No recovery path, user-visible failure or deadline breach occurred, or code comments/tests explicitly mark the state invalid.
- **`intended: unclear`:** Ambiguous or missing intent markers. Record as an explicit gap (or verifier `INTERPRETATION_DISPUTE`, which downgrades strength to `{{scoring.disputed_counts_as}}`) and let the server cap confidence at `Medium`.

## Pitfalls
- Alarming telemetry on a designed fallback can still signal capacity saturation — distinguish "not a code defect" from "operational tuning recommended".
- Never infer intent from log wording alone without checking the enclosing control flow and caller outcome.
