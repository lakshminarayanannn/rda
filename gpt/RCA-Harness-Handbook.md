# A practical reference for AI-assisted root cause analysis

**Design recommendation for a managed agent harness with source-code and log-analysis tools**  
**Revision 1.0 · December 6, 2026**  
**Companion:** [ALGORITHM.md](ALGORITHM.md) contains the complete investigator role instructions. This reference is for the engineer who owns the harness. Load the companion into the investigator session and keep this longer document available to maintainers.

## 1. The design I would ship

**Use one investigator to maintain a partial incident timeline, understand system behavior, and choose the next piece of evidence. Give one fresh verifier a bounded opportunity to disprove the proposed cause. Store the evidence and decisions outside both sessions.** Keep the tool server responsible for repeatable reads, evidence references, budgets, and report assembly.

Start from whatever arrived. A vague ticket may justify clarifying what failed. A precise error and build can take you straight to source. A dump showing a blocked thread can be more valuable than a day of logs. A log line can reveal a branch whose handling is visible only in code. The central decision recurs after every meaningful finding: **what can I learn next that would change which explanation I believe or how strongly I can state it?**

Your timeline idea belongs at the center. Create the timeline when the case opens, even if it says only “operator reports startup failed.” Develop it throughout the investigation. Building a complete timeline before reading code can waste as much time as exhaustively reading logs. Code often explains which events matter, and missing event order can be exactly what prevents a diagnosis.

### What changes from your setup

| Current behavior | Proposed change | Reason and observable benefit |
|---|---|---|
| Intake regularly sends the case through log analysis and then code analysis. | Keep case creation. Replace both analysis phases with one investigator loop using either capability at any time. | The next read can depend on the previous finding. Measure useful evidence obtained per serial model turn. |
| The investigator can collect material before articulating the uncertainty. | Carry a current question, a partial timeline, and the live explanations in the case record. | An engineer can see what the next read is intended to resolve. Detect redundant reads in replay. |
| The validator may send a case through both phases again. | Review the causal claims. A repair identifies the exact claim and any dependent claims invalidated. | Local errors get local repairs. A wrong-build diagnosis still receives a scope-wide recheck. |
| Report writing can consume a separate open-ended session. | Render the checked facts and use a short prose pass only if needed. | Track time from settled evidence to report delivery and count claims introduced during writing. |
| Follow-up questions may start a fresh investigation. | Reopen the same incident record and check which earlier claims still apply. | A question about a known timestamp is a lookup. A question about a different build creates new work. |
| Skills might become many incident-specific workflows. | Expose a catalog of techniques and component knowledge. Resolve a skill against the investigator’s current question. | Updating the investigation strategy has one edit location. Adding domain expertise stays local to a skill. |

### What success means

First minimize consequential wrong diagnoses while maintaining useful coverage. A system that abstains on every incident has zero wrong confirmations and zero confirmed coverage. Among versions with acceptable quality, choose the lower-cost version that meets your latency target. Track the slow tail alongside the median. If the cheaper policy has worse tail latency, show the tradeoff explicitly.

Your earlier proposals used a median cost in the $4–$6 range and a stretch time of 25 minutes. Use them as planning targets until incident replays establish what your workload can support. Define in advance whether the time goal applies to the median, p90, or a specified fraction of final reports. A status update and a verified final report are different milestones.

**Contents.** Sections 2–3 cover the evidence and design choices. Sections 4–7 describe the harness, algorithm, ledger and skills. Sections 8–10 cover review, realistic incidents and efficiency. Sections 11–13 give the evaluation, migration, and maintenance plan. The appendix contains a sample report and adoption checklist.

## 2. What the research supports

### Production engineering accounts

| Source | What was actually reported | What I would take into your harness |
|---|---|---|
| OpenAI, Performance Factory, November 2026 | The team checks onset, affected requests and rollout exposure, then examines whether source behavior accounts for the incident. A fresh reviewer caught a proposed dependency cause that had recovered while failures continued. In a manual sample, 70 of 100 suggested causes were graded accurate. | Give the verifier incident chronology, the strongest rival and access to raw evidence. Grade whether the explanation covers persistence and recovery. The reported 70% describes that sample and workflow. [Engineering account](https://openai.com/index/how-openai-performance-factory-keeps-chatgpt-fast/) |
| Datadog, Bits investigation redesign and Scout, late 2026 | Datadog reports improvements from changing orchestration, tool execution and model choices. Its investigation tools can combine data operations behind a single model call. The subsequent Scout release also changes the economics through specialization. | Test server-side joins and a simpler loop under your fixed model. Comparing your costs with an end-to-end system that also changes the model would confound the result. [Redesign](https://www.datadoghq.com/blog/bits-investigations-cost-speed-accuracy/) · [Scout](https://www.datadoghq.com/blog/ai/introducing-scout-sre-specialized-model-bits-ai/) |
| Datadog, SRE evaluation platform, April 2026 | Each evaluation case includes a hidden root-cause label and a snapshot of signals available during the incident. Their team describes improvements in one class of investigation that caused regressions elsewhere. | Preserve the original evidence surface and distractors. Score several incident families every time the algorithm changes. [Engineering account](https://www.datadoghq.com/blog/engineering/bits-ai-eval-platform/) |
| AWS DevOps Agent | AWS describes investigating with system context, competing explanations and evidence, using several specialized capabilities. | Keep a durable investigation record and use topology to identify relevant dependencies. Your agent count deserves its own experiment given the overhead you observed. [Architecture](https://aws.amazon.com/blogs/devops/how-aws-devops-agent-uses-multi-agent-reasoning-to-find-root-causes/) |
| Microsoft Azure Functions incident investigations | The team describes the maintenance burden of specifying detailed workflows and how engineers contributed skills, tools and domain material to an adaptable investigation environment. | Make component expertise easy to add. Give the agent freedom to follow an unexpected dependency across components. [Case study](https://techcommunity.microsoft.com/blog/appsonazureblog/from-coding-agents-to-cloud-automation-ai-assisted-customer-related-incidents-in/4516112) |
| Google SRE, Effective Troubleshooting | The chapter uses system knowledge, hypotheses, reduction and tests to narrow a failure. A reproducible input makes controlled comparisons easier. | Ask what a successful operation looks like at each relevant boundary. An early inexpensive read may be valuable simply because it identifies the boundary to test. [SRE book](https://sre.google/sre-book/effective-troubleshooting/) |
| Anthropic, Messages API migration | A controlled migration offered opportunities to compare implementations and validate behavior under realistic traffic. That setting supplies experimental controls many production incidents lack. | When a comparable isolated reproduction exists, use it to check mechanism. State the remaining differences between test and incident. [Engineering account](https://www.anthropic.com/research/migrating-api-to-rust) |

### Diagnostic algorithms and agent benchmarks

| Source | Finding or scope | Design implication |
|---|---|---|
| de Kleer and Williams, *Diagnosing Multiple Faults* | Model-based diagnosis uses predicted behavior to choose informative measurements and allows interacting faults. Their setting included a known component model. | Borrow the question “which measurement separates the candidates?” Software investigators often discover the candidates and available measurements as they read. A fixed probability table is a stronger assumption. [Paper](https://doi.org/10.1016/0004-3702(87)90063-4) |
| Inquest, November 2026 preprint | On a log-guided code-localization benchmark, its staged system reported 53.8% top-1 changed-function localization, 14 percentage points above a freer agent loop using the same model and tools. The reference target comes from the eventual fix. | Structure matters. When the question really is “which function should I inspect?”, a bounded localization procedure is attractive. Incident causality also requires linking the behavior to this occurrence. Evaluate both outcomes separately. [Paper](https://arxiv.org/abs/2611.19554) |
| LATS-RCA, 2026 | Reflection-guided tree search explores multiple microservice hypotheses. The authors report lower accuracy and higher computational cost in their more complex production setting than in the smaller evaluation system. | Keep alternatives alive. Consider explicit tree search as an escalation for persistent ambiguity if a replay shows it adds value at your cost. [Paper](https://arxiv.org/abs/2605.03505) |
| RCAEval, Cloud-OpsBench and ORCA-bench | These benchmarks examine different parts of diagnosis, including telemetry-based fault localization and agentic on-call investigations. Their evidence surfaces and expected outputs differ. | Public benchmarks can exercise methods and expose failure modes. Local incident-era replays must decide whether your agent can explain the particular builds, machines and workflows you operate. [RCAEval](https://arxiv.org/abs/2412.17015) · [Cloud-OpsBench](https://arxiv.org/abs/2603.00468v3) · [ORCA-bench](https://arxiv.org/abs/2607.28545v3) |
| Google Research, scaling agent systems | Their controlled evaluation found that the benefit of additional agents depended on task properties, including how easily work could be separated. | Parallel tool reads are the first parallelism to test. A second investigator needs a disjoint question, an evidence contract and a measured advantage after handoff costs. [Study summary](https://www.research.google/blog/towards-a-science-of-scaling-agent-systems-when-and-why-agent-systems-work/) |

### Harness and skills research

- **A small entry point.** OpenAI describes keeping repository guidance navigable and placing detailed knowledge near its subject. Give a role the instructions needed for its job and links to deeper material. This makes it practical to change one policy and review its diff. [OpenAI harness engineering](https://openai.com/index/harness-engineering/)
- **Stable workflow around adaptive reasoning.** Anthropic distinguishes code-directed workflows from agents that choose actions using feedback. Your case lifecycle is predictable. The investigative path often becomes apparent only after an observation. Those two facts justify a small controller around an adaptive investigator. [Building effective agents](https://www.anthropic.com/research/building-effective-agents)
- **Progressive loading.** Agent Skills defines a named folder with a `SKILL.md`, discovery metadata and optional scripts or references. Expose concise descriptions early and load details when the question warrants them. [Agent Skills specification](https://agentskills.io/specification)
- **Skill quality varies.** The SkillsBench project reports an average improvement with curated skills in its evaluated configurations. Its published results are benchmark- and version-dependent. A skill that helps one incident class may send another down the wrong path. Pair each new skill with positive and misleading-match cases. [Project publication](https://www.microsoft.com/en-us/research/publication/skillsbench-benchmarking-how-well-agent-skills-work-across-diverse-tasks/)
- **Retrieval has a cost.** SkillSeek evaluates candidate retrieval at marketplace scale and reports competitive results using conventional retrieval methods under its tested conditions. A small internal catalog can start with names, descriptions and exact component keys. Add more retrieval machinery when selection failures or context cost become measurable. [Preprint](https://arxiv.org/abs/2609.38822)

### Your own evidence has a different status

The following observations come from the supplied RCA material. I did not independently replay the cases or audit billing exports. They are useful for choosing experiments.

| Reported observation | Engineering decision it supports |
|---|---|
| An older serial baseline reportedly took about 152 minutes at the median and about $52.50. The review loop reportedly triggered on 87% of runs. | Instrument and remove broad reinvestigation first where it repeats verified work. Compare against your strongest current baseline as well as this historical one. |
| The newer sequential-plus-review examples were roughly 47–85 minutes and $9.70–$14.70. One writing session reportedly took 34 minutes. | Measure investigation, review, repair and writing separately. A few cases establish possible bottlenecks but cannot estimate production p90. |
| Raw fetches reportedly averaged about 517 seconds; indexed queries were much faster. Some helper sessions reportedly made 71–207 tool calls. | Instrument blocked time and bytes for raw reads. Try scoped reads, useful overlap and server batching before adding reasoning workers. |
| Follow-ups reportedly reran the full chain in 20 of 25 cases. | A saved verified ledger gives an immediately testable improvement. Label a follow-up by whether it changes a fact or simply requests an explanation. |
| The supplied simulations produce different outcomes as assumptions about batching, prediction accuracy, and reviewer errors change. One blueprint forecasts roughly 20 minutes and $3 under favorable assumptions. | Use simulations for sensitivity analysis and experiment selection. The validation claim for your product must come from incident replay or observed production outcomes. |

Earlier designs differed on universal log prefetch, mechanical scoring, polling cadence, and worker counts. These are real decisions with different costs. I would settle them using the conditions below, with the fixed model and effort level held constant.

## 3. Why this algorithm over the alternatives?

| Option | Useful property | Where I would use it |
|---|---|---|
| Fixed logs → source → validator | Easy to instrument and reproduce. Some localization tasks have a predictable evidence sequence. | Keep it as the baseline. Retain a well-tested fixed procedure inside a narrowly applicable skill. |
| Unconstrained agent with all tools | Flexible when a novel issue crosses component boundaries. | Keep flexible tool choice. Add evidence state, explicit alternatives, bounded resources and independent review so the resulting claim can be checked. |
| Parallel log agent and source agent | Can reduce latency if both questions are useful and independent. | Start with one model that sees both evidence streams. Test a specialist only where expensive work genuinely overlaps and its output survives integration. |
| Ranked fixed hypothesis table | Reproducible scoring when failure classes and diagnostic likelihoods are known. | Suitable for well-characterized subsystems with empirical priors and tests. New software behavior often changes the hypothesis set mid-run. |
| Breadth-first search, exhaustive tree search or MCTS | Can recover an overlooked explanation. | Escalate on recurring hard cases with genuine branches and explicit budgets. First measure whether one investigator retaining rivals already catches them. |
| Dynamic, evidence-guided investigation with bounded review | Can learn system behavior, choose a discriminator, repair scoped errors and finish with a useful unresolved question. | My default for your mixed incident population. Its chief risks are bad initial hypotheses, premature stopping and overconfident interpretation. The ledger and reviewer are designed around these risks. |

“Best next check” is a practical heuristic. Even with known likelihoods, a greedy information-per-dollar rule can miss a cheap two-step path. Finding a request ID may provide little direct diagnostic information yet unlock the decisive trace. Give the model room to select such prerequisites. Avoid fabricated posterior probabilities. If you later have calibrated probabilities for a closed fault family, test a numerical selector against this baseline on that family.

## 4. Harness ownership and files

| Path in the proposed harness | Responsibility | Example edit |
|---|---|---|
| `AGENTS.md` | Short map of roles, ledger access, skills, and tool entry points. | Point to the canonical algorithm when loading the investigator. |
| `roles/ALGORITHM.md` | The supplied companion. Sole authority for the investigator’s diagnostic procedure. | Improve next-check selection or how the investigator handles a missing baseline. |
| `roles/verifier.md` | Reviewer objective, evidence access and outcome contract. | Improve how the reviewer challenges the strongest competing cause. |
| `skills/<name>/SKILL.md` | Technique or component knowledge with applicability and limitations. | Teach how acquisition retries reuse operation IDs in a particular release. |
| `workflow.py` | Open, resume, investigate, review, bounded repair, render and close. | Change which cases need a new review on follow-up. |
| `mcp_server/` | Read tools, stable evidence references, ledger writes, quota enforcement and deterministic checks. | Return coverage metadata when a log range is only partially available. |
| `config/default.yaml` | Operational parameters and versions. Keep numeric budgets and limits in one place. | Change allowed tool calls or elapsed time for a profile. |
| `evals/` | Cutoff-aware incident fixtures, graders, paired-run summaries and skill-selection tests. | Add a regression where the last warning is a handled retry. |
| Per-incident case storage | Persistent record and artifact pointers, keyed by incident and run version. | Resume a case after a reporter supplies a build identifier. |

These paths are a logical layout. The managed platform can call MCP endpoints for state transitions and checks. Use the persistence and scheduler you already have. In particular, an MCP read quota bounds work your server actually serves. It cannot guarantee the model’s total billed tokens or interrupt an idle platform session. Measure those at the runtime boundary; enforce a deadline there if the platform exposes one.

**Why there is an algorithm file this time.** You explicitly want a deployable file and a human reference. Install the companion as the investigator role itself. A platform that expects `roles/investigator.md` can give it that name or reference the same source at packaging time. Maintaining both as independently editable copies would create drift.

**Session startup.** Supply the active role, incident identifier, case snapshot or ticket, available tool/skill descriptions and remaining budget. A case may start with zero attachments. Inventory already-known artifact handles cheaply. Request richer data on demand. A mandatory full log bundle would quietly restore your old phase ordering.

**A practical maintenance rule.** Ask who can establish the fact. The model interprets a call stack. Code can verify that the cited stack frame exists in the stored dump. The runtime can enforce a permitted operation count. A domain skill can document why a particular frame often appears during normal shutdown. Keeping these responsibilities distinct makes failures easier to debug.


## 5. The algorithm in detail

### Step A. Establish the claim the ticket is asking you to explain

Capture the observed deviation at the narrowest useful scope. “Acquisition is slow” might mean time to first frame, duration of the exposure, UI response time, or a throughput regression. If the ticket already provides a reproducible input, build and expected behavior, start there. If one fast read resolves the ambiguity, take it. If only the reporter can clarify which operation failed, ask a specific question and preserve the case.

The earliest abnormal event currently visible is a candidate onset. The alert timestamp is a detection time. The oldest available record is a coverage boundary. Record these separately. A telemetry outage can make the first retained failure look like the onset of an incident that started hours before.

### Step B. Build two kinds of understanding

1. **Incident history.** What was reported or observed in this occurrence? Use evidence identity, a time or relative ordering, and a coverage note. Two components writing at 10:03 may be reporting different requests.
2. **System behavior.** What does the relevant code, configuration, protocol, or contract allow? Which branch handles this input? Can handling the warning still violate the caller’s deadline? Can another subsystem emit the same message?

Interleave the two whenever each can inform the other. If source shows the same warning is emitted from three sites, look for the field that distinguishes those sites. If a trace shows a version-specific handler, inspect that handler on the deployed revision. If a stack excludes two branches immediately, drop them. Persist just the facts and decision rationale an engineer would need to resume.

### Step C. Generate and revise explanations

A useful hypothesis predicts what the investigator would observe. “A regression in the imaging pipeline” is too broad. “Frame 2 waited behind a stale completion token after frame 1 was canceled; the worker would be blocked on completion even though the device is idle” gives a testable mechanism. A credible rival might be a device operation that actually is still running. An idle-device read and worker stack for the same acquisition could separate them.

An early case may support only a question. Do an orientation read before inventing rivals. Once there is a leader, seek the most credible alternative that would matter to the verdict. Consider configuration, input, a failure elsewhere, expected behavior, or two conditions that combine. Distinguish “this warning is expected” from “the entire incident was expected.” Reopen a discarded explanation if its disqualifying evidence becomes unreliable.

### Step D. Select the next check

Use this decision order as guidance. The examples are deliberately specific so a maintainer can tell good execution from rote compliance.

| Question | Example decision |
|---|---|
| What result would change the conclusion? | If a timeout actually recovered on the affected operation, move from “device timed out” to investigating the next deadline or failure. |
| Does the check cover the affected execution? | Prefer a captured stack on the affected host to a broad stack search across other builds. |
| What could each plausible result establish? | A matching stack may localize the block. An empty search is informative only with adequate capture coverage. |
| Can a cheap prerequisite unlock a definitive read? | Resolve an acquisition ID from an existing trace index before requesting raw files for the entire machine. |
| What are the marginal cost and wall time? | Reuse an existing dump now. Start a narrow slow fetch concurrently if either result will be useful. |
| Is there useful work to do while waiting? | Read the deployed function for its timeout semantics while the server fetches the specific request window. |
| Could a single targeted question settle it? | Ask which build ran on the affected host when the answer determines whether the candidate code was deployed. |

**A small numerical example, illustrative only.** Suppose an indexed check takes 5 seconds and can answer whether the retry succeeded in 3 out of 4 comparable cases. A complete raw read takes 120 seconds and answers every case. If both produce equally trustworthy answers when successful, indexed-first averages `5 + 0.25 × 120 = 35` seconds of serial work. If the index systematically drops the failures you care about, its apparent success rate from other cases is irrelevant. If an existing dump already answers the question, its marginal acquisition cost may be smaller still. The purpose of the arithmetic is to decide which measurements to collect locally.

### Step E. Determine what changed after the read

For each important result, record one observation, its provenance and which open explanations it changes. A warning followed by a successful same-operation retry weakens a claim that retries were exhausted. It leaves open a timeout in a different operation and a caller deadline that expired before recovery. Updating the record this way prevents the next turn from seeing only the word “timeout.”

A missing result has three common interpretations. The query may have failed. The event may have gone unrecorded. Or the event was genuinely absent within a complete observation window. Tool coverage and system behavior determine which interpretation is justified.

### Step F. Stop at a defensible result

| Verdict | Minimum meaning | Good wording |
|---|---|---|
| **Confirmed** | The material chain for the stated scope is supported by incident-linked evidence, a serious rival has been challenged, and the independent review supports that scope. | “On acquisition A17 the controller rejected completion because its token belonged to the previous acquisition. The capture contains both token values and the deployed comparison path.” |
| **Likely** | One mechanism fits the observations better than the alternatives. A specific material inference or exposure gap remains. | “The worker was waiting on the device when sampled. An overdue device response is likely; the missing device-side completion record prevents attribution to firmware.” |
| **Inconclusive** | The available evidence cannot distinguish plausible causes or establish the requested scope. | “The UI stopped responding. The deployed handler can block on a lock or a device. A thread dump captured during the freeze would distinguish them.” |

“Expected behavior” is a possible finding, independent of verdict strength. A known configuration can fully explain an intentional rejection, while the question of who selected that configuration remains unresolved. Confidence attaches to the specific sentence being asserted. A confirmed symptom can coexist with an inconclusive root cause.

### Controller pseudocode

This is design pseudocode. The companion is the actual investigator instruction file. Keep only the lifecycle and enforceable contracts in controller code.

```python
def run_case(request, services):
    case = services.open_or_resume(request)
    investigator = services.investigator(case.policy_version)

    while case.can_investigate():
        decision = investigator.next_action(case.compact_view())
        if decision.kind == "submit_candidate":
            case.record_candidate(decision)
            break
        if decision.kind == "finish_inconclusive":
            case.record_gap(decision)
            break
        if decision.kind == "request_observation":
            case.record_missing_observation(decision)
            if case.has_independent_work():
                continue
            return services.save_pending_case(case)
        result = services.execute_scoped_read(decision, case.budget)
        case.commit_observations(result, investigator.interpret(result, case))

    if case.has_candidate():
        checks = services.check_artifacts_and_scope(case)
        if checks.usable:
            review = services.fresh_review(case.review_packet())
            services.apply_review(case, review)  # bounded repair and recheck
        else:
            services.repair_or_downgrade(case, checks)
    elif not case.has_recorded_gap():
        case.record_inconclusive(case.stop_reason(), case.open_questions())

    return services.render_checked_state(case)
```

In a managed agent loop, interpretation can ride in the next tool call as a ledger update. The pseudocode describes two logical decisions; it need not cost two extra model invocations. An independent review failure or a repair that runs out of budget leaves the candidate provisional. A pending case follows your existing timeout policy and can close with an explicit gap.

## 6. A ledger engineers can audit and agents can resume

A ledger is a small structured incident record. It earns its keep when another engineer can tell which observations support the conclusion, which assumptions remain, and what to do next. Full logs and transcripts belong in artifact storage. Preserve enough identifiers to resolve evidence after a session ends.

| Record | Minimum useful fields | Why each exists |
|---|---|---|
| Scope | Incident ID, operation or affected cohort, environment, build or unknown, time window, replay cutoff if applicable | Stops conclusions from silently moving to another request, machine, release or future evidence window. |
| Evidence | ID, source, stable artifact version, exact locator, content type, event time if known, available-at time for replay, coverage and origin | Lets a verifier resolve a line, frame, diff or reported statement; exposes missing coverage and duplicate evidence. |
| Timeline | Event ID, concise event, reported/observed/inferred, time or interval if known, clock domain, operation ID, evidence or parent claims | Supports a partial order without inventing time. An inferred link remains visible as an inference. |
| Hypothesis | ID, mechanism, prediction, potential refuter, status, evidence for and against | Supports backtracking and exposes equally compatible rivals. |
| Causal claim | ID, subject and scope, one material claim, evidence IDs, dependency IDs, unresolved qualifications | Enables targeted invalidation. An engineer can distinguish a wrong commit from a wrong mechanism. |
| Work state | Current question, completed check fingerprints, pending job handles, missing sources, remaining budget, policy and tool version | Supports restart, deduplication, and a predictable response to slow or failed tools. |
| Review and decision | Reviewed revision, verdict per material claim, disputed or invalid claims, reviewer evidence, final stop reason | Prevents an old review from approving a later changed claim. |

**Illustrative fragment.** This is deliberately a partial record. The stored observation is narrow enough for another reader to verify.

```json
{
  "case_id": "EXAMPLE-17",
  "scope": {"operation": "A17", "build": "b421"},
  "events": [
    {"id": "T1", "type": "reported", "event": "Start appeared frozen", "evidence": ["ticket#comment-1"]},
    {"id": "T2", "type": "observed", "event": "UI thread sampled in acquire_lock", "evidence": ["dump-A17#thread-4/frame-2"]}
  ],
  "claims": [
    {"id": "C1", "text": "The UI thread was waiting on this lock at sample time.", "support": ["T2"]},
    {"id": "C2", "text": "A deadlock caused the entire freeze.", "status": "unverified", "depends_on": ["C1"], "gap": "owner and wait cycle unknown"}
  ],
  "next_question": "Can the lock owner and its wait target be recovered from this dump?"
}
```

**Timing discipline.** Preserve all plausible event orderings when clock uncertainty overlaps them. Use request IDs, parent/child spans, sequence counters, attempt IDs and thread-local order to establish relationships. A log ingested at 14:02 can describe an event that occurred at 14:00. For replay eligibility also consider when the investigator could have obtained the artifact. A postmortem written tomorrow about yesterday's failure is still future evidence in a replay today.

**State reliability.** A retried read that returns the identical artifact should point at the existing evidence entry. Give writes idempotency keys and track case revision. Review a specific revision; when it changes, recheck the dependent claims. For parallel tool reads, merge returned evidence by stable IDs and preserve each result’s coverage. Store tool errors as failed attempts so follow-ups can distinguish “never checked,” “checked with no matches,” and “unavailable.” A verifier can legitimately reread a source independently even when the investigator already consumed it.

## 7. Skills, tools and the boundary between them

A **tool** accesses or transforms data. A **skill** describes a technique for answering a class of questions. The **algorithm** decides which question is worth asking. A good skill reduces rediscovery while leaving room for the actual case to differ.

| Initial skill | When it is useful | Useful output |
|---|---|---|
| `trace-retry-behavior` | A timeout, cancel or retry occurs near a failed operation. | Same-operation attempt sequence, terminal outcome, caller deadline and unknowns. |
| `map-log-to-code` | An event has several possible emitters or its severity is ambiguous. | Candidate emission sites on the pinned build, branch conditions, handling and a way to distinguish sites. |
| `inspect-blocked-thread` | A dump or stack sample exists during a freeze. | Frame, thread, wait target, owner if available, sample time and limits on duration inference. |
| `verify-build-exposure` | A recent change appears to explain a failing code path. | Commit → artifact → deployed instance → affected request, with missing links identified. |
| `compare-healthy-run` | A comparable successful run could separate rival mechanisms. | Matching criteria, differences, confounders and which comparison is informative. |
| A component-specific skill | Local naming, state transitions or logging semantics repeatedly mislead investigators. | Versioned component knowledge, relevant invariants, and a cheap check to detect an inapplicable version. |

### Example skill body

```markdown
---
name: trace-retry-behavior
description: Trace attempts for one operation when a retry or timeout appears near a failure. Use it to determine whether the caller observed recovery or a terminal error.
---

Read the retry loop and caller deadline at the relevant revision if available.
Identify the stable operation ID and the per-attempt identifier.
Collect the smallest evidence window that includes the terminal result.
Return each attempt, the caller-visible result, and the evidence IDs.
If attempt IDs are reused, identify the field that distinguishes sessions.
If coverage ends before the terminal result, record the missing interval.
A successful internal retry can still finish after the caller deadline.
```

Generate a skill index from the metadata if your runtime needs one. Match stable component IDs and signatures first when available. Let the investigator search descriptions or use a tool directly when a clue is ambiguous. Load the full skill and deep references on demand. An archived RCA can suggest an explanation, but its conclusions describe a different occurrence. Seek incident evidence before adopting them.

**Practical tool contracts.** These are suggested capabilities, readily mapped onto existing MCP calls. Add only the wrappers that close measured gaps.

| Capability | Input and returned evidence | Engineering detail |
|---|---|---|
| Targeted source lookup | Pinned revision and symbol or literal → matching sites, context, source locator and ambiguity. | Return callers or relevant history when requested; avoid sending a whole subtree on every lookup. |
| Windowed log query | Host, operation or bounded time window → matched records, total coverage, truncation and reference to raw rows. | Support filters and partial results. Explain sampling and index coverage so absence can be interpreted. |
| Batch independent reads | Several independent operations → per-operation results or errors. | Charge and time constituent work. A single wrapper call must not hide unbounded backend cost. |
| Background raw fetch | Scoped query → job handle → status, coverage, partial or final artifact. | Deduplicate identical fetches. Set a backend timeout. Resume from saved state after completion where supported. |
| Evidence and ledger update | Referenced artifacts and concise findings → accepted record or actionable validation error. | Validate references and allowed scope. Preserve superseded findings for audit. |
| Case rendering | Reviewed ledger revision → report with stable links and outstanding gaps. | Render from checked fields. A prose pass may improve readability; check that it introduces no unsupported claim. |

**What to enforce mechanically.** A reference resolves. A quote occurs at its locator. A revision is the one retrieved. A timestamp meets the replay cutoff. A job stayed inside its scope. A reviewed claim has its required fields. These are effective checks. Whether a quoted line proves the cause still requires interpretation. A literal match alone is insufficient grounds to increase confidence.


## 8. Verification, correction and confidence

The reviewer’s first job is to find the easiest way the proposed diagnosis could be wrong. Supply the incident scope, the candidate causal links, original artifact handles, counter-evidence and the strongest alternative. A fresh session reduces carryover of the investigator’s narrative. The same underlying model can still share its blind spots, so let the reviewer access original evidence and perform a bounded independent read.

**Suggested verifier role text**

> Identify the claim whose failure would most change this verdict. Inspect its supporting evidence in the affected execution. Construct the best alternative explanation that fits the facts. Check the timing, scope, exposure, recovery, and intended behavior wherever they distinguish the two. Return the claim ID, the observation that supports or challenges it, what remains unknown, and your review outcome. A plausible alternative should name the evidence that would separate it from the leader.

| Review result | Controller action | Example |
|---|---|---|
| Supported | Render the reviewed revision at the defensible level. | The build and trace identify the same branch on the failed transaction. |
| Local factual error | Return the broken claim and its dependents for one scoped repair by default. Recheck changed claims. | The time unit was microseconds. Recalculate duration and revisit claims about exceeding the deadline. |
| Wrong scope | Retract claims that depend on the wrong request, host, build or cutoff. Reopen on clean evidence if worthwhile. | Every cited stack came from a healthy sibling. A wider restart may be justified. |
| Interpretation disputed | Record both readings and the single observation that separates them. If it is unavailable or exceeds budget, downgrade or abstain. | Two reviewers agree the lock was held but disagree whether waiting was abnormal. |
| Evidence gap | Explain the missing observation and narrow the verdict to what is supported. | A pre-fix replay ends before the deployment that allegedly fixed the issue. |
| Unable to review | Preserve prior evidence and label the candidate provisional. | Tool quota or elapsed time was exhausted before the reviewer checked the material claim. |

Avoid a numerical confidence percentage until calibration is demonstrated. A server-side rule can block an unsupported verdict, e.g., a claimed introducing commit with no exposure evidence. It cannot make the underlying inference true. If the UI needs a single status, display the scoped diagnosis status prominently and give attribution its own status underneath.

## 9. Worked investigations

These are constructed examples. They demonstrate tool choice, evidence handling and stopping decisions. They are not results from your production system.

### Case A. A freeze after Start, with no logs

**Ticket.** “I pressed Start and the UI froze until I restarted.” The reporter supplies the affected build. No logs are attached. The ticket establishes reported sequence; the duration and blocked component are unknown.

| Decision | Read or finding | What changes |
|---|---|---|
| Learn what Start can do | Deployed handler enters a device handshake and then updates shared state under a lock. | Device wait and lock contention become credible. Source provides a map of possibilities. |
| Choose a discriminator | A support bundle contains a process dump from the affected machine, captured during the freeze. | Inspect the UI thread before requesting any raw logs. |
| Localize the block | The thread is sampled in the lock acquisition. | Directly supports a lock wait at sample time. Weakens the idea that this thread was then in the handshake. |
| Challenge the stronger claim | Dump lacks ownership metadata. No second sample or wait-cycle evidence is available. | Lock contention, a long valid critical section and deadlock remain possible. |
| Stop | Report sampled location and request an ownership-capable dump or second timed sample if it recurs. | The location is supported. The cause of the entire prolonged freeze remains unresolved. |

**If the dump never existed:** code would still identify two concrete failure paths and one useful capture. The correct report would acknowledge that neither occurred in verified incident evidence. Additional source exploration is useful only if it can disqualify a path under the known inputs.

### Case B. A loud timeout that recovered

**Ticket.** A 500 ms capture operation returned failure. The logs show a device timeout. The message comes from inside a retryable branch. The following times are relative to submission of the same operation, using a shared clock.

| Time | Evidence | Consequence |
|---|---|---|
| 0 ms | Caller begins operation R7 with an effective 500 ms deadline. | Scope and expected deadline are established. |
| 300 ms | Attempt 1 logs a device timeout. | Compatible with both eventual recovery and terminal failure. |
| 500 ms | Caller emits deadline-exceeded for R7. | Identifies the caller-visible failure. |
| 620 ms | Attempt 2 completes successfully for R7. | Contradicts a claim that all device attempts failed. Internal recovery was too late for the caller. |

Read the caller’s deployed deadline logic and the retry path. If the operation identity and branch semantics align, the proximate mechanism is supported: the caller deadline elapsed during a retry that eventually succeeded. “Firmware caused the first attempt to time out” is a separate attribution. It needs device-side evidence. A healthy run with one timeout followed by recovery at 420 ms would help illustrate the boundary but is unnecessary to establish the observed ordering in R7.

**What the verifier checks:** operation ID reuse, clock origin, and whether the 620 ms event was a real successful completion. Those checks are more valuable than rereading a thousand occurrences of the warning.

### Case C. A convincing source diff on the wrong build

**Ticket.** A worker drops frames after a deployment. Source history shows a recent change to queue capacity. A test on the newest revision reproduces frame drops under load. This gives the investigator a mechanism worth checking.

1. Ask whether the change reached the affected worker before its first dropped frame. Check the running artifact digest and deployment record for that instance. A merge timestamp is insufficient.
2. Suppose the digest maps to the earlier build. Retract the commit attribution and its dependent claim that the new capacity caused these drops. Keep the incident’s measured drops and the separately scoped test result.
3. Inspect the actual build and effective configuration. If a runtime override on this host reduced capacity, and the impacted frame trace shows the queue-full branch, pursue that configuration path. A different host’s default will not settle it.
4. If the before/after configuration history is missing, the mechanism can be established for the observed effective value while its origin remains unknown.

**Maintenance lesson:** more accurate blame output would have made the wrong candidate more persuasive. The improvement here is build and instance exposure in the evidence contract.

### Case D. Slow raw logs with a useful alternative

**Ticket.** Intermittent frame loss on one machine near 17:00. The raw archive is large. An indexed counter and source metadata are already accessible.

Ask first whether frames were missing at acquisition or were dropped after entering the pipeline. Query the affected sequence range and available counters. If they identify a gap after enqueue, the next question becomes which downstream stage dropped those sequence numbers. A narrow raw query for that window might be worthwhile. Begin it in the background while reading the deployed drop conditions. If the query returns partial data, record the actual covered interval.

Suppose the evidence establishes a queue-full drop but no observation of why the consumer stalled. Report the proximate mechanism and name the unresolved upstream cause. If affordable, compare consumer service time against a similar healthy run under the same input rate. A slow archive should extend the critical path only if its result can change the verdict. A source read during an unneeded fetch creates extra load even if wall time appears free.

### Case E. A real failure needs two conditions

**Ticket.** Exports fail only on one host and only for large images. A new decoder reached that host yesterday. The failure disappears on another machine.

A decoder-only hypothesis predicts failures on comparable large inputs across hosts using the same build. A host-limit-only hypothesis predicts failures for both decoder versions above the same resource threshold. A combined hypothesis predicts that the new decoder’s larger buffer crosses the affected host’s configured memory limit. The build, input sizes and host limit can be checked independently.

| Isolated comparison using the same input | Old decoder | New decoder |
|---|---|---|
| Original low limit | Succeeds | Fails at allocation |
| Higher limit | Succeeds | Succeeds |

This controlled comparison supports an interaction in the test environment. To apply it to the incident, verify the deployed decoder, effective limit and allocation failure on the affected export. A confirmed causal chain can include both a triggering change and an enabling condition. If the incident’s allocation event is missing, report a reproduced mechanism with the remaining attribution gap. It is legitimate for a case to have multiple contributing causes.

### Case F. A follow-up changes the question

Yesterday’s checked finding says that acquisition A17 finished at 620 ms. Today the reporter asks “When did it finish?” Answer from the saved evidence. If they ask “Did yesterday’s fix resolve it on build B?”, reuse the old case for context, open a new scoped claim, and obtain post-deployment exposure and outcome data. If they say “The timestamp was from the adjacent machine,” invalidate all claims depending on that identity and revisit the verdict. These follow-ups can have radically different costs despite referencing the same ticket.

## 10. Cost and latency engineering

Optimize the slowest *necessary* chain of dependent work. A fast action that never needed to run improves when removed; parallelizing it still incurs backend or inference cost.

| Observed bottleneck | First intervention to test | What to measure |
|---|---|---|
| Many turns spent locating a function and callers | Return symbol, revision, relevant callers and evidence locators in one scoped tool result. | Serial turns removed, bytes sent, relevant callers omitted, case accuracy. |
| Raw file download blocks everything | Indexed windows or timestamp seeks where storage and ordering support them; background jobs with deduplication. | Bytes read, time to first relevant row, blocked seconds, timeouts, coverage, queued work canceled after closure. |
| Large logs repeatedly enter context | Filter and correlate in the tool server or sandbox; return compact findings and raw references. | Model input/output and cache use, successful verifier resolution of original evidence, false negatives introduced by filters. |
| Long sessions repeatedly process old material | Persist compact state, then resume from a snapshot when measured savings exceed restart and lost-context costs. | Token and dollar deltas, reconstruction errors, repeated reads after restart. |
| Validator reruns everything | Review claim IDs and invalidate their dependency set. | Repair rounds, number of invalidated claims, stale claims surviving an invalidation. |
| Writer or follow-up opens another full investigation | Render checked state and answer unchanged questions from the ledger. | Time after review, follow-up cost, supported facts lost or invented in prose. |

**Budgeting.** Give the investigator and verifier separate allowances. Reserve capacity for verification and report closure before authorizing a costly optional read. Track tool work, inference use and elapsed time separately. A cap of 45 calls can mean 45 tiny indexed reads or 45 large batches. Use actual consumption and constituency of batches to decide whether caps control what you think they control. Candidate thresholds in the attachments are starting values to test.

**Waiting.** The supplied designs disagree on polling intervals. Prefer completion events if your runtime supports them. Otherwise do independent useful work and poll on a bounded cadence informed by observed job durations, request pricing and cache behavior. Tight polling can buy repeated high-effort model turns to learn only that nothing changed. An occasional cache rewrite may be cheaper than keeping an idle session alive. Measure with your actual billing categories.

**Accounting.** For dollars, add billed input including any separate cache classes, billed output, and priced external operations using the actual rate card and usage fields. Avoid double-counting cached input. For elapsed time, measure from case acceptance through final verified report, including queueing, independent reads, review and writing. Sum durations for work accounting; use wall-clock spans for latency. Parallel 40-second reads can consume 80 seconds of backend work while adding about 40 seconds of wall time.

**Status updates.** If humans need an early response, publish the confirmed facts, current question and missing evidence. Record separate times for first useful update and final diagnosis. Avoid publishing a provisional guess as a settled root cause to meet a response-time goal.

## 11. Evaluate before claiming an improvement

### Replay design

1. Select incidents across log-rich, log-free, source-only, misleading-error, wrong-build, timing-sensitive, expected-behavior, multi-cause and genuinely unresolved cases. Include representative easy cases to expose added overhead.
2. For each case, freeze the ticket and evidence a real investigator could access at the decision time. Omit future fix text, postmortems, later comments and skills created from that same held-out incident. Keep unrelated warnings that were visible then.
3. Store a hidden reference answer and its scope. List required evidence, acceptable alternatives, permissible partial conclusions, and the strongest conclusion possible at the cutoff. A known eventual answer can still be unanswerable at that cutoff.
4. Compare on the same incidents and evidence snapshots with the same model, effort, tool versions and grading rules. Randomize or balance order when backend/cache effects matter. Repeat selected runs to estimate model variability.
5. Blind graders to the harness version where feasible. Resolve ambiguous reference labels with a domain engineer. Record disagreements. Keep a development set and an untouched holdout, splitting related incidents or near-duplicate families together.
6. Keep traces of evidence IDs, skill choices, scoped reads, timestamps, cache usage, review result, final verdict and stop reason. These traces let you diagnose *why* a policy gained quality or lost speed.

### Scorecard

| Metric | Definition or denominator | Failure it exposes |
|---|---|---|
| Supported diagnosis rate | Cases with correct scoped mechanism and adequate incident evidence / all answerable cases | Lucky guesses, right component but wrong chain. |
| False confirmation rate | Wrong or unsupported confirmed cases / all cases. Also report / all confirmed cases. | A system that sounds certain when wrong; changes hidden by varying coverage. |
| Confirmed coverage | Confirmed cases / all cases, with a separate view on answerable cases. | A system that buys precision by abstaining everywhere. |
| Correct handling of unanswerable cases | Cases correctly closed with a material evidence gap / reference-unanswerable cases. | Overconfident guesses and unhelpful generic abstentions. |
| Evidence and chronology | Fraction of material claims with resolvable support; grade correctness of scope, timing and interpretation separately. | Citation-shaped evidence, clock mistakes, incorrect data joins. |
| Cost and elapsed time | Per-case dollars and accepted-to-final wall time. Report median, p90 and paired differences by incident family. | A few easy savings masking hard-case regressions. |
| Efficiency diagnostics | Serial model turns, repeated reads, raw bytes, blocked time, review/repair rate, report time and follow-up cost. | Explains where to optimize next. Call count alone is insufficient. |

**How to compare changes.** A useful paired table has one row per case and baseline/candidate columns for verdict, correctness, evidence closure, cost and time. Count cases both solve, only baseline solves, only candidate solves, and neither solves. Inspect every candidate-only false confirmation. Report uncertainty across incidents; for repeated runs, preserve the grouping by incident when estimating intervals. A few replays give debugging feedback, not production guarantees. If zero wrong confirmations are seen in 30 independent representative confirmations, the rough one-sided 95% upper bound is still about 10% (the rule of three). Correlation and unrepresentative data weaken that inference further.

**Promotion decision.** Set the acceptable quality loss, minimum useful coverage and operating targets before opening holdout results. Promote a candidate when its quality is acceptable and paired costs/times justify the change. If a version improves cost but increases consequential errors, inspect the failing families and revise the policy. If results are too uncertain, increase the representative sample. Test variations on development cases before using the holdout again.

## 12. Rollout with one interpretable change at a time

| Stage | Change | Keep stable | Decision |
|---|---|---|---|
| 0. Establish a real control | Instrument the strongest deployed sequential-plus-validator baseline. Also retain historic runs for context. | Existing model, tools and workflow. | Confirm reproducible results and honest evidence cutoff. |
| 1. Give both systems comparable state | Add a minimal evidence/timeline record and observe overhead. Retain the old phase order. | Diagnostic order, checks, review and budgets. | Ensure useful evidence survives and reports retain fidelity. |
| 2. Test your main idea | With the same ledger and tools, let one investigator interleave code, logs and other observations. | Model, evidence access, reviewer and budget. | Compare supported diagnoses, false confirmations and cost/time. Inspect cases where adaptation hurts. |
| 3. Improve review | Enable fresh claim-level challenges and scoped repair. Test separately from a writing change. | Investigator policy and tools. | Check that wrong-scope incidents retract all dependent claims and that review cost earns its place. |
| 4. Test infrastructure wins | Introduce one scoped batch tool, then a background targeted fetch as separate trials. | Diagnostic policy and reviewer. | Verify coverage and compare critical-path time, backend load and tokens. |
| 5. Reduce recurring overhead | Render checked reports, reuse ledgers on follow-ups, then test skills for measured failures. | Core diagnosis rules during each experiment. | Grade report fidelity, follow-up answers and per-skill regressions. |
| 6. Escalate selectively | Trial a bounded specialist, numerical selector, or wider search on a predeclared difficult class. | Everything outside the chosen escalation. | Keep it only where it beats the simpler policy after all costs. |

The earlier recommendation to batch evidence first answers an infrastructure question. Your latest priority is whether adaptive investigation improves diagnosis, so stage 2 tests that question before changing the available tools. If access latency currently prevents usable baseline runs, fix that technical dependency for both arms first. A simultaneous replacement of the algorithm, reviewer, tools, budget and model may ship a useful system yet reveal little about which change helped.

**Shadow deployment.** Run the candidate on incoming cases with its own ledger and compare it with the operational diagnosis after resolution. Start with a small representative sample, track resource consumption, and preserve an easy switch to the old policy. A deployment transition should pin the policy version per in-flight case. A future follow-up can explicitly reopen on a newer policy while retaining provenance of the older verdict.

## 13. How to improve it tomorrow

| Desired improvement | Where the edit belongs | Regression case |
|---|---|---|
| Prefer checks that distinguish two equally plausible causes. | Investigator `ALGORITHM.md`. | Two rivals predict the same warning but different terminal outcomes. |
| Learn that firmware v4 reuses retry IDs across sessions. | Versioned component skill and its test. | Two sessions share an attempt number but have different operation IDs. |
| Correct UTC conversion in log reads. | Tool adapter and deterministic tests. | Sources span a local offset change; original timestamp and offset survive. |
| Persist lock ownership alongside a stack. | Artifact/ledger contract with backward-compatible missing fields. | Old cases resume correctly; new dumps expose owner when captured. |
| Reduce how long a raw query can run. | Runtime/tool configuration and enforcement. | A timed-out job yields a coverage gap and permits closure. |
| Change what happens after a disputed review. | Controller routing and verifier contract if the outcome shape changes. | Exact factual error, interpretation dispute and wrong-scope error follow different routes. |
| Improve prose or layout. | Report renderer. | Every output claim maps to the same checked revision before and after. |

Version the algorithm, skills, tool contracts and budget profile. Save their versions with each case. Review changes in the smallest unit that owns the behavior. CI can validate skill metadata, links, schema compatibility, reference resolution, and configuration consistency. Check the actual delivered prompt size if your platform has truncation behavior. Pick size limits and caps from your deployment measurements. Automated checks can detect a duplicated numeric setting; semantic contradictions still need examples and review.

## Appendix A. An engineer-facing report

**Illustrative incident R7 · Confirmed caller deadline expiry during recovery**

**Finding.** R7 crossed its 500 ms caller deadline during a retry. The device operation subsequently completed at 620 ms. The evidence establishes why the caller received failure. The source of the first device timeout remains unresolved.

| Relative time | Event | Evidence |
|---|---|---|
| 0 ms | R7 started with a 500 ms caller deadline. | `caller-trace/R7/start` and effective configuration |
| 300 ms | First device attempt returned timeout. | `device-trace/R7/attempt-1` |
| 500 ms | Caller returned deadline-exceeded. | `caller-trace/R7/end` |
| 620 ms | Second device attempt succeeded. | `device-trace/R7/attempt-2` |

**Mechanism.** The deployed handler retries a recoverable device timeout. The caller enforces its deadline independently and completed before the retry succeeded. All four records refer to R7 on the same clock. Source and configuration references accompany the incident artifacts in the ledger.

**Alternative checked.** Exhausted device retries would imply a terminal device failure. The successful second attempt contradicts that account. The reviewer checked operation identity and the terminal result.

**Remaining question.** Device-side timing data for attempt 1 would help distinguish delayed processing from delayed delivery. No introducing change has been established.

## Appendix B. Acceptance checklist for the first version

- [ ] A ticket with no attachments can open a case and produce a useful first question.
- [ ] The same investigator can go from source to logs, logs to source, or finish a scoped diagnosis with another evidence type.
- [ ] The timeline permits unknown times and uncertain ordering. Each material event has a source or a labeled inference.
- [ ] The model can explain what result would change its leading hypothesis. A tool timeout and an absent event are represented differently.
- [ ] The reviewer can resolve the original evidence, challenge a rival, and identify the precise claim to repair.
- [ ] A wrong build retracts dependent claims. A minor timestamp correction preserves independent evidence.
- [ ] A report can say “likely” or “inconclusive” and name a specific observation that would move the case forward.
- [ ] Follow-up questions can reuse checked evidence without rereading an entire incident.
- [ ] The current baseline and the candidate can run on identical snapshots with actual dollars, elapsed time and evidence quality recorded.
- [ ] A change to investigator reasoning has one editable source, one policy version and at least one representative replay.

**Final engineering decision.** Ship an auditable investigator loop with a partial timeline, on-demand skills, shared evidence state and bounded independent review. Keep the next diagnostic question under AI control. Put enforceable contracts and resource accounting in code. The first result worth trusting is a paired replay showing which incidents this design explains better, what it costs to do so, and where the sequential baseline still wins.

