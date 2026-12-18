# Automated Multi-Agent Root-Cause Analysis (RCA) — Research, Harness & Field Evolution

This repository documents the end-to-end design, mathematical modeling, executable reference harness, and real-world shadow-mode evolution of an automated LLM Root-Cause Analysis (RCA) system operating on a fixed frontier reasoning model (`xhigh`).

> **If you are new to this repo, start here:**
> 1. **[`rca_a6_hybrid/A6_1_MASTER_SPEC.md`](./rca_a6_hybrid/A6_1_MASTER_SPEC.md)** — **The current production target (A6.1)** (synthesizes all prior design tracks, real shadow-mode results, and 4 independent reviews into one conflict-free blueprint).
> 2. **[`rca_a6_hybrid/A6_2_BLIND_PARALLEL_FALSIFIER_SPEC.md`](./rca_a6_hybrid/A6_2_BLIND_PARALLEL_FALSIFIER_SPEC.md)** — **Peer-review hardened A6.2-BPF v2.0 shadow-pilot specification** (Phase 0 ships Leased Serial Arm 0 first, then runs a paired ≥3-repeat 4-arm pilot testing Truly Blind Parallel Falsifier vs. Arm 0, Arm 1 Doorbell, and Arm 3 Equal-Budget Solo).
> 3. **[`rca_a6_hybrid/docs/A6_SHADOW_RESULTS.md`](./rca_a6_hybrid/docs/A6_SHADOW_RESULTS.md)** — First shadow-mode field results on 3 real incidents (`44` sessions) comparing A6 against the 10–14 agent baseline.
> 4. **[`oss_parallel_lab/README.md`](./oss_parallel_lab/README.md)** — Live dual-agent observability UI (`http://127.0.0.1:8765`), replay-safe MCP CLI, and verbatim raw live-LLM transcripts (`sample_live_traces/`).
> 5. **[Ledger-mediated coordination](./rca_a6_hybrid/simulation/ledger_coordination/README.md)** — Offline post-merge experiment, protocol, research references, and evaluation plan. Run `python3 -m unittest discover -s rca_a6_hybrid/simulation/ledger_coordination/ -v` without models or external services.

---

## Evolution at a Glance

| Stage | Architecture | Empirical Result | Key Lesson |
|---|---|---|---|
| **Baseline (Production)** | Phased multi-agent pipeline (`10–14` agents, up to `2` Validator rework loops) | Avg `$51.90` / `129 min` / `879` tool calls across 3 shadow incidents | High quality via Validator remediation tasks, but severe multi-agent cold-prefix and context-handoff tax. |
| **A6 (`rca_a6_hybrid/`)** | `1` continuous Investigator + `1` fresh Adversarial Verifier + MCP ledger + async raw-log seek (`0` rework loops on disputes) | Avg **`$14.00`** (**3.3–4.9x cheaper**) / **`38.7 min`** (**2.7–3.9x faster**) / `320` tool calls; `0` OVW-High | Two-agent economics worked decisively, but banning post-verifier discovery on open causal hops caused Incident C's Investigator to adopt an unverified rival and propose editing a working guard. |
| **A6.1 (Current Target)** | Same `2`-agent core + **`OPEN_CAUSAL_HOP`** (`<= 2` bounded remediation rounds) + conditional **`input_provenance`** + leader-bound **`attribution`** & verification + **`H_UNKNOWN`** + **`fix_decision`** gate + non-truncatable renderer | Projected `$17–$20` (`~$23` worst case) / `48–55 min` on atomic tools (`< 50%` of baseline); **`37/37` unit tests passing** | Keep the **algorithm in Markdown instructions** (swappable tomorrow) and enforce only **4 tiny algorithm-agnostic primitives** in the production MCP server (renderer, call lease, publish safety gate, fast I/O). |
| **A6.2-BPF v2.0 (Shadow Pilot Candidate)** | **Phase 0:** Ship Leased, Scoped Serial Arm 0 first. **Phase 1:** Paired ≥3-repeat 4-arm pilot testing **Truly Blind Parallel Falsifier** (`tool_calls` + `max_wall_s` leases, server-derived mission, zero `H_lead` leak, `ledger_wait<=150s`, server-materialized Fresh Gate with abstention, Incident-A full static analysis preserved) | Live OSS smoke tests (`5,358`-file Kafka + `1M` log & `1.42M`-row RCAEval) completed with `0` duplicate reads & `100%` gold coverage (**feasibility only**, not production proof); `10` new A6.2 pilot unit tests added alongside `37` A6/A6.1 tests | Parallelism must beat **both** Leased Serial (Arm 0) **and** Equal-Budget Solo (Arm 3) under strict **regression** and **zero-wrong-fix** kill gates before promotion. |

---

## Repository Map

| Folder | Role |
|---|---|
| **[`rca_a6_hybrid/`](./rca_a6_hybrid/)** | **Active canonical package (A6 + A6.1 + opt-in A6.2-BPF v2.0 pilot):** Master specs, shadow report, runnable zero-dependency Python 3 engines (`a6_engine.py`, `a6_1_engine.py`, `a6_2_pilot_primitives.py`), `47` unit tests, Incident C replay, async binary-search raw-log seek, CRN simulator, CI linter, and production-ready role docs. |
| **[`oss_parallel_lab/`](./oss_parallel_lab/)** | **Live Parallel RCA Observability UI & MCP CLI:** Local SSE mission-control dashboard (`server.py` + `static/index.html`), real OSS DistDebug-Bench & RCAEval tool runner, and verbatim live-LLM feasibility transcripts (`sample_live_traces/`). |
| [`rca_harness_starter_claude/`](./rca_harness_starter_claude/) | Earlier reference harness & policy implementation (`reference.py`) from the initial design exploration. |
| [`gpt/`](./gpt/) | Earlier conceptual RCA harness handbook (`RCA-Harness-Handbook.md`, `ALGORITHM.md`). |
| [`neon/`](./neon/) | Earlier engineering bible (`rca_engineering_bible.md`) introducing `symbol_bundle`, `sandbox_client`, and `batch_calls`. |

---

## Verify Everything Locally (Zero Dependencies — Python 3 Stdlib Only)

```bash
# Run the MCP server test suite
python3 -m unittest discover -s rca_a6_hybrid/mcp_server/tests -v

# Replay Incident C under A6 vs A6.1
python3 rca_a6_hybrid/simulation/incident_c_replay.py

# Validate harness docs, placeholders, JSON schema & safety invariants
python3 rca_a6_hybrid/ci/lint_harness.py
```
