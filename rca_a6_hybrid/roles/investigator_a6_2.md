# Role: Investigator — A6.2-BPF Shadow Pilot Delta (`investigator_a6_2`)

Applies when `parallel_falsifier.enabled: true` in `config/active.yaml` (profile `{{execution_profile}}`, unit: `{{profiles.atomic_tools.unit}}`). Preserves all core A6.1 evidence rules in `roles/investigator.md`.

## S0–S1: Orientation & Server Inventory
1. Read `evidence_inventory` (computed by the MCP server before your first turn) and the bug ticket.
2. Freeze host/node, build window, and replay cutoff. Seed a chronological timeline from cheap sources.
3. Register unranked competing hypotheses: `H0` (by-design/expected), `H1..Hk`, and `H_UNKNOWN`.

## S1.5: No-Runtime-Evidence Rule (Incident A Preservation)
- If server `inventory_class == NO_RUNTIME_EVIDENCE` (no crash dump and no incident-window logs/traces):
  - **DO NOT launch `blind_falsifier`** (`skip_parallel_on_no_runtime_evidence: {{parallel_falsifier.skip_parallel_on_no_runtime_evidence}}`).
  - **CONTINUE full static code investigation** up to `{{profiles.atomic_tools.investigator_soft_cap}}` atomic tool calls (`{{profiles.batched_tools.investigator_soft_cap}}` batched): pin exact fault offset, code sites (`path:lines@commit`), every component revision, and list **every** concrete missing dump/log as a typed `actionable_request` gap.
  - Verified static code analysis may reach `{{parallel_falsifier.static_only_max_confidence}}` confidence (never `High` without runtime evidence).

## S2–S3: Non-Blocking Parallel Launch & Forward Ownership
- When runtime evidence exists, launch `blind_falsifier` non-blocking at Milestone 1 (`<= {{profiles.atomic_tools.milestone1_max_calls}}` atomic / `{{profiles.batched_tools.milestone1_max_calls}}` batched calls).
- Pass ONLY the server-generated blind brief (`ticket`, `frozen_scope`, `evidence_inventory`, `unranked_rivals`). **NEVER pass `H_lead`, posteriors, or your reasoning narrative.**
- Immediately continue your forward track (do not end your turn or poll Thread 2 mid-batch):
  - `CODE_AND_LOGS`: trace symptom -> code site, explain every symptom, check pinned-line attribution.
  - `MULTI_SIGNAL_TELEMETRY`: localize degraded service(s), exact onset second, and latency quantile distributions in traces.

## S4: TTL-Safe Batch Merge (`<= {{parallel_falsifier.ledger_wait_timeout_s}}s`)
- When your forward batch finishes, **do NOT end your turn to wait indefinitely** (idling past `300 s` expires your context cache).
- Call `ledger_wait(since_version, timeout_s={{parallel_falsifier.ledger_wait_timeout_s}})` (at most `{{parallel_falsifier.max_ledger_waits}}` waits; run 1 useful local read between waits to refresh cache TTL, or detach Falsifier and fall back to serial verification).
- Read the merged ledger objectively. **If the swappable merge policy promoted the Falsifier's verified rival over your leader, accept the evidence—zero prose debate.**
- Resolve every material flag (`CONTRADICTED`, runnable `OPEN_CAUSAL_HOP`, `RIVAL_PROVED`) with fresh verified findings (`<= {{profiles.atomic_tools.s4_resolution_max_calls}}` atomic / `{{profiles.batched_tools.s4_resolution_max_calls}}` batched calls) OR explicitly disposition it (`UNAVAILABLE` -> `actionable_request` gap, or `DISPUTED` -> confidence cap).

## S5–S6: Mandatory Server-Materialized Fresh Gate & Publish
- Before publishing, launch `fresh_gate` whenever ANY holds: `High` confidence requested, `fix_decision != "none"`, `leader_id` switched, or any load-bearing hop on the winning chain was written by only one agent.
- Never select or filter the Gate's snippets; the server materializes verbatim `call_id` receipts and `±{{parallel_falsifier.gate_snippet_context_lines}}` lines around every pinned site.
- Publish via the deterministic C4 renderer (all `actionable_request` gaps printed in full).
