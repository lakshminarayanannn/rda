# RCA A6 / A6.1 Hybrid — Production Root-Cause Analysis Harness & Field Evolution

`rca_a6_hybrid/` is a complete, runnable, **zero-external-dependency Python 3** architecture, reference policy engine, and engineering research package for automated Root-Cause Analysis (RCA) on a fixed frontier reasoning model (`xhigh`).

> **Design Priority:** **1. Correctness & Epistemic Safety** (zero wrong fixes at any confidence; zero overconfident-wrong at High) > **2. Cost** (`< 50%` of multi-agent baseline) > **3. Wall Time** (`< 65 min` on atomic tools; `< 25 min` stretch via power tools / async raw-log seek).

---

## Start Here: What's New in A6.1 (Dec 9, 2026 Shadow-Mode Upgrade)

We tested **A6** (`1 Investigator + 1 fresh Adversarial Verifier`) in live shadow mode side-by-side against our existing 10–14 agent baseline across **3 real incidents (`44` sessions, same model, same atomic tools)**:

| Metric | Multi-Agent Baseline (10–14 agents) | A6 Shadow Measured (2 agents) | **A6.1 Target (2 agents, Instruction-First + 4 Generic Guards)** |
|---|---:|---:|---:|
| **Total Cost (3 incidents)** | `$155.70` (avg `$51.90`) | **`$42.00`** (avg `$14.00`, **3.3–4.9x cheaper**) | **`$17–$20`** avg (`~$23` worst case, still `< 50%` baseline) |
| **Total Wall Time (3 incidents)** | `387 min` (avg `129 min`) | **`116 min`** (avg `38.7 min`, **2.7–3.9x faster**) | **`48–55 min`** avg (`~64 min` worst case) |
| **Tool Calls (3 incidents)** | `2,636` | **`960`** (**2.5–2.9x fewer**) | Bounded remediation (`<= 2` rounds x `<= 20` calls) |
| **Quality & Safety** | 2 wins, 1 tie | 0 wins, 1 tie, 2 losses (F1–F4 exposed; 0 OVW-High) | Closes **F1–F4**, **2 engine bugs**, and **4 hardened edge cases** (`37/37` tests passing) |

### Read in This Order
1. **[`A6_1_MASTER_SPEC.md`](./A6_1_MASTER_SPEC.md)** — **The unified, conflict-free A6.1 blueprint** (current production target).
2. **[`A6_2_BLIND_PARALLEL_FALSIFIER_SPEC.md`](./A6_2_BLIND_PARALLEL_FALSIFIER_SPEC.md)** — **Peer-review hardened A6.2-BPF v2.0 shadow-pilot specification** (Phase 0 ships Leased Serial Arm 0 first; Phase 1 paired ≥3-repeat 4-arm pilot).
3. **[`docs/A6_SHADOW_RESULTS.md`](./docs/A6_SHADOW_RESULTS.md)** — Raw empirical field report from the 3 shadow-mode incidents (44 sessions) and the 4 failure modes (F1–F4).
4. **[`FINAL_REPORT.md`](./FINAL_REPORT.md)** — Original A6 mathematical foundations, prompt-cache proofs, binary-search raw-log seek engine, and $N = 1{,}000$ CRN benchmark.
5. **[`visuals/rca-step-by-step.html`](./visuals/rca-step-by-step.html)** — Interactive visual walkthrough of the architecture and raw-log seek.

### What Changed in A6.1 (C1–C8)
- **C1 (`OPEN_CAUSAL_HOP` vs `INTERPRETATION_DISPUTE`):** Verifier returns per-hop verdicts (`SUPPORTED | CONTRADICTED | OPEN | DISPUTED | UNVERIFIABLE`); server computes overall verdict. `OPEN` requires a runnable separating/obligation probe and unlocks up to `2` bounded remediation rounds (`<= 20` calls each) with fresh re-verification (including closing `full_reverify` after Round 2). Pure disputes keep **0 rework loops**.
- **C2 (Conditional `input_provenance`):** Data-triggered per mismatched `ValueFact` key (dynamic cheapest-first `log -> code` or `code -> log` order) + zero-cost regex extractor for config-mismatch rejection literals.
- **C3 (Leader-Bound `attribution` at Every Band):** Obligations bind strictly to the leader's pinned `path:lines@commit`, closing `attribution` at Medium too when the build window is known.
- **C4 (Renderer Anchors, Full Actionable Gaps & `fix_decision` Gate):** Always prints `Key facts` (`fault_offset`, pinned sites, revisions, build window), never truncates `actionable_request` gaps on Low/Medium, and sets `fix_decision = "none"` whenever the leader is unverified, Low, `H_UNKNOWN`, or provenance is open.
- **C5 + C6 + C7 (Unverified-Rival Ban, Version-Bound Verification & Open-World `H_UNKNOWN`):** Verification binds to `(leader_id, chain_hash)`; switching leaders yields `STALE_LEADER` (`Low`, `fix_decision = "none"`) until re-verified. `H_UNKNOWN` prevents refuting `H0` from artificially dumping Bayes mass onto an unverified local guard.
- **Instruction-First Philosophy:** Keep diagnostic strategy in `roles/investigator.md` & `roles/verifier.md` (so you can swap algorithms in 1 file tomorrow); keep production MCP server changes limited to **4 generic, algorithm-agnostic primitives** (renderer, call lease, publish safety gate, fast I/O).

---

## Quickstart Commands

All code uses **Python 3 standard library only** (zero `pip install`). Run from the repository root:

```bash
# 1. Run ALL 37 unit tests (14 A6 core/seek/guardrail tests + 23 A6.1 regression & hardening tests)
python3 -m unittest discover -s rca_a6_hybrid/mcp_server/tests -v

# 2. Replay Incident C end-to-end under A6 vs A6.1 (shows C1 + C2 + leader-bound verification live)
python3 rca_a6_hybrid/simulation/incident_c_replay.py

# 3. Run the CI harness linter (validates doc sizes, {{config.*}} placeholders, schema & safety invariants)
python3 rca_a6_hybrid/ci/lint_harness.py

# 4. Run the Common Random Numbers (CRN) Monte Carlo benchmark (A1–A7 across 7 stress regimes)
python3 rca_a6_hybrid/simulation/run_benchmark.py --bugs 1000 --seed 2026

# 5. Open the interactive step-by-step visual guide
open rca_a6_hybrid/visuals/rca-step-by-step.html
```

---

## Complete Directory Tree

```text
rca_a6_hybrid/
├── README.md                                  # Overview, A6 -> A6.1 shadow results, quickstart (this file)
├── A6_1_MASTER_SPEC.md                        # Unified, conflict-free A6.1 architecture & rollout specification
├── FINAL_REPORT.md                            # Original A6 mathematical foundations, raw-log seek & CRN benchmark
├── AGENTS.md                                  # Agent entry point & hard-enforced MCP invariants
├── docs/
│   └── A6_SHADOW_RESULTS.md                   # Field report from 3 real shadow-mode incidents (44 sessions)
├── config/
│   ├── active.yaml                            # Single source of truth for all numeric thresholds ({{section.key}})
│   ├── capabilities.yaml                      # Tool costs, latencies, batch/async flags, obligations, skill routing
│   ├── experts.yaml                           # Immutable Investigator & fresh-context Verifier agent definitions
│   └── profiles.yaml                          # Execution profiles (default A6, high_stakes, followup, beam2_experimental)
├── core/
│   └── kernel.md                              # Universal rules: evidence classes, cluster IDs, cutoff, async I/O, C* reset
├── roles/
│   ├── investigator.md                        # A6.1 Investigator instructions (C1-C7 ready for instruction-first deploy)
│   └── verifier.md                            # A6.1 Adversarial Verifier instructions (per-hop verdicts + OPEN probes)
├── schema/
│   └── ledger.schema.json                     # Strict JSON Schema (H_UNKNOWN, value_facts, anchors, verification, fix_decision)
├── report/
│   └── template.md                            # Deterministic report template (Key Facts + un-truncated actionable gaps)
├── skills/
│   ├── _index.yaml                            # Tier-1 skill routing index (max 3 active skills)
│   └── techniques/                            # Focused debugging skills (attribution, by-design-intent, compare-healthy-run, etc.)
├── mcp_server/
│   ├── policies/
│   │   ├── a6_engine.py                       # Core A6 cluster-capped scoring, 2-step DAG EIG, S1b multi-cause
│   │   └── a6_1_engine.py                     # Hardened A6.1 extension (leader-bound verif/obligations, provenance, H_UNKNOWN, fix gate)
│   ├── tools/
│   │   ├── async_log_seek.py                  # MCP Tasks async API, binary-search Range seek, NVMe cache + single-flight
│   │   ├── power_tools.py                     # symbol_bundle, trace_to_code, batch_calls, compare_window, sandbox_client
│   │   └── guardrails.py                      # Progress-gated stagnation guard, C* reset calculator, out-of-band watchdog
│   └── tests/
│       ├── test_a6_mcp.py                     # 14 A6 core, binary seek, cache & guardrail tests
│       └── test_a6_1.py                       # 23 A6.1 regression & hardening tests (F1-F4 + 6 audited edge-case fixes)
├── simulation/
│   ├── incident_c_replay.py                   # Executable Incident C replay comparing A6 vs A6.1 (Scenarios A, B, C)
│   └── run_benchmark.py                       # Reproducible N=1,000 CRN simulator (A1–A7 x 7 stress regimes + bootstrap CIs)
├── ci/
│   └── lint_harness.py                        # Static CI validator (doc size caps, placeholders, TTL & round-limit invariants)
└── visuals/
    └── rca-step-by-step.html                  # Self-contained interactive HTML guide to A6 & async raw-log seek
```
