---
name: map-log-to-code
description: Maps a symptom (log template, error literal, stack frame, dump frame, metric, or UI message) to its emitting code at the pinned commit, models possible behavior, and resolves UNSURE predictions. Load at orientation and whenever UNSURE mass triggers an understanding read.
---
# Technique: Map Symptom to Code & Model Behavior

## When to Use
- At S0/S1 orientation to understand unfamiliar code paths before locking hypotheses.
- Whenever `probe_next` flags an understanding read because `unsure` probability mass `>= {{suggestions.unsure_mass_trigger}}`.
- To satisfy the mandatory `code_site` obligation.

## Procedure
1. **Locate Emitting Site (`trace_to_code`):**
   - Strip variable tokens (request IDs, hostnames, numbers, timestamps) and search the exact constant template, error literal, or stack frame at the **pinned commit** (never assume `HEAD` matches deployed code).
   - If the same template is emitted from multiple call sites, list all sites and add a probe to identify which site ran.
2. **Inspect Context Serially (`symbol_bundle`, `code_probes_batched: {{batch.code_probes_batched}}`):**
   - Retrieve function definition, direct callers, direct callees, and recent git blame in ONE call.
   - Walk at most one hop up (callers) or down (callees) when a live hypothesis requires it.
   - Capture: trigger conditions, state mutations (locks, queues, caches, flags), error handling (retry, fallback, swallow, raise), companion log lines on the same path, and intent markers.
3. **Separate Understanding from Runtime Evidence:**
   - Call `behaviour_add` to record what the code *can* do (`intended: yes | no | unclear`). Behaviour entries are NOT findings and NEVER enter the timeline.
   - Submit yes/no code-site facts (e.g., guard present/absent at pinned commit) with `evidence_class: code_behaviour` and `satisfies: [code_site]`.
4. **Spawn Follow-On Probes & 2-Step Prerequisites (`lookahead_depth: {{suggestions.lookahead_depth}}`):**
   - Use companion logs, metrics, or state checks found in the code to register high-EIG `incident_observed` probes.
   - If a decisive probe requires first locating an operation ID, lock owner, or config key, register the prerequisite probe and link `requires: [P_prereq]` so 2-step lookahead scores the pair jointly.

## Pitfalls
- Proving a function *can* deadlock (`code_behaviour`) does NOT prove the incident thread *was* deadlocked (`incident_observed`).
- Never batch speculative `symbol_bundle` reads — let each code read sharpen the next question.
