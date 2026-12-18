# Ledger-mediated agent coordination

**Research proposal and offline example.** A6.1 remains the target. The [A6.2-BPF pilot](../../A6_2_BLIND_PARALLEL_FALSIFIER_SPEC.md) keeps its original arms and promotion criteria. This experiment introduces no live agent, calls no model, and changes no MCP policy.

## Try the failure case

From the repository root, run with Python 3.10+ and the standard library.

```sh
cd rca_a6_hybrid/simulation/ledger_coordination
python3 board.py
python3 -m unittest -v
```

A timeout looks like a timer defect. The reviewer requests the last writer of the timer input. A log appears to answer that question. A later process-ID check shows the log belongs to another process. Watch `q1` appear, disappear and return. The timer theory remains a proposal. No fix is authorized.

The distinction matters. If the **answer** loses its support, reopen the question. If the **premise** disappears, retire the dependent question and reassess the remaining branches. Historical records stay available in both cases.

## Where the current system ends

| Existing capability | Proposed extension | Why it might help |
|---|---|---|
| [A6.1](../../A6_1_MASTER_SPEC.md) identifies open causal hops and limits repair | Give each probe a stable identity and dependencies | Reuse a valid answer, reopen a stale one |
| [A6.2 primitives](../../mcp_server/policies/a6_2_pilot_primitives.py) provide leases, inventory dispatch, blind projections, bounded waits and gate checks | After merge, route changes to the responsible role using a cursor | Reduce repeated context without compromising blind discovery |
| A6.2 compares predeclared orchestration arms | Separately test choosing the next probe or worker from unresolved questions | Spend concurrency only on independent work |
| [OSS lab](../../../oss_parallel_lab/README.md) has live trace examples | Replay recorded events before commissioning more runs | Test mechanics cheaply, then measure decisions live |

Use explicit arm names in data. The lab calls Continuous Watch “Arm 3” while the BPF v2 specification uses “Arm 3” for Equal-Budget Solo. Use the latter as the budget control.

## Communication contract

```mermaid
flowchart TD
    I[Investigator] --> M[Controlled merge]
    B[Blind Falsifier] --> M
    M --> L[(Versioned ledger)]
    L --> Q[Open questions]
    Q --> S[Select next probe]
    S --> W[Leased worker]
    W --> L
    L --> G[Fresh Gate on frozen version]
    G -->|Unresolved and budget remains| Q
    G -->|Checked result or abstention| R[Report]
```

**Before merge** keep the blind worker on its existing server-derived projection. Never forward Investigator events, queue order, counts, timing hints, or task titles through a shared subscription. A worker that receives a targeted challenge has left the blind role. Record the transition and preserve its sealed first answer.

**After merge** agents communicate through durable entries. A notification carries an authorized cursor or wake-up hint. The reader retrieves permitted changes plus required dependencies and commits its cursor only after processing. A lost notification is recoverable by reading from the last cursor. Start a fresh verification context with the existing server-materialized packet.

| Event | References in the example | Meaning |
|---|---|---|
| OBSERVE | Receipt ID in value | Pointer to an observation |
| PROPOSE | Observations or earlier proposals | Candidate explanation |
| CHALLENGE | One proposal | A specific weakness |
| REQUEST | One challenge | A runnable probe with a scoped fingerprint |
| RESOLVE | Request and observation | Candidate answer to that probe |
| REFUTE | Target and correcting observation | Already adjudicated correction supplied by replay |

[board.py](board.py) models one trusted writer, one frozen case and an in-memory ordered log. Equal event keys require identical content. Only pending fingerprints are deduplicated. References point backwards, so one forward pass propagates invalidation. Each dependency is required. Encode independent support as separate proposals. A correction is terminal for that record. Reintroduce corrected facts under new IDs.

**Boundaries.** The demo uses synthetic receipt labels. It checks structure only. Actor names are untrusted strings outside this fixture. It has no authentication, durable storage, live subscriptions, leases, causal adjudication or confidence calculation. An empty queue can mean that every premise failed. Never map it to VERIFIED.

## Proposed live integration

1. **Transport.** Bind events to authenticated role, run, incident, snapshot, replay cutoff and ledger version. Validate immutable call receipts, literal spans and evidence class before accepting observations. Keep code behavior separate from observed runtime facts. Fingerprint normalized tool, arguments, scope and snapshot. Recheck authorization before reuse. Keep unavailable data distinct from negative findings.
2. **Concurrency.** Claim work atomically with an expiring lease and fencing token. Reject late writes from expired owners and recheck dependencies against the current version. Deduplicate retries by event ID. Attach multiple interested questions to a shared probe and deliver results only to authorized readers. Reserve gate budget before scheduling workers.
3. **Editable policy.** In role instructions, require a challenge to name the disputed link, distinguishing test and expected outcomes under each rival. Route interpretation-only disputes to uncertainty reporting. Keep scoring, materiality and activation thresholds in swappable policy/configuration. Preserve existing repair limits. Do not count repeated views of the same receipt as independent support.
4. **Final decision.** A resolution answers one question. Require fresh verification and version-bound checkout before publishing. If the leader changes, recheck the whole chain. Recheck changed dependencies for a stable leader. Surface missing evidence, abstain on unresolved ownership and withhold unsafe fixes.

### Example role instructions for a future trial

- Investigator — publish the narrowest supported causal link. Name a rival and the observation that would change your conclusion.
- Reviewer after merge — request a runnable read when a material link lacks evidence. Check process, timestamp and upstream writer before attributing failure to a guard.
- Worker — return a receipt or a precise coverage gap. Stop when the assigned probe is answered or its lease expires.
- Fresh Gate — independently test the current causal chain against the source packet. Reject unsupported ownership even when every worker agrees.

## How many agents?

Keep one active investigator for a serial dependency chain. Consider another worker when two probes can start now, access distinct evidence and could independently change the decision. Keep the final verifier separate. Count active concurrency, total sessions and peak context separately.

For eligible actions compare expected reduction in wrong-decision loss less weighted incremental dollars and critical-path seconds. Include context handoff, repeated evidence and correlated failures. A read already in flight rarely justifies another worker. Until estimates are calibrated, use the simple independence rule above as a baseline. Log alternatives and costs. Hard safety gates dominate any score. No universal agent count or optimality claim follows.

## Evaluation with a spending limit

1. **Fixtures first.** Run [the tests](test_board.py). Next add crash recovery, expired lease races, stale checkout and a blind-view noninterference test before wiring live notifications. Vary the hidden leader while holding the authorized input fixed. The blind worker's observable output from transport should remain identical.
2. **Recorded traces.** Map existing tool receipts and timestamps to events where possible. Measure duplicate eligible reads, bytes delivered, invalidated answers and time to first actionable challenge. Mark missing fields unknown. Replay cannot recover an unchosen probe's result or establish accuracy gains. Simulate task depth, independent branch count, error correlation and overhead with paired seeds before buying inference.
3. **Separate follow-up trial.** Freeze the BPF pilot first. Compare unchanged BPF, BPF plus post-merge deltas, then deltas plus adaptive worker activation. Include Leased Serial and Equal-Budget Solo controls. Hold model, artifacts, cutoff, total budget and gate rules fixed. Pair by incident and repeat. Cap total spend in advance. End the trial when the cap is reached and report incomplete comparisons.
4. **Decision.** Use the existing [section 8 promotion rules](../../A6_2_BLIND_PARALLEL_FALSIFIER_SPEC.md) as minimum safeguards. Blind-grade owner, cause and proposed fix. Stop for any high-confidence wrong diagnosis or wrong fix. Report paired incident-level changes, uncertainty, abstentions, p50/p90 latency, cost, tokens, peak workers and duplicate calls. Repeats of one incident are correlated. Prefer the simpler policy if evidence is inconclusive.

## Research behind the choices

These sources motivate experiments. Results on math, finance and software benchmarks do not establish RCA gains.

| Source | Design lesson and limit |
|---|---|
| [Microsoft Magentic-One](https://www.microsoft.com/en-us/research/articles/magentic-one-a-generalist-multi-agent-system-for-solving-complex-tasks/) | Separate task state from progress and detect stalls. Progress alone cannot establish causality. |
| [Blackboard architecture](https://arxiv.org/abs/2507.01701) | Select work from shared state. In RCA, evidence gates take precedence over consensus. |
| [Sparse communication in multi-agent debate](https://research.google/pubs/improving-multi-agent-debate-with-sparse-communication-topology/) | Test selective routing against broadcasting. Measure omitted dependencies too. |
| [Scaling agent systems](https://research.google/blog/towards-a-science-of-scaling-agent-systems-when-and-why-agent-systems-work/) | Parallelizable and sequential tasks responded differently across 180 configurations. Stratify by dependency depth. |
| [Stellar Colosseum](https://arxiv.org/abs/2609.15983) and [Google's research examples](https://www.research.google/blog/advancing-science-engineering-with-antigravitys-teamwork-feature/) | Retain failed attempts, checks and reusable intermediate results. A proof checker has stronger guarantees than an RCA reviewer. |
| [The Station](https://arxiv.org/abs/2608.23691) | Explore reusable discoveries across sessions. Carry only reviewed, scoped strategies across incidents. |
| [Agent Hunt](https://arxiv.org/abs/2603.06737) | Turn unresolved proof obligations into claimable tasks. Test simple leases before considering a marketplace. |
| [Heavy-vehicle RCA](https://arxiv.org/abs/2611.23294) and [Diviner](https://arxiv.org/abs/2610.21281) | Reuse scoped telemetry and evaluate groundedness against reviewed outcomes. Measure local costs independently. |
