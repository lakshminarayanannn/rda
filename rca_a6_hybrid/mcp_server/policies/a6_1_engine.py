"""
A6.1: Production-hardened extension of the A6 policy engine (mcp_server/policies/a6_engine.py).

Wraps and reuses A6's core cluster-attenuated Bayesian scoring without mutating a6_engine.py,
while closing every failure mode (F1-F4) and engine bug discovered in shadow-mode field runs
and multi-review code audits:

  F1 / Bug 1  Version-bound verification (leader_id + chain_ids + findings_count_at_check).
              Server computes the overall verdict from per-hop verdicts.
              OPEN hops require a registered runnable probe separating leader from a live
              rival, closing an obligation, or testing a nominated unverified_candidate
              hypothesis; otherwise mechanically downgraded to DISPUTED.
              Up to 2 bounded repair rounds (<= 20 calls/round) with closing re-verification
              always permitted after Round 2. Retracting a CONTRADICTED finding triggers
              REPAIR_FACTUAL cleanly instead of falsely jumping to STALE_LEADER.
              Any post-verification leader switch cannot publish above Low until re-verified.

  F2          Data-triggered input_provenance tracked PER mismatched ValueFact key
              (log -> code or code -> log order; missing logs convert hop 1 into an
              actionable gap without blocking code-writer analysis), plus zero-cost regex
              mismatch candidate extraction.

  F3 / Bug 2  Obligations (code_site, attribution) bound strictly to the current leader's
              pinned path:lines@commit. Attribution is derived and enforced at Medium too
              when the build window is known (otherwise emits an access_request gap).

  F4          Deterministic renderer always emits Key Facts (verified incident observations,
              pinned sites, revisions, build window), all actionable gaps ranked by EIG/call,
              and a server-computed fix_decision ("firm" | "tentative" | "none").

  C7 / Guard  Explicit open-world H_UNKNOWN support (never blocks stop as an uncontradicted
              rival; gated by max_unknown_mass <= 0.05; leader == H_UNKNOWN forces Low / no fix)
              and explicit stop_status == "stop" enforcement in compute_confidence61().
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from typing import Literal, Optional

from mcp_server.policies import a6_engine as A
from mcp_server.policies.a6_engine import Hypothesis, Ledger, Probe, counted, posterior

CONFIG61: dict[str, object] = {
    "max_repair_rounds": 2,
    "repair_round_max_calls": 20,
    "delta_verify_max_calls": 6,
    "full_reverify_max_calls": 10,
    "attribution_cost_calls": 2.0,
    "provenance_log_cost_calls": 3.0,
    "provenance_code_cost_calls": 4.0,
    "live_rival_min_posterior": 0.01,
    "unknown_prior": 0.10,
    "max_unknown_mass": 0.05,
    "max_summarised_notes": 5,
}

UNKNOWN_HYP_ID = "H_UNKNOWN"
HopVerdict = Literal["SUPPORTED", "CONTRADICTED", "OPEN", "DISPUTED", "UNVERIFIABLE"]
PIN = re.compile(r"^[^@\s]+:\d+(-\d+)?@[0-9a-fA-F]{6,40}$")  # path:line[-line]@commit
BANDS = ("Low", "Medium", "High")

# Zero-cost deterministic extractor for config/parameter mismatch rejection literals.
MISMATCH_LITERAL_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"parameter\s+['\"](?P<key>[A-Za-z0-9_.-]+)['\"]\s+not\s+in\s+active\s+config", re.I),
    re.compile(r"unknown\s+(?:parameter|config|key|option)\s*[:=]?\s*['\"]?(?P<key>[A-Za-z0-9_.-]+)['\"]?", re.I),
    re.compile(r"(?:config|value|state)\s+mismatch\s+(?:for|on)\s+['\"]?(?P<key>[A-Za-z0-9_.-]+)['\"]?", re.I),
)


# --------------------------------------------------------------------------- data model
@dataclass
class HopCheck:
    hop: str  # finding id on the proposed chain, or "missing:<label>" for an uninvestigated link
    verdict: HopVerdict
    probe_id: Optional[str] = None  # OPEN: runnable probe that would close the hop
    candidate_hypothesis_id: Optional[str] = None  # optional open-world unverified candidate
    literal: str = ""  # CONTRADICTED: verbatim contradicting literal
    call_id: str = ""
    note: str = ""


@dataclass
class Verification:
    leader_id: str
    chain_ids: frozenset
    chain_hash: str
    hops: list
    findings_count_at_check: int
    repair_round_at_check: int
    rival_id: Optional[str] = None
    overall: str = ""  # computed by the server
    downgraded: list = field(default_factory=list)


@dataclass
class ValueFact:
    key: str
    observed: str
    configured: Optional[str]  # None: absent from the configured source
    finding_id: str


@dataclass
class Gap:
    id: str
    kind: Literal["evidence_request", "access_request", "note"]
    text: str
    probe_id: Optional[str] = None


@dataclass
class Ledger61(Ledger):
    verifications: list = field(default_factory=list)
    value_facts: list = field(default_factory=list)
    gaps: list = field(default_factory=list)
    unavailable: set = field(default_factory=set)
    build_window: Optional[tuple] = None  # (last_good_build, failing_build)
    revisions: dict = field(default_factory=dict)
    unverified_candidates: set = field(default_factory=set)
    repair_rounds: int = 0
    repair_calls_used: int = 0


# --------------------------------------------------------------------------- helpers
def _finding(L: Ledger61, fid: str):
    return next(f for f in L.findings if f.id == fid)


def _cap(band: str, top: str) -> str:
    return band if BANDS.index(band) <= BANDS.index(top) else top


def ensure_unknown_hypothesis(L: Ledger61, prior: Optional[float] = None) -> Hypothesis:
    """Ensure the open-world catch-all H_UNKNOWN exists (predicts 'unsure' on every probe)."""
    for h in L.hypotheses:
        if h.id == UNKNOWN_HYP_ID:
            return h
    p = float(CONFIG61["unknown_prior"]) if prior is None else float(prior)
    unk = Hypothesis(
        id=UNKNOWN_HYP_ID,
        statement="Unmodeled root cause outside current candidate hypotheses",
        kind="environment",  # compatible with A6 HypothesisKind; identified by UNKNOWN_HYP_ID
        prior=p,
    )
    L.hypotheses.append(unk)
    return unk


def register_unverified_candidate(
    L: Ledger61,
    hid: str,
    statement: str,
    kind: str = "defect",
    prior: float = 0.08,
) -> Hypothesis:
    """Allow the verifier to nominate an unmodeled upstream hypothesis without promoting it.
    Leader-bound verification guarantees it cannot be published above Low without new evidence
    and a full fresh re-verification."""
    for h in L.hypotheses:
        if h.id == hid:
            L.unverified_candidates.add(hid)
            return h
    cand = Hypothesis(id=hid, statement=statement, kind=kind, prior=prior)  # type: ignore[arg-type]
    L.hypotheses.append(cand)
    L.unverified_candidates.add(hid)
    return cand


def extract_value_mismatch_candidates(literal: str) -> list[str]:
    """Zero-cost deterministic regex detector for config/parameter mismatch literals."""
    found: list[str] = []
    for pat in MISMATCH_LITERAL_PATTERNS:
        for m in pat.finditer(literal or ""):
            key = m.group("key")
            if key not in found:
                found.append(key)
    return found


def leader_of(L: Ledger61) -> Optional[str]:
    post = posterior(L)
    return max(post, key=lambda h: (post[h], h)) if post else None


def chain_of(L: Ledger61, hid: str) -> list:
    """Counted findings whose outcome the hypothesis predicted."""
    return [
        f for f in L.findings
        if counted(f) and L.probes[f.probe_id].predictions.get(hid, "unsure") == f.outcome
    ]


def chain_hash_of(L: Ledger61, hid: str) -> str:
    """Deterministic SHA-256 hash over (leader_id, supporting finding_ids, outcomes, literals)."""
    parts = [hid]
    for f in sorted(chain_of(L, hid), key=lambda x: x.id):
        parts.append(f"{f.id}:{f.probe_id}:{f.outcome}:{f.cls}:{f.verified}:{f.dispute}:{f.literal}")
    return hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()[:16]


def pinned(probe: Probe) -> bool:
    return bool(probe.code_ref and PIN.match(probe.code_ref))


def _path(ref: Optional[str]) -> Optional[str]:
    return ref.split(":")[0].split("@")[0] if ref else None


def add_gap(L: Ledger61, gap: Gap) -> None:
    if all(g.id != gap.id for g in L.gaps):
        L.gaps.append(gap)


def add_probe(L: Ledger61, probe: Probe) -> None:
    if probe.id in L.probes:
        raise ValueError(f"probe {probe.id} already registered")
    L.probes[probe.id] = probe


def set_predictions(L: Ledger61, probe_id: str, preds: dict) -> None:
    """Fill predictions on server-derived probes before running them."""
    L.probes[probe_id].predictions.update(preds)


def mark_unavailable(L: Ledger61, probe_id: str, reason: str) -> None:
    """Mark evidence for a probe unavailable: stops blocking, becomes an actionable gap,
    and unblocks any dependent probe that required it."""
    p = L.probes[probe_id]
    L.unavailable.add(probe_id)
    add_gap(L, Gap(f"gap:{probe_id}", "evidence_request", f"{p.question} Unavailable: {reason}", probe_id))
    p.satisfies = ()
    for q in L.probes.values():
        if q.requires == probe_id:
            q.requires = None


# --------------------------------------------------------------------------- obligations (bound to the leader)
def mismatched_value_keys(L: Ledger61) -> list[str]:
    keys: list[str] = []
    for vf in L.value_facts:
        if vf.configured != vf.observed and vf.key not in keys:
            keys.append(vf.key)
    return keys


def provenance_required(L: Ledger61) -> bool:
    return bool(mismatched_value_keys(L))


def leader_sites(L: Ledger61, site_ids: list) -> list:
    """The leader's own code sites: pinned sites on its chain that separate it from a live rival.
    Falls back to every pinned site on the chain when none separates (e.g. a by-design guard)."""
    lead = leader_of(L)
    if lead is None:
        return []
    rivals = _live_rivals(L, lead)
    own = [fid for fid in site_ids if _separates(L.probes[_finding(L, fid).probe_id], lead, rivals)]
    return own or list(site_ids)


def _provenance_findings_for_key(L: Ledger61, key: str) -> list[str]:
    """Counted findings satisfying input_provenance specifically for `key` (or generic if only 1 key)."""
    mismatched = mismatched_value_keys(L)
    out: list[str] = []
    for f in L.findings:
        if not counted(f):
            continue
        p = L.probes[f.probe_id]
        if "input_provenance" not in p.satisfies:
            continue
        # Match key-scoped derived probes (prov_*:<key>) or explicit key tag; allow generic only for 1 mismatch
        if p.id.endswith(f":{key}") or f"input_provenance:{key}" in p.satisfies or len(mismatched) == 1:
            out.append(f.id)
    return out


def obligations61(L: Ledger61) -> dict[str, list[str]]:
    lead = leader_of(L)
    on_chain = {f.id for f in chain_of(L, lead)} if lead else set()
    met = A.obligations(L)
    # code_site: pinned to a commit and on the current leader's chain
    met["code_site"] = [
        fid for fid in met["code_site"]
        if fid in on_chain and pinned(L.probes[_finding(L, fid).probe_id])
    ]
    site_paths = {_path(L.probes[_finding(L, fid).probe_id].code_ref) for fid in leader_sites(L, met["code_site"])}
    # attribution: about the leader's code site (or generic, if the probe names no code)
    met["attribution"] = [
        fid for fid in met["attribution"]
        if L.probes[_finding(L, fid).probe_id].code_ref is None
        or _path(L.probes[_finding(L, fid).probe_id].code_ref) in site_paths
    ]
    keys = mismatched_value_keys(L)
    if keys:
        all_prov: list[str] = []
        for k in keys:
            per_key = _provenance_findings_for_key(L, k)
            if len(keys) > 1:
                met[f"input_provenance:{k}"] = per_key
            all_prov.extend(per_key)
        # Aggregate input_provenance is met ONLY if EVERY mismatched key has a finding (or is unavailable)
        if all(
            _provenance_findings_for_key(L, k) or f"prov_writer_code:{k}" in L.unavailable
            for k in keys
        ):
            met["input_provenance"] = all_prov
        else:
            met["input_provenance"] = []
    return met


def derive_obligation_probes(L: Ledger61) -> list[str]:
    """Register probes an obligation needs when they follow mechanically from the ledger.
    Idempotent. Returns ids of newly registered probes."""
    new: list[str] = []
    unsure = {h.id: "unsure" for h in L.hypotheses}
    met = obligations61(L)
    if not met["attribution"]:
        for fid in leader_sites(L, met["code_site"]):
            ref = L.probes[_finding(L, fid).probe_id].code_ref
            site = ref.split("@")[0]
            pid = f"auto_attr:{site}"
            if pid in L.probes:
                continue
            if L.build_window is None:
                add_gap(L, Gap(
                    f"gap:attr:{site}", "access_request",
                    f"Attribution for {site}: provide the last-good and failing build ids "
                    f"so the history of these lines can be checked.",
                ))
                continue
            last_good, failing = L.build_window
            add_probe(L, Probe(
                id=pid, capability="code_history",
                question=f"Did any commit touch {site} between {last_good} and {failing}?",
                predictions=dict(unsure), strength="weak",
                cost_calls=float(CONFIG61["attribution_cost_calls"]),
                code_ref=ref, satisfies=("attribution",),
            ))
            new.append(pid)
    for vf in L.value_facts:
        if vf.configured == vf.observed:
            continue
        p1, p2 = f"prov_last_write:{vf.key}", f"prov_writer_code:{vf.key}"
        if p1 not in L.probes:
            add_probe(L, Probe(
                id=p1, capability="log_query",
                question=(
                    f"Before onset, which writes of '{vf.key}' to shared or persisted state "
                    f"executed, and does the last one carry {vf.observed!r}?"
                ),
                predictions=dict(unsure), strength="strong",
                cost_calls=float(CONFIG61["provenance_log_cost_calls"]),
            ))
            new.append(p1)
        if p2 not in L.probes:
            add_probe(L, Probe(
                id=p2, capability="code_trace",
                question=f"Which code path performed that last write of '{vf.key}'?",
                predictions=dict(unsure), strength="strong",
                cost_calls=float(CONFIG61["provenance_code_cost_calls"]),
                requires=None if p1 in L.unavailable else p1,
                satisfies=("input_provenance", f"input_provenance:{vf.key}"),
            ))
            new.append(p2)
    return new


def open_obligation_probes61(L: Ledger61) -> dict[str, list[str]]:
    completed = {f.probe_id for f in L.findings if counted(f)}
    met = obligations61(L)
    site_paths = {_path(L.probes[_finding(L, fid).probe_id].code_ref) for fid in leader_sites(L, met["code_site"])}
    keys = mismatched_value_keys(L)
    obl_keys = list(A.OBLIGATIONS)
    if len(keys) == 1:
        obl_keys.append("input_provenance")
    elif len(keys) > 1:
        obl_keys.extend(f"input_provenance:{k}" for k in keys)

    def relevant(o: str, p: Probe) -> bool:
        if o == "attribution":
            return p.code_ref is None or _path(p.code_ref) in site_paths
        if o.startswith("input_provenance:"):
            k = o.split(":", 1)[1]
            return p.id.endswith(f":{k}") or o in p.satisfies
        return True

    return {
        o: [
            p.id for p in L.probes.values()
            if (o in p.satisfies or (o.startswith("input_provenance:") and "input_provenance" in p.satisfies and relevant(o, p)))
            and relevant(o, p)
            and p.id not in completed
            and p.id not in L.unavailable
        ]
        for o in obl_keys if not met.get(o)
    }


def _rivals_ruled_out_excl_unknown(L: Ledger61, leader: str) -> dict[str, list[str]]:
    res = A.rivals_ruled_out(L, leader)
    res.pop(UNKNOWN_HYP_ID, None)
    return res


def should_stop61(L: Ledger61) -> tuple[str, str]:
    derive_obligation_probes(L)
    if L.calls_used >= int(A.CONFIG["runaway_guard_calls"]):
        return A.should_stop(L)

    post = posterior(L)
    if not post:
        return "continue", "no hypotheses registered"
    lead = leader_of(L)
    assert lead is not None

    pending = {o: ps for o, ps in open_obligation_probes61(L).items() if ps}
    if pending:
        done = {f.probe_id for f in L.findings if counted(f)}

        def route(pid: str) -> str:
            req = L.probes[pid].requires
            return f"{req} -> {pid}" if req and req not in done else pid

        return "continue", "obligations pending: " + ", ".join(f"{o} via {route(ps[0])}" for o, ps in pending.items())

    # Open-world H_UNKNOWN handling: H_UNKNOWN predicts 'unsure' everywhere, so exclude it from
    # contradiction requirements and gate 'stop' on post[H_UNKNOWN] <= max_unknown_mass.
    has_unknown = UNKNOWN_HYP_ID in post
    if lead == UNKNOWN_HYP_ID:
        return "continue", f"H_UNKNOWN leads at {post[UNKNOWN_HYP_ID]:.3f}; discover unmodeled hypothesis"

    if has_unknown:
        unk_mass = post[UNKNOWN_HYP_ID]
        max_unk = float(CONFIG61["max_unknown_mass"])
        code_findings = sum(
            1 for f in L.findings if counted(f) and L.probes[f.probe_id].capability.startswith("code")
        )
        rivals = _rivals_ruled_out_excl_unknown(L, lead)
        open_obl = open_obligation_probes61(L)
        stop_post = float(A.CONFIG["stop_posterior"])
        min_code = int(A.CONFIG["min_code_findings"])
        if (
            post[lead] >= stop_post
            and unk_mass <= max_unk
            and all(rivals.values())
            and code_findings >= min_code
            and A.refuter_attempted(L, lead)
            and not open_obl
        ):
            return "stop", f"{lead} at {post[lead]:.3f} (H_UNKNOWN={unk_mass:.3f}); rivals contradicted; obligations met"
        sugg = [s for s in A.rank_next(L) if s.kind == "evidence"]
        best = sugg[0].score if sugg else 0.0
        if best < float(A.CONFIG["voi_epsilon"]) and post[lead] >= float(A.CONFIG["voi_min_posterior"]):
            return "voi_stop", f"best gain/call {best:.4f} < eps; confidence capped at Medium"
        return "continue", f"posterior {post[lead]:.3f}, H_UNKNOWN={unk_mass:.3f}"

    return A.should_stop(L)


# --------------------------------------------------------------------------- verification and repair
def _live_rivals(L: Ledger61, leader: str) -> list[str]:
    post = posterior(L)
    floor = float(CONFIG61["live_rival_min_posterior"])
    return [h for h, p in post.items() if h != leader and h != UNKNOWN_HYP_ID and p >= floor]


def _separates(p: Probe, leader: str, rivals: list[str]) -> bool:
    a = p.predictions.get(leader, "unsure")
    return a != "unsure" and any(p.predictions.get(r, "unsure") not in ("unsure", a) for r in rivals)


def submit_verification(L: Ledger61, leader_id: str, hops: list, rival_id: Optional[str] = None) -> Verification:
    lead = leader_of(L)
    if leader_id != lead:
        raise ValueError(f"verification must target the current leader ({lead}), not {leader_id}")
    chain_ids = frozenset(f.id for f in chain_of(L, lead))
    v = Verification(
        leader_id=lead,
        chain_ids=chain_ids,
        chain_hash=chain_hash_of(L, lead),
        hops=list(hops),
        findings_count_at_check=len(L.findings),
        repair_round_at_check=L.repair_rounds,
        rival_id=rival_id,
    )
    rivals = _live_rivals(L, lead)
    completed = {f.probe_id for f in L.findings if counted(f)}
    for hc in v.hops:
        if hc.verdict == "OPEN":
            p = L.probes.get(hc.probe_id or "")
            cand_rivals = list(rivals)
            if hc.candidate_hypothesis_id and hc.candidate_hypothesis_id in {h.id for h in L.hypotheses}:
                cand_rivals.append(hc.candidate_hypothesis_id)
            ok = p is not None and p.id not in completed and p.id not in L.unavailable and (
                _separates(p, lead, cand_rivals) or bool(p.satisfies)
            )
            if not ok:
                hc.verdict = "DISPUTED"
                v.downgraded.append(f"{hc.hop}: OPEN without a registered, separating, runnable probe")
        if hc.verdict == "CONTRADICTED" and not (hc.literal and hc.call_id):
            hc.verdict = "DISPUTED"
            v.downgraded.append(f"{hc.hop}: CONTRADICTED without a quoted literal and call id")
    on_chain = [hc for hc in v.hops if hc.hop in chain_ids]
    if any(hc.verdict == "CONTRADICTED" for hc in on_chain):
        v.overall = "REPAIR_FACTUAL"
    elif any(hc.verdict == "OPEN" for hc in v.hops):
        v.overall = "REPAIR_OPEN_HOP"
    elif any(hc.verdict == "DISPUTED" and (hc.hop in chain_ids or hc.hop.startswith("missing:")) for hc in v.hops):
        # An objection the verifier cannot turn into a runnable probe is a dispute, never a pass.
        v.overall = "INTERPRETATION_DISPUTE"
    elif any(hc.verdict == "UNVERIFIABLE" for hc in v.hops):
        v.overall = "UNVERIFIABLE"
    else:
        v.overall = "VERIFIED"
    for hc in on_chain:
        f = _finding(L, hc.hop)
        if hc.verdict == "DISPUTED":
            f.dispute = True  # A6 rule: scored at weak strength
        if hc.verdict == "CONTRADICTED":
            f.verified = False  # retracted until the repair round re-reads it
    # Recompute chain_hash after applying dispute/retraction mutations so STALE_CHAIN detects only post-verif edits
    v.chain_hash = chain_hash_of(L, lead)
    L.verifications.append(v)
    L.verifier_verdict = {"REPAIR_FACTUAL": "FACTUAL_ERROR", "REPAIR_OPEN_HOP": "UNVERIFIABLE"}.get(v.overall, v.overall)
    return v


def verification_status(L: Ledger61) -> tuple[str, list[str]]:
    if not L.verifications:
        return "NOT_RUN", []
    v = L.verifications[-1]
    # If the latest verification explicitly requested repair AND no new findings have been added yet,
    # preserve REPAIR_FACTUAL / REPAIR_OPEN_HOP even if retracting a contradicted finding temporarily
    # shifted the posterior before repair_plan() ran (fixes Bug 4).
    if v.overall in ("REPAIR_FACTUAL", "REPAIR_OPEN_HOP") and len(L.findings) == v.findings_count_at_check:
        return v.overall, []
    lead = leader_of(L)
    if lead != v.leader_id:
        return "STALE_LEADER", [f"leader changed {v.leader_id} -> {lead} after verification"]
    changed = sorted({f.id for f in chain_of(L, lead)} - set(v.chain_ids))
    if changed:
        return "STALE_CHAIN", changed
    return v.overall, []


def repair_plan(L: Ledger61) -> dict:
    """What to do after a verification. Never a debate: only probes, then re-verification."""
    status, detail = verification_status(L)
    v = L.verifications[-1] if L.verifications else None
    if status == "STALE_LEADER":
        # Allow a closing full_reverify after ANY completed repair round (including Round 2!),
        # blocking only if we already ran a verification after the last repair round (fixes Bug 1).
        already_verified_after_last_round = (
            v is not None
            and L.repair_rounds >= int(CONFIG61["max_repair_rounds"])
            and v.repair_round_at_check >= L.repair_rounds
            and len(L.findings) > v.findings_count_at_check
        )
        if already_verified_after_last_round:
            return {"action": "publish", "note": "leader changed after final closing verification: published at Low"}
        return {"action": "full_reverify", "lease_calls": CONFIG61["full_reverify_max_calls"], "why": detail}
    if status == "STALE_CHAIN":
        return {"action": "delta_verify", "hops": detail, "lease_calls": CONFIG61["delta_verify_max_calls"]}
    if status not in ("REPAIR_FACTUAL", "REPAIR_OPEN_HOP") or v is None:
        return {"action": "publish"}
    completed = {f.probe_id for f in L.findings if counted(f)}
    targets: list[str] = []
    for hc in v.hops:
        if hc.verdict == "CONTRADICTED" and hc.hop in v.chain_ids:
            targets.append(_finding(L, hc.hop).probe_id)  # re-read the contradicted fact
        if hc.verdict == "OPEN" and hc.probe_id:
            targets.append(hc.probe_id)
    plan: list[str] = []
    for pid in targets:
        req = L.probes[pid].requires
        if req and req not in completed and req not in plan and req not in L.unavailable:
            plan.append(req)  # two-hop: prerequisite first
        if pid not in plan and pid not in L.unavailable:
            plan.append(pid)
    if L.repair_rounds >= int(CONFIG61["max_repair_rounds"]) or not plan:
        for pid in plan:
            add_gap(L, Gap(
                f"gap:{pid}", "evidence_request",
                f"Unresolved after {L.repair_rounds} repair round(s): {L.probes[pid].question}",
                pid,
            ))
        return {"action": "publish", "note": "repair budget spent; open hops published as gaps"}
    return {
        "action": "repair",
        "round": L.repair_rounds + 1,
        "probes": plan,
        "lease_calls": CONFIG61["repair_round_max_calls"],
        "then": "run the probes, then should_stop61 (obligations of the new leader), then the step repair_plan names",
    }


def begin_repair_round(L: Ledger61) -> int:
    if L.repair_rounds >= int(CONFIG61["max_repair_rounds"]):
        raise RuntimeError("repair budget spent")
    L.repair_rounds += 1
    return L.repair_rounds


def record_delta_verification(L: Ledger61, hops: list) -> Verification:
    """Re-verify only the hops added since the last verification; earlier hop verdicts carry over."""
    prev = L.verifications[-1]
    status, changed = verification_status(L)
    if status != "STALE_CHAIN":
        raise ValueError(f"delta verification needs STALE_CHAIN, status is {status}")
    if {hc.hop for hc in hops} - set(changed):
        raise ValueError("delta verification may only cover hops added since the last verification")
    carried = [hc for hc in prev.hops if hc.hop in prev.chain_ids and hc.verdict in ("SUPPORTED", "DISPUTED", "UNVERIFIABLE")]
    return submit_verification(L, prev.leader_id, carried + list(hops), prev.rival_id)


# --------------------------------------------------------------------------- confidence, fix gate, report
def compute_confidence61(L: Ledger61, stop_status: str) -> tuple[str, list[str]]:
    status, detail = verification_status(L)
    post = posterior(L)
    lead = leader_of(L)
    saved = L.verifier_verdict
    L.verifier_verdict = {
        "VERIFIED": "VERIFIED",
        "INTERPRETATION_DISPUTE": "INTERPRETATION_DISPUTE",
        "UNVERIFIABLE": "UNVERIFIABLE",
        "REPAIR_FACTUAL": "FACTUAL_ERROR",
        "REPAIR_OPEN_HOP": "UNVERIFIABLE",
    }.get(status)
    try:
        band, caps = A.compute_confidence(L, stop_status)
    finally:
        L.verifier_verdict = saved

    # If H_UNKNOWN is present, strip A6's spurious "rivals not contradicted (H_UNKNOWN)" cap
    # and instead gate High cleanly on post[H_UNKNOWN] <= max_unknown_mass.
    if UNKNOWN_HYP_ID in post:
        caps = [c for c in caps if c != f"rivals not contradicted ({UNKNOWN_HYP_ID}) -> max Medium"]
        if lead == UNKNOWN_HYP_ID:
            caps.append("leading hypothesis is H_UNKNOWN (unmodeled cause) -> Low")
            band = "Low"
        elif post[UNKNOWN_HYP_ID] > float(CONFIG61["max_unknown_mass"]):
            caps.append(f"H_UNKNOWN posterior {post[UNKNOWN_HYP_ID]:.3f} > {CONFIG61['max_unknown_mass']} -> max Medium")
            band = _cap(band, "Medium")
        else:
            # Re-evaluate band after removing spurious H_UNKNOWN rival cap
            if (
                not caps
                and lead is not None
                and post[lead] >= float(A.CONFIG["stop_posterior"])
                and status == "VERIFIED"
            ):
                band = "High"

    # Explicitly enforce stop_status == "stop" for High (fixes A6 Bug 3).
    if stop_status != "stop":
        cap_msg = f"stop status '{stop_status}' != 'stop' -> max Medium"
        if not any("stop" in c for c in caps):
            caps.append(cap_msg)
        band = _cap(band, "Medium")

    met = obligations61(L)
    base = A.obligations(L)
    if base["code_site"] and not met["code_site"]:
        caps.append("code site not pinned to a commit on the leader's chain -> max Medium")
        band = _cap(band, "Medium")
    if base["attribution"] and not met["attribution"]:
        caps.append("attribution evidence is not about the leader's code site -> max Medium")
        band = _cap(band, "Medium")
    if provenance_required(L) and not met.get("input_provenance"):
        caps.append("input provenance open: unexpected value with unknown writer -> max Medium")
        band = _cap(band, "Medium")
    if status == "STALE_LEADER":
        caps.append("published leader was never verified -> Low")
        band = "Low"
    elif status == "STALE_CHAIN":
        caps.append(f"chain changed since verification ({', '.join(detail)}) -> max Medium until delta-verified")
        band = _cap(band, "Medium")
    elif status == "REPAIR_OPEN_HOP":
        caps.append("open causal hop not closed within the repair budget -> max Medium")
        band = _cap(band, "Medium")
    return band, caps


def fix_decision(L: Ledger61, stop_status: str) -> tuple[str, str]:
    """'firm' | 'tentative' | 'none', with reason. Never proposes a fix on an unverified chain."""
    band, _ = compute_confidence61(L, stop_status)
    status, _ = verification_status(L)
    lead = leader_of(L)
    if lead is None or lead == UNKNOWN_HYP_ID:
        return "none", "unmodeled cause (H_UNKNOWN)"
    kind = next(h.kind for h in L.hypotheses if h.id == lead)
    met = obligations61(L)
    if kind == "by_design":
        return "none", "by design: no code fix; tuning or documentation only"
    if band == "Low":
        return "none", "confidence Low"
    if status not in ("VERIFIED", "INTERPRETATION_DISPUTE", "UNVERIFIABLE"):
        return "none", f"verification status {status}"
    if not met["code_site"]:
        return "none", "no pinned code site on the leader's chain"
    if provenance_required(L) and not met.get("input_provenance"):
        return "none", "the component that raised the symptom may be correct: the unexpected value's writer is unknown"
    return ("firm", "verified chain") if status == "VERIFIED" else ("tentative", f"verifier: {status}")


def _gap_rank(L: Ledger61, g: Gap, post: dict) -> float:
    p = L.probes.get(g.probe_id or "")
    if p is None or not post:
        return 0.0
    return A.expected_info_gain(L, p, post) / max(p.cost_calls, 1e-9)


def render_report61(L: Ledger61, stop_status: str) -> str:
    post = posterior(L)
    band, caps = compute_confidence61(L, stop_status)
    status, detail = verification_status(L)
    lead = leader_of(L)
    h = {x.id: x for x in L.hypotheses}
    fix, why = fix_decision(L, stop_status)
    out = [
        "# RCA Report",
        "",
        f"**Root cause ({band}):** {h[lead].statement} (`{lead}`, posterior={post[lead]:.3f})",
        f"**Verification:** {status}" + (f" ({'; '.join(detail)})" if detail else ""),
        f"**Repair rounds:** {L.repair_rounds}/{CONFIG61['max_repair_rounds']}",
        f"**Fix decision:** {fix} ({why})",
        f"**Confidence caps:** {'; '.join(caps) if caps else 'none'}",
        "",
    ]
    out.append("## Key facts (always shown)")
    for f in L.findings:
        p = L.probes[f.probe_id]
        if f.verified is True and (f.cls == "incident_observed" or pinned(p)):
            site = f" @ `{p.code_ref}`" if pinned(p) else ""
            out.append(f"- `{f.id}` [{f.cls}]{site}: `{f.literal}` (call `{f.call_id}`)")
    for name, rev in sorted(L.revisions.items()):
        out.append(f"- revision `{name}`: `{rev}`")
    if L.build_window:
        out.append(f"- build window: last good `{L.build_window[0]}`, failing `{L.build_window[1]}`")
    out.append("")
    out.append("## Evidence chain")
    for i, f in enumerate(chain_of(L, lead), 1):
        out.append(f"{i}. `{f.id}` ({f.probe_id}={f.outcome}; {f.cls}{'; disputed' if f.dispute else ''}): `{f.literal}`")
    out.append("")
    out.append("## Obligations")
    for o, refs in obligations61(L).items():
        out.append(f"- **{o}:** {', '.join(refs) if refs else 'MISSING'}")
    out.append("")
    out.append("## Rivals")
    for rid, refs in sorted(_rivals_ruled_out_excl_unknown(L, lead).items()):
        out.append(f"- `{rid}` ({post[rid]:.3f}): {', '.join(refs) if refs else 'NOT CONTRADICTED'}")
    out.append("")
    actionable = sorted((g for g in L.gaps if g.kind != "note"), key=lambda g: (-_gap_rank(L, g, post), g.id))
    notes = [g for g in L.gaps if g.kind == "note"]
    out.append(f"## Evidence and access requests ({len(actionable)}, all listed, most informative first)")
    for g in actionable:
        out.append(f"- [{g.kind}] {g.text}")
    if notes:
        k = int(CONFIG61["max_summarised_notes"])
        out.append(f"## Notes ({len(notes)})")
        out.extend(f"- {g.text}" for g in notes[:k])
        if len(notes) > k:
            out.append(f"- ... {len(notes) - k} more notes in the ledger")
    return "\n".join(out) + "\n"
