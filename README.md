# Automated Multi-Agent Root-Cause Analysis (RCA) — Research, Harness & Field Evolution

This repository documents the end-to-end design, mathematical modeling, executable reference harness, and real-world shadow-mode evolution of an automated LLM Root-Cause Analysis (RCA) system operating on a fixed frontier reasoning model (`xhigh`).

> **If you are new to this repo, start here:**
> 1. **[`rca_a6_hybrid/A6_1_MASTER_SPEC.md`](./rca_a6_hybrid/A6_1_MASTER_SPEC.md)** — **The unified, current A6.1 specification** (synthesizes all prior design tracks, real shadow-mode results, and 4 independent reviews into one conflict-free blueprint).
> 2. **[`rca_a6_hybrid/docs/A6_SHADOW_RESULTS.md`](./rca_a6_hybrid/docs/A6_SHADOW_RESULTS.md)** — First shadow-mode field results on 3 real incidents (`44` sessions) comparing A6 against the 10–14 agent baseline.
> 3. **[`rca_a6_hybrid/README.md`](./rca_a6_hybrid/README.md)** — Full runnable reference package, quickstart commands, and architecture breakdown.

---

## Evolution at a Glance

| Stage | Architecture | Empirical Result | Key Lesson |
|---|---|---|---|
| **Baseline (Production)** | Phased multi-agent pipeline (`10–14` agents, up to `2` Validator rework loops) | Avg `$51.90` / `129 min` / `879` tool calls across 3 shadow incidents | High quality via Validator remediation tasks, but severe multi-agent cold-prefix and context-handoff tax. |
| **A6 (`rca_a6_hybrid/`)** | `1` continuous Investigator + `1` fresh Adversarial Verifier + MCP ledger + async raw-log seek (`0` rework loops on disputes) | Avg **`$14.00`** (**3.3–4.9x cheaper**) / **`38.7 min`** (**2.7–3.9x faster**) / `320` tool calls; `0` OVW-High | Two-agent economics worked decisively, but banning post-verifier discovery on open causal hops caused Incident C's Investigator to adopt an unverified rival and propose editing a working guard. |
| **A6.1 (Current Target)** | Same `2`-agent core + **`OPEN_CAUSAL_HOP`** (`<= 2` bounded remediation rounds) + conditional **`input_provenance`** + leader-bound **`attribution`** & verification + **`H_UNKNOWN`** + **`fix_decision`** gate + non-truncatable renderer | Projected `$17–$20` (`~$23` worst case) / `48–55 min` on atomic tools (`< 50%` of baseline); **`37/37` unit tests passing** | Keep the **algorithm in Markdown instructions** (swappable tomorrow) and enforce only **4 tiny algorithm-agnostic primitives** in the production MCP server (renderer, call lease, publish safety gate, fast I/O). |

---

## Repository Map

| Folder | Role |
|---|---|
| **[`rca_a6_hybrid/`](./rca_a6_hybrid/)** | **Active canonical package (A6 + A6.1):** Master spec, shadow report, runnable zero-dependency Python 3 engines (`a6_engine.py`, `a6_1_engine.py`), `37` unit tests, Incident C replay, async binary-search raw-log seek, CRN simulator, CI linter, and production-ready role docs. |
| [`rca_harness_starter_claude/`](./rca_harness_starter_claude/) | Earlier reference harness & policy implementation (`reference.py`) from the initial design exploration. |
| [`gpt/`](./gpt/) | Earlier conceptual RCA harness handbook (`RCA-Harness-Handbook.md`, `ALGORITHM.md`). |
| [`neon/`](./neon/) | Earlier engineering bible (`rca_engineering_bible.md`) introducing `symbol_bundle`, `sandbox_client`, and `batch_calls`. |

---

## Verify Everything Locally (Zero Dependencies — Python 3 Stdlib Only)

```bash
# Run all 37 unit tests (14 A6 + 23 A6.1 regression & hardening tests)
python3 -m unittest discover -s rca_a6_hybrid/mcp_server/tests -v

# Replay Incident C under A6 vs A6.1
python3 rca_a6_hybrid/simulation/incident_c_replay.py

# Validate harness docs, placeholders, JSON schema & safety invariants
python3 rca_a6_hybrid/ci/lint_harness.py
```
