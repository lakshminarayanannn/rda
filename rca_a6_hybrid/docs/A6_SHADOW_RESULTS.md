# A6 in Practice: First Shadow-Mode Results on Real Incidents

**Date:** 2026-12-09  
**What this is:** Early field results from running the A6 design in `rca_a6_hybrid/` (one Investigator, one fresh adversarial Verifier, a ledger, server-computed confidence, bounded repair) in shadow mode on 3 real software incidents, side-by-side against an existing 10–14 agent RCA pipeline.  
**Status:** Preliminary (`3` incidents, `1` run per arm, `1` non-blind reviewer). Sufficient to expose structural failure mechanisms (F1–F4), not sufficient to claim general statistical effect sizes.

---

## 1. Setup

- **A6 arm:** One Investigator session runs the entire investigation, then one fresh-context Verifier reads the ledger and re-reads cited evidence. Rule: at most one targeted re-check; after a second failure, publish with gap stated and confidence capped; zero rework loops on `INTERPRETATION_DISPUTE`.
- **Baseline arm:** Phased multi-agent pipeline (Orchestrator -> phase-specific Investigators -> Validator -> Summarizer). When the Validator fails checkpoints, it writes **specific remediation tasks**, a fresh Investigator executes them, and the Validator checks again (up to 2 loopbacks).
- **Held constant:** Same frontier model at `xhigh`, same atomic tools, same evidence, started within `1 s` of each other.
- **Incidents (anonymized):**
  - **Incident A:** Native crash in a desktop UI process when opening a specific view; no crash dump or tool-side logs available.
  - **Incident B:** Live monitoring view stays empty; upstream produces results, aggregation step drops them.
  - **Incident C:** Safety guard rejects a request after a successful operation because the request carries a parameter absent from active configuration.

---

## 2. Time and Cost (44 Total Sessions)

| Incident | Arm | Agents | Tool Calls | Wall Time | Cost |
|---|---|---:|---:|---:|---:|
| A | **A6** | 2 | 285 | **31 min** | **`$10.20`** |
| A | Baseline | 10 | 813 | 121 min | `$49.70` |
| B | **A6** | 2 | 335 | **45 min** | **`$17.10`** |
| B | Baseline | 14 | 980 | 150 min | `$57.20` |
| C | **A6** | 2 | 340 | **40 min** | **`$14.70`** |
| C | Baseline | 10 | 843 | 116 min | `$48.80` |
| **Total** | **A6** | **6** | **960** | **116 min** | **`$42.00`** |
| **Total** | Baseline | 34 | 2,636 | 387 min | `$155.70` |

- **Savings:** A6 was **3.3–4.9x cheaper**, **2.7–3.9x faster**, and used **2.5–2.9x fewer tool calls**.
- **Gap vs. simulator (`$1.68` / `9.4 min`):** Real cost was **6–10x higher** and real wall time **3–5x longer**, because shadow mode ran on atomic tools (`285–340` tool calls, Verifier `$3.0–$3.8` checking `22–35` findings, and no `$C^*$` context resets—at least `63–68%` of A6 spend was prompt cache).

---

## 3. Quality Outcome & Four Failure Modes (F1–F4)

| Incident | Better Report | Summary |
|---|---|---|
| B | **Tie** | Same root cause, code site, counts, and confidence (`Medium`). A6 explained mechanism more clearly; Baseline also named the exposing change. |
| A | **Baseline, slightly** | Both `Low` and blocked on missing dump. Baseline kept exact fault offset, pinned revisions, and all `16` evidence requests; A6 dropped the fault offset and showed `5 of 22` gaps. |
| C | **Baseline** | Baseline traced **where the unexpected parameter came from** (earlier op copied it into shared state; later request replayed it). A6 left the owner undetermined and proposed changing the guard, which works as designed. |

- **F1 (Verifier overturned finding, zero remediation):** On Incident C, A6's Verifier caught the wrong `"by design"` verdict (`confirmed 23, contradicted 4, disputed 7, unverifiable 1`) and reopened a rival (`guard runs too early`), but A6's `"zero rework loops"` rule led the Investigator to adopt the unverified rival and publish with `0` re-checks. Baseline's Validator wrote concrete remediation tasks (`"trace every writer of the parameter in shared state"`) and found the true root cause in 2 rounds (`~55 min` / `~$25` extra).
- **F2 (No `input_provenance` obligation):** None of `("code_site", "intent", "attribution")` required identifying who wrote an unconfigured/stale value before onset.
- **F3 (`attribution` left open at Medium):** Unrelated file commits or unregistered history probes let Incident B stop at Medium without checking the pinned lines' commit history.
- **F4 (Renderer dropped verified facts & cut gaps):** Verified fault offset (Incident A) was omitted from the report and actionable gaps were truncated (`5 of 22` on A, `4 of 14` on C).

See **[`../A6_1_MASTER_SPEC.md`](../A6_1_MASTER_SPEC.md)** for the full unified A6.1 fix specification, and run `python3 rca_a6_hybrid/simulation/incident_c_replay.py` to watch A6 vs A6.1 execute Incident C end-to-end.
