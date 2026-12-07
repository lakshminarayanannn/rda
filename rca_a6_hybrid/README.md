# RCA A6 Hybrid — Production Root-Cause Analysis Harness & Research Report

`rca_a6_hybrid/` is a complete, runnable, **zero-external-dependency Python 3** implementation and engineering research package for automated Root-Cause Analysis (RCA). It synthesizes the strongest architectural ideas from `rca_harness_starter_claude/`, `gpt/`, and `neon/` in this repository while fixing their specific operational bugs and introducing three mathematically validated upgrades:

1. **Pure A6 Reasoning Algorithm (`Generator → Prerequisite-Aware Cluster-Debiased Discriminator → Counterfactual Validator Gate`)** — replaces i.i.d. Bayes double-counting, 1-step greedy EIG myopia, and single-fault rigidity with cluster-capped geometric attenuation ($\gamma^{n_c}$, $\gamma = 0.25$), 2-step prerequisite-DAG lookahead, residual-triggered multi-cause expansion ($H_i \wedge H_j$), and a fresh-context Adversarial Counterfactual Validator.
2. **Non-Blocking MCP Raw-Log Seek Engine** — eliminates the `517 s` blocking raw-log bottleneck and 5-minute (`300 s`) prompt-cache expiry cliff using MCP Tasks (`fetch_start` `< 2 s`, `fetch_wait <= 180 s`), $O(\log N)$ byte-offset binary-search timestamp seek (**595× less data**, `10,240 MB → 17.2 MB`), and a local NVMe chunk cache with single-flight deduplication (**`0.5 s`, `0 MB`** on repeat reads).
3. **Quality-Preserving Progress-Gated Continuation** — rejects tight hard call budgets that truncate deep bugs, replacing them with stagnation detection, a high p99 runaway circuit-breaker (`250` calls), scoped secondary caps (Validator `<= 10`, single 1-hop factual patch `<= 5–6`), an out-of-band watchdog, and clean session resets at the exact prompt-cache threshold $C^* = R + \frac{25R + 100H}{K}$.

> **Design Priority:** **1. Quality & Epistemic Truth** (near-zero overconfident-wrong) $\succ$ **2. Cost** $\succ$ **3. Wall Time** (stretch target `< 25 min`).

---

## Headline Verified Results

| Dimension | Baseline / Prior Starter | **RCA A6 Hybrid** | Delta |
|---|---:|---:|---|
| **Accuracy (Nominal S0, $N = 1{,}000$ CRN)** | `47.6%` (A1) / `70.6%` (A3 i.i.d.) | **`89.2%`** | `+41.6 pp` vs A1, `+18.6 pp` vs A3 |
| **Overconfident-Wrong Rate (OVW)** | `46.7%` (A1) / `4.1%` (A3) / `4.2%` (A5) | **`1.0%`** | `4.1×` lower than A3/A5, `46.7×` lower than A1 |
| **Asymmetric-Risk Utility ($+1$ / $-5$ OVW)** | `-1.925` (A1) / `+0.165` (A3) / `+0.572` (A5) | **`+0.712`** | `+0.547 [+0.469, +0.629]` vs A3; `+0.141 [+0.091, +0.193]` vs A5 |
| **Correlated Mirage Accuracy** | `19.1%` (A3 i.i.d.) | **`82.4%`** | **`+63.3 pp`** via $\gamma^{n_c}$ cluster attenuation |
| **Cost & Time vs A7 (Beam-2 ToH)** | `$2.27` / `12.5 min` (Util `+0.700`) | **`$1.68` / `9.4 min`** (Util **`+0.712`**) | **`-26%` cost**, **`-25%` wall time**, strictly Pareto-dominant |
| **Raw-Log Fetch (10 GB, 5-min window + 3 turns)** | `577.5 s` total (`517.0 s` blocked, cache expired) | **`60.5 s` cold** (`0 s` blocked) / **`0.5 s` warm NVMe** | **`9.5×` faster cold**, **`595×` less network data**, **`$0` cache penalty** |

For full mathematical proofs, literature citations, stress-regime results, cache derivations, and the rollout/evaluation protocol, see **[`FINAL_REPORT.md`](./FINAL_REPORT.md)**. For an interactive walkthrough of how A6 and async binary-search seek work step by step, open **[`visuals/rca-step-by-step.html`](./visuals/rca-step-by-step.html)**.

---

## Quickstart Commands

All code uses **Python 3 standard library only** (no `pip install`, no external packages required). Run from the repository root:

```bash
# 1. Run all MCP server, A6 policy engine, async binary-search seek, and guardrail unit tests
python3 -m unittest discover -s rca_a6_hybrid/mcp_server/tests -v

# 2. Run the Common Random Numbers (CRN) Monte Carlo benchmark (A1–A7 across 7 stress regimes)
python3 rca_a6_hybrid/simulation/run_benchmark.py --bugs 1000 --seed 2026

# 3. Run the CI harness linter (validates config placeholders, tool profiles, schema, and limits)
python3 rca_a6_hybrid/ci/lint_harness.py

# 4. Open the interactive visual step-by-step architecture & raw-log walkthrough
open rca_a6_hybrid/visuals/rca-step-by-step.html
```

---

## Complete Directory Tree

```text
rca_a6_hybrid/
├── README.md                                  # Overview, quickstart, head-to-head comparison (this file)
├── FINAL_REPORT.md                            # Complete 8-section research report, proofs, MCP spec & rollout plan
├── AGENTS.md                                  # Agent entry point & hard-enforced MCP invariants
├── config/
│   ├── active.yaml                            # Single source of truth for all numeric thresholds ({{section.key}})
│   ├── capabilities.yaml                      # Tool costs, latencies, batch/async flags, obligations, skill routing
│   ├── experts.yaml                           # Immutable Investigator & fresh-context Verifier agent definitions
│   └── profiles.yaml                          # Execution profiles (default A6, high_stakes, followup, beam2_experimental)
├── core/
│   └── kernel.md                              # Universal rules: evidence classes, cluster IDs, cutoff, async I/O, C* reset
├── roles/
│   ├── investigator.md                        # Pure A6 state machine (S0 → S1 → S2 → S1b → S3 → S4 → S5)
│   └── verifier.md                            # Fresh-context Adversarial Counterfactual Validator (ledger-only input)
├── schema/
│   └── ledger.schema.json                     # Strict JSON Schema for hypotheses, clusters, probes, findings & checks
├── report/
│   └── template.md                            # Deterministic report template rendered from verified ledger state
├── skills/
│   ├── _index.yaml                            # Tier-1 skill routing index (max 3 active skills)
│   └── techniques/
│       ├── attribution/SKILL.md               # Commit/PR/deployment attribution & replay-cutoff hygiene
│       ├── by-design-intent/SKILL.md          # Distinguishing intentional behavior (H0) from true defects
│       ├── compare-healthy-run/SKILL.md       # Counterfactual exposure & removal checks against healthy baselines
│       ├── map-log-to-code/SKILL.md           # Deterministic trace-to-source mapping at pinned commit
│       └── timeline-refine/SKILL.md           # Bounded incident_observed onset narrowing & async range seek
├── mcp_server/
│   ├── policies/
│   │   └── a6_engine.py                       # Cluster-capped scoring, 2-step DAG EIG/cost, S1b multi-cause, stop gate
│   ├── tools/
│   │   ├── async_log_seek.py                  # MCP Tasks async API, binary-search Range seek, NVMe cache + single-flight
│   │   ├── power_tools.py                     # symbol_bundle, trace_to_code, batch_calls, compare_window, sandbox_client
│   │   └── guardrails.py                      # Progress-gated stagnation guard, C* reset calculator, out-of-band watchdog
│   └── tests/
│       └── test_a6_mcp.py                     # Unit & integration tests for A6 math, binary seek, cache & guardrails
├── simulation/
│   └── run_benchmark.py                       # Reproducible N=1,000 CRN simulator (A1–A7 × 7 stress regimes + bootstrap CIs)
├── ci/
│   └── lint_harness.py                        # Static CI validator preventing config/prose drift & TTL contradictions
└── visuals/
    └── rca-step-by-step.html                  # Self-contained interactive HTML guide to A6 & async raw-log seek
```

---

## Head-to-Head Evaluation: Prior Proposals vs. `rca_a6_hybrid/`

The table below audits the three prior design tracks in this repository (`rca_harness_starter_claude/`, `gpt/`, and `neon/`) against `rca_a6_hybrid/`, documenting the **concrete operational bugs and algorithmic gaps** discovered and fixed.

| Capability / Failure Mode | `rca_harness_starter_claude/` | `gpt/` (`ALGORITHM.md`, `Handbook`) | `neon/` (`rca_engineering_bible.md`) | **`rca_a6_hybrid/` (This Package)** |
|---|---|---|---|---|
| **Prompt-Cache TTL Safety** (`300 s` from *request start*) | **BUG:** `config/active.yaml` sets `poll_wait_s: 240` & `max_blocking_tool_s: 240`. A `60–90 s` `xhigh` turn + `240 s` wait = `300–330 s`, silently expiring the 5-min cache and triggering a 25× rewrite (`$3.20/M` vs `$0.128/M`). | Conceptual cache notes only; no enforced MCP wait cap or TTL math. | **INTERNAL CONTRADICTION:** §1.4 explicitly warns *"Never poll every 45 s—that wastes xhigh turns"*, yet its embedded `config/active.yaml` sets `poll_max_wait_s: 45`. | **FIXED:** `fetch_wait_max_s: 180` (`60–90 s` turn + `<= 180 s` wait `<= 270 s < 300 s` TTL), verified by `ci/lint_harness.py`, plus exact break-even wait math $P > \frac{m \cdot o \cdot q}{w - (m+1)r}$. |
| **Correlated Evidence Scoring** | **BUG:** `mcp_server/policies/reference.py` assumes i.i.d. Bayes updates; repeated clues from the same noisy cluster double-count log-odds and collapse to **`19.1%` accuracy** on correlated mirages. | Conceptual discussion of evidence quality; no executable debiased likelihood update. | Heuristic scoring without geometric correlation attenuation. | **FIXED:** Cluster-capped geometric attenuation $\gamma^{n_c}$ ($\gamma = 0.25$) caps any single correlation cluster at $\sum_{k=0}^\infty \gamma^k = \frac{4}{3}\times$ one clue, jumping correlated-mirage accuracy from **`19.1% → 82.4%`**. |
| **Prerequisite-Chain Planning** | **GAP:** 1-step greedy `expected_info_gain` assigns `0` immediate EIG to prerequisite lookups (`trace_to_code`, ID discovery), stalling on multi-hop chains. | High-level search discussion without 2-step DAG EIG/cost selector. | Fixed phase heuristics; no 2-step VOI lookahead. | **FIXED:** 2-step prerequisite-DAG EIG/cost selector values zero-EIG prerequisites by the downstream discriminating probes they unlock. |
| **Multi-Cause Incidents ($H_i \wedge H_j$)** | **GAP:** Static single-fault hypothesis space `L.hypotheses` scores `0%` on true conjunctive multi-cause incidents. | Mentions multi-factor causes conceptually; no residual trigger. | Single root-cause assumption. | **FIXED:** Stage `S1b` residual-triggered multi-cause expansion generates pairwise conjunctions $H_i \wedge H_j$ when no single cause explains the observed anomaly vector. |
| **Verification & Anti-Sycophancy Gate** | Mechanical gate + verifier, but vulnerable under high LLM noise without strict counterfactual checklist & dispute bounds. | Conceptual verifier notes. | Verifier role outlined, but paired with over-tight investigator cap. | **FIXED:** Fresh-context Adversarial Counterfactual Validator (ledger-only, zero investigator prose) checks **Exposure, Removal, Timing, Intent + rival steelman**; max 1 scoped 1-hop factual patch (`<= 5–6` calls), **zero rework loops** on `INTERPRETATION_DISPUTE`. |
| **Continuation Policy & Runaway Protection** | Good runaway guard (`260` calls), static snapshot every `38` calls. | No runaway watchdog or exact $C^*$ reset threshold. | **BUG (Quality Risk):** Over-tight hard cap `investigator_max_calls: 45` truncates deep multi-hop & timing bugs, directly violating Quality > Cost > Time. | **FIXED:** **Progress-gated continuation** (stagnation nudge `8`, stagnation stop `15`, dup limit `3`) + high p99 runaway circuit-breaker (`250` calls) + exact $C^* = R + \frac{25R + 100H}{K}$ clean ledger-snapshot reset + out-of-band watchdog. |
| **Operational MCP Raw-Log & Code Tooling** | Spec & pure-Python scoring reference; no executable binary-search seek or power tools. | **GAP:** Pure markdown handbook; lacks MCP Tasks async API, binary-search Range seek, NVMe cache + single-flight, `symbol_bundle`, `sandbox_client`, watchdog, and non-circular eval. | Blueprint prose only; not runnable Python/MCP code or unit-tested. | **COMPLETE & RUNNABLE:** Full zero-dependency Python 3 implementation (`a6_engine.py`, `async_log_seek.py`, `power_tools.py`, `guardrails.py`, `test_a6_mcp.py`, `run_benchmark.py`, `lint_harness.py`) + non-circular LOBO/LOAO evaluation protocol. |

---

## Key Architectural Highlights

- **Single Source of Truth (`config/active.yaml` + `ci/lint_harness.py`):** Every numeric constant in prompts and roles is referenced via `{{section.key}}` placeholders and statically checked in CI, making prose/config contradictions (like `neon`'s `45 s` polling conflict or `claude`'s `240 s` TTL overrun) structurally impossible.
- **Ledger as System of Record (`schema/ledger.schema.json`):** Hypotheses, correlation clusters, probes, verbatim exact-literal findings, timeline events, and counterfactual checks live in a deterministic MCP ledger. Confidence is computed strictly by the server—never self-reported by the LLM.
- **Non-Blocking Parallelism Without Multi-Agent Tax:** Empirical v4.1 runs showed parallel LLM helper agents cost **2–4× more** (`$16–$50.5` vs `$9.7–$14.7`) because prompt caches cannot be shared across sessions. A6 gets parallelism where it is free—**async MCP I/O** (`fetch_start`/`fetch_wait`, `batch_calls`, `sandbox_exec`)—while keeping reasoning inside **one continuous Investigator** plus **one fresh-context Verifier**.

---

## Next Reading

- **[`FINAL_REPORT.md`](./FINAL_REPORT.md)** — Full 8-section engineering & research report (platform physics, 2025–2026 verified SOTA synthesis, POMDP proof of A6, $N=1{,}000$ CRN simulation across stress regimes, raw-log binary-search architecture, prompt-cache proofs, complete MCP upgrade spec, and blind-graded rollout plan).
- **[`visuals/rca-step-by-step.html`](./visuals/rca-step-by-step.html)** — Interactive visual explainer for engineers and stakeholders.
