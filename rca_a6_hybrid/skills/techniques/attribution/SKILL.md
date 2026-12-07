---
name: attribution
description: Separates mechanism diagnosis from introducing-change attribution and proves whether a commit, PR, build, or config change reached the affected host before observed onset. Load before blaming any change and to satisfy the attribution obligation.
---
# Technique: Introducing-Change Attribution & Build Exposure

## When to Use
- Whenever a hypothesis attributes an incident to a recent commit, PR, release, or config change.
- To satisfy the mandatory `attribution` obligation (including proving that nothing changed).

## Procedure
1. **Separate Mechanism from Change:** First confirm *where* the mechanism executes (`code_site`), then ask *what changed* and *whether it reached the affected execution*.
2. **Collect History & Deployed State (Batch up to `{{batch.max_cheap_ops}}` cheap calls):**
   - Query `code_history` on the mechanism files/component for commits, PRs, and branch merges prior to `{{run.replay_cutoff}}`.
   - Query `changes_in_effect` for the exact build SHA, release manifest, and config active on the affected host/cohort at onset.
3. **Verify All Three Attribution Conditions:**
   A change is attributable ONLY if ALL three hold with verified verbatim citations:
   - **(a) Path Touch:** The change modifies the mechanism code site, its direct dependency, or active configuration.
   - **(b) Build/Config Presence:** The change is contained in the exact branch/build or config deployed on the affected host/cohort.
   - **(c) Pre-Onset Exposure:** Deployment or config activation completed **before** the first `incident_observed` onset (and strictly before `{{run.replay_cutoff}}`).
4. **Handle Non-Regression & Unknown-Build Cases Honestly:**
   - **Nothing changed:** Submit a verified `attribution` finding stating the code/config is long-standing; shift investigation to trigger conditions (load, data shape, upstream state, environment).
   - **Multiple candidate commits:** Add a discriminating probe on a code branch or metric affected by only one candidate.
   - **Build identity unknown:** Use source code to determine possible mechanisms, leave `reached_before_onset: unknown`, and record a `missing_build_attribution` gap (server caps confidence at `Medium`).

## Pitfalls
- "Most recent commit to the file" is NOT proof of attribution unless (a), (b), and (c) hold.
- A commit merged only to another branch, or rolled out after onset, is refuted on timing/exposure.
- Never leak or infer from a post-cutoff revert or fix beyond `{{run.replay_cutoff}}`.
