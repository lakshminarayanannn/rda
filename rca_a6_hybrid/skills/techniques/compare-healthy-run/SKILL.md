---
name: compare-healthy-run
description: Tests counterfactual Exposure and Removal by comparing the failing incident window against a comparable healthy window, peer host, or previous build. Load whenever testing whether a suspected cause actually separates failing from healthy executions.
---
# Technique: Healthy-Run Counterfactual Comparison

## When to Use
- To test **Exposure** (*does the symptom appear without the suspected cause?*) or **Removal** (*did the symptom stop when the suspected condition cleared?*).
- During Investigator S2 discrimination or Verifier Step 2 counterfactual checks.

## Baseline Selection Hierarchy (Pick First Valid Match)
1. **Same host, pre-onset window:** Bounded `<= {{raw_logs.window_max_minutes}}` min window before onset at comparable time-of-day and traffic/workload.
2. **Peer host / cohort, same window:** Identical build and configuration without the suspected trigger or condition.
3. **Same host, previous build:** Immediately prior release before deployment of the suspected change.
4. **None available:** Do NOT fabricate a comparison. Record `counterfactuals.<kind>.status: unverifiable` and add a `missing_baseline` gap naming what baseline would settle the question.

## Procedure
1. **State Predictions Before Querying:** Register the probe with explicit predictions for each live hypothesis on the healthy baseline.
2. **Run Matched Queries:** Use `compare_window` (or pack both windows plus workload/build sanity checks into one `batch_calls` turn, up to `{{batch.max_cheap_ops}}` cheap ops).
3. **Check Confounders:** Verify comparable workload, request mix, build SHA, feature flags, and log sampling rate before interpreting a difference. Align cross-host timestamps on a shared correlation event rather than assuming synced wall clocks.
4. **Submit with Independent Cluster ID:** Record the healthy-baseline observation (`evidence_class: incident_observed`) under a distinct `cluster_id` (e.g., `CL_healthy_baseline_compare`) from the failing burst (`CL_failing_burst`) so the counterfactual scores independently.

## Interpreting Outcomes
- **Symptom present in healthy case WITHOUT suspected cause:** Suspected cause is **REFUTED** (or incomplete; check S1b multi-cause / wrong trigger).
- **Failures persist AFTER suspected condition recovered/rolled back:** Suspected cause is **INCOMPLETE / REFUTED** on Removal.
- **Symptom absent AND suspected cause absent (comparable load):** Consistent with the hypothesis (supporting, not standalone proof).
