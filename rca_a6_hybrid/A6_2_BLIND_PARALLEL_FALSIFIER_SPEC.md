# A6.2 Shadow-Pilot Specification: Orthogonal Blind Parallel Falsifier (BPF)

**Version:** 2.0 *(Peer-Review Hardened — Pilot Candidate, NOT Architecture of Record)*  
**Date:** 2026-12-10 · **Builds on:** [A6_1_MASTER_SPEC.md](./A6_1_MASTER_SPEC.md)  
**Target Platform:** Fixed frontier model at `xhigh` reasoning effort · Managed runtime (`launch`, `send_message`, `terminate`, turn-end worker delivery, no platform harness budgets, no cross-session prompt cache, `300 s` request-start cache TTL) · Custom MCP tool server.  
**Optimization Priority:** **1. Quality (0% overconfident-wrong & 0 wrong fixes at any confidence)** → **2. Cost** → **3. Wall Time (`< 25 min` stretch goal)**.

> [!IMPORTANT]
> **Status & Rollout Order:** A6.2-BPF is approved for a **controlled shadow pilot ONLY** — not for production rollout. **Ship Arm 0 (Leased, Scoped Serial A6.1) FIRST** to capture the ~40% serial-capping win and establish a fair control baseline, then run the paired 3-repeat shadow pilot below before deciding whether concurrency earns its complexity.

---

## 0. Review Changelog (v1.0 → v2.0 — All 6 Blockers & 7 Corrections Resolved)

| # | Blocker / Review Finding | Resolution in v2.0 |
|---|---|---|
| **B1** | `45 / 25 / 8` caps would truncate real 285–340 call production incidents; unit ambiguous (turns vs. tool calls); stragglers depend on wall time, not just call count. | Explicitly state unit = **`tool_calls`**; calibrate two profiles (`atomic_tools` at A6 p90: `260 / 110 / 25` with progress-gated extension; `batched_tools`: `75 / 35 / 15`); add **`max_wall_s`** straggler cap alongside call caps (§4.2, §6.1). |
| **B2** | `S1.5` no-evidence short-circuit skipped static code investigation that won Incident A (fault offset, pinned revisions, 16 requests). | On `MODE_NO_EVIDENCE`, **skip launching the parallel Falsifier**, **keep full Investigator static code analysis**, and allow verified static code analysis to reach **`Medium`** (never `High` without runtime evidence) with full actionable gap list (§4.2 `S1.5`). |
| **B3** | Investigator sat idle at `S4` turn-end merge; if Falsifier ran `> 180 s`, Investigator’s 200–300k context expired from prompt cache (`~\$0.80` rewrite). | Investigator uses bounded **`ledger_wait(since_version, timeout_s=150)`** (leaving 150 s margin below the 300 s request-start TTL) instead of open-ended turn-end idle; falls back cleanly to capped serial verification if Falsifier exceeds wall cap (§4.2 `S4`). |
| **B4** | `read_ledger --blind` leaked `H_lead` and depended on Investigator’s `ValueFact`/mode labels (if Investigator missed the `ValueFact`, Incident C still failed). | **Server derives Falsifier trigger & mission** from the deterministic `evidence_inventory` + regex mismatch scanner, NOT Investigator’s labels. **True blindness:** Falsifier receives ONLY `{ticket, frozen_scope, evidence_inventory, unranked_rival_set}` — **zero `H_lead` name, zero Investigator findings** (§4.2 `S2`). |
| **B5** | Forward chain could go unchecked; Investigator chose Gate snippets; 8 calls was too small for 4 counterfactuals + steelman; unread vs. unresolved flags. | **Server materializes Gate snippets** directly from immutable `call_id` receipts + pinned `path:lines@commit` (±30 surrounding lines). Fresh Gate is **mandatory** for any `High` verdict, any `fix_decision != "none"`, any leader switch, or any single-agent unchecked hop. Budget raised to **`15–25` tool calls** with explicit **`UNVERIFIED_BUDGET_CAP` abstention**. Publish gate requires material flags to be **resolved or explicitly dispositioned**, not merely read (§4.2 `S5`–`S6`). |
| **B6** | Pilot couldn’t detect regressions: Arm 1 undefined, Arm 0 wasn’t leased/scoped, 1 run/incident too noisy, no equal-budget solo control, Kafka/RCAEval & literature citations overstated. | Defined all **4 arms** explicitly (Arm 0 Leased Serial, Arm 1 Milestone Doorbell, Arm 2 BPF, **Arm 3 Equal-Budget Solo**); paired **≥ 3 repeats/incident** on private/post-cutoff bugs; added explicit **regression** and **wrong-fix-at-any-confidence** kill gates; corrected all citations and caveats (§2.2, §2.3, §8). |
| **P1** | Keep Bayesian scoring & provenance derivation in swappable policy layer, not hardcoded in server transport. | Separated **4 tiny transport-level server guardrails** from the **swappable `policy/` module** (§5). |

---

## 1. Executive Summary

Serial verification in A6.1 caught real traps (such as Incident C’s wrong `"by design"` verdict), but spent **28–36 minutes** (33–44% of cost) in serial Verifier passes and rework loops—partly from uncapped Verifier drift (e.g., a 99-call / 14-min delta re-verify) and partly from late discovery of upstream causes.

**A6.2-BPF** tests whether pairing **hard server leases** with **truly blind, orthogonally scoped parallel discovery** outperforms both **Leased Serial A6.1 (Arm 0)** and an **Equal-Budget Solo Investigator (Arm 3)**:

1. **Deterministic Inventory & Server-Driven Dispatch (`S0`–`S2`):** Server builds the `evidence_inventory`, runs deterministic mismatch heuristics, and decides whether runtime evidence exists and which complementary track the **Blind Falsifier** takes — removing dependency on the Investigator’s labels.
2. **No-Evidence Preservation (`S1.5`):** When runtime logs/dumps are absent (Incident A), skip the parallel Falsifier but let the Investigator complete full static code analysis (eligible for `Medium` confidence + full un-truncated evidence-request checklist).
3. **True Blind Parallelism (`S2`–`S3`):** Investigator runs forward from the symptom; **Blind Falsifier** launches concurrently with **zero knowledge of `H_lead` or Investigator’s findings**, bounded by both **`max_tool_calls`** and **`max_wall_s`** to prevent stragglers.
4. **TTL-Safe Batched Merge + Rival Promotion (`S4`):** Investigator joins via bounded `ledger_wait(timeout_s=150)` (never letting its 200–300k context cross the 300 s cache TTL). The swappable scoring policy merges both agents’ verified findings objectively — **and can promote Falsifier’s verified rival over Investigator’s leader automatically**.
5. **Server-Materialized Fresh Verification Gate (`S5`–`S6`):** Mandatory before any `High` verdict, any non-`none` fix recommendation, any leader switch, or any unchecked load-bearing hop. The **server** pulls pinned code/log snippets from immutable receipts (never Investigator-selected excerpts), enforces `15–25` calls with **explicit abstention**, and blocks `publish` until all material flags are **resolved or explicitly dispositioned**.

---

## 2. Evidence Base (Measured Physics, Verified Literature & Honest Caveats)

### 2.1 Hard Platform Physics (Measured Over 938 Sessions)

| Constraint | Measured Value | Architectural Rule |
|---|---|---|
| Per-call latency (`xhigh`) | `2.63 s + 6.27 ms / output_tok` (~13–15 s/call) | Wall time scales with critical-path turns; cap serial loops and bound parallel stragglers by wall time. |
| Token pricing (`/1M`) | Output `\$12.80` · Cache write `\$3.20` · Cache read `\$0.128` | Cache write is **25×** cache read; a single cache expiry on a 250k Investigator context costs **~\$0.80**. |
| Prompt-cache TTL | `300 s` measured from **request start** | No active session (Investigator OR worker) may block/idle past **`150–180 s`**. |
| Cross-session cache | None (`~28k` prefix/session ≈ `\$0.09–\$0.13`) | Keep total sessions to 2–3; never use worker pools. |
| Platform budgets | None (prose budgets fail at `xhigh`: 99-call delta) | Every budget (`max_tool_calls`, `max_wall_s`) **must** be enforced by the MCP server. |
| Worker delivery | Reports arrive only between turns | Use shared MCP ledger + bounded `ledger_wait(<=150s)` so Investigator never idles into TTL expiry waiting for a turn-end report. |

### 2.2 External Literature (Strictly Scoped — No Overclaiming)

| Source | What It Actually Shows (Verified Scope) | Exact Relevance to A6.2-BPF |
|---|---|---|
| *When Debate Helps* ([arXiv:2610.04686](https://arxiv.org/abs/2610.04686)) | Gains require **(1) proposal diversity** plus **(2) a verification-aware readout that can recover a correct minority**. | Partially supports BPF **only because** orthogonal tracks create diversity AND our `S4` merge policy can **promote Falsifier’s verified finding over Investigator’s leader**. |
| *SWE-PRM* ([arXiv:2509.02360](https://arxiv.org/abs/2509.02360)) | `40.0% → 50.6%` gain came from a **stronger closed-source PRM**; **same-model** PRMs did not consistently help. | **Caution:** Our Investigator and Falsifier share the **same `xhigh` model**, so passive same-model review is unlikely to help — reinforcing why Thread 2 must do *independent orthogonal evidence gathering* rather than passive step grading. |
| *Async-RBench* ([arXiv:2610.32429](https://arxiv.org/abs/2610.32429)) & *Are Large Reasoning Models Interruptible?* ([arXiv:2510.11713](https://arxiv.org/abs/2510.11713)) | Benchmark for asynchronous subagent delivery and reasoning interruption; reports agent struggle with uncoordinated mid-stream async updates. *(Exact numerical gap not independently reproduced from paper PDF here.)* | Motivates **batched checkpoint sync** over continuous mid-stream watch chatter. |
| *Peacemaker or Troublemaker* ([arXiv:2509.23055](https://arxiv.org/abs/2509.23055)) & *Tool-MAD* ([arXiv:2601.04742](https://arxiv.org/abs/2601.04742)) | Sycophantic prose debate collapses onto wrong consensus; grounding critiques in fresh external tool calls breaks closed-loop hallucinations. | Motivates **zero prose debate** and **evidence-only `call_id` ledger channel**. |
| *Worse Together / MAMUBench* ([arXiv:2610.00583](https://arxiv.org/abs/2610.00583)) | Studies multi-user personal agents competing over shared resources (does **not** claim communication never helps, and does **not** directly study RCA Investigator–Verifier). | Used strictly as a **systems analogy** for enforcing programmatic checkout gates rather than relying on prose cooperation rules. |

### 2.3 Feasibility Smoke Test (Not Proof of Production Superiority)

Before proposing a production pilot, we ran 4 unscripted live-LLM smoke runs (`1` run per arm on `2` public benchmarks, `18–25` coarse CLI/SQL calls, `\$0.87–\$1.16` projected `xhigh` cost):

| Public Case | Scale | Arm 0 (Serial) | Arm 2 (Parallel) | Observed Caveats |
|---|---|---:|---:|---|
| Apache Kafka 3.8.0 (`kafka-17062`) | 5,358 files + 1,000,011-line log | `549.8 s`, `17+8=25` calls, `2/2` | `258.8 s`, `9+10=19` calls, `0` dups, `2/2` | **Public pre-cutoff bug** (model may recall it); Investigator did `9` vs `17` calls (speedup came partly from **dividing work**, not pure concurrency). |
| RCAEval TrainTicket (`re2tt`) | 1.15M spans + 266k logs + 372 metrics | `560.9 s`, `10+8=18` calls, `3/3` | `467.4 s`, `8+10=18` calls, `0` dups, `3/3` | **Straggler Law exposed:** Thread 2 took `314.4 s` vs Thread 1’s `169.6 s`, gating wall time to `max(T1, T2)`. |

> [!WARNING]
> **What these 4 runs DO NOT prove:** Both arms scored 100% on 2 easy/small-call public runs (`18–25` calls vs. your real incidents’ `285–340` calls). They establish **engineering feasibility** (zero duplicate reads, clean orthogonal merge, straggler sensitivity) — **never** superiority on private production incidents. Only the shadow pilot in §8 can establish that.

---

## 3. Architecture Overview

### 3.1 System Flow

```mermaid
flowchart LR
    Ticket["Bug Ticket + Attachments"] --> Inv0["S0: Deterministic Server Inventory<br/>Scope Freeze + Regex Mismatch Scan"]
    Inv0 --> ModeCheck{"Runtime Evidence<br/>in Inventory?"}

    ModeCheck -- "No (Incident A: Static Only)" --> StaticOnly["Skip Parallel Falsifier<br/>Full Investigator Static Code Analysis<br/>(Cap: Medium + Full Gap Checklist)"]
    ModeCheck -- "Yes (Runtime Logs/Traces)" --> Dispatch["S2: Server-Derived Orthogonal Dispatch<br/>(No H_lead Leak)"]

    Dispatch --> Inv["Thread 1: Investigator<br/>Forward Symptom -> Code/Trace<br/>(Cap: tool_calls + max_wall_s)"]
    Dispatch --> Chal["Thread 2: Truly Blind Falsifier<br/>No H_lead, No Inv Findings<br/>Provenance + H0 + Red Herrings<br/>(Cap: tool_calls + max_wall_s)"]

    Inv -- "Verified Findings + Pinned Sites" --> Ledger[("Shared MCP Ledger<br/>(Transport Layer)")]
    Chal -- "Verified Findings + Typed Flags" --> Ledger

    Ledger --> Policy["S4: Swappable Policy Merge<br/>TTL-Safe ledger_wait(<=150s)<br/>Can Promote Falsifier Rival"]
    StaticOnly --> GateCheck
    Policy --> GateCheck{"Mandatory Gate?<br/>(High / fix!=none / Leader Switch /<br/>Unchecked Load-Bearing Hop)"}

    GateCheck -- "Yes" --> Gate["S5: Server-Materialized Fresh Gate<br/>(15-25 calls, Can Abstain)"]
    GateCheck -- "No" --> Pub
    Gate --> Pub["S6: Resolution-Gated Publish<br/>Deterministic C4 Renderer"]
```

### 3.2 TTL-Safe Synchronization Sequence

```mermaid
sequenceDiagram
    participant S as "MCP Server (Transport + Inventory)"
    participant I as "Investigator (xhigh)"
    participant B as "Blind Falsifier (xhigh)"
    participant G as "Fresh Verification Gate (xhigh)"

    S->>S: "S0: evidence_inventory() + extract_value_mismatch_candidates()"
    I->>S: "S1: read_ticket, seed timeline, initial hypotheses (no leader lock)"
    Note over S,B: "S2: Server selects orthogonal track from inventory (NOT Investigator labels)"
    I->>B: "launch(blind_falsifier, ticket, scope, inventory, unranked_rivals)"
    par "Concurrent Execution (Bounded by tool_calls AND max_wall_s)"
        I->>S: "Forward track: symptom -> code/trace + attribution"
        B->>S: "read_ledger(blind=true) -> ZERO H_lead, ZERO Investigator prose"
        B->>S: "Orthogonal track: upstream provenance / metrics / red herrings / H0"
        B->>S: "record_finding(V1..Vm) + post_flag(RIVAL_PROVED | OPEN_CAUSAL_HOP | CONTRADICTED)"
    end
    Note over I,S: "S4: TTL-safe join (Investigator NEVER idles > 150s)"
    I->>S: "ledger_wait(since_version, timeout_s=150)"
    alt "Falsifier finished within 150s"
        S-->>I: "Merged ledger (policy may promote Falsifier rival over Investigator leader)"
    else "Falsifier timed out / exceeded max_wall_s"
        S-->>I: "Partial Falsifier findings + fallback_to_serial=true (cache stays warm!)"
    end
    I->>S: "Resolve/disposition material flags (<=1 bounded batch) -> propose_verdict"
    S->>S: "S5: Server pulls verbatim snippets from call_ids & pinned path:lines@commit"
    I->>G: "launch(fresh_gate, server_materialized_packet, cap=15..25)"
    G->>S: "Verify forward + rival hops + 4 counterfactuals (or UNVERIFIED_BUDGET_CAP)"
    S->>S: "S6: Checkout Gate (all material flags resolved/dispositioned) -> C4 Render"
```

---

## 4. Formal Algorithm Specification (`A6.2-BPF v2.0`)

### 4.1 Core Data & Budget Contracts

- **Explicit Unit:** All call caps are measured in **MCP `tool_calls`** (strictly enforced by the MCP server returning `BUDGET_EXHAUSTED`). Every agent ALSO carries a wall-clock lease **`max_wall_s`** to defeat stragglers caused by slow raw-log fetches (`517 s` mean).
- **Progress-Gated Extension (R2):** If Investigator hits its soft cap while still actively recording **new discriminating verified findings** (`>= 2` new findings in the last 30 calls, and `< 2` extensions used), the server grants one bounded extension (`+60` atomic calls / `+20` batched calls). Blind Falsifier and Fresh Gate receive **zero extensions** (strictly bounded).
- **Leader-Bound Verification:** `verification_binding = {leader_id, chain_hash, verified_hop_ids, verdict}`. Any change to `leader_id` or `chain_hash` mechanically sets `STALE_LEADER`.

### 4.2 Step-by-Step Procedure

```text
ALGORITHM A6.2-BPF-v2(ticket, repo, logs, telemetry, config, policy):

S0. DETERMINISTIC SERVER INVENTORY (No Model Calls)
    - MCP server inventories available artifacts: crash dumps, indexed logs, raw log shares,
      metrics/traces, attachments, git commit/build window, replay_cutoff.
    - Server runs deterministic mismatch detectors over ticket + cheap metadata
      (e.g., parameter/config divergence strings, version mismatches).
    - Server classifies inventory_class:
        * NO_RUNTIME_EVIDENCE: zero dumps AND zero incident-window logs/traces/metrics.
        * MULTI_SIGNAL_TELEMETRY: traces + metrics + multi-container logs present.
        * CODE_AND_LOGS: codebase + incident logs/stack/repro present.

S1. ORIENTATION & MILESTONE 1 (Investigator Solo, <= milestone1_max_calls)
    - Investigator reads ticket, inventory, and seeds chronological timeline from cheap sources.
    - Registers unranked competing hypotheses: H0 (by-design/expected), H1..Hk, H_UNKNOWN.
    - Records initial incident_observed anchor(s).

S1.5. NO-EVIDENCE HANDLING (Incident A Fix — NEVER Skip Static Code Analysis!)
    - IF inventory_class == NO_RUNTIME_EVIDENCE:
        * DO NOT launch Blind Falsifier (saves 100% parallel spend).
        * Investigator CONTINUES full static code investigation up to inv_soft_cap:
            - Pin exact fault offset / crash site / static code path (`path:lines@commit`).
            - Pin every relevant build/component revision.
            - Enumerate EVERY concrete missing dump/log/trace as typed `actionable_request` gaps.
        * Policy allows verified static code analysis to reach `Medium` confidence
          (NEVER `High` without runtime evidence); `fix_decision` remains `none` unless a
          provable unconditional static invariant violation is verified by Fresh Gate.
        * Proceed to S5 (if Medium+ or fix!=none) -> S6.

S2. SERVER-DERIVED TRULY BLIND DISPATCH (Non-Blocking)
    - Triggered deterministically when S1 completes (or at `milestone1_max_calls`),
      NOT gated on whether Investigator spotted a ValueFact!
    - Server dynamically selects orthogonal mission tracks from `inventory_class` + ticket signals:
        * MULTI_SIGNAL_TELEMETRY:
            - Investigator: traces + exact onset + operation latency distributions.
            - Blind Falsifier: full resource metrics scan + log red-herring elimination + ownership.
        * CODE_AND_LOGS:
            - Investigator: forward trace from reported symptom to code site + symptom coverage.
            - Blind Falsifier: backward state/config/input provenance (who writes unexpected state?)
              + downstream consumers/cleanup + H0 by-design boundary check + rival hypothesis search.
    - TRUE BLINDNESS CONTRACT (`read_ledger(blind=true)`):
        * Blind Falsifier receives ONLY: {raw_ticket, frozen_scope, evidence_inventory,
          server_detected_mismatches, unranked_hypotheses_without_leader_label}.
        * Blind Falsifier NEVER receives `H_lead`, Investigator’s posteriors, or Investigator’s findings.
    - Hard leases enforced by server:
        * Falsifier `max_tool_calls` (110 atomic / 35 batched) AND `max_wall_s` (<= 900s atomic / 480s batched).
        * Falsifier budget is ALWAYS <= Investigator’s remaining budget to prevent stragglers.

S3. CONCURRENT EXECUTION (Zero Mid-Stream Interrupts, Zero Prose Chat)
    - Both threads execute concurrently against MCP tools and write verified records to shared ledger.
    - Investigator NEVER polls Falsifier mid-batch; finishes its forward batch cleanly.
    - Blind Falsifier posts ONLY verified findings (V1..Vm with `call_id` + literal + pinned site)
      and typed flags (`RIVAL_PROVED`, `OPEN_CAUSAL_HOP` with runnable probe, `CONTRADICTED`, `DISPUTED`).

S4. TTL-SAFE BATCH MERGE & SERVER RIVAL PROMOTION (Investigator)
    - When Investigator finishes its forward batch, instead of ending its turn and idling indefinitely:
        * IF Falsifier is still running:
            Investigator calls `ledger_wait(since_version, timeout_s=150)`
            (strictly below the 300s request-start TTL so Investigator’s 200-300k cache NEVER expires!).
        * IF Falsifier finishes within 150s: proceed to merge.
        * IF `ledger_wait` times out at 150s AND Falsifier still running:
            - Server returns partial Falsifier findings + `falsifier_status`.
            - Investigator either runs ONE quick low-cost attribution read (refreshing its own cache TTL)
              and calls `ledger_wait(timeout_s=150)` once more, OR detaches/terminates Falsifier and
              proceeds with serial verification (fallback_to_serial=true).
    - POLICY MERGE (Swappable Policy Module — `When Debate Helps` Readout):
        * Recompute comparative hypothesis scores over ALL verified findings (F1..Fk + V1..Vm).
        * **Crucial rule:** If Falsifier’s verified findings overturn Investigator’s leader and support
          a rival hypothesis, the policy **promotes the Falsifier’s rival automatically** (Investigator
          cannot suppress verified findings via prose!).
    - FLAG RESOLUTION (No Debate, Bounded Action):
        * Every material flag (`CONTRADICTED`, runnable `OPEN_CAUSAL_HOP`, `RIVAL_PROVED`) MUST be
          either **resolved** with fresh verified findings (<= 1 bounded batch) OR **explicitly
          dispositioned** (marked `UNAVAILABLE` -> typed `actionable_request` gap, or `DISPUTED` ->
          confidence cap).
        * Zero rework loops on `DISPUTED` (same evidence, two readings, no separating probe).

S5. MANDATORY SERVER-MATERIALIZED FRESH VERIFICATION GATE
    - Unambiguous Trigger — Fresh Gate runs WHENEVER ANY of (a)–(d) holds:
        (a) Proposed confidence is `High`, OR
        (b) `fix_decision != "none"`, OR
        (c) `leader_id` switched after S3 merge (including Falsifier rival promotion), OR
        (d) ANY load-bearing hop on the winning chain was written by only one agent and never
            independently re-read (ensures the forward chain is ALWAYS checked!).
    - **Server-Materialized Evidence Packet (Anti-Cherry-Picking):**
        * The MCP server — NEVER the Investigator — builds the Gate’s packet by pulling verbatim
          outputs from the immutable `call_id` receipts and reading ±30 surrounding lines around
          every pinned `path:start-end@commit` directly from the repo!
    - **Fresh Context + Realistic Cap + Explicit Abstention:**
        * Fresh session (zero boiling-frog bias; never wakes an agent idle > 180s).
        * Hard cap: `25` tool calls (atomic) / `15` tool calls (batched), `max_wall_s = 360s`.
        * Checks: (1) independent re-read of unchecked forward & rival hops, (2) 4 counterfactuals
          (Exposure, Removal, Timing, Intent/H0), (3) strongest-rival steelman, (4) pinned-line attribution.
        * **Explicit Abstention:** If budget runs out before load-bearing hops are verified, Gate MUST
          return `UNVERIFIED_BUDGET_CAP` (never rubber-stamp!) -> caps confidence at `Medium`/`Low`
          and forces `fix_decision = "none"`.

S6. RESOLUTION-GATED PUBLISH & DETERMINISTIC C4 RENDERER
    - Checkout Gate blocks `publish` unless:
        * Every material flag (`CONTRADICTED`, runnable `OPEN_CAUSAL_HOP`, `RIVAL_PROVED`) is
          **resolved or explicitly dispositioned**, AND
        * `verification_binding` matches current `(leader_id, chain_hash)` (otherwise caps at `Low`
          and forces `fix_decision = "none"`).
    - Confidence & Fix Rules (enforced by Policy Module):
        * `High`: requires `stop_status == "stop"`, Fresh Gate `VERIFIED` on current leader+chain,
          runtime incident evidence verified, all obligations closed (`code_site`, `intent`,
          `attribution`, and conditional `input_provenance`).
        * `Medium`: static-code-only (Incident A) OR runtime evidence with 1 non-fatal gap/dispute.
        * `fix_decision = "none"`: mandatory whenever leader is unverified, Gate abstained
          (`UNVERIFIED_BUDGET_CAP`), or the writer of an unexpected state/value is unknown.
    - C4 Renderer prints: verbatim diagnostic header (fault offset, all pinned `path:lines@commit`,
      revisions), causal chain (`[read]` / `[inferred]` + `call_id`), ruled-out rivals + H0 verdict,
      and **100% of `actionable_request` gaps (never truncated)**.
```

---

## 5. Clean Separation: Transport Guardrails vs. Swappable Policy Layer

To honor the **instruction-first / swappable-algorithm** requirement (R2 P1), split code into **two clean layers**:

| Layer | What Lives Here | Why |
|---|---|---|
| **1. MCP Server Transport Guardrails** *(Algorithm-agnostic, tiny, permanent)* | 1. **Hard Lease Enforcer:** `max_tool_calls` + `max_wall_s` per `(session, role)` + optional progress extension.<br>2. **Ledger Views & Wait:** `read_ledger(blind=true|false)` + `ledger_wait(since_version, timeout_s<=150)`.<br>3. **Immutable Receipts & Server Snippet Puller:** replay cutoff, `call_id` storage, server-pulled ±30-line Gate packets.<br>4. **Resolution Checkout Gate & C4 Renderer:** blocks `publish` on unresolved flags or `STALE_LEADER`; never truncates actionable gaps. | Needed by *any* future multi-agent algorithm on this platform (no harness budgets, 300 s TTL, anti-cherry-picking). |
| **2. Swappable Policy Plugin** *(e.g. `policies/a6_2_bpf.py`, hot-swappable)* | Comparative Bayesian scoring, server rival promotion rules, `ValueFact` mismatch regexes, `input_provenance` obligation derivation, confidence band & `fix_decision` mapping. | Can be swapped tomorrow for a completely different scoring/decision algorithm without touching MCP server transport. |
| **3. Markdown Role Cards & Skills** *(Editable without deploy)* | `roles/investigator.md`, `roles/blind_falsifier.md`, `roles/fresh_gate.md`, `skills/*`, `config/active.yaml`. | Fast iteration on reasoning heuristics and domain playbooks. |

---

## 6. Copy-Ready Configuration & Role Cards

### 6.1 `config/active.yaml` (Explicit Units & Two Calibrated Profiles)

```yaml
execution_profile: atomic_tools          # switch to `batched_tools` once batch/sandbox tools ship

profiles:
  atomic_tools:                          # calibrated to A6 measured p90 (285-340 total calls)
    unit: tool_calls
    milestone1_max_calls: 25
    investigator_soft_cap: 200
    investigator_hard_cap: 260           # +60 progress-gated extension if >=2 new findings in last 30 calls
    investigator_max_wall_s: 1500        # 25 min hard wall lease
    blind_falsifier_cap: 110             # strictly <= investigator cap
    blind_falsifier_max_wall_s: 900      # 15 min straggler ceiling
    s4_resolution_max_calls: 30
    fresh_gate_cap: 25                   # server-materialized snippets + 4 counterfactuals + steelman
    fresh_gate_max_wall_s: 360

  batched_tools:                         # after batch_calls / sandbox read-client ship
    unit: tool_calls
    milestone1_max_calls: 12
    investigator_soft_cap: 55
    investigator_hard_cap: 75
    investigator_max_wall_s: 900
    blind_falsifier_cap: 35
    blind_falsifier_max_wall_s: 480
    s4_resolution_max_calls: 15
    fresh_gate_cap: 15
    fresh_gate_max_wall_s: 240

parallel_falsifier:
  enabled: false                         # opt-in per shadow pilot arm
  skip_parallel_on_no_runtime_evidence: true   # Incident A: skip Thread 2, KEEP full Investigator static code work
  static_only_max_confidence: Medium
  true_blind_view: true                  # strips H_lead AND Investigator findings/prose from Thread 2
  mission_derived_by: server_inventory   # NEVER Investigator labels
  ledger_wait_timeout_s: 150             # strictly below 300s request-start TTL (leaves 150s safety margin)
  max_ledger_waits: 2                    # after 2 waits, detach/fallback to serial (never expire cache)
  allow_server_rival_promotion: true     # policy promotes Falsifier verified rival automatically
  gate_snippets_materialized_by: server  # Investigator NEVER selects Gate snippets
  allow_gate_abstention: true            # UNVERIFIED_BUDGET_CAP -> caps confidence, fix_decision: none
  require_flags_resolved_or_dispositioned: true
```

### 6.2 `roles/investigator_a6_2.md` (Delta Rules)

```markdown
## A6.2-BPF Investigator Rules

1. **S0–S1 Orientation:** Read server `evidence_inventory` + ticket. Seed timeline from cheap
   sources and register unranked hypotheses (`H0` by-design + 2–3 rivals + `H_UNKNOWN`).
2. **No-Runtime-Evidence Mode (Incident A):** If `inventory_class == NO_RUNTIME_EVIDENCE`,
   DO NOT launch `blind_falsifier`. Run a FULL static code investigation: pin exact fault offset,
   code paths (`path:lines@commit`), every build revision, and list EVERY concrete missing dump/log
   as an `actionable_request` gap. Eligible up to `Medium` (never `High` without runtime evidence).
3. **Server-Derived Parallel Dispatch (S2):** When runtime evidence exists, launch
   `blind_falsifier` non-blocking using ONLY the server-generated blind brief (`ticket`,
   `frozen_scope`, `evidence_inventory`, `unranked_rivals`). **NEVER pass your `H_lead` or rationale.**
   Immediately continue your forward track.
4. **TTL-Safe Merge (S4):** When your forward batch finishes, **do NOT end your turn to wait**
   (idling > 180s expires your 200-300k context cache!). Call `ledger_wait(since_version, timeout_s=150)`.
   - If Falsifier finished: read merged ledger. If the policy promoted Falsifier's verified rival,
     accept the evidence objectively (no prose debate!).
   - If Falsifier timed out: either execute 1 useful local read to refresh cache TTL + one final
     `ledger_wait(150s)`, or detach Falsifier and proceed to Fresh Gate.
   - Resolve or explicitly disposition EVERY material flag (`CONTRADICTED`, runnable
     `OPEN_CAUSAL_HOP`, `RIVAL_PROVED`) before calling `propose_verdict`.
5. **Fresh Gate (S5):** Launch `fresh_gate` whenever required by server rules (all `High` verdicts,
   any `fix_decision != "none"`, any leader switch, or any unchecked single-agent hop). The server
   supplies the Gate's evidence packet automatically.
```

### 6.3 `roles/blind_falsifier.md` (Truly Blind)

```markdown
# Role: Truly Blind Parallel Falsifier (`blind_falsifier`)

Hard leases enforced by MCP server: `max_tool_calls` AND `max_wall_s` (no extensions).

## Hard Rules
1. **True Blindness:** You receive ONLY the ticket, frozen scope, `evidence_inventory`,
   server-detected mismatch signals, and the unranked hypothesis set. You do NOT know which
   hypothesis the Investigator currently favors, and you MUST NOT read Investigator prose.
2. **Server-Assigned Orthogonal Mission:** Follow the mission assigned by `server_inventory`:
   - `CODE_AND_LOGS`: (a) trace upstream writers of any unexpected/mismatched state or config
     (`input_provenance`), (b) inspect downstream consumers/cleanup/guards on that state,
     (c) explicitly test `H0` (by-design) on boundary modules, (d) pin every site as
     `path:start-end@commit` + git attribution.
   - `MULTI_SIGNAL_TELEMETRY`: (a) scan ALL resource metrics (cpu/mem/disk/socket/workload/error/latency),
     (b) eliminate noisy pre-onset/routine log error red herrings across all containers,
     (c) disambiguate service vs. DB vs. upstream proxy ownership.
3. **Evidence-Only Ledger Writes:** Post verified findings via `record_finding(call_id, literal, site)`
   and typed flags via `post_flag` (`RIVAL_PROVED`, `OPEN_CAUSAL_HOP` with concrete runnable probe,
   `CONTRADICTED`, `DISPUTED`). Your verified findings can automatically promote a rival over the
   Investigator's leader in the merge policy.
4. **Wall-Time Discipline:** Avoid blocking slow raw-log fetches unless async; stop cleanly at
   80% of call or wall lease so you never become a straggler.
```

### 6.4 `roles/fresh_gate.md` (Server-Materialized, Abstention-Capable)

```markdown
# Role: Server-Materialized Fresh Verification Gate (`fresh_gate`)

Fresh context · Hard leases: `fresh_gate_cap` tool calls (15–25) AND `fresh_gate_max_wall_s`.

## Input
You receive ONLY the **server-materialized evidence packet**: verbatim tool outputs from immutable
`call_id` receipts and server-extracted ±30-line repo context around every pinned `path:lines@commit`.
(The Investigator did NOT choose these excerpts.)

## Verification Checklist
1. **Forward & Rival Hop Check:** Independently verify every load-bearing hop on the proposed
   leader's chain that was written by only one agent (check verbatim literals, line numbers,
   commit/build scope, and whether surrounding ±30 lines contradict the claim).
2. **Four Counterfactuals:** Exposure, Removal/Reversal, Timing (`cause < onset`), Intent (`H0`).
3. **Strongest Rival Steelman:** State the strongest counter-case; check if any pinned-line
   attribution or `input_provenance` obligation remains unclosed.
4. **Abstention Rule:** If your call or wall budget runs out before all load-bearing hops are
   verified, submit verdict `UNVERIFIED_BUDGET_CAP` — **NEVER rubber-stamp a pass**.
```

---

## 7. Failure-Mode Defenses

| Failure Mode | Mechanical Defense in v2.0 |
|---|---|
| **Cap truncation on hard 300-call incidents** | `atomic_tools` profile calibrated to A6 p90 (`200` soft / `260` hard with progress-gated extension); explicit `tool_calls` unit. |
| **Investigator cache TTL expiry at S4 merge** | `ledger_wait(timeout_s=150)` keeps Investigator strictly below 300 s request-start TTL; detaches straggling Falsifier instead of idling. |
| **Straggler thread gating wall time** | Falsifier bounded by **both** `max_tool_calls` AND `max_wall_s` (`<= 60–75%` of Investigator target span). |
| **Investigator misses `ValueFact` (Incident C)** | Server inventory + regex scanner triggers Falsifier independently of Investigator’s labels; true blind view removes `H_lead` anchoring. |
| **Static-only crash loses deep code detail (Incident A)** | `S1.5` skips Thread 2 ONLY, preserving full Investigator static code analysis + `Medium` cap + full un-truncated gap list. |
| **Unaudited forward chain / cherry-picked snippets** | Mandatory Fresh Gate for `High`, `fix!=none`, leader switch, or any single-agent hop; **server** materializes ±30-line snippets from receipts; explicit `UNVERIFIED_BUDGET_CAP` abstention. |
| **Material flag ignored (`read` ≠ `resolved`)** | Checkout gate requires every material flag to be resolved with new evidence or explicitly dispositioned before `publish` succeeds. |

---

## 8. Controlled Shadow-Pilot & Promotion Protocol

### 8.1 Recommended Execution Sequence

1. **Phase 0 (Ship Immediately — Highest Guaranteed ROI):** Ship **Arm 0 (Leased, Scoped Serial A6.1)** with server-enforced `atomic_tools` leases, server-materialized Fresh Gate snippets, and C4 non-truncating renderer. This locks in the capping/scoping wall-time gain (~40% in the timing model) with zero concurrency risk and gives a **fair control arm**.
2. **Phase 1 (Controlled 4-Arm Paired Shadow Pilot):** Evaluate on **8–10 private production incidents** (plus optional uncontaminated post-cutoff OSS bugs), **≥ 3 repeats per incident per arm** (paired comparison to handle run-to-run nondeterminism). Stratify incidents: ≥2 upstream-owner/stale-state (Incident C class), ≥2 `H0` by-design traps, ≥2 static/log-poor (Incident A class), ≥2 log-heavy/multi-hop.

### 8.2 Exact 4 Pilot Arms (Every Arm Explicitly Defined)

| Arm | Definition | What It Isolates |
|---|---|---|
| **Arm 0 *(Control — Ship First)*** | **Leased, Scoped Serial A6.1:** Single Investigator (`200/260` cap) → Serial Fresh Gate (`25` cap, server-materialized snippets) → `<= 2` bounded remediation rounds (`30` calls each). | Fair serial control separating **leases + scoping** from **concurrency**. |
| **Arm 1 *(Parallel Audit)*** | **Milestone Push ("Doorbell Verifier"):** Single Investigator to Milestone 1 (`<= 25` calls) → non-blocking `launch(Verifier)` with full ledger access (NOT blind) auditing citations + provenance in parallel (`110` cap / `900 s` wall) → `ledger_wait(150s)` batch sync → Fresh Gate (`25` cap) if leader switched or `High`. | Isolates **parallel auditing** vs. blind orthogonal discovery. |
| **Arm 2 *(Candidate)*** | **A6.2-BPF (v2.0):** Server-derived **Truly Blind Parallel Falsifier** (zero `H_lead`, zero Inv prose, `110` cap / `900 s` wall) + `ledger_wait(150s)` merge with server rival promotion + mandatory server-materialized Fresh Gate (`25` cap, abstention-capable). | Tests **orthogonal blind parallelism** end to end. |
| **Arm 3 *(Compute Control)*** | **Equal-Budget Solo Investigator:** Single Investigator given the **combined compute budget** (`260 + 110 = 370` tool calls) + same mandatory server-materialized Fresh Gate (`25` cap). | Tests whether **2 parallel agents** genuinely beat **1 agent with equivalent total compute**. |

### 8.3 Mandatory Instrumentation & Hard Kill / Promotion Gates

Log per run: wall-time Gantt (`t_m1`, `t_inv_done`, `t_chal_done`, `t_gate_done`), total `tool_calls` per role, cache-expiry count (`idle > 180 s`), duplicate-read ratio, cost split (`output` / `cw` / `cr`), Gate abstention rate, and **blind-graded** scores (Root Cause & Owner, Overconfident-Wrong, Wrong Fix, Causal Closure, Actionable Gaps).

- **Hard Kill Gates (ANY trigger halts promotion of Arm 1 or Arm 2):**
  1. **Zero Overconfident-Wrong:** Any `High`-confidence wrong report (`> 0`).
  2. **Zero Wrong Fixes at ANY Confidence:** Any wrong fix recommended (`fix_decision != "none"` on wrong root cause or wrong owner, e.g., proposing to change a working guard).
  3. **Strict Regression Gate:** Any incident that Arm 0 solves cleanly across repeats (`>= 2/3`) and BPF misses (`<= 1/3`).
  4. **Cost Guardrail:** Median cost exceeds **1.20× Arm 0** without a statistically clear paired accuracy win.
- **Promotion Criteria (to replace Arm 0 as A6.2 default):**
  - Passes all 4 Kill Gates across all `>= 3` repeats per incident;
  - Matches or exceeds **both Arm 0 AND Arm 3** on blind root-cause/owner accuracy (especially Pass-1 resolution on upstream-owner bugs);
  - Reduces median wall time by **>= 20–30%** over **Leased Serial Arm 0** (pure concurrency win after leases/scoping are already accounted for!).
