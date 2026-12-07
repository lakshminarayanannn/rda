# RCA A6 Hybrid — Entry Point

Read-only Root-Cause Analysis (RCA) harness.
**Priority:** 1. Epistemic accuracy (0% overconfident-wrong) -> 2. Cost -> 3. Wall time.

## Map
| Component | Path | Purpose |
|---|---|---|
| Kernel | `core/kernel.md` | Evidence classes, clusters, cutoff, async I/O, continuation, confidence |
| Investigator | `roles/investigator.md` | Pure A6 loop (`S0..S5`), 2-step lookahead, context reset, follow-up |
| Verifier | `roles/verifier.md` | Fresh adversarial skeptic (4 counterfactuals, ledger-only) |
| Skills | `skills/_index.yaml` | Tier-1 index; at most `{{skills.max_active}}` active skills |
| Config | `config/active.yaml` | Single source of truth for all numeric limits |

## First Call
Run `evidence_inventory(work_item_id)` for available artifacts, coverage limits, seeded timeline, and matched skills from `skills/_index.yaml`.

## MCP Server Invariants (Hard-Enforced)
- **Ledger is System of Record:** Unrecorded prose claims do not exist; persist via `ledger_*` tools.
- **Exact Literals Only:** Every finding cites a verbatim substring from its `call_id` output; paraphrases fail the gate.
- **Evidence Classes:** Only `incident_observed` counts as runtime evidence or onset; `code_behaviour` is rejected from the timeline; `reported` never scores.
- **Replay Cutoff:** Artifacts after `{{run.replay_cutoff}}` are non-existent and fail verification.
- **Non-Blocking I/O:** Never wait past `{{time.fetch_wait_max_s}}` s (`fetch_start`/`fetch_wait`).
- **Server Confidence & Guardrails:** Server computes confidence, detects stagnation, triggers $C^*$ context resets, and enforces the `{{guardrails.investigator_runaway_guard_calls}}`-call runaway guard.

Load `core/kernel.md` and your assigned role card before acting.
