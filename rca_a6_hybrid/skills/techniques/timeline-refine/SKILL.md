---
name: timeline-refine
description: Constructs and refines a chronological incident timeline strictly from incident_observed (and reported) sources, aligns clocks, identifies true onset, and handles bounded non-blocking raw-log seeks and coverage gaps.
---
# Technique: Timeline Construction & Onset Refinement

## When to Use
- Establishing whether a suspected cause preceded the first observed anomaly (`onset`).
- Reconciling timestamps across multiple hosts, services, logs, metrics, or crash dumps.
- Fetching bounded raw-log slices without risking prompt-cache expiry.

## Procedure
1. **Pick the Cheapest Sufficient Source First:**
   - Start with `log_indexed` (`log_query`) or attached artifacts before requesting raw logs.
   - If a static/code-only bug has no time-stamped artifacts, set `timeline_status: not_applicable_no_logs` and do not waste calls hunting absent logs.
2. **Bounded Non-Blocking Raw-Log Seek (`log_raw_seek`):**
   - Restrict every raw-log window to `<= {{raw_logs.window_max_minutes}}` min around seeded anchor events.
   - Launch asynchronously with `fetch_start`; rely on binary-search seek, NVMe cache, and partial checkpoints (every `{{time.partial_checkpoint_s}}` s).
   - Never wait in `fetch_wait` past `{{time.fetch_wait_max_s}}` s — do code or history work while the fetch finishes.
3. **Correlate & Align Clocks (`sandbox_exec`):**
   - Run a Python script against the mounted read-only data client to merge sources, detect clock skew using shared request/correlation IDs, prefer monotonic sequence numbers over buffered wall timestamps, and emit a structured digest `<= {{results.digest_max_chars}}` chars.
4. **Update Timeline Strictly (`timeline_add`):**
   - Only `incident_observed` and `reported` entries are permitted. **NEVER** submit `code_behaviour` to the timeline (server rejects it).
   - Respect `{{run.replay_cutoff}}` strictly.
   - Tag `certainty: exact | approx | relative` and record `clock_note` whenever cross-host skew exists.
   - Mark `onset: true` ONLY on the **earliest `incident_observed` anomaly** (often a subtle state transition before the loudest downstream error burst).

## Empty Results & Coverage Gaps
Before treating an empty query as evidence that an event did not occur:
1. Verify retrieval succeeded without timeout, truncation, or access error.
2. Confirm the deployed build and log level emit that signal.
3. Verify retention, sampling, host, and time window cover the operation ID.
If any check fails, record `outcome: coverage_gap` and add a `coverage_gap` entry via `gap_add` instead of scoring `no`.
