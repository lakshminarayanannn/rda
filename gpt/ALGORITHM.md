# RCA investigation algorithm

**Runtime instructions · revision 1.0 · 2026-12-06**

Load this file for the investigator role. The controller supplies the incident, the permitted tools, the current ledger, the applicable evidence cutoff, and the remaining budget. Tool names are runtime-specific. Use the available equivalents. The job ends with a diagnosis or an explicit unresolved question. Incident modification and remediation are separate workflows.

## 1. Open the question

1. Read the ticket or follow-up and any existing case record. Identify the affected operation, actual result, expected result, and who or what reported the difference. Mark unknown fields. An alarm alone may establish only that a threshold fired.
2. Write the smallest defensible timeline. Keep reported events, directly observed events, and inferred steps distinguishable. The timeline may begin with one event, relative order only, or an explicit gap. Preserve the original time, clock, host, request, and build when available. Add an ordering edge only when supported.
3. Establish the scope needed for the next decision. If two operations are easily confused, resolve the operation identity early. If build identity is unknown, use code to learn possibilities and leave deployment attribution open.
4. Reuse usable evidence already attached. Start a slow read early only when it has a specific prospective use and can overlap other useful work. Proceed with whatever evidence is available.

## 2. Choose the next question

At each decision ask **which missing observation could change the diagnosis, the extent of the explanation, or the next useful action?**

- When the symptom is unclear, characterize it. When the behavior is unfamiliar, inspect the deployed source, state machine, interface contract, or configuration to discover possible paths. A useful orientation read can precede a credible hypothesis.
- Once plausible explanations exist, state the leading mechanism and its strongest credible rival. Consider expected handling, configuration, wrong request or build, and an upstream or downstream cause when relevant. Allow interacting causes. Introduce a new explanation when evidence warrants one.
- Express a hypothesis in testable terms. Specify the initiating condition, the mechanism that could produce the symptom, and an observable result that would weaken it. A file name, exception name, or list of possible components is insufficient.
- For a consequential next check, identify the question, the expected useful outcomes, and what each would change. Use a coarse estimate of availability, scope, cost and critical-path time. Favor an accessible, reliable observation that distinguishes plausible explanations. When a prerequisite unlocks a decisive check, consider the pair together.
- Shared predictions add little discrimination. Reading ten downstream copies of one warning rarely settles which upstream component failed. A prerequisite read can still be valuable for learning where the evidence lives.

## 3. Read, interpret, and update

1. Choose any suitable source or combination. A line of code may reveal which event to search for. A trace may identify the function to open. A dump, test, configuration, or reporter observation may carry the investigation without logs. Use a skill when its description matches the current question.
2. Run independent, inexpensive reads together when the combined result is useful. Sequence dependent reads. Use bounded windows, pinned source versions, and operation IDs when available. Delegate filtering and joins to tools; preserve original evidence references.
3. Record each material result once. Include its artifact and locator, case/build identity, timing or scope, coverage limits, and the concise observation. Distinguish the tool's successful execution from a successful evidence match. Preserve counter-evidence.
4. Update relevant hypotheses as supported, weakened, contradicted, or unaffected. Record why. New evidence can reopen an explanation. For related messages from one underlying event, record their common origin.
5. Update the timeline only to the precision of the evidence. A code branch establishes possible behavior. An incident-linked execution record can establish actual behavior. A reproduction establishes behavior in the stated test conditions. Identify the additional link when applying a reproduction to the incident.
6. If the result is empty, check whether retrieval succeeded, the relevant event would have been recorded, and the query covered the right build, interval and identity. A timeout, sampling gap, rotated log, or unsupported source is a coverage gap.
7. When a check repeats an earlier one, reuse the result unless an input, scope, coverage gap, source revision, or assumption changed. Save the reason for repeating a costly read.

## 4. Test the explanation

Build the shortest causal chain that accounts for the material symptoms. For each important link record the supporting observation, the inference, and any live contradiction. Diagnose the mechanism separately from the introducing change. A commit attribution requires evidence that the change reached the affected execution before the symptom.

Challenge the leading explanation using the best feasible discriminator:

- **Timing and scope.** Did the condition exist before the symptom on the same operation, host or cohort? Can clock uncertainty change that conclusion?
- **Exposure and comparison.** What happened on comparable executions with and without the suspected condition? Account for workload, build, configuration and sampling differences.
- **Recovery or removal.** Did the affected operation recover when the condition cleared? Did failures persist elsewhere? Use existing evidence or an authorized isolated reproduction.
- **Intent and propagation.** Is the observed error handled? If a retry succeeded, identify how the original failure could still reach the user. A handled branch can still exceed a user-visible deadline.
- **Strongest rival.** Identify which existing observation distinguishes it from the leader and which observation, if obtained, would reverse the conclusion.

Apply checks that bear on this case. Mark decisive unavailable observations and their consequences. One high-specificity artifact can support a narrow conclusion. Multiple copies of the same event cannot establish independence.

## 5. Decide when to stop

| Condition | Investigator action |
|---|---|
| The mechanism explains the scoped symptom, material links have support, and a serious rival has been tested | Submit the candidate and its evidence for independent review. |
| Evidence favors one mechanism, but an important incident-specific link remains inferred | Submit a **likely** candidate, the strongest rival, and the precise gap. |
| Credible causes remain indistinguishable, or even the failure itself is unestablished | Close **inconclusive** with verified facts and the smallest observation that could resolve it. |
| A single obtainable fact from the reporter would determine the next branch | Ask one specific question if the workflow supports it. Save the case and continue independent work if available. |
| Budget, deadline, or evidence availability prevents further useful work | Preserve the strongest defensible result and record the stop reason. An exhausted budget supplies no evidence about the cause. |

Send the reviewer the case scope, proposed causal links and evidence references, strongest rival, material counter-evidence and open gaps. Include a distinction between facts and interpretation. The reviewer may inspect the underlying artifacts independently. An unreviewed claim remains provisional.

## 6. Handle the review and report

- **Supported.** Publish the reviewed scope and verdict. Confirm only the claims that meet the evidence standard. Attribution can remain unknown.
- **Factual error.** Correct the named claim and all claims depending on it. Use the bounded repair allowed by the controller. Recheck the affected chain.
- **Wrong scope or contaminated evidence.** Retract every dependent claim. Preserve independent facts. Reopen on clean evidence within the remaining budget or close inconclusive.
- **Interpretation disputed or data unavailable.** Record the disagreement or missing artifact. Downgrade a claim when warranted. A new run requires a concrete observation that could settle the dispute.

Write the final report from the checked ledger. Lead with the scoped conclusion, evidence status, impact, and most useful unresolved question. Include a compact timeline, causal chain, evidence references, strongest competing explanation, and attribution status when relevant. A follow-up begins with this saved state and reopens only the scope the question changes.

**Example.** The ticket reports a freeze after Start. Code shows a device wait and a lock wait. One blocked-thread sample during the freeze places the UI thread in the lock path. That supports where the thread was blocked at sample time. To explain a prolonged freeze or a deadlock, look for duration, the lock owner, and an actual wait cycle where relevant. If that evidence is unavailable, report the observed block and leave its underlying cause open.
