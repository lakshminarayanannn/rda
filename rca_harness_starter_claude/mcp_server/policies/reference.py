"""
Reference implementation of the RCA ledger policies (scoring, suggestions, stop, confidence,
timeline checks, mechanical gate). Pure functions over a ledger. No I/O, no model calls.

This is a REFERENCE: small, readable, unit-testable. Port it into the MCP server's
`mcp_server/policies/` and `mcp_server/ledger/`. All numbers come from CONFIG (config/active.yaml).

Run:  python3 rca_policies_reference.py      (runs the worked examples / self-tests)
"""
from __future__ import annotations
import math
from dataclasses import dataclass, field
from typing import Literal, Optional

Outcome = Literal["yes", "no"]
Pred = Literal["yes", "no", "unsure"]
EvClass = Literal["reported", "code_behaviour", "incident_observed"]

CONFIG = {
    "likelihood_ratio": {"strong": 0.10, "weak": 0.30},   # P(outcome | h predicted the other) / P(outcome | h predicted it)
    "stop_posterior": 0.95,
    "voi_min_posterior": 0.80,
    "voi_epsilon": 0.004,          # nats of expected information per model call
    "min_code_findings": 2,        # code site + attribution/intent
    "runaway_guard_calls": 260,    # ~p95 of measured calls; a stuck-run guard, not a budget
    "suggestions": 5,
    "unsure_mass": 0.10,           # an UNSURE on a hypothesis with >= this posterior triggers an understanding read
}

# ----------------------------------------------------------------------------- objects
@dataclass
class Hypothesis:
    id: str
    statement: str
    kind: Literal["defect", "by_design", "environment", "config"]
    prior: float

@dataclass
class Probe:
    id: str
    capability: str                      # key into capabilities.yaml (cost, technique skill)
    question: str                        # yes/no question about the incident
    predictions: dict[str, Pred]         # hypothesis id -> yes | no | unsure
    strength: Literal["strong", "weak"]
    cost_calls: float                    # from capabilities.yaml (log probe ~1, code probe ~26)
    code_ref: Optional[str] = None       # where an understanding read would go if UNSURE
    satisfies: tuple = ()                # report obligations it can meet: code_site | intent | attribution

@dataclass
class Finding:
    id: str
    probe_id: str
    outcome: Outcome
    literal: str                         # exact quoted text from the tool result
    call_id: str                         # the tool call that produced it (re-runnable)
    cls: EvClass
    tag: Literal["read", "inferred"] = "read"
    timestamp: Optional[float] = None    # incident time, if it has one
    verified: Optional[bool] = None      # set by the mechanical gate (re-run + literal check)
    dispute: bool = False                # INTERPRETATION_DISPUTE from the verifier

@dataclass
class TimelineEvent:
    t: float
    source: str
    event: str
    cls: EvClass
    anomaly: bool = False
    finding_id: Optional[str] = None

@dataclass
class Ledger:
    hypotheses: list[Hypothesis]
    probes: dict[str, Probe] = field(default_factory=dict)
    findings: list[Finding] = field(default_factory=list)
    timeline: list[TimelineEvent] = field(default_factory=list)
    calls_used: int = 0
    verifier_verdict: Optional[str] = None   # VERIFIED | FACTUAL_ERROR | INTERPRETATION_DISPUTE | UNVERIFIABLE
    replay_cutoff: Optional[float] = None

# ----------------------------------------------------------------------------- scoring
def p_outcome_given_h(pred: Pred, outcome: Outcome, strength: str) -> float:
    """Likelihood with a fixed ratio LR between 'predicted the other outcome' and 'predicted this one'."""
    lr = CONFIG["likelihood_ratio"][strength]
    if pred == "unsure":
        return 0.5
    return 1 / (1 + lr) if pred == outcome else lr / (1 + lr)

def counted(f: Finding) -> bool:
    """FACTUAL_ERROR / failed mechanical check removes a finding; reported facts never score."""
    return f.verified is not False and f.cls != "reported"

def posterior(L: Ledger) -> dict[str, float]:
    """Comparative scoring: every finding is scored against EVERY hypothesis.
    A finding that all hypotheses predict identically changes nothing (the anti-anchoring property)."""
    logp = {h.id: math.log(h.prior) for h in L.hypotheses}
    for f in L.findings:
        if not counted(f):
            continue
        pr = L.probes[f.probe_id]
        strength = "weak" if f.dispute else pr.strength          # a disputed reading counts at weak strength
        for h in L.hypotheses:
            logp[h.id] += math.log(p_outcome_given_h(pr.predictions[h.id], f.outcome, strength))
    m = max(logp.values())
    z = sum(math.exp(v - m) for v in logp.values())
    return {k: math.exp(v - m) / z for k, v in logp.items()}

def entropy(p: dict[str, float]) -> float:
    return -sum(x * math.log(x) for x in p.values() if x > 0)

def expected_info_gain(L: Ledger, pr: Probe, post: dict[str, float]) -> float:
    """Expected reduction in entropy over hypotheses (minimum-expected-entropy probe choice)."""
    h0 = entropy(post); eh = 0.0
    for o in ("yes", "no"):
        joint = {h: post[h] * p_outcome_given_h(pr.predictions[h], o, pr.strength) for h in post}
        po = sum(joint.values())
        if po > 0:
            eh += po * entropy({h: v / po for h, v in joint.items()})
    return h0 - eh

# ----------------------------------------------------------------------------- suggestions
@dataclass
class Suggestion:
    kind: Literal["evidence", "understand"]
    probe_id: str
    score: float
    reason: str

def rank(L: Ledger) -> list[Suggestion]:
    """Ranked SUGGESTIONS for the investigator (it may choose otherwise; a pick outside the top 3 is logged)."""
    post = posterior(L)
    used = {f.probe_id for f in L.findings}
    out: list[Suggestion] = []
    for pr in L.probes.values():
        if pr.id in used:
            continue
        g = expected_info_gain(L, pr, post)
        unsure_mass = sum(post[h] for h, p in pr.predictions.items() if p == "unsure")
        if unsure_mass >= CONFIG["unsure_mass"] and pr.code_ref:
            # resolving the UNSURE first could make this probe decisive
            resolved = Probe(**{**pr.__dict__, "predictions": {h: ("yes" if p == "unsure" else p)
                                                             for h, p in pr.predictions.items()}})
            potential = max(expected_info_gain(L, resolved, post),
                            expected_info_gain(L, Probe(**{**pr.__dict__, "predictions": {
                                h: ("no" if p == "unsure" else p) for h, p in pr.predictions.items()}}), post))
            out.append(Suggestion("understand", pr.id, (potential - g) / 26.0,
                                  f"UNSURE on {unsure_mass:.0%} of belief; read {pr.code_ref} first"))
        out.append(Suggestion("evidence", pr.id, g / pr.cost_calls,
                              f"gain {g:.3f} nats / {pr.cost_calls:g} calls"))
    out.sort(key=lambda s: s.score, reverse=True)
    return out[: CONFIG["suggestions"]]

# ----------------------------------------------------------------------------- obligations
OBLIGATIONS = ("code_site", "intent", "attribution")

def obligations(L: Ledger) -> dict[str, list[str]]:
    """Report obligations met by counted findings. These are REQUIRED, not optional extra
    information, so the value-of-information stop can never skip them."""
    met = {o: [] for o in OBLIGATIONS}
    for f in L.findings:
        if counted(f):
            for o in L.probes[f.probe_id].satisfies:
                met[o].append(f.id)
    return met

def open_obligation_probes(L: Ledger) -> dict[str, list[str]]:
    used = {f.probe_id for f in L.findings}; met = obligations(L)
    return {o: [p.id for p in L.probes.values() if o in p.satisfies and p.id not in used]
            for o in OBLIGATIONS if not met[o]}

# ----------------------------------------------------------------------------- stop rule
def rivals_ruled_out(L: Ledger, leader: str) -> dict[str, list[str]]:
    """For each rival, the counted findings whose outcome that rival predicted the OTHER way."""
    res = {h.id: [] for h in L.hypotheses if h.id != leader}
    for f in L.findings:
        if not counted(f) or f.verified is not True:
            continue
        pr = L.probes[f.probe_id]
        for h in res:
            if pr.predictions[h] not in ("unsure", f.outcome):
                res[h].append(f.id)
    return res

def refuter_attempted(L: Ledger, leader: str) -> bool:
    """At least one counted finding where the leader made a definite prediction that could have failed."""
    return any(counted(f) and L.probes[f.probe_id].predictions[leader] != "unsure"
               and len({p for p in L.probes[f.probe_id].predictions.values() if p != "unsure"}) > 1
               for f in L.findings)

def should_stop(L: Ledger) -> tuple[str, str]:
    post = posterior(L)
    leader = max(post, key=post.get)
    code_findings = sum(1 for f in L.findings if counted(f) and L.probes[f.probe_id].capability.startswith("code"))
    rivals = rivals_ruled_out(L, leader)
    if L.calls_used >= CONFIG["runaway_guard_calls"]:
        return "guard_stop", "runaway guard reached; confidence capped at Low"
    open_obl = open_obligation_probes(L)
    pending = {o: ps for o, ps in open_obl.items() if ps}          # unmet AND a probe could meet it
    if (post[leader] >= CONFIG["stop_posterior"] and all(rivals.values())
            and code_findings >= CONFIG["min_code_findings"] and refuter_attempted(L, leader)
            and not open_obl):
        return "stop", f"{leader} at {post[leader]:.3f}; rivals contradicted; obligations met"
    if pending:
        return "continue", "obligations pending: " + ", ".join(f"{o} via {ps[0]}" for o, ps in pending.items())
    sugg = [s for s in rank(L) if s.kind == "evidence"]
    best = sugg[0].score if sugg else 0.0
    if best < CONFIG["voi_epsilon"] and post[leader] >= CONFIG["voi_min_posterior"]:
        return "voi_stop", f"best gain/call {best:.4f} < eps; confidence capped at Medium"
    missing = []
    if post[leader] < CONFIG["stop_posterior"]: missing.append(f"posterior {post[leader]:.3f} < {CONFIG['stop_posterior']}")
    missing += [f"rival {h} not yet contradicted" for h, fs in rivals.items() if not fs]
    if code_findings < CONFIG["min_code_findings"]: missing.append(f"{code_findings} code findings < {CONFIG['min_code_findings']}")
    return "continue", "; ".join(missing)

# ----------------------------------------------------------------------------- confidence
def confidence(L: Ledger, stop_status: str) -> tuple[str, list[str]]:
    post = posterior(L); leader = max(post, key=post.get); caps = []
    chain = [f for f in L.findings if counted(f) and L.probes[f.probe_id].predictions[leader] == f.outcome]
    runtime = any(f.cls == "incident_observed" and f.verified for f in chain)
    if not runtime: caps.append("no verified incident-observed evidence on the chain → max Medium")
    met = obligations(L)
    if not met["intent"]: caps.append("no intent check → max Medium")
    if not met["attribution"]: caps.append("no attribution evidence (what changed, and that it reached the machine before onset) → max Medium")
    if not met["code_site"]: caps.append("no verified code site → max Medium")
    if stop_status == "voi_stop": caps.append("value-of-information stop → max Medium")
    if stop_status == "guard_stop": caps.append("runaway guard → Low")
    if L.verifier_verdict in ("INTERPRETATION_DISPUTE", "UNVERIFIABLE"): caps.append(f"verifier: {L.verifier_verdict} → max Medium")
    if L.verifier_verdict == "FACTUAL_ERROR": caps.append("unresolved FACTUAL_ERROR → Low")
    if any("→ Low" in c for c in caps) or post[leader] < CONFIG["voi_min_posterior"]:
        return "Low", caps
    if caps or post[leader] < CONFIG["stop_posterior"] or L.verifier_verdict != "VERIFIED":
        if L.verifier_verdict is None: caps.append("verifier not run → max Medium")
        return "Medium", caps
    return "High", caps

# ----------------------------------------------------------------------------- timeline + gate
def timeline_add(L: Ledger, ev: TimelineEvent) -> None:
    if ev.cls == "code_behaviour":
        raise ValueError("REFUSED: code behaviour describes what CAN happen; it is not a timeline event")
    if L.replay_cutoff is not None and ev.t > L.replay_cutoff:
        raise ValueError("REFUSED: event after the replay cutoff")
    L.timeline.append(ev); L.timeline.sort(key=lambda e: e.t)

def onset(L: Ledger) -> Optional[TimelineEvent]:
    """First anomaly observed in the incident (not the loudest, not a reported impression)."""
    obs = [e for e in L.timeline if e.anomaly and e.cls == "incident_observed"]
    return obs[0] if obs else None

def timing_check(L: Ledger, cause_time: float) -> str:
    o = onset(L)
    if o is None: return "UNVERIFIABLE: no observed onset"
    return "PASS: cause precedes onset" if cause_time <= o.t else "REFUTED: cause after onset"

def gate(L: Ledger, rerun) -> list[str]:
    """Mechanical checks. `rerun(call_id)` returns the tool output text (server re-executes the call)."""
    problems = []
    for f in L.findings:
        if f.cls == "incident_observed":
            ok = f.literal in (rerun(f.call_id) or "")
            f.verified = ok
            if not ok: problems.append(f"{f.id}: literal not found in re-run of {f.call_id}")
            if L.replay_cutoff is not None and f.timestamp and f.timestamp > L.replay_cutoff:
                f.verified = False; problems.append(f"{f.id}: after replay cutoff")
        elif f.cls == "code_behaviour":
            ok = f.literal in (rerun(f.call_id) or "")
            f.verified = ok
            if not ok: problems.append(f"{f.id}: code literal not found at pinned commit")
    return problems

# ----------------------------------------------------------------------------- worked example
def _example_designed_logging():
    """Example A from the bible: alarming 'retry exhausted' rows — defect or designed logging?"""
    H = [Hypothesis("H1", "retry logic broken: requests are lost after retries", "defect", .50),
         Hypothesis("H2", "designed logging of a recoverable condition; fallback path serves the request", "by_design", .30),
         Hypothesis("H3", "dependency outage made every retry fail", "environment", .20)]
    P = {
     "p_errors_present": Probe("p_errors_present", "log_indexed", "Do 'retry exhausted' rows appear in the window?",
                               {"H1": "yes", "H2": "yes", "H3": "yes"}, "strong", 1),
     "p_req_completed": Probe("p_req_completed", "log_indexed", "Do the affected request ids later log 'completed'?",
                              {"H1": "no", "H2": "yes", "H3": "no"}, "strong", 1),
     "p_dep_health": Probe("p_dep_health", "log_indexed", "Did the dependency report unhealthy in the window?",
                           {"H1": "no", "H2": "unsure", "H3": "yes"}, "strong", 1, code_ref="dep_client/health.*"),
     "p_fallback_code": Probe("p_fallback_code", "code_evidence", "Does the caller route to a fallback after retry exhaustion?",
                              {"H1": "no", "H2": "yes", "H3": "unsure"}, "strong", 26, code_ref="client/retry_policy.*",
                              satisfies=("code_site",)),
     "p_log_level_intent": Probe("p_log_level_intent", "code_evidence", "Is the 'retry exhausted' log documented/handled as expected?",
                                 {"H1": "no", "H2": "yes", "H3": "no"}, "weak", 26, code_ref="client/retry_policy.*",
                                 satisfies=("intent",)),
     "p_history": Probe("p_history", "code_history", "Did retry/fallback code change in the 30 days before onset?",
                        {"H1": "yes", "H2": "no", "H3": "no"}, "weak", 3, satisfies=("attribution",)),
    }
    L = Ledger(H, P)
    out = []
    def show(step):
        post = posterior(L); st, why = should_stop(L)
        out.append(f"{step}\n   posterior " + ", ".join(f"{k}={v:.3f}" for k, v in post.items())
                   + f"\n   stop: {st} ({why})")
        sg = rank(L)
        if sg: out.append("   top suggestions: " + "; ".join(f"{s.kind}:{s.probe_id} [{s.reason}]" for s in sg[:3]))
    show("0. priors (loudest-error story H1 is the favourite)")
    L.findings.append(Finding("f1", "p_errors_present", "yes", "WARN retry exhausted id=7781", "c11", "incident_observed", verified=True))
    show("1. the alarming rows are there (all hypotheses predicted this, so nothing moves)")
    L.findings.append(Finding("f2", "p_req_completed", "yes", "INFO request id=7781 completed via fallback", "c12", "incident_observed", verified=True))
    show("2. the 'failed' requests completed")
    L.findings.append(Finding("f3", "p_fallback_code", "yes", "on RetryExhausted: route(fallback)", "c13", "code_behaviour", verified=True))
    show("3. code: fallback route exists")
    L.findings.append(Finding("f4", "p_dep_health", "no", "dependency health=OK 14:02-14:40", "c14", "incident_observed", verified=True))
    show("4. dependency healthy")
    L.findings.append(Finding("f5", "p_history", "no", "last change to retry_policy: 11 months before onset", "c15", "code_behaviour", verified=True))
    show("5. history: no change to the path before onset (attribution: behaviour is long-standing)")
    L.findings.append(Finding("f6", "p_log_level_intent", "yes", "// expected under load; logged for capacity tuning", "c16", "code_behaviour", verified=True))
    show("6. intent: comment marks the log as expected")
    st, _ = should_stop(L)
    L.verifier_verdict = "VERIFIED"
    band, caps = confidence(L, st)
    out.append(f"   confidence after verifier VERIFIED: {band} {caps}")
    return "\n".join(out)

def _self_tests():
    # comparative-scoring property: a finding every hypothesis predicts identically moves nothing
    H = [Hypothesis("a", "", "defect", .6), Hypothesis("b", "", "by_design", .4)]
    P = {"same": Probe("same", "log_indexed", "", {"a": "yes", "b": "yes"}, "strong", 1)}
    L = Ledger(H, P); before = posterior(L)
    L.findings.append(Finding("f", "same", "yes", "x", "c", "incident_observed", verified=True))
    after = posterior(L)
    assert all(abs(before[k] - after[k]) < 1e-12 for k in before), "shared facts must not move belief"
    # reported facts never score
    L.findings.append(Finding("r", "same", "no", "operator said", "c2", "reported"))
    assert posterior(L) == after
    # timeline refuses code behaviour
    try:
        timeline_add(L, TimelineEvent(1.0, "code", "handler can block", "code_behaviour")); assert False
    except ValueError:
        pass
    # EIG of a non-discriminating probe is zero
    assert abs(expected_info_gain(L, P["same"], posterior(L))) < 1e-12
    return "self-tests passed"

if __name__ == "__main__":
    print(_self_tests())
    print(_example_designed_logging())
