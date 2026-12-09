# RCA A6.1 Hybrid — Unified Master Specification

**Date:** 2026-12-09  
**Baseline:** `lakshminarayanannn/rda` (`rca_a6_hybrid/`) + first shadow-mode field runs (3 real incidents, 44 sessions)  
**Priority Order:** **1. Correctness & Epistemic Safety** (zero wrong fixes at any confidence; zero overconfident-wrong at High) > **2. Cost** (`< 50%` of baseline, target `$15–$23`) > **3. Wall Time** (`< 65 min` on atomic tools; `< 25 min` stretch is a separate call-reduction / power-tools track)  
**Architectural Philosophy:** **Instruction-first algorithm** (swappable in Markdown tomorrow) backed by **4 tiny, algorithm-agnostic server guardrails** (zero A6 lock-in in production server code).

---

## 1. Executive Summary: From A6 Shadow Mode to A6.1

Running A6 (`1 Investigator + 1 fresh Adversarial Verifier`) side-by-side in shadow mode against the existing 10–14 agent pipeline across three real incidents (`44` total sessions, identical frontier model at `xhigh`, identical atomic tools, started within `1 s`) proved two critical facts:

1. **The two-agent economic thesis holds in production:** A6 was **3.3–4.9x cheaper** (`$42.0` vs `$155.7` total) and **2.7–3.9x faster** (`116 min` vs `387 min`), used **2.5–2.9x fewer tool calls** (`960` vs `2,636`), produced **0 overconfident-wrong High outputs**, and maintained coherent context across `285–340` tool calls.
2. **A6 lost on quality (`0` wins, `1` tie, `2` losses) due to 4 behavioral failure modes (F1–F4) and 2 engine bugs** in `a6_engine.py` that synthetic simulation masked—most critically, A6's blanket `"zero rework loops on dispute"` rule prevented verification-driven discovery on Incident C, where the Investigator adopted an unverified Verifier rival and recommended editing a guard that works as designed.

**Core A6.1 Shift:** Keep the exact 2-agent topology, but split **interpretation disputes** (`0` rework loops) from **open causal hops** (up to `2` bounded evidence-driven remediation rounds with fresh re-verification), add **conditional `input_provenance`**, enforce **leader-bound `attribution` at Medium too**, add **open-world `H_UNKNOWN`**, and enforce a **deterministic renderer + `fix_decision` gate**.

---

## 2. Shadow-Mode Empirical Summary (3 Real Incidents)

Full field report: [`docs/A6_SHADOW_RESULTS.md`](./docs/A6_SHADOW_RESULTS.md).

| Incident | Arm | Agents | Tool Calls | Wall Time | Cost | Quality Outcome |
|---|---|---:|---:|---:|---:|---|
| **A** (Desktop UI crash, no dump) | **A6** | 2 | 285 | **31 min** | **`$10.20`** | Baseline slightly better (A6 dropped verified fault offset, showed `5 of 22` gaps, left a revision unpinned) |
| **A** | Baseline | 10 | 813 | 121 min | `$49.70` | Pinned revisions, exact fault offset, all 16 evidence requests |
| **B** (Empty live monitoring view) | **A6** | 2 | 335 | **45 min** | **`$17.10`** | Tie on root cause & Medium confidence; A6 missed exposing commit |
| **B** | Baseline | 14 | 980 | 150 min | `$57.20` | Same root cause + named exposing change on first pass |
| **C** (Guard rejects stale param) | **A6** | 2 | 340 | **40 min** | **`$14.70`** | Baseline clearly better; A6 adopted unverified rival & proposed changing a working guard |
| **C** | Baseline | 10 | 843 | 116 min | `$48.80` | Found upstream shared-state writer via 2 Validator remediation rounds |
| **Total** | **A6** | **6** | **960** | **116 min** | **`$42.00`** | **3.3–4.9x cheaper, 2.7–3.9x faster, 0 OVW-High; 0 wins, 1 tie, 2 losses** |
| **Total** | Baseline | 34 | 2,636 | 387 min | `$155.70` | 2 wins, 1 tie, 0 losses |

> **Proven 63–68% Cache-Spend Lower Bound:** From the measured `6.27 ms/tok` generation-time law, maximum possible output-token cost on Incidents A / B / C is `$3.80` / `$5.51` / `$4.90` out of `$10.20` / `$17.10` / `$14.70`. Therefore **at least 63–68% of A6's shadow spend is prompt cache (read + write)** — confirming `$C^*$` context resets did not run during the `285–340` call sessions.

---

## 3. Root-Cause Audit: Four Field Failures + Two Engine Bugs + Four Hardening Fixes

| ID | Defect | Exact Location | Mechanical Root Cause & A6.1 Fix |
|---|---|---|---|
| **F1** | Verifier overturned finding, yet `0` remediation occurred | `roles/verifier.md`, `roles/investigator.md`, `config/active.yaml` | Conflated interpretation disputes with open causal hops; Verifier self-selected one global string so `4` contradicted steps on C were filed as a dispute. **Fix (C1):** Per-hop verdicts; server computes overall verdict; `OPEN_CAUSAL_HOP` valid only with a runnable separating/obligation probe; `<= 2` rounds of `<= 20` calls. |
| **Bug 1** | Switched leader inherited prior verification verdict | `a6_engine.py` (`Ledger.verifier_verdict`) | One unbound global string allowed Incident C's switched rival `H1` to publish at Medium with zero verification. **Fix (C5+C6):** Bind verification to `(leader_id, chain_hash)`; any leader switch forces `STALE_LEADER` -> `Low` + `fix_decision: "none"` until full fresh re-verification. |
| **F2** | No obligation to trace unexpected/stale input provenance | `a6_engine.py:25` (`OBLIGATIONS`) | Guard rejection at Component A passed `code_site` + `intent` without tracing upstream writers at Component B. **Fix (C2):** Conditional, data-triggered `input_provenance` per mismatched `ValueFact` key (dynamic `log -> code` or `code -> log` order) + zero-cost regex mismatch extractor. |
| **F3 + Bug 2** | `attribution` skipped at Medium or satisfied by wrong file | `a6_engine.py:427–451, 516–523, 561` | Any finding tagged `satisfies=("attribution",)` closed attribution globally—even for an unrelated older file (Incident B)—and missing attribution carried zero penalty once confidence was already Medium. **Fix (C3):** Bind obligations strictly to the leader's pinned `path:lines@commit`; auto-derive history probe and block `voi_stop` at Medium too when build window is known. |
| **F4** | Renderer dropped verified fault offset & cut actionable gaps | `a6_engine.py:702–718` & production renderer | `Evidence Chain` printed only findings matching the leader's prediction (dropping `unsure` coordinates like fault offset), and length caps cut `22` gaps to `5`. **Fix (C4):** Non-truncatable `Key facts` block, full ranked actionable gaps on `Low`/`Medium`, and server-computed `fix_decision`. |
| **Closed-World Bug** | Refuting `H0` dumps Bayes mass onto wrong proximate owner | `a6_engine.py:170–200`, `run_benchmark.py` | Without an open-world catch-all, refuting `H0` forces normalization onto `H1` (proximate guard) with zero proof. **Fix (C7):** Explicit `H_UNKNOWN` (`prior=0.10`, `pred="unsure"`) + `register_unverified_candidate()` for Verifier-nominated upstream hops. |
| **A6.1 Engine Hardening** | 4 subtle state-transition bugs caught during audit of `a6_1_engine.py` | `mcp_server/policies/a6_1_engine.py` | **All 4 fixed & regression-tested (`test_a6_1.py`, 23/23 passing):** (1) Round-2 leader flips always allowed closing `full_reverify`; (2) `CONTRADICTED` retraction runs `REPAIR_FACTUAL` instead of jumping to `STALE_LEADER`; (3) multiple `ValueFact` mismatches tracked per key (`input_provenance:<key>`); (4) `compute_confidence61()` explicitly enforces `stop_status == "stop"` for `High`. |

---

## 4. Architecture Flow (A6.1)

```mermaid
flowchart TD
    S0["S0-S1: Single Investigator (Instructions)\nOrient, Seed Timeline, H0 (By-Design) + Rivals + H_UNKNOWN"]
    S2["S2: Interleaved Code & Log Search\nC2: Data-triggered input_provenance (log<->code)\nC3: Pinned-site attribution at every band"]
    S3["S3: Pre-Verify Gate\nObligations met or marked unavailable\nRecord Key Facts + Typed Gaps"]
    S4["S4: Fresh Adversarial Verifier (Ledger-Only)\nPer-hop verdicts: SUPPORTED | CONTRADICTED | OPEN | DISPUTED | UNVERIFIABLE\nStep 1: Config/state value mismatch check + 4 counterfactuals + Rival Steelman"]
    DEC{"Server-Computed Verdict\n(From Per-Hop Checks)"}
    V_OK["VERIFIED\n(Leader + Chain Hash Match)"]
    V_DISP["INTERPRETATION_DISPUTE / UNVERIFIABLE\n0 rework loops; downgrade weak; cap Medium"]
    V_REM["FACTUAL_ERROR (<=1 rd, <=6 calls) or OPEN_CAUSAL_HOP (<=2 rds, <=20 calls)\nRequires runnable separating/obligation probe\nMust produce materially new evidence"]
    REVER{"Leader Changed?"}
    DELTA["Fresh Delta Re-Verify\n(New/Changed Hops Only)"]
    FULL["Fresh Full Re-Verify\n(Always Permitted After Round 2)"]
    PUB["S5: Deterministic Publish (C4)\nKey Facts (Never Truncated) + All Actionable Gaps\nfix_decision = none if Unverified, Low, H_UNKNOWN, or Provenance Open"]

    S0 --> S2 --> S3 --> S4 --> DEC
    DEC -->|"All load-bearing SUPPORTED"| V_OK --> PUB
    DEC -->|"Pure dispute / no runnable probe / missing data"| V_DISP --> PUB
    DEC -->|"Chain CONTRADICTED (literal) or OPEN (probe)"| V_REM --> REVER
    REVER -->|"Same leader, hops added"| DELTA --> DEC
    REVER -->|"Leader switched (STALE_LEADER)"| FULL --> DEC
```

---

## 5. Production Split: Instruction-First Algorithm vs. 4 Algorithm-Agnostic Server Primitives

**Why not hardcode A6.1 math into your production MCP server?** Because tomorrow you may test a completely different RCA algorithm (Tree Search, Two-Track, Hypothesis-Free Causal Tracing). Keep the **algorithm in Markdown** (`roles/investigator.md`, `roles/verifier.md`) and put **only 4 tiny, algorithm-agnostic primitives** in your production MCP server:

| Layer | What Lives Here | Lock-In to A6? |
|---|---|---|
| **Instructions (Markdown — User Space)** | Interleaved code/log search, timeline anchoring, `H0` by-design + `H_UNKNOWN`, conditional `input_provenance` (`log <-> code`), Medium `attribution`, 4 counterfactuals, `OPEN_CAUSAL_HOP` vs `INTERPRETATION_DISPUTE`, and the Unverified-Rival Ban. **Swap algorithms in 1 file tomorrow.** | None |
| **1. Renderer (Server Code — C4)** | Always print `Key facts` (`fault_offset`, pinned `file:line@commit`, revisions, build window); never truncate `actionable_request` gaps on `Low`/`Medium` (group by owner/artifact); emit `fix_decision`. | **Zero** |
| **2. Generic Call Lease (Server Code)** | Generic `lease(max_calls)` returning `[budget: X/Y]` and `BUDGET_EXHAUSTED` at `0`. Explicitly separate **`max_llm_turns`** from **`max_tool_calls`** so atomic-tool shadow runs (`285–340` tool calls) aren't killed by turn-sized caps. | **Zero** |
| **3. Publish Safety Gate (Server Code)** | 3 generic booleans before allowing `High` confidence or `fix_decision="firm"`: `(a) verified_conclusion_id == published_conclusion_id`, `(b) cited call_ids exist & predate replay_cutoff`, `(c) no fatal open evidence/provenance blocker`. | **Zero** |
| **4. Fast I/O & `$C^*$` Reset (Later Phase)** | Async raw-log binary-search seek, `symbol_bundle`, `sandbox_exec`, and `$C^*$` context resets (targeting the `63–68%` cache spend and `< 25 min` stretch goal). | **Zero** |

*(Keep `mcp_server/policies/a6_1_engine.py` in `rda/` strictly as the executable specification, regression harness, and offline simulator.)*

---

## 6. Simulator Calibration (C8) & Expected A6.1 Operating Envelope

### Why Real Runs Were 6–10x Costlier and 3–5x Slower Than Simulated
1. **Probe turn-count gap:** `simulation/run_benchmark.py` assumed `1–4` calls/probe (`~17` Investigator + `5` hardcoded Verifier turns = `~22` turns), whereas shadow-mode A6 ran on atomic tools (`285–340` tool calls; Verifier alone checked `22–35` findings for `$3.0–$3.8` vs `$0.28` simulated).
2. **Cache dominance (`>= 63–68%` of spend):** Un-reset single sessions over `285–340` calls paid quadratic cache-read growth.

### Two-Stage LOBO Refit Plan
- **Stage A — Immediate Physics Refit (from the 44 existing transcripts):** Refit (1) peak context, `growth_tokens_per_call`, `cache_rewrites`, `$C^*$` reset count; (2) `calls_per_probe` by tool family + `tool_calls_per_llm_turn` (split `atomic_tools` vs `power_tools`); (3) Verifier turns, findings checked, and trigger rate on correct vs wrong leaders; (4) per-role `mean_out_tokens` and `tool_wait_s` (p50/p90).
- **Stage B — Deferred Quality LOBO Refit (after `>= 10–15` unseen blind-graded incidents):** Never fit quality parameters on `N = 3`. Add the genuinely **open-world `upstream_owner` archetype** (`H_upstream_writer` absent from initial hypotheses, discoverable only via `ValueFact` provenance or Verifier `OPEN_CAUSAL_HOP`).

### Expected A6.1 Cost & Time (Atomic Tools, Pre-Power-Tools)

| Scenario | Mean Cost (vs `$51.90` Baseline) | Mean Time (vs `129 min` Baseline) |
|---|---:|---:|
| A6 measured (3 incidents) | `$14.00` (`0.27x`) | `38.7 min` (`0.30x`) |
| **A6.1 expected** (mechanical `OPEN` gate, `~0.5–1.0` rounds avg) | **`$17–$20`** (`0.33–0.39x`) | **`48–55 min`** (`0.37–0.43x`) |
| **A6.1 worst case** (`2` full rounds on every run) | **`~$23.00`** (`0.44x`) | **`~64 min`** (`0.50x`) |

---

## 7. Phased Rollout & Blind Validation Protocol

1. **Step 1 (Fast Signal — Instructions + Renderer Only):** Deploy updated `roles/investigator.md`, `roles/verifier.md`, and production renderer fix (**C4**). Smoke-test on Incidents A, B, and C (dev set only: confirms C reaches the writer with no guard fix, B names the exposing change, A preserves exact fault offset + all actionable gaps).
2. **Step 2 (Generic Server Safety Guards):** Add the 3 tiny generic MCP guards (call lease, version-bound publish gate + `fix_decision`, immutable `call_id`/cutoff check) before trusting fix proposals.
3. **Step 3 (Unseen Blind Pilot — Validation Set):** Run **10–15 unseen shadow incidents** (`2` repeats each), **blind dual-human graded** (`Cohen's kappa >= 0.70`).
   - **Hard promotion gates:** (a) **0 wrong fixes proposed at any confidence band** (critical when `High` is rarely issued), (b) **0 overconfident-wrong at `High`**, (c) quality `>=` Baseline at `< 50%` Baseline cost (`< $25.95`).
   - **Gap telemetry:** Track which `actionable_request` items engineers actually fulfill in follow-ups.
4. **Step 4 (Separate Cost & `< 25 min` Speed Phase):** Audit peak context and reset counts in the 44 transcripts; test `$C^*$` resets, load-bearing-only Verifier scoping, `symbol_bundle`, `sandbox_exec`, and async raw-log seek one isolated step at a time.

---

## 8. Grounded Literature Basis (Corrected)

- **Huang et al. (ICLR 2024)**, *Large Language Models Cannot Self-Correct Reasoning Yet* (`arXiv:2310.01798`) — Intrinsic self-correction without external feedback fails.
- **Kamoi et al. (TACL 2024)**, *When Can LLMs Actually Correct Their Own Mistakes?* (`aclanthology.org/2024.tacl-1.78`) — Self-correction succeeds when backed by reliable external feedback (supports evidence-gated `OPEN_CAUSAL_HOP`).
- **Gou et al. (ICLR 2024)**, *CRITIC* (`arXiv:2305.11738`) — Tool-verified critiquing improves outputs.
- **Cemri et al. (2025)**, *Why Do Multi-Agent LLM Systems Fail? (MAST)* (`arXiv:2503.13657`) — Multi-agent taxonomy covering premature termination and incomplete verification; does *not* prohibit bounded missing-evidence remediation.
- **Yin et al. (Oct 2026)**, *VerifierBench* (`arXiv:2610.28679`) — Evaluates executable verifier generation and shared-assumption self-testing; does *not* establish a ban on missing-evidence remediation loops.
