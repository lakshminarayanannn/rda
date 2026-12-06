# The Multi-Agent RCA Engineering Bible

**Definitive Architecture, Research Synthesis, Production Algorithm Files, Harness Layout, Worked Examples & Evaluation Protocol**

**Target Platform:** Fixed frontier model at `xhigh` reasoning effort | Managed agent runtime (no harness budgets, no cross-session cache, \~5-minute cache TTL, turn-end worker delivery) | Custom-owned MCP tool server + 0.6 s Python sandbox.

**Optimization Priority:** **1. Quality (0% overconfident-wrong)** → **2. Cost (\$3–$5 median)** → **3. Wall Time (< 25 min stretch goal)**.

**Core Philosophy:** **AI-First, General-Purpose Intelligence** — zero rigid phases, zero brittle hardcoded log-only starter packets, maximum freedom for the frontier model to interleave code, logs, git, and attachments, backed by generic power tools and hard server-side guardrails.

# PART 1: Complete Research Synthesis & Platform Physics

## 1.1 Why the Phased Baseline Fails (6 Structural Defects)

The legacy sequential pipeline (`Phase 1: Get Data → Phase 2: All Logs → Phase 3: All Code → Validator → Conditional Rework Loop → Summarizer`) fails because of algorithm design, not prompt wording:

1. **Fixed Phase Ordering Destroys Information Efficiency:** Reading all logs before touching code burns 20–40 minutes on noisy, slow data before checking whether a 1-second code read proves the behavior is *by-design* (Bug A).

2. **No Comparative Hypothesis Tracking (Confirmation Bias):** Without scoring every finding against *all* competing hypotheses (including a mandatory non-defect option), the model anchors on the loudest error line—explaining why **100% of wrong v1 reports were published at High confidence**.

3. **Late, Unconstrained Validation Causes Expensive Rework Loops:** In v1, **87%** of runs looped back from Validator to Investigator (avg 1.2 loops × 29 min / 276k tokens each), yet confidence dropped in only **1 of 16** FAIL runs.

4. **1-Read-Per-Turn Ping-Pong Pays the `xhigh` Tax \~200 Times:** At fixed `xhigh`, every turn generates \~1,650–1,850 output tokens (76% hidden reasoning) and takes \~13–15 s, plus quadratic $O(N^2)$ cache reads—even though real data-dependency chains are only 10–12 levels deep (work/chain median **7.8×**).

5. **Blocking Raw-Log Fetches Break the 5-Minute Prompt Cache:** Raw-log fetches average **517 s** (max 1,819 s, frequent 600 s timeouts), exceeding the 300 s cache TTL. Every blocking fetch forces a full-context cache rewrite at **25× the read price** (`$3.20/M` vs `$0.128/M`, costing `$4–$20`/run on log-heavy bugs).

6. **Auxiliary Waste:** 20 of 25 follow-up questions re-ran the full chain (`$21.50` / 42 min vs `$2.90` / 6 min without workers), and unconstrained Writer sessions caused extreme tail anomalies (34 min on Bug A).

## 1.2 Why Naive Multi-Agent Parallelism (`HV`, `DP`) Also Failed

Spawning 3 LLM helper agents to capture the 7.8× latent parallelism backfired (v4.0 HV cost `$82` / 109 min; v4.1 HV still cost `$28–$49` with 1.6–2.3× baseline output):

* **Task Inflation under `xhigh`:** With no platform harness budgets, prompt limits are advisory. Delegated "12-call tasks" inflated to 27–130 calls; helpers ran 71–207 calls each and grew contexts to \~850k tokens.

* **No Cross-Session Cache:** Every new worker pays a 25–30k cold prefix write and re-reads its own growing context.

* **Stale-Belief Drift:** Parallel workers choosing reads concurrently act on outdated hypotheses, multiplying total reasoning rather than splitting it.

## 1.3 Verified External Research (2024–2026)

| Source | Verified Key Finding | Direct Design Rule Adopted | 
| ----- | ----- | ----- | 
| **Google Research, DeepMind & MIT** (*Towards a Science of Scaling Agent Systems*, arXiv:2512.08296) | Adding sub-agents degraded sequential reasoning by 39–70% and amplified errors 17.2× (independent) vs 4.4× (centralized). | Keep **one** focused Coordinator brain for investigation; never use pools of LLM read helpers. | 
| **Anthropic** (*Equipping Agents with Agent Skills*, Oct 2025) | 3-Tier Progressive Disclosure (Tier 1 tiny metadata → Tier 2 `SKILL.md` on match → Tier 3 bundled scripts/refs) scales context without bloating prefixes. | Organize domain knowledge into curated `skills/` folders loaded dynamically on demand. | 
| **SkillsBench & arXiv:2607.17598** (2026) | Curated skills lift pass rates (33.9% → 50.5%), while model-authored skills add nothing. Pure LLM selection degrades as catalogs grow; exact-key/retrieval-first triples accuracy (RAG-MCP). | Human-curate skills; match by exact keys first (component, path, error string), LLM search as fallback; max **3 active skills**. | 
| **OpenAI Performance Factory** (Nov 2026) | Uses a separate adversarial session to disprove diagnoses via counterfactuals (*did unexposed requests stay healthy? did rollback fix it?*). Caught a blamed service that had already recovered. | Use **one** fresh, server-capped Adversarial Verifier testing counterfactuals + strongest rival. | 
| **Datadog Bits & Eval Platform** (Nov–Dec 2026) | Moving from fixed phases to a tool-driven loop + **code execution in the MCP server** cut cost `$25 → $6.50` (and `$4` with better tools). *(Note: their `$2.50` step used Scout, a cheaper model, which does not transfer at fixed `xhigh`.)* | Give the AI a **Python Sandbox with a read-only data client** to execute multi-step joins/filters in 1 turn. | 
| **Cloud-OpsBench** (Nov 2026, arXiv:2603.00468v3) | Frontier models name the right cause without **evidence closure** in \~30–33% of cases. | Grade **Evidence Closure** (every hop cited as read vs inferred) separately from **Verdict Accuracy**. | 
| **Huang et al.** (ICLR 2024) | LLMs cannot reliably self-correct reasoning without external/tool feedback. | Run deterministic code-side quote/cutoff checks + fresh independent verification. | 

## 1.4 Closed-Form Platform Physics

From your 938 measured sessions:

* **Call Latency:** $\tau(o) = 2.63 + 0.00627 \cdot o\text{ s}$ (production) / $1.34 + 0.00702 \cdot o\text{ s}$ (lab). At `xhigh`, mean $o \approx 1,650\text{–}1,850$ tokens ($\approx 13\text{–}15\text{ s}$/call).

* **Exact Pricing (per 1M tokens):** Output `$12.80`, Cache Write `$3.20`, Cache Read `$0.128` (**25× write/read ratio**).

* **Session Cost Equation:**
  

  $$
  \text{Cost}(N) = N \bar{o} c_{\text{out}} + (P + Ng + E C_{\text{exp}}) c_{\text{cw}} + \left(NP + \frac{N(N-1)}{2}g\right) c_{\text{cr}}
  $$

* **Optimal Session Restart Interval:**
  

  $$
  K^* = \sqrt{\frac{2(P+S)c_{\text{cw}}}{c_{\text{cr}} g}} \approx 36\text{–}44\text{ calls}
  $$

  
  Resetting a long investigation into a fresh session from a compact ledger snapshot every \~40 calls prevents $O(N^2)$ cache-read blowup (cutting p90 cost by \~34–50%).

* **5-Minute Cache TTL Cliff:** Letting a 200k-token context expire costs `\$0.614` (and `\$1.23` at 400k). Overlapping async I/O with fast code work costs `\$0.00`; even a fallback poll at 240 s is **4–8× cheaper** than a cache rewrite. (Never poll every 45 s—that wastes `xhigh` turns.)

* **25-Minute Critical-Path Ceiling:** At fixed `xhigh`, hitting < 25 min requires cutting sequential critical-path turns from \~180 down to **\~40–60 turns** using generic power tools (`batch_calls` + Sandbox Read-Client + 1-call `symbol_bundle`) and non-blocking async I/O.

# PART 2: Architectural Philosophy & Final Design Decisions

## The 5 Non-Negotiable Principles

1. **Decouple I/O Parallelism from Reasoning Parallelism:** Move concurrent reads, background raw-log downloads, hard budgets, and citation verification into the **MCP server + Python sandbox**. Keep investigation inside **one** focused AI brain.

2. **No Hardcoded Log-Only Starter Packets (Stay 100% General):** Real bugs sometimes have no logs, live only in code/logic, or arrive as crash dumps/attachments. Never hardcode a log-first pipeline. Let the AI read the ticket and choose its own entry point.

3. **Timeline-First Anchor (When Applicable) + Interleaved Code & Logs:** If time-stamped evidence exists (logs, deploys, alerts, ticket timestamps), anchor the ledger with a short chronological timeline first so cause-before-effect is never violated. Then freely **interleave code reads and log/runtime checks** around competing hypotheses. If no timeline exists (static/code-only bug), mark `timeline: N/A` and go straight to code + hypotheses.

4. **Markdown Guides Thinking; Code Enforces Limits:** Put process and domain knowledge in Markdown (`roles/`, `skills/`). Put call budgets, replay cutoffs, quote verification, and confidence caps in **MCP server code**.

5. **Single Source of Truth Everywhere:** No separate `rules/` or `algorithms/` folders. Every numeric knob lives in `config/active.yaml` and is injected into docs via `{{config.*}}` placeholders so documents can never contradict each other.

# PART 3: Definitive Harness Repository Structure & Maintainability

## 3.1 Copy-Ready Repository Tree

```
rca-harness/
├── AGENTS.md                        # Tiny universal entry point (< 2 KB)
├── roles/                           # ONLY 2 agent roles (1 file each, < 15 KB)
│   ├── investigator.md              # THE CORE RCA ALGORITHM (Timeline → Hypotheses → Interleave Code & Logs)
│   └── verifier.md                  # Fresh-context Adversarial Skeptic (4 Counterfactuals + Rival Steelman)
├── skills/                          # Curated domain & technique knowledge (3-Tier Progressive Disclosure)
│   ├── _index.yaml                  # Auto-generated Tier-1 routing catalog (name + trigger/scope/output)
│   ├── components/                  # 1 folder per major system component
│   │   └── <component-name>/
│   │       ├── SKILL.md             # Log quirks, by-design traps, key invariants, known failure signatures
│   │       ├── scripts/             # Optional Tier-3 Python sandbox scripts (executable directly)
│   │       └── references/          # Optional Tier-3 deep reference tables (loaded only on demand)
│   └── techniques/                  # Reusable cross-component debugging techniques
│       ├── by-design-intent/SKILL.md
│       ├── git-attribution/SKILL.md
│       ├── trace-retry-behavior/SKILL.md
│       └── crash-and-dumps/SKILL.md
├── config/                          # Single source of truth for ALL numbers (zero prose)
│   ├── active.yaml                  # Production budgets, timeouts, restart thresholds, confidence rules
│   └── experiment_template.yaml     # Override file for clean A/B lab runs
├── mcp_server/                      # Hard enforcement & generic power tools (Python/TS)
│   ├── budgets.py                   # Per-session hard call caps + [BUDGET: X/Y left] footer
│   ├── ledger.py                    # Persistent incident ledger (timeline, hypotheses, findings, checks)
│   ├── ledger_gate.py               # Automatic literal quote check, replay cutoff guard, confidence cap
│   ├── skill_resolver.py            # Exact-key match → AI search fallback (max 3 active) + {{config.*}} renderer
│   └── tools/
│       ├── batch_calls.py           # Concurrent execution of 2–6 independent cheap read-only calls
│       ├── sandbox_client.py        # Read-only data client mounted inside the 0.6 s Python sandbox
│       ├── async_fetch.py           # Non-blocking raw-log/file jobs (seek + host cache + partial results)
│       └── symbol_bundle.py         # 1-call function definition + callers + callees + recent git blame
├── evals/                           # Frozen historical incidents (with logs, without logs, inconclusive)
│   ├── suite_manifest.yaml          # 10–12 stratified bugs (≥ 4 strictly held-out)
│   ├── replay_runner.py             # Paired, interleaved A/B runner enforcing strict replay cutoff
│   └── rubric.md                    # Blind dual-grading rubric (Verdict 0–8 + Evidence Closure separate)
└── ci/
    └── lint_harness.py              # Fails PR on >20 KB docs, hardcoded numbers, bad metadata, or stale code paths

```

## 3.2 Maintainability Matrix (1 Change = 1 File)

| If you want to change this tomorrow... | Touch ONLY this file | Everything else stays untouched | 
| ----- | ----- | ----- | 
| Improve the core RCA algorithm | `roles/investigator.md` | All skills, tools, verifier, configs | 
| Test a new algorithm variant safely | Git branch + `evals/replay_runner.py` | Production `main` | 
| Adjust call caps, timeouts, or restart interval | `config/active.yaml` | Every doc (`{{config.*}}` updates automatically) | 
| Add knowledge for a new component or bug class | `skills/components/<name>/SKILL.md` | Core algorithm, roles, MCP server | 
| Tighten verification or confidence rules | `roles/verifier.md` or `mcp_server/ledger_gate.py` | Investigator loop & skills | 
| Speed up a tool or add seek/caching | `mcp_server/tools/` | Every prompt, role, and skill | 

## 3.3 Skill Resolution Rules (3-Tier Progressive Disclosure)

1. **Tier 1 (Always in prompt):** `_index.yaml` exposes only `name` + a 2–3 sentence routing description (*Trigger, Scope, Output* — \~60–100 tokens/skill). Never put how-to instructions in Tier 1.

2. **Matching Order:** `skill_resolver.py` matches by **exact keys first** (component name, file paths, error strings, machine/platform type) and exposes LLM semantic search as a fallback.

3. **Active Cap:** At most **3 skills active simultaneously** per session to protect context quality.

4. **Promotion Gate:** A new skill ships only if it improves pass rate or cuts calls on $\ge 3$ eval scenarios. CI flags any skill as **stale** if a file path or symbol it references no longer exists in the repo.

# PART 4: THE ACTUAL PRODUCTION FILES (Copy-Ready)

> The five files below are written to drop directly into your repository. Placeholders like `{{budgets.investigator_max_calls}}` are filled dynamically by `mcp_server/skill_resolver.py` from `config/active.yaml`.

## File 1: `AGENTS.md` (Universal Entry Point)

```
# RCA Agent System — Entry Point

You are an automated Root-Cause Analysis (RCA) engineer operating on a read-only incident workspace.
**Priority order:** 1. Truth & Epistemic Accuracy (never publish a wrong High-confidence claim) → 2. Cost efficiency → 3. Speed.

## Universal Invariants (Apply to Every Role)
1. **Observed vs. Inferred:** Every claim in the incident ledger must be tagged `OBSERVED` (backed by a verbatim tool/sandbox citation) or `INFERRED` (reasoning linking observations). Never present an inference as a fact.
2. **Replay Cutoff:** Treat any commit, PR, comment, or artifact after the incident's replay cutoff as non-existent.
3. **Honest Gaps Over Plausible Guesses:** If available evidence cannot separate two competing causes (e.g., missing logs, no healthy comparison), state the exact missing observation and cap confidence at `Medium` or `Low`.
4. **Single Source of Truth:** All timeline events, hypotheses, findings, and checks live in the persistent MCP incident ledger (`ledger_*` tools). Do not rewrite large markdown tables in chat prose.
5. **Dynamic Skills:** Inspect the skill index only when a component quirk or specialized technique applies. Load at most {{skills.max_active}} skills per session.
6. **Hard Budgets:** Your MCP server tracks your remaining tool calls (`[BUDGET: X/Y left]`). When you see `BUDGET_EXHAUSTED`, immediately submit your best evidence-backed state.

## Active Role
Follow the role document loaded for your session (`roles/investigator.md` or `roles/verifier.md`).

```

## File 2: `roles/investigator.md` (THE CORE RCA ALGORITHM FILE)

```
# Role: RCA Investigator

Your job is to diagnose the incident accurately, cheaply, and quickly by **anchoring a timeline (when time-based data exists)**, **maintaining competing hypotheses**, and **interleaving source code and runtime/log analysis** until one explanation survives rigorous testing—or until you prove what evidence is missing.

**Session Budget:** Hard-capped at {{budgets.investigator_max_calls}} tool calls by the MCP server.
**Snapshot Rule:** If you reach {{budgets.snapshot_restart_calls}} calls without converging, call `ledger_snapshot()` and exit cleanly so a fresh session resumes with a lean context.

---

## Phase 0 — Scope & Initial Read (1–2 Calls)
1. Read the work item, comments, attachments, and metadata (machine, build/commit, timestamp).
2. Call `ledger_init(work_item_id, scope)` to freeze the incident identity, affected host/build (or `UNKNOWN`), and reported symptoms.
3. If the ticket mentions a known component, error signature, or specialized artifact (e.g., crash dump, retry storm), check if a matching skill exists in `skills/_index.yaml` and load it (max {{skills.max_active}}).

---

## Phase 1 — Anchor the Timeline (If Time-Based Evidence Exists)
*Do not blindly jump back and forth before knowing the order of events—but do not force log queries if this is a static/code-only bug.*

- **If time-stamped evidence exists** (ticket timestamps, indexed logs, alerts, deploy/config history, or timestamped attachments):
  1. Spend 1–2 fast calls (using `batch_calls` or a Python sandbox script) to build a compact chronological **Timeline** in the ledger (`ledger_add_timeline`):
     - What changed before the incident (deployed build, config change, recent commits)?
     - What was the **first anomaly** (onset)—not just the loudest downstream error?
     - When did the user-visible symptom occur?
     - Is a **healthy comparison** available (same machine pre-onset, or sibling machine on the same build)? If not, record `healthy_comparison: UNAVAILABLE` in the ledger.
- **If no time-stamped evidence exists** (e.g., pure logic/code bug, static bug report, missing logs):
  1. Record `timeline_status: NOT_APPLICABLE_OR_NO_LOGS` in the ledger and move immediately to Phase 2.

---

## Phase 2 — Form 2 to 4 Competing Hypotheses
Call `ledger_set_hypotheses(...)` with **2 to 4 concrete, mutually distinct explanations**:
- **Mandatory Non-Defect Hypothesis:** At least one hypothesis MUST be a non-defect explanation (`BY_DESIGN`, handled/recoverable logging, operator/config error, or external environment issue) unless the ticket proves a crash/corruption.
- **Explicit Predictions:** For each hypothesis, state in 1 sentence what must be true in the **code** and/or **runtime/logs** if it is the real cause.
- Never anchor on the first or loudest error message.

---

## Phase 3 — Interleaved Code & Evidence Investigation Loop
Repeat until a Stop Condition is met:

### Step 3A — Pick the Highest-Value Discriminating Question
Look at your top 2 surviving hypotheses in the ledger. Ask:
1. *What single fact would be TRUE under Hypothesis A and FALSE under Hypothesis B?*
2. *Should I check **source code** (to understand intended behavior, invariants, guards, or commits) or **logs/runtime/attachments** (to see what actually happened on this machine)?*
   - **Rule:** Understanding *what the code can do* is a code finding; proving *what happened on this machine* requires incident evidence. Interleave both naturally as each answer informs the next question.

### Step 3B — Execute Using Power Tools (Minimize Sequential Turns)
Choose the fastest tool that answers your question without wasting `xhigh` turns:
- **Cheap Independent Reads (Batch 2–5 in ONE turn):** Use `batch_calls([...])` to run independent indexed log queries, file reads, git diffs, or PR lookups simultaneously.
- **Multi-Step Filtering, Parsing & Joins (1 Turn in Sandbox):** Use `sandbox_exec(python_script)` with the mounted read-only data client to filter logs, align timestamps, parse dumps, or correlate events and print only a compact structured digest (< 2,000 chars).
- **Code Navigation (1-Call Bundle):** Use `symbol_bundle(file, symbol, commit)` to inspect a function, its callers/callees, and recent git blame in one call. **Serialize deep multi-file code investigations 1 at a time**—never fire 3 speculative code explorations in parallel.
- **Slow Raw-Log / Network File Fetches (NEVER BLOCK):**
  - Call `fetch_async(host, target, window)` which returns a `job_id` immediately.
  - **Overlap the wait:** While the job runs in the background, perform code reading, git attribution, or intent analysis.
  - Poll with `poll_jobs(job_ids, max_wait_s={{timeouts.poll_max_wait_s}})` only when you need the data or before {{timeouts.cache_keepalive_s}} s of idle time so your prompt cache never expires.

### Step 3C — Update Ledger with Comparative Scoring
After every probe, call `ledger_add_finding(...)`:
- Cite the exact `call_id`, file/artifact ID, line/byte range, and verbatim literal.
- Score the finding as `SUPPORTS`, `CONTRADICTS`, or `NEUTRAL` against **every** active hypothesis.
- *Critical Rule:* A symptom predicted by both Hypothesis A and Hypothesis B is `NEUTRAL` (context, not proof).
- Update the **Timeline** only with incident-verified `OBSERVED` events (never mix hypothetical code paths into the observed timeline).

---

## Phase 4 — Stop Conditions & Mechanical Gate
Stop investigating when EITHER:
1. **Convergence:** One hypothesis clearly leads, every rival has at least one `CONTRADICTS` finding (or explicit impossibility), you have verified **intent** (*is this by-design?*), you have checked **attribution** (*which change introduced it, and did it reach the machine before onset?*), and you have attempted **at least one refuting check** against your leading hypothesis.
2. **Value-of-Information / Missing Evidence Stop:** No remaining accessible tool call can separate the surviving hypotheses (or budget reaches 85%). Record the exact missing observation in `ledger_record_gap(...)`.

Then call `ledger_gate()` (deterministic server check, $0 LLM cost):
- If `ledger_gate()` flags a broken citation, missing symptom mapping, or replay-cutoff violation, fix it immediately in 1–2 turns.

---

## Phase 5 — Hand Off to Fresh Verifier & Publish
1. Launch the fresh `verifier` role (`roles/verifier.md`) passing **only** the `ledger_id` (never paste a persuasive essay). End your turn so the verifier's report delivers cleanly.
2. Handle the verifier's structured verdict:
   - `VERIFIED`: Proceed directly to publish.
   - `FACTUAL_ERROR`: Run **at most 1** targeted patch (3–5 calls max) to re-check that exact broken hop, update the ledger, and re-run `ledger_gate()`.
   - `INTERPRETATION_DISPUTE` or `UNANSWERABLE_GAP`: **Do NOT re-investigate.** Accept the server's `Medium` confidence cap and include the verifier's dissent/gap verbatim.
3. Call `ledger_render_report()` and polish into a concise (< 350 words outside structured fields) final RCA comment. **Do not spawn a separate Writer agent.**
   - Required sections: Mechanism (each hop tagged `OBSERVED` or `INFERRED`), Code Site, Symptom Coverage, Intended vs. Defect Verdict, Introducing Change (or `Unattributed`), Ruled-Out Rivals, Counterfactual Gaps/Dissent, and Server-Computed Confidence Band.

```

## File 3: `roles/verifier.md` (Fresh-Context Adversarial Counterfactual Verifier)

```
# Role: Adversarial Counterfactual Verifier

You are an **independent, fresh-context skeptic**. Your job is NOT to re-investigate the whole incident or agree with the investigator—your job is to **disprove the proposed root cause** if it is wrong, incomplete, or overconfident.

**Session Budget:** Hard-capped at {{budgets.verifier_max_calls}} tool calls by the MCP server.
**Input:** You receive ONLY the structured `ledger_id` (load-bearing causal hops, cited evidence snippets, timeline, and rival hypotheses). You do not trust unverified prose.

---

## Mandatory Checks (Execute in Order)

### 1. The 4 Counterfactual Questions (Answer Each via Read or Report Gap)
1. **Exposure:** Did a healthy time window (pre-onset) or a sibling machine *without* the suspected cause show the same symptom? *(If YES → `FACTUAL_ERROR` / cause refuted.)*
2. **Removal:** Did the symptom stop when the suspected condition or change stopped? *(If unavailable or blocked by replay cutoff → record `UNANSWERABLE_GAP` for Removal; do NOT penalize as a factual error.)*
3. **Timing:** Does the suspected trigger/change strictly precede the first observed anomaly on the timeline? *(If NO → `FACTUAL_ERROR` / cause refuted.)*
4. **Intent (Anti-Trap Check):** Inspect the cited code site—does the code treat this path as a handled, recoverable, or intentionally logged condition? *(Catches Bug A by-design traps.)*

### 2. Strongest Rival Steelman
Take the #2 hypothesis (if the proposed winner is a defect, you MUST steelman `BY_DESIGN` or `WRONG_CHANGE_ATTRIBUTED`). Spend 2–3 calls trying to find the strongest evidence supporting that rival.

### 3. Evidence Closure Check
Verify that the load-bearing causal chain (3–6 hops) does not contain an unlabeled logical leap. Every hop tagged `OBSERVED` must genuinely say what the investigator claims it says—not a misread log line or an unexecuted code branch.

---

## Structured Verdict (Call `ledger_submit_review(...)`)
Return exactly ONE status:
- `VERIFIED`: Load-bearing hops hold, no counterfactual refutation, intent and attribution checked, strongest rival adequately ruled out.
- `FACTUAL_ERROR`: Name the exact `hop_id` or `finding_id` that is objectively false (e.g., blamed commit landed after onset, misread branch condition) and cite your counter-evidence.
- `INTERPRETATION_DISPUTE`: The cited facts are real, but a plausible alternative interpretation (e.g., `BY_DESIGN` or rival cause) remains viable. State your concise dissent note (2–3 sentences). *This caps confidence at `Medium` without triggering a rework loop.*
- `UNANSWERABLE_GAP`: A critical counterfactual (e.g., Exposure or Removal) cannot be tested with available data. Name the exact missing observation. *This caps confidence at `Medium`.*

```

## File 4: `config/active.yaml` (Single Source of Truth for All Numbers)

```
# Single source of truth for all numeric limits and thresholds.
# Served into docs via {{section.key}} placeholders; enforced in code by mcp_server/.

budgets:
  investigator_max_calls: 45
  snapshot_restart_calls: 40
  verifier_max_calls: 10
  factual_patch_max_calls: 5
  max_patch_rounds: 1
  followup_max_calls: 12

timeouts:
  poll_max_wait_s: 45           # Never block an LLM turn longer than 45s
  cache_keepalive_s: 240        # Never idle past 240s (300s cache TTL cliff)
  raw_log_hard_timeout_s: 180   # Return partial results before hard timeout
  status_update_after_min: 15   # Post non-verdict status update only if elapsed > 15m

skills:
  max_active: 3
  max_doc_kb: 20                # CI fails if any doc exceeds 20 KB (prevents 32 KB truncation)

confidence_gate:
  high_requires:
    - mechanical_literals_verified
    - replay_cutoff_clean
    - all_symptoms_mapped
    - intent_check_recorded
    - rival_refuted
    - runtime_evidence_present
    - verifier_status_equals_VERIFIED
  downgrade_to_medium_on:
    - verifier_status_equals_INTERPRETATION_DISPUTE
    - verifier_status_equals_UNANSWERABLE_GAP
    - healthy_comparison_unavailable
    - budget_exhausted_stop

```

## File 5: Sample Skill (`skills/techniques/by-design-intent/SKILL.md`)

```
---
name: by-design-intent
description: >
  Trigger when a ticket reports alarming error/warning logs, retries, or defensive
  fallbacks without a proven crash or data corruption. Covers checking code guards,
  error-handling paths, and telemetry severity to separate intentional recoverable
  behavior from real defects. Outputs a verified INTENT finding for the ledger.
keys:
  symptoms: ["alarming log", "error spike", "retry warning", "recoverable", "expected behavior"]
---

# Technique: Proving By-Design vs. Defect

## When This Matters
Production v1 repeatedly misclassified intentional, recoverable error logging as a High-confidence defect (the Bug A trap). Never assume a log level of `ERROR` or `WARN` means a bug.

## 3-Step Verification Procedure
1. **Locate the Exact Emitter:** Use `symbol_bundle` on the function emitting the alarming log or status.
2. **Trace the Caller & Recovery Path (1–2 Calls):**
   - Does the caller catch, retry, or cleanly fall back after this log?
   - Is there an explicit comment, feature flag, or metric counter treating this as an expected transient state?
   - Check `git blame` / PR description on the log statement itself—authors frequently explain *why* the log was added (e.g., "added warning for visibility during expected failover").
3. **Check Downstream Impact:** Verify in logs/metrics (or ticket symptoms) whether user-visible work actually failed, or whether the operation succeeded after the log.

## Ledger Recording Rule
- If the path is explicitly handled and recovers cleanly → record `SUPPORTS` for `BY_DESIGN` and `CONTRADICTS` for `DEFECT`.
- If the code handles it *incorrectly* (e.g., swallows an error that causes silent data loss or a hang) → cite the exact broken branch and record `SUPPORTS` for `DEFECT`.

```

# PART 5: MCP Tool Server Contracts & Hard Guardrails

All six capabilities live inside `mcp_server/` (requiring zero changes to the managed agent platform):

| Server Module | Contract | Why It Matters | 
| ----- | ----- | ----- | 
| **`budgets.py`** | Tracks `(session_lease_id, role) → calls_used`. Appends `[BUDGET: 3/10 calls left]` to every response. At `0`, read tools return `BUDGET_EXHAUSTED: submit verdict now`; only ledger/submit tools remain open. | Eliminates 130-call tasks and 207-call runaway helpers permanently. | 
| **`tools/batch_calls.py`** | Accepts `ops: [{tool, args}, ...]` (up to 6 read-only ops), runs them concurrently on the server, returns compact digests (full results stored in sandbox with artifact IDs). | Captures 2–4× read parallelism inside 1 `xhigh` turn with zero extra LLM sessions. | 
| **`tools/sandbox_client.py`** | Exposes a read-only Python SDK (`rca.query_logs(...)`, `rca.read_file(...)`, `rca.git_log(...)`, `rca.load_artifact(...)`) inside the 0.6 s Python sandbox. | Lets the AI run 10-step filtering, timestamp alignment, and dump parsing in **1 LLM turn**. | 
| **`tools/async_fetch.py`** | `fetch_async(host, target, window) → job_id`; `poll_jobs(ids, max_wait_s=45)`. Implements: (1) P0 async wrapper, (2) P1 time-range file selection + binary-search byte-offset seek, (3) per-host cache + single-flight dedup, (4) 180 s partial-result timeout, (5) 0.2 s pre-index summary on completion. | Drops cache TTL expiries to **0.00** and cuts raw-log latency from 517 s → 15–45 s. | 
| **`tools/symbol_bundle.py`** | `symbol_bundle(file, symbol, commit)` returns function body + direct callers + callees + recent git blame/PR metadata in 1 call. | Directly cuts \~26-call code investigations down to \~5–8 calls. | 
| **`ledger.py` & `ledger_gate.py`** | Stores versioned `timeline`, `hypotheses`, `findings`, `checks`, `gaps`. `ledger_gate()` deterministically verifies every `OBSERVED` literal against stored artifacts, enforces replay cutoff, checks symptom coverage, and computes the **hard confidence ceiling**. Persists per work item for **0-worker follow-up mode** (\~3–5 min, `$1–$2`). | Drives citation/cutoff errors to 0 at `$0.00` LLM cost and eliminates the `$21.50` / 42 min follow-up waste. | 

# PART 6: Three End-to-End Worked Examples

## Example 1: No-Log / Pure Code & Freeze Bug

**Ticket:** *"Machine froze immediately after operator clicked Start. No logs attached."*

1. **Phase 0 & 1 (Anchor — 1 call):** Investigator reads ticket, calls `ledger_init`. No logs attached; quick indexed-log check returns empty. Records `timeline: [t1: Start clicked (REPORTED), t2: UI freeze (REPORTED)]`, `healthy_comparison: UNAVAILABLE`, `logs: NONE`.

2. **Phase 2 (Hypotheses — 1 call):** Uses `symbol_bundle` on `onStartClicked()` → sees two blocking paths: (H1) synchronous wait on hardware ACK without timeout, (H2) deadlock on `stateLock`, (H3) `BY_DESIGN` long calibration wait.

3. **Phase 3 (Interleaved Code + Evidence — 4 calls):**

   * Checks `git log` + diffs on `onStartClicked()` and `stateLock` via `batch_calls`. Finds Commit `a91f` (2 days before incident) removed the 5 s timeout on the hardware ACK wait.

   * Checks if a thread dump or crash attachment exists (none).

   * Checks `BY_DESIGN` calibration docs (H3 contradicted: calibration runs asynchronously on a background thread).

4. **Phase 4 & 5 (Gate + Fresh Skeptic — 5 calls):**

   * `ledger_gate()` passes literals & cutoff, but flags `runtime_evidence_present = FALSE` → **automatically caps confidence at `Medium`**.

   * Fresh Verifier checks Exposure/Removal (`UNANSWERABLE_GAP: no thread dump or device logs`), Timing (Commit `a91f` preceded incident: PASS), Intent (timeout removal was accidental in refactor PR: PASS), and steelmans H2 (`stateLock` deadlock is also possible on older firmware).

   * Verdict: **`Medium` confidence** — cites exact code site and Commit `a91f`, explicitly marks mechanism as *code-proven, runtime-unconfirmed*, and names the single missing observation (a thread dump or device ACK log) that would confirm `High`.

## Example 2: By-Design Trap Bug (Bug A Archetype)

**Ticket:** *"Seeing burst of `ERROR: QueueSyncTimeout` rows in logs on Host-04 at 14:12."*

1. **Phase 1 (Timeline — 1 sandbox call):** Investigator runs a 10-line Python sandbox script over indexed logs (`14:00–14:30`) + pre-onset baseline (`13:00–14:00`): finds `QueueSyncTimeout` fires right after a scheduled leader election at `14:11:58`, followed 200 ms later by `INFO: QueueResyncComplete`, with zero dropped requests.

2. **Phase 2 (Hypotheses):** H1: `BY_DESIGN` expected failover warning logged at `ERROR` severity; H2: Queue regression defect; H3: Network partition.

3. **Phase 3 (Interleave — 2 calls):** Loads `skills/techniques/by-design-intent/SKILL.md`. Calls `symbol_bundle` on the `QueueSyncTimeout` log line → sees explicit retry loop + PR comment *"Log at ERROR temporarily for failover telemetry; caller retries cleanly."*

4. **Phase 4 & 5 (Gate + Skeptic — 4 calls):** Verifier confirms Exposure (same pattern occurred during last week's healthy failover with zero impact), Intent (explicitly handled), and steelmans H2 (checks if any request actually timed out at the API layer → 0 failures).

5. **Result:** **`High` confidence: `BY_DESIGN` (Non-Defect)** in \~8 minutes, `~$1.10`. *(Production v1 wrongly called this a High-confidence defect after 150+ minutes.)*

## Example 3: Hard Timing / Slow Raw-Log Bug (Bug C Archetype)

**Ticket:** *"Intermittent queue stall on Host-19 around 03:40 UTC; indexed logs show only downstream watchdog reset."*

1. **Phase 1 (Timeline + Async Launch — 2 calls):** Indexed logs show watchdog reset at `03:42:10`, but no root cause. Investigator calls `fetch_async(host="Host-19", window="03:25-03:45")` → gets `job_id` immediately (non-blocking).

2. **Phase 2 & 3 (Overlap Code Work While Raw Logs Fetch — 12 calls):**

   * While the raw log fetches in the background (0 idle time, **0 cache expiries**), Investigator uses `symbol_bundle` on the watchdog trigger and inspects recent pre-cutoff commits touching the queue scheduler. Forms H1 (lock inversion under burst), H2 (timer wraparound), H3 (external I/O stall), H4 (`BY_DESIGN` backpressure).

   * Calls `poll_jobs([job_id])` → raw log is ready in sandbox with a 0.2 s pre-index summary showing first anomaly at `03:39:44`.

   * Runs **1 Python sandbox script** correlating thread IDs between `03:39:40` and `03:42:10` → pinpoints exact lock-order inversion between Thread-A and Thread-B, matching H1 and contradicting H2/H3/H4.

3. **Phase 4 & 5 (Gate + Skeptic — 8 calls):** `ledger_gate()` verifies every raw-log line offset and commit timestamp. Fresh Verifier checks pre-onset window (`03:00–03:30`: healthy), Timing (PR #4812 changed lock acquisition order 4 days earlier), Intent (unintended regression), and steelmans H3 (disk latency was normal during the stall).

4. **Result:** **`High` confidence: Real Regression (PR #4812)** in **\~18–22 minutes**, `~$3.10`, **0 cache TTL rewrites**. *(Production v1 took 246 minutes, `$72`, and got the trigger wrong.)*

# PART 7: Quantitative Proof, Best Practices & Lab Evaluation Protocol

## 7.1 Calibrated Simulation Results (300 Paired Bugs Under Measured `xhigh` Laws)

| Algorithm | Median Time | p90 Time | % Under 25 min | Median Cost | Accuracy | Overconf-Wrong | Cache Rewrites | 
| ----- | ----- | ----- | ----- | ----- | ----- | ----- | ----- | 
| **v1 Baseline** (Serial + Loops) | 151.3 min | 217.2 min | 0% | \$46.10 | 56.7% | 32.3% | 0.91 | 
| **v4.1-HV** (3 LLM Helpers) | 44.1 min | 73.1 min | 0% | \$39.51 | 95.3% | 0.3% | 0.95 | 
| **v4.1-SS** (Seq + End Verifier) | 53.6 min | 94.4 min | 0% | \$12.76 | 90.7% | 0.7% | 0.98 | 
| **AI-First General RCA (Current Log Server)** | 20.9 min | 31.7 min | 73% | \$3.04 | 97.7% | 0.3% | 0.18 | 
| **AI-First General RCA (Seek Log Server)** | **20.0 min** | **24.9 min** | **91%** | **\$2.94** | **97.7%** | **0.0%** | **0.00** | 

### Sensitivity Check (Honoring Hidden Sequential Dependencies $\pi \approx 0.5$)

| Effective Turn Packing (`batch_calls` + Sandbox) | Median Time | p90 Time | % Under 25 min | Median Cost | 
| ----- | ----- | ----- | ----- | ----- | 
| **1.8×** (conservative, high hidden deps) | 28.8 min | 36.4 min | 17% | \$4.79 | 
| **2.2×** (realistic middle ground) | **24.3 min** | 30.8 min | 55% | **\$3.85** | 
| **3.0×** (strong sandbox + `symbol_bundle` use) | **19.4 min** | **24.0 min** | **96%** | **\$2.89** | 

> **Honest Caveat:** Simulations rank mechanisms and expose sensitivities—they are not proof. Real performance depends on two quantities you must measure in the lab: **(1) effective packing ratio** (`underlying_ops / llm_calls`) and **(2) calls per code finding** once `symbol_bundle` and the Sandbox Read-Client are live.

## 7.2 Engineering Best Practices & Anti-Patterns

| Do This (Best Practice) | Never Do This (Anti-Pattern) | 
| ----- | ----- | 
| Put hard limits (`budgets.py`, `ledger_gate.py`) in MCP server code. | Put "please use at most 12 calls" in Markdown and hope `xhigh` obeys. | 
| Let the AI choose code vs. logs dynamically, anchored by a Timeline if one exists. | Hardcode a rigid `Phase 2 Logs → Phase 3 Code` or a brittle log-only Starter Packet. | 
| Batch cheap read-only calls (`batch_calls`) and run multi-step joins in Python sandbox. | Spawn 3 parallel `xhigh` LLM helper sessions to parallelize reading. | 
| Serialize deep multi-file code probes 1 at a time with `symbol_bundle`. | Fire 3 speculative multi-turn code investigations in parallel. | 
| Downgrade `INTERPRETATION_DISPUTE` to `Medium` + dissent note. | Trigger a 30-minute Validator → Investigator rework loop on disagreements. | 
| Post a neutral status update (facts + open hypotheses, no verdict) if elapsed > 15 min. | Publish an unverified `High`-confidence draft root cause at 15 min. | 
| Serve all numbers via `{{config.*}}` and lint doc sizes (< 20 KB) in CI. | Duplicate thresholds across role cards and algorithm files. | 

## 7.3 Prioritized Build & Non-Confounded Lab Proof Plan

### Rollout Order (One Change per Arm)

1. **Step 0 (Baseline & Telemetry):** Instrument `v4.1-SS` on 10–12 frozen bugs (3–4 Trap/By-Design, 3 Regression/Attribution, 3 Timing/Raw-Log, 2 No-Log/Inconclusive; **≥ 4 strictly held out**). Record full cost split (`output / cache_read / cache_write`), cache-rewrite count, calls/finding, and blind dual-graded **Verdict (0–8)** + **Evidence Closure**.

2. **Step 1 (Core Loop + Guardrails):** Deploy `AGENTS.md`, `roles/investigator.md`, `roles/verifier.md`, `config/active.yaml`, `budgets.py`, `ledger.py`, and `ledger_gate.py`. Freeze old tools. *Proves timeline + interleaved code/logs + hard caps + counterfactual verifier lift.*

3. **Step 2 (Power Tools + Async I/O):** Add `batch_calls`, `sandbox_client`, `symbol_bundle`, and P0 `async_fetch` wrapper (over existing raw-log backend). *Proves turn-count reduction and zero cache TTL expiries.*

4. **Step 3 (Raw-Log Seek + Follow-Up Mode + Curated Skills):** Add binary-search timestamp seek + per-host cache, 0-worker ledger follow-up mode, and your first 3–5 curated `skills/` (each gated on $\ge 3$ eval scenarios).

5. **Step 4 (Conditional Escalation Only If Needed):** Add 1 MCP-capped (12–16 call) Log Triage Worker (`A5`) *only* if Bug C-class runs still miss 25 min on held-out bugs after Step 3.

### Promotion Gates (Hard Statistical Discipline)

* **Cost & Time:** Paired log-differences across 7+ bugs reliably detect $\ge 25\%$ improvements.

* **Quality Guardrail:** Accuracy must match or beat `v4.1-SS`, Evidence Closure must improve, and **0 overconfident-wrong reports** are allowed on trap bugs (remember: 0 wrong in $n$ runs bounds the true error rate at $3/n$ at 95% confidence—report the bound honestly, and require $\ge 95\%$ empirical accuracy on `High` across 30+ graded runs before enabling any confidence-gated auto-fix or draft verdict).