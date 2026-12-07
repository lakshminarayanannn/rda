"""
A6 Hybrid RCA Policy Engine.

Pure, zero-external-dependency Python 3 implementation of:
- Comparative hypothesis scoring with geometric cluster attenuation (anti-anchoring & mirage defense)
- 1-step and 2-step prerequisite-chain expected information gain ranking
- Residual-triggered conjunctive multi-cause hypothesis expansion
- Strict timeline guards (no code_behaviour, no post-replay_cutoff events)
- Mechanical verbatim-quote & replay-cutoff verification gate
- Stop rule, epistemic confidence capping, and deterministic Markdown report rendering
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Callable, Literal, Optional

Outcome = Literal["yes", "no"]
Pred = Literal["yes", "no", "unsure"]
EvClass = Literal["reported", "code_behaviour", "incident_observed"]
HypothesisKind = Literal["defect", "by_design", "environment", "config", "multi_cause"]
Strength = Literal["strong", "weak"]

OBLIGATIONS: tuple[str, ...] = ("code_site", "intent", "attribution")

CONFIG: dict[str, object] = {
    "likelihood_ratio": {"strong": 0.10, "weak": 0.30},
    "cluster_gamma": 0.25,
    "stop_posterior": 0.95,
    "voi_min_posterior": 0.80,
    "voi_epsilon": 0.004,
    "min_code_findings": 2,
    "runaway_guard_calls": 250,
    "suggestions": 5,
    "unsure_mass": 0.10,
    "understand_cost_calls": 26.0,
}


# --------------------------------------------------------------------------- Data model
@dataclass
class Hypothesis:
    id: str
    statement: str
    kind: HypothesisKind
    prior: float
    conjunctive_of: Optional[tuple[str, ...]] = None


@dataclass
class Probe:
    id: str
    capability: str
    question: str
    predictions: dict[str, Pred]
    strength: Strength
    cost_calls: float
    cluster_id: Optional[str] = None
    requires: Optional[str] = None
    code_ref: Optional[str] = None
    satisfies: tuple[str, ...] = ()


@dataclass
class Finding:
    id: str
    probe_id: str
    outcome: Outcome
    literal: str
    call_id: str
    cls: EvClass
    cluster_id: Optional[str] = None
    tag: Literal["read", "inferred"] = "read"
    timestamp: Optional[float] = None
    verified: Optional[bool] = None
    dispute: bool = False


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
    verifier_verdict: Optional[str] = None
    replay_cutoff: Optional[float] = None
    incident_summary: str = ""
    symptoms: list[dict[str, str]] = field(default_factory=list)
    counterfactuals: dict[str, str] = field(default_factory=dict)


@dataclass
class Suggestion:
    kind: Literal["evidence", "understand"]
    probe_id: str
    score: float
    reason: str
    unlocks: Optional[str] = None


# --------------------------------------------------------------------------- Cluster weighting & scoring
def cluster_weight(cluster_count: int, gamma: float = 0.25) -> float:
    """Geometric attenuation gamma ** cluster_count bounding total cluster log-odds to <= 1 / (1 - gamma)."""
    if cluster_count < 0:
        raise ValueError("cluster_count must be >= 0")
    if not (0.0 <= gamma < 1.0):
        raise ValueError("gamma must lie in [0.0, 1.0)")
    return float(gamma ** cluster_count)


def _probe_cluster_id(probe: Probe) -> str:
    return probe.cluster_id if probe.cluster_id is not None else probe.id


def _finding_cluster_id(finding: Finding, probe: Probe) -> str:
    if finding.cluster_id is not None:
        return finding.cluster_id
    return _probe_cluster_id(probe)


def p_outcome_given_h(
    pred: Pred,
    outcome: Outcome,
    strength: str,
    weight: float = 1.0,
) -> float:
    """Likelihood kernel with tempered ratio lr_eff = lr ** weight.

    When weight=1.0, matches standard binary likelihood with ratio lr.
    For weight in [0, 1], preserves exact log-odds scaling w * log(1 / lr) between
    definite opposing predictions while remaining a valid normalized distribution over {yes, no}.
    """
    lr_map = CONFIG["likelihood_ratio"]
    assert isinstance(lr_map, dict)
    lr = float(lr_map[strength])
    if pred == "unsure" or weight <= 0.0:
        return 0.5
    lr_eff = lr ** weight
    return 1.0 / (1.0 + lr_eff) if pred == outcome else lr_eff / (1.0 + lr_eff)


def counted(finding: Finding) -> bool:
    """Exclude reported claims and findings that failed mechanical verification."""
    return finding.verified is not False and finding.cls != "reported"


def _cluster_counts(ledger: Ledger) -> dict[str, int]:
    counts: dict[str, int] = {}
    for finding in ledger.findings:
        if not counted(finding):
            continue
        probe = ledger.probes[finding.probe_id]
        cid = _finding_cluster_id(finding, probe)
        counts[cid] = counts.get(cid, 0) + 1
    return counts


def posterior(ledger: Ledger, gamma: Optional[float] = None) -> dict[str, float]:
    """Comparative posterior across ALL hypotheses with geometric cluster attenuation.

    Properties:
    - Shared predictions across all hypotheses move the posterior by exactly 0.0 (anti-anchoring).
    - Correlated findings sharing a cluster_id attenuate as gamma ** k (total weight <= 1 / (1 - gamma)).
    - Excludes reported facts and verified=False findings.
    - Disputed findings are scored at weak strength.
    """
    if not ledger.hypotheses:
        return {}
    g = float(CONFIG["cluster_gamma"]) if gamma is None else float(gamma)
    logp = {h.id: math.log(max(h.prior, 1e-300)) for h in ledger.hypotheses}
    seen_clusters: dict[str, int] = {}

    for finding in ledger.findings:
        if not counted(finding):
            continue
        probe = ledger.probes[finding.probe_id]
        cid = _finding_cluster_id(finding, probe)
        w = cluster_weight(seen_clusters.get(cid, 0), gamma=g)
        seen_clusters[cid] = seen_clusters.get(cid, 0) + 1
        strength = "weak" if finding.dispute else probe.strength
        for h in ledger.hypotheses:
            pred = probe.predictions.get(h.id, "unsure")
            logp[h.id] += math.log(p_outcome_given_h(pred, finding.outcome, strength, weight=w))

    max_lp = max(logp.values())
    z = sum(math.exp(v - max_lp) for v in logp.values())
    return {hid: math.exp(v - max_lp) / z for hid, v in logp.items()}


def entropy(dist: dict[str, float]) -> float:
    """Shannon entropy in nats."""
    return -sum(p * math.log(p) for p in dist.values() if p > 0.0)


def expected_info_gain(
    ledger: Ledger,
    probe: Probe,
    post: dict[str, float],
    weight: float = 1.0,
) -> float:
    """Cluster-weighted expected information gain EIG_w(probe) in nats."""
    h0 = entropy(post)
    expected_h = 0.0
    for outcome in ("yes", "no"):
        joint = {
            hid: post[hid]
            * p_outcome_given_h(
                probe.predictions.get(hid, "unsure"),
                outcome,
                probe.strength,
                weight=weight,
            )
            for hid in post
        }
        p_out = sum(joint.values())
        if p_out > 0.0:
            cond = {hid: v / p_out for hid, v in joint.items()}
            expected_h += p_out * entropy(cond)
    return max(0.0, h0 - expected_h)


# --------------------------------------------------------------------------- Probe ranking (1-step + 2-step)
def rank_next(ledger: Ledger, gamma: Optional[float] = None) -> list[Suggestion]:
    """Rank next investigative actions:
    1. 1-step feasible probes scored by EIG_w(t) / cost(t)
    2. 2-step prerequisite chains (prereq -> unlocked_probe) scored by
       EIG_w(t_unlocked) / (cost(t_pre) + cost(t_unlocked)), pointing to prereq
       with unlocks=unlocked_probe.id
    3. 'understand' code-read suggestions when UNSURE posterior mass >= 0.10 and code_ref is set.
    """
    g = float(CONFIG["cluster_gamma"]) if gamma is None else float(gamma)
    post = posterior(ledger, gamma=g)
    if not post:
        return []

    completed = {f.probe_id for f in ledger.findings if counted(f)}
    counts = _cluster_counts(ledger)

    def is_feasible(pr: Probe) -> bool:
        return pr.id not in completed and (pr.requires is None or pr.requires in completed)

    best_by_key: dict[tuple[str, str], Suggestion] = {}

    def record(sugg: Suggestion) -> None:
        key = (sugg.kind, sugg.probe_id)
        prev = best_by_key.get(key)
        if prev is None or sugg.score > prev.score:
            best_by_key[key] = sugg

    unsure_threshold = float(CONFIG["unsure_mass"])
    understand_cost = float(CONFIG["understand_cost_calls"])

    for pr in ledger.probes.values():
        if pr.id in completed:
            continue

        cid = _probe_cluster_id(pr)
        w_pr = cluster_weight(counts.get(cid, 0), gamma=g)
        eig_pr = expected_info_gain(ledger, pr, post, weight=w_pr)

        # Understand suggestion when UNSURE mass >= threshold and code_ref is present.
        unsure_mass = sum(
            post[hid] for hid in post if pr.predictions.get(hid, "unsure") == "unsure"
        )
        if unsure_mass >= unsure_threshold and pr.code_ref:
            preds_yes = {
                hid: ("yes" if pr.predictions.get(hid, "unsure") == "unsure" else pr.predictions[hid])
                for hid in post
            }
            preds_no = {
                hid: ("no" if pr.predictions.get(hid, "unsure") == "unsure" else pr.predictions[hid])
                for hid in post
            }
            resolved_yes = Probe(**{**pr.__dict__, "predictions": preds_yes})
            resolved_no = Probe(**{**pr.__dict__, "predictions": preds_no})
            potential = max(
                expected_info_gain(ledger, resolved_yes, post, weight=w_pr),
                expected_info_gain(ledger, resolved_no, post, weight=w_pr),
            )
            understand_score = max(0.0, potential - eig_pr) / understand_cost
            record(
                Suggestion(
                    kind="understand",
                    probe_id=pr.id,
                    score=understand_score,
                    reason=f"UNSURE on {unsure_mass:.0%} of belief; read {pr.code_ref} first",
                    unlocks=None,
                )
            )

        if is_feasible(pr):
            record(
                Suggestion(
                    kind="evidence",
                    probe_id=pr.id,
                    score=eig_pr / pr.cost_calls,
                    reason=f"gain {eig_pr:.3f} nats / {pr.cost_calls:g} calls",
                    unlocks=None,
                )
            )
        elif pr.requires is not None and pr.requires in ledger.probes:
            pre = ledger.probes[pr.requires]
            if is_feasible(pre):
                pre_cid = _probe_cluster_id(pre)
                unlocked_count = counts.get(cid, 0) + (1 if pre_cid == cid else 0)
                w_unlocked = cluster_weight(unlocked_count, gamma=g)
                eig_unlocked = expected_info_gain(ledger, pr, post, weight=w_unlocked)
                chain_cost = pre.cost_calls + pr.cost_calls
                chain_score = eig_unlocked / chain_cost
                record(
                    Suggestion(
                        kind="evidence",
                        probe_id=pre.id,
                        score=chain_score,
                        reason=(
                            f"2-step chain {pre.id} -> {pr.id}: "
                            f"unlocks gain {eig_unlocked:.3f} nats / {chain_cost:g} calls"
                        ),
                        unlocks=pr.id,
                    )
                )

    ranked = sorted(
        best_by_key.values(),
        key=lambda s: (-s.score, s.kind, s.probe_id),
    )
    limit = int(CONFIG["suggestions"])
    return ranked[:limit]


# --------------------------------------------------------------------------- Multi-cause expansion
def _verified_contradictions(ledger: Ledger, hypothesis_id: str) -> list[str]:
    out: list[str] = []
    for finding in ledger.findings:
        if not counted(finding) or finding.verified is not True:
            continue
        probe = ledger.probes[finding.probe_id]
        pred = probe.predictions.get(hypothesis_id, "unsure")
        if pred not in ("unsure", finding.outcome):
            out.append(finding.id)
    return out


def _combine_conjunctive_prediction(pred_a: Pred, pred_b: Pred) -> Pred:
    """Noisy-OR conjunctive emission rule for combining two component hypotheses."""
    if pred_a == pred_b:
        return pred_a
    if pred_a == "unsure":
        return pred_b
    if pred_b == "unsure":
        return pred_a
    return "yes"


def maybe_expand_multicause(
    ledger: Ledger,
    pair: tuple[str, str],
    predictions: Optional[dict[str, Pred]] = None,
    statement: Optional[str] = None,
) -> Optional[Hypothesis]:
    """Residual-triggered multi-cause expansion.

    Triggers only when EVERY single (non-multi_cause) hypothesis has >= 1 verified contradiction.
    Spawns conjunctive hypothesis '{a}_and_{b}' with kind='multi_cause' and populates its
    predictions across all probes so it is immediately retroactively scored against ledger history.
    """
    singles = [h for h in ledger.hypotheses if h.kind != "multi_cause"]
    if not singles:
        return None

    if not all(_verified_contradictions(ledger, h.id) for h in singles):
        return None

    h_by_id = {h.id: h for h in ledger.hypotheses}
    id_a, id_b = pair
    if id_a not in h_by_id or id_b not in h_by_id:
        raise ValueError(f"Unknown hypothesis in pair {pair!r}")
    if id_a == id_b:
        raise ValueError("Multi-cause pair must contain two distinct hypotheses")

    h_a, h_b = h_by_id[id_a], h_by_id[id_b]
    new_id = f"{id_a}_and_{id_b}"
    existing_pairs = {
        frozenset(h.conjunctive_of)
        for h in ledger.hypotheses
        if h.kind == "multi_cause" and h.conjunctive_of
    }
    if new_id in h_by_id or frozenset((id_a, id_b)) in existing_pairs:
        return None

    prior = max(1e-4, h_a.prior * h_b.prior)
    stmt = statement or f"Concurrent interaction of {id_a} ({h_a.statement}) AND {id_b} ({h_b.statement})"
    new_h = Hypothesis(
        id=new_id,
        statement=stmt,
        kind="multi_cause",
        prior=prior,
        conjunctive_of=(id_a, id_b),
    )

    overrides = predictions or {}
    for probe in ledger.probes.values():
        if probe.id in overrides:
            probe.predictions[new_id] = overrides[probe.id]
        elif new_id not in probe.predictions:
            pa = probe.predictions.get(id_a, "unsure")
            pb = probe.predictions.get(id_b, "unsure")
            probe.predictions[new_id] = _combine_conjunctive_prediction(pa, pb)

    ledger.hypotheses.append(new_h)
    return new_h


# --------------------------------------------------------------------------- Obligations, stop & confidence
def obligations(ledger: Ledger) -> dict[str, list[str]]:
    """Report obligations met by counted findings."""
    met: dict[str, list[str]] = {o: [] for o in OBLIGATIONS}
    for finding in ledger.findings:
        if not counted(finding):
            continue
        probe = ledger.probes[finding.probe_id]
        for obl in probe.satisfies:
            if obl in met:
                met[obl].append(finding.id)
    return met


def open_obligation_probes(ledger: Ledger) -> dict[str, list[str]]:
    completed = {f.probe_id for f in ledger.findings if counted(f)}
    met = obligations(ledger)
    return {
        obl: [
            p.id
            for p in ledger.probes.values()
            if obl in p.satisfies and p.id not in completed
        ]
        for obl in OBLIGATIONS
        if not met[obl]
    }


def rivals_ruled_out(ledger: Ledger, leader: str) -> dict[str, list[str]]:
    """For every rival hypothesis != leader, list verified counted findings contradicting it."""
    res: dict[str, list[str]] = {h.id: [] for h in ledger.hypotheses if h.id != leader}
    for finding in ledger.findings:
        if not counted(finding) or finding.verified is not True:
            continue
        probe = ledger.probes[finding.probe_id]
        for rival_id in res:
            pred = probe.predictions.get(rival_id, "unsure")
            if pred not in ("unsure", finding.outcome):
                res[rival_id].append(finding.id)
    return res


def refuter_attempted(ledger: Ledger, leader: str) -> bool:
    """True if at least one counted discriminating probe put the leader at risk."""
    for finding in ledger.findings:
        if not counted(finding):
            continue
        probe = ledger.probes[finding.probe_id]
        if probe.predictions.get(leader, "unsure") == "unsure":
            continue
        definite_preds = {
            probe.predictions.get(h.id, "unsure")
            for h in ledger.hypotheses
            if probe.predictions.get(h.id, "unsure") != "unsure"
        }
        if len(definite_preds) > 1:
            return True
    return False


def should_stop(ledger: Ledger) -> tuple[str, str]:
    """Decide whether to stop investigation ('stop' | 'voi_stop' | 'guard_stop' | 'continue')."""
    if ledger.calls_used >= int(CONFIG["runaway_guard_calls"]):
        return "guard_stop", "runaway guard reached; confidence capped at Low"

    post = posterior(ledger)
    if not post:
        return "continue", "no hypotheses registered"

    leader = max(post, key=lambda hid: (post[hid], hid))
    code_findings = sum(
        1
        for f in ledger.findings
        if counted(f) and ledger.probes[f.probe_id].capability.startswith("code")
    )
    rivals = rivals_ruled_out(ledger, leader)
    open_obl = open_obligation_probes(ledger)
    pending = {obl: ps for obl, ps in open_obl.items() if ps}

    stop_post = float(CONFIG["stop_posterior"])
    min_code = int(CONFIG["min_code_findings"])
    if (
        post[leader] >= stop_post
        and all(rivals.values())
        and code_findings >= min_code
        and refuter_attempted(ledger, leader)
        and not open_obl
    ):
        return "stop", f"{leader} at {post[leader]:.3f}; rivals contradicted; obligations met"

    if pending:
        detail = ", ".join(f"{obl} via {ps[0]}" for obl, ps in pending.items())
        return "continue", f"obligations pending: {detail}"

    sugg = [s for s in rank_next(ledger) if s.kind == "evidence"]
    best = sugg[0].score if sugg else 0.0
    if best < float(CONFIG["voi_epsilon"]) and post[leader] >= float(CONFIG["voi_min_posterior"]):
        return "voi_stop", f"best gain/call {best:.4f} < eps; confidence capped at Medium"

    missing: list[str] = []
    if post[leader] < stop_post:
        missing.append(f"posterior {post[leader]:.3f} < {stop_post}")
    missing.extend(f"rival {hid} not yet contradicted" for hid, fs in rivals.items() if not fs)
    if code_findings < min_code:
        missing.append(f"{code_findings} code findings < {min_code}")
    if not refuter_attempted(ledger, leader):
        missing.append("no discriminating refuter attempted against leader")
    return "continue", "; ".join(missing)


def compute_confidence(ledger: Ledger, stop_status: str) -> tuple[str, list[str]]:
    """Compute epistemic confidence band ('High' | 'Medium' | 'Low') and active caps."""
    post = posterior(ledger)
    if not post:
        return "Low", ["no hypotheses in ledger -> Low"]

    leader = max(post, key=lambda hid: (post[hid], hid))
    caps: list[str] = []

    chain = [
        f
        for f in ledger.findings
        if counted(f) and ledger.probes[f.probe_id].predictions.get(leader, "unsure") == f.outcome
    ]
    has_verified_runtime = any(
        f.cls == "incident_observed" and f.verified is True for f in chain
    )
    if not has_verified_runtime:
        caps.append("no verified incident-observed evidence on the chain -> max Medium")

    met = obligations(ledger)
    if not met["code_site"]:
        caps.append("no verified code site -> max Medium")
    if not met["intent"]:
        caps.append("no intent check -> max Medium")
    if not met["attribution"]:
        caps.append("no attribution evidence -> max Medium")

    rivals = rivals_ruled_out(ledger, leader)
    uncontradicted = [hid for hid, fs in rivals.items() if not fs]
    if uncontradicted:
        caps.append(f"rivals not contradicted ({', '.join(uncontradicted)}) -> max Medium")

    if stop_status == "voi_stop":
        caps.append("value-of-information stop -> max Medium")
    if stop_status == "guard_stop":
        caps.append("runaway guard -> Low")

    if ledger.verifier_verdict in ("INTERPRETATION_DISPUTE", "UNVERIFIABLE"):
        caps.append(f"verifier: {ledger.verifier_verdict} -> max Medium")
    elif ledger.verifier_verdict == "FACTUAL_ERROR":
        caps.append("unresolved FACTUAL_ERROR -> Low")
    elif ledger.verifier_verdict is None:
        caps.append("verifier not run -> max Medium")
    elif ledger.verifier_verdict != "VERIFIED":
        caps.append(f"verifier verdict {ledger.verifier_verdict} != VERIFIED -> max Medium")

    voi_min = float(CONFIG["voi_min_posterior"])
    stop_post = float(CONFIG["stop_posterior"])
    if any("-> Low" in c for c in caps) or post[leader] < voi_min:
        return "Low", caps
    if caps or post[leader] < stop_post or ledger.verifier_verdict != "VERIFIED":
        return "Medium", caps
    return "High", caps


# --------------------------------------------------------------------------- Timeline & mechanical gate
def timeline_add(ledger: Ledger, ev: TimelineEvent) -> None:
    """Append a timeline event after enforcing strict class and replay_cutoff guards."""
    if ev.cls == "code_behaviour":
        raise ValueError(
            "REFUSED: code_behaviour describes what CAN happen; it is not a timeline event"
        )
    if ledger.replay_cutoff is not None and ev.t > ledger.replay_cutoff:
        raise ValueError(
            f"REFUSED: event timestamp {ev.t} exceeds replay_cutoff {ledger.replay_cutoff}"
        )
    ledger.timeline.append(ev)
    ledger.timeline.sort(key=lambda e: e.t)


def onset(ledger: Ledger) -> Optional[TimelineEvent]:
    """First directly observed anomaly on the timeline."""
    observed = [e for e in ledger.timeline if e.anomaly and e.cls == "incident_observed"]
    return observed[0] if observed else None


def timing_check(ledger: Ledger, cause_time: float) -> str:
    first = onset(ledger)
    if first is None:
        return "UNVERIFIABLE: no observed onset"
    return "PASS: cause precedes onset" if cause_time <= first.t else "REFUTED: cause after onset"


def mechanical_gate(
    ledger: Ledger,
    rerun_fn: Callable[[str], Optional[str]],
) -> list[str]:
    """Verify every incident_observed and code_behaviour literal verbatim via rerun_fn(call_id)
    and enforce replay_cutoff. Mutates f.verified in place and returns problem descriptions."""
    problems: list[str] = []
    for finding in ledger.findings:
        if finding.cls not in ("incident_observed", "code_behaviour"):
            continue
        raw_output = rerun_fn(finding.call_id) or ""
        literal_ok = bool(finding.literal) and (finding.literal in raw_output)
        cutoff_ok = not (
            ledger.replay_cutoff is not None
            and finding.timestamp is not None
            and finding.timestamp > ledger.replay_cutoff
        )
        finding.verified = literal_ok and cutoff_ok
        if not literal_ok:
            kind_label = "code literal" if finding.cls == "code_behaviour" else "literal"
            problems.append(f"{finding.id}: {kind_label} not found in re-run of {finding.call_id}")
        if not cutoff_ok:
            problems.append(
                f"{finding.id}: timestamp {finding.timestamp} exceeds replay_cutoff {ledger.replay_cutoff}"
            )
    return problems


# --------------------------------------------------------------------------- Deterministic Markdown renderer
def render_report(ledger: Ledger, stop_status: str) -> str:
    """Deterministic, zero-LLM Markdown report renderer from the verified ledger."""
    post = posterior(ledger)
    band, caps = compute_confidence(ledger, stop_status)
    lines: list[str] = ["# RCA Report", ""]

    if not post:
        lines.extend(
            [
                f"**Root cause ({band}):** Unresolved (no hypotheses in ledger)",
                "**Status:** insufficient_evidence",
                f"**Stop status:** {stop_status}",
            ]
        )
        return "\n".join(lines) + "\n"

    h_by_id = {h.id: h for h in ledger.hypotheses}
    ordered_h = sorted(post.items(), key=lambda kv: (-kv[1], kv[0]))
    leader_id, leader_p = ordered_h[0]
    leader = h_by_id[leader_id]
    verdict_kind = "insufficient_evidence" if band == "Low" else leader.kind

    lines.extend(
        [
            f"**Root cause ({band}):** {leader.statement} (`{leader.id}`, posterior={leader_p:.3f})",
            f"**Status:** {verdict_kind}",
            f"**Stop status:** {stop_status}",
            f"**Verifier verdict:** {ledger.verifier_verdict or 'not_run'}",
            f"**Confidence caps:** {'; '.join(caps) if caps else 'none'}",
            "",
        ]
    )

    if ledger.incident_summary:
        lines.extend(["## Incident Summary", ledger.incident_summary, ""])

    lines.append("## Posterior Distribution")
    for hid, prob in ordered_h:
        h = h_by_id[hid]
        conj = f" [conjunctive_of={','.join(h.conjunctive_of)}]" if h.conjunctive_of else ""
        lines.append(f"- `{hid}` ({h.kind}{conj}): {prob:.4f} — {h.statement}")
    lines.append("")

    lines.append("## Timeline")
    if ledger.timeline:
        for ev in sorted(ledger.timeline, key=lambda e: e.t):
            mark = " [ANOMALY]" if ev.anomaly else ""
            ref = f" (finding: {ev.finding_id})" if ev.finding_id else ""
            lines.append(f"- `t={ev.t}` [{ev.cls}] {ev.source}: {ev.event}{mark}{ref}")
    else:
        lines.append("- N/A (no timeline events recorded)")
    lines.append("")

    lines.append("## Evidence Chain")
    chain = [
        f
        for f in ledger.findings
        if counted(f) and ledger.probes[f.probe_id].predictions.get(leader_id, "unsure") == f.outcome
    ]
    if chain:
        for idx, f in enumerate(chain, start=1):
            flags = [f.cls, f.tag, f"verified={f.verified}"]
            if f.dispute:
                flags.append("disputed")
            lines.append(
                f"{idx}. `{f.id}` (`{f.probe_id}`={f.outcome}; {', '.join(flags)}; "
                f"call=`{f.call_id}`): `{f.literal}`"
            )
    else:
        lines.append("- No supporting evidence recorded on the leading chain.")
    lines.append("")

    met = obligations(ledger)
    lines.append("## Obligations")
    for obl in OBLIGATIONS:
        refs = ", ".join(met[obl]) if met[obl] else "MISSING"
        lines.append(f"- **{obl}:** {refs}")
    lines.append("")

    rivals = rivals_ruled_out(ledger, leader_id)
    lines.append("## Alternatives Ruled Out")
    if rivals:
        for rival_id in sorted(rivals):
            rh = h_by_id[rival_id]
            refs = ", ".join(rivals[rival_id]) if rivals[rival_id] else "NOT CONTRADICTED"
            lines.append(f"- `{rival_id}` ({rh.statement}): {refs}")
    else:
        lines.append("- None")
    lines.append("")

    if ledger.symptoms:
        lines.append("## Symptoms")
        for sym in ledger.symptoms:
            lines.append(
                f"- {sym.get('symptom', '?')} -> {sym.get('explained_by', 'UNEXPLAINED')}"
            )
        lines.append("")

    if ledger.counterfactuals:
        lines.append("## Counterfactuals")
        for k in sorted(ledger.counterfactuals):
            lines.append(f"- **{k}:** {ledger.counterfactuals[k]}")
        lines.append("")

    lines.append("## To Raise Confidence")
    if caps:
        for cap in caps:
            lines.append(f"- Resolve: {cap}")
    else:
        lines.append("- None — all criteria for High confidence are satisfied.")

    return "\n".join(lines) + "\n"
