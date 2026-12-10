"""
A6.2-BPF v2.0 Reference Transport Guardrails & Swappable Pilot Policy Primitives.

Zero external dependencies (Python 3 stdlib only). Wraps A6.1 (`a6_1_engine.py`)
without modifying A6/A6.1 defaults, implementing the peer-review hardened v2.0
blockers (B1-B6):
  - B1: Explicit `tool_calls` + `max_wall_s` leases with progress-gated Investigator
        extension (non-extendable Falsifier & Fresh Gate leases).
  - B2: `NO_RUNTIME_EVIDENCE` skips parallel Falsifier while preserving full
        Investigator static code analysis (eligible up to Medium, never High).
  - B3: TTL-safe `ledger_wait` helper (`<= 150 s`, strictly below 300 s request-start TTL).
  - B4: Server-derived inventory dispatch + truly blind view (strips `H_lead`,
        posteriors, and Investigator findings/prose).
  - B5: Mandatory Fresh Gate trigger + server-materialized +/-30-line evidence
        packet + explicit `UNVERIFIED_BUDGET_CAP` abstention + resolution-gated publish.
  - B6: Objective server-side rival promotion when Falsifier findings overturn leader.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, Optional

from mcp_server.policies import a6_1_engine as E

InventoryClass = Literal["NO_RUNTIME_EVIDENCE", "MULTI_SIGNAL_TELEMETRY", "CODE_AND_LOGS"]
FlagStatus = Literal["open", "resolved", "dispositioned_unavailable", "dispositioned_disputed"]
GateVerdict = Literal["VERIFIED", "CONTRADICTED", "OPEN_CAUSAL_HOP", "UNVERIFIED_BUDGET_CAP"]

PROFILES: dict[str, dict[str, Any]] = {
    "atomic_tools": {
        "unit": "tool_calls",
        "milestone1_max_calls": 25,
        "investigator_soft_cap": 200,
        "investigator_hard_cap": 260,
        "investigator_extension_calls": 60,
        "investigator_extension_min_findings": 2,
        "investigator_max_wall_s": 1500.0,
        "blind_falsifier_cap": 110,
        "blind_falsifier_max_wall_s": 900.0,
        "s4_resolution_max_calls": 30,
        "fresh_gate_cap": 25,
        "fresh_gate_max_wall_s": 360.0,
    },
    "batched_tools": {
        "unit": "tool_calls",
        "milestone1_max_calls": 12,
        "investigator_soft_cap": 55,
        "investigator_hard_cap": 75,
        "investigator_extension_calls": 20,
        "investigator_extension_min_findings": 2,
        "investigator_max_wall_s": 900.0,
        "blind_falsifier_cap": 35,
        "blind_falsifier_max_wall_s": 480.0,
        "s4_resolution_max_calls": 15,
        "fresh_gate_cap": 15,
        "fresh_gate_max_wall_s": 240.0,
    },
}

MAX_SAFE_LEDGER_WAIT_S = 150.0
CACHE_TTL_REQUEST_START_S = 300.0

MISMATCH_PATTERNS = (
    re.compile(r"not in (active|configured|current)", re.IGNORECASE),
    re.compile(r"reconfig[^\n]{0,40}disabled", re.IGNORECASE),
    re.compile(r"expected\s+[^\s,;]+.*?(got|actual|observed)\s+[^\s,;]+", re.IGNORECASE),
    re.compile(r"stale\s+(config|state|verifier|parameter|value)", re.IGNORECASE),
)


# ---------------------------------------------------------------------------
# B1: Hard Transport Lease Enforcer (tool_calls + max_wall_s + progress ext.)
# ---------------------------------------------------------------------------
@dataclass
class AgentLease:
    role: Literal["investigator", "blind_falsifier", "fresh_gate"]
    soft_cap: int
    hard_cap: int
    max_wall_s: float
    allow_progress_extension: bool = False
    extension_step: int = 0
    extension_min_recent_findings: int = 2
    max_extensions: int = 1
    calls_used: int = 0
    extensions_granted: int = 0
    finding_call_indices: list[int] = field(default_factory=list)

    @property
    def current_cap(self) -> int:
        return min(self.hard_cap, self.soft_cap + self.extensions_granted * self.extension_step)

    def record_verified_finding(self) -> None:
        self.finding_call_indices.append(self.calls_used)

    def charge_call(self, elapsed_wall_s: float) -> tuple[bool, str]:
        if elapsed_wall_s > self.max_wall_s:
            return False, f"WALL_BUDGET_EXHAUSTED ({self.role}: {elapsed_wall_s:.1f}s > {self.max_wall_s:.1f}s)"
        if self.calls_used >= self.current_cap:
            if (
                self.allow_progress_extension
                and self.extensions_granted < self.max_extensions
                and self.current_cap < self.hard_cap
            ):
                window_start = max(0, self.calls_used - 30)
                recent = sum(1 for idx in self.finding_call_indices if idx >= window_start)
                if recent >= self.extension_min_recent_findings:
                    self.extensions_granted += 1
                    self.calls_used += 1
                    return True, f"EXTENDED_CAP ({self.current_cap} tool_calls)"
            return False, f"BUDGET_EXHAUSTED ({self.role}: {self.calls_used}/{self.current_cap} tool_calls)"
        self.calls_used += 1
        return True, "OK"


def make_leases(profile_name: str = "atomic_tools") -> dict[str, AgentLease]:
    if profile_name not in PROFILES:
        raise ValueError(f"Unknown profile: {profile_name}")
    p = PROFILES[profile_name]
    if p["blind_falsifier_cap"] > p["investigator_soft_cap"]:
        raise ValueError("Invariant violated: blind_falsifier_cap must be <= investigator_soft_cap")
    if p["blind_falsifier_max_wall_s"] > p["investigator_max_wall_s"]:
        raise ValueError("Invariant violated: blind_falsifier_max_wall_s must be <= investigator_max_wall_s")
    return {
        "investigator": AgentLease(
            role="investigator",
            soft_cap=p["investigator_soft_cap"],
            hard_cap=p["investigator_hard_cap"],
            max_wall_s=p["investigator_max_wall_s"],
            allow_progress_extension=True,
            extension_step=p["investigator_extension_calls"],
            extension_min_recent_findings=p["investigator_extension_min_findings"],
            max_extensions=1,
        ),
        "blind_falsifier": AgentLease(
            role="blind_falsifier",
            soft_cap=p["blind_falsifier_cap"],
            hard_cap=p["blind_falsifier_cap"],
            max_wall_s=p["blind_falsifier_max_wall_s"],
            allow_progress_extension=False,
        ),
        "fresh_gate": AgentLease(
            role="fresh_gate",
            soft_cap=p["fresh_gate_cap"],
            hard_cap=p["fresh_gate_cap"],
            max_wall_s=p["fresh_gate_max_wall_s"],
            allow_progress_extension=False,
        ),
    }


# ---------------------------------------------------------------------------
# B2 + B4: Deterministic Server Inventory Dispatch & Truly Blind Projection
# ---------------------------------------------------------------------------
@dataclass
class EvidenceInventory:
    has_crash_dump: bool = False
    has_runtime_logs: bool = False
    has_traces: bool = False
    has_metrics: bool = False
    has_source_repo: bool = True
    ticket_text: str = ""
    build_window: Optional[tuple[str, str]] = None


@dataclass
class DispatchPlan:
    inventory_class: InventoryClass
    launch_parallel_falsifier: bool
    investigator_full_static_mode: bool
    investigator_track: str
    falsifier_track: Optional[str]
    server_mismatch_signals: list[str]


def server_inventory_dispatch(inv: EvidenceInventory) -> DispatchPlan:
    """
    Derives incident mode and Falsifier mission strictly from deterministic
    server inventory + regex mismatch signals — NEVER from Investigator labels.
    """
    signals = [m.group(0) for pat in MISMATCH_PATTERNS for m in pat.finditer(inv.ticket_text)]
    has_runtime = inv.has_crash_dump or inv.has_runtime_logs or inv.has_traces or inv.has_metrics

    if not has_runtime:
        # B2 fix: skip parallel Falsifier, KEEP full Investigator static code analysis!
        return DispatchPlan(
            inventory_class="NO_RUNTIME_EVIDENCE",
            launch_parallel_falsifier=False,
            investigator_full_static_mode=True,
            investigator_track="full_static_code_analysis_and_gap_enumeration",
            falsifier_track=None,
            server_mismatch_signals=signals,
        )

    if inv.has_traces and inv.has_metrics:
        return DispatchPlan(
            inventory_class="MULTI_SIGNAL_TELEMETRY",
            launch_parallel_falsifier=True,
            investigator_full_static_mode=False,
            investigator_track="traces_onset_and_latency_quantiles",
            falsifier_track="metrics_saturation_log_red_herrings_and_ownership",
            server_mismatch_signals=signals,
        )

    return DispatchPlan(
        inventory_class="CODE_AND_LOGS",
        launch_parallel_falsifier=True,
        investigator_full_static_mode=False,
        investigator_track="forward_symptom_to_code_and_attribution",
        falsifier_track="backward_input_provenance_downstream_consumers_and_h0_intent",
        server_mismatch_signals=signals,
    )


def blind_ledger_view(
    L: E.Ledger61,
    ticket_summary: str,
    frozen_scope: dict[str, Any],
    dispatch: DispatchPlan,
) -> dict[str, Any]:
    """
    B4 fix: True blindness projection for Blind Falsifier.
    Exposes ONLY ticket, frozen scope, server inventory/mismatch signals,
    and UNRANKED rival hypotheses — strictly omits H_lead, posteriors,
    Investigator findings, and Investigator prose!
    """
    unranked_rivals = [
        {"id": h.id, "kind": h.kind, "statement": h.statement}
        for h in L.hypotheses
        if h.id != E.UNKNOWN_HYP_ID
    ]
    return {
        "mode": "TRUE_BLIND_VIEW",
        "ticket_summary": ticket_summary,
        "frozen_scope": dict(frozen_scope),
        "inventory_class": dispatch.inventory_class,
        "assigned_mission": dispatch.falsifier_track,
        "server_mismatch_signals": list(dispatch.server_mismatch_signals),
        "unranked_hypotheses": unranked_rivals,
        # Explicitly absent by design: leader_id, posteriors, investigator findings/notes
    }


# ---------------------------------------------------------------------------
# B3: TTL-Safe ledger_wait Discipline
# ---------------------------------------------------------------------------
def ttl_safe_wait_budget(
    requested_timeout_s: float,
    waits_already_done: int,
    max_waits: int = 2,
    elapsed_since_last_request_s: float = 0.0,
) -> tuple[bool, float, str]:
    """
    Enforces that Investigator never idles past the 300s request-start prompt-cache TTL.
    Returns (should_wait, clamped_timeout_s, action).
    """
    if waits_already_done >= max_waits:
        return False, 0.0, "DETACH_AND_FALLBACK_SERIAL"
    remaining_safe = max(0.0, MAX_SAFE_LEDGER_WAIT_S - elapsed_since_last_request_s)
    if remaining_safe < 15.0:
        return False, 0.0, "REFRESH_CACHE_WITH_LOCAL_READ_FIRST"
    clamped = min(float(requested_timeout_s), remaining_safe)
    return True, round(clamped, 1), "WAIT_LEDGER"


# ---------------------------------------------------------------------------
# B5: Server-Materialized Fresh Gate & Resolution-Gated Publish
# ---------------------------------------------------------------------------
@dataclass
class MaterialFlag:
    id: str
    verdict: Literal["CONTRADICTED", "OPEN_CAUSAL_HOP", "RIVAL_PROVED", "DISPUTED"]
    hop: str
    status: FlagStatus = "open"
    resolution_call_id: Optional[str] = None
    disposition_note: str = ""


def gate_required(
    proposed_confidence: str,
    proposed_fix_decision: str,
    leader_switched: bool,
    winning_hop_authors: dict[str, set[str]],
) -> tuple[bool, list[str]]:
    """
    Unambiguous mandatory trigger for Server-Materialized Fresh Gate (B5).
    Prevents any single-agent forward chain from publishing unchecked!
    """
    reasons: list[str] = []
    if proposed_confidence == "High":
        reasons.append("high_confidence_requested")
    if proposed_fix_decision != "none":
        reasons.append("non_none_fix_decision")
    if leader_switched:
        reasons.append("leader_switched_after_merge")
    single_agent_hops = [
        hop for hop, authors in winning_hop_authors.items() if len(authors) < 2
    ]
    if single_agent_hops:
        reasons.append(f"single_agent_unchecked_hops:{','.join(sorted(single_agent_hops))}")
    return (len(reasons) > 0), reasons


def materialize_gate_packet(
    leader_id: str,
    chain_finding_ids: list[str],
    receipts: dict[str, str],
    pinned_sites: list[str],
    repo_root: Optional[Path] = None,
    context_lines: int = 30,
) -> dict[str, Any]:
    """
    B5 anti-cherry-picking fix: MCP server (NEVER Investigator) builds the Fresh
    Gate's evidence packet from immutable `call_id` receipts and +/-30 surrounding
    lines read directly from the pinned repository snapshot.
    """
    raw_receipts = {cid: receipts[cid] for cid in chain_finding_ids if cid in receipts}
    code_excerpts: list[dict[str, Any]] = []
    for site in pinned_sites:
        clean = site.split("@")[0]
        if ":" not in clean:
            continue
        rel_path, rng = clean.rsplit(":", 1)
        if "-" in rng:
            s_str, e_str = rng.split("-", 1)
            start, end = int(s_str), int(e_str)
        else:
            start = end = int(rng)
        excerpt = "(repo_root not mounted)"
        if repo_root is not None:
            fp = (repo_root / rel_path).resolve()
            if str(fp).startswith(str(repo_root.resolve())) and fp.is_file():
                lines = fp.read_text(encoding="utf-8", errors="replace").splitlines()
                lo = max(1, start - context_lines)
                hi = min(len(lines), end + context_lines)
                excerpt = "\n".join(f"{i:4d}: {lines[i - 1]}" for i in range(lo, hi + 1))
        code_excerpts.append(
            {
                "site": site,
                "context_window": f"±{context_lines} lines",
                "server_excerpt": excerpt,
            }
        )
    return {
        "materialized_by": "mcp_server",
        "leader_id": leader_id,
        "immutable_receipts": raw_receipts,
        "pinned_code_excerpts": code_excerpts,
    }


def evaluate_publish_gate(
    leader_id: str,
    chain_hash: str,
    verified_leader_id: Optional[str],
    verified_chain_hash: Optional[str],
    gate_verdict: Optional[GateVerdict],
    material_flags: list[MaterialFlag],
    has_runtime_evidence: bool,
    proposed_confidence: Literal["Low", "Medium", "High"],
    proposed_fix: Literal["firm", "provisional", "none"],
    provenance_open: bool = False,
) -> dict[str, Any]:
    """
    B2 + B5 + R2 Checkout Gate before `publish`:
      1. Blocks publish if any material flag is still `open` (must be resolved
         with a fresh call_id OR explicitly dispositioned).
      2. Enforces leader + chain binding (STALE_LEADER -> Low + fix=none).
      3. Handles explicit Gate abstention (`UNVERIFIED_BUDGET_CAP` -> caps below
         High and forces `fix_decision = "none"`).
      4. Enforces static-only ceiling (`Medium` max without runtime evidence;
         never `High`).
      5. Never permits a fix recommendation when leader is unverified or
         `input_provenance` is still open.
    """
    unresolved = [
        f.id
        for f in material_flags
        if f.verdict in ("CONTRADICTED", "OPEN_CAUSAL_HOP", "RIVAL_PROVED")
        and f.status == "open"
    ]
    if unresolved:
        return {
            "allow_publish": False,
            "reason": f"UNRESOLVED_MATERIAL_FLAGS: {unresolved}",
            "final_confidence": "Low",
            "final_fix_decision": "none",
        }

    conf = proposed_confidence
    fix = proposed_fix
    caps_applied: list[str] = []

    leader_bound = (
        verified_leader_id == leader_id and verified_chain_hash == chain_hash
    )
    if not leader_bound:
        conf = "Low"
        fix = "none"
        caps_applied.append("STALE_LEADER_UNVERIFIED")
    elif gate_verdict == "UNVERIFIED_BUDGET_CAP":
        if conf == "High":
            conf = "Medium"
        fix = "none"
        caps_applied.append("GATE_ABSTAINED_BUDGET_CAP")
    elif gate_verdict != "VERIFIED":
        if conf == "High":
            conf = "Medium"
        fix = "none"
        caps_applied.append(f"GATE_NOT_VERIFIED:{gate_verdict}")

    if not has_runtime_evidence and conf == "High":
        conf = "Medium"
        caps_applied.append("STATIC_ONLY_MAX_MEDIUM")

    if provenance_open:
        if conf == "High":
            conf = "Medium"
        fix = "none"
        caps_applied.append("OPEN_INPUT_PROVENANCE")

    return {
        "allow_publish": True,
        "reason": "OK" if not caps_applied else "; ".join(caps_applied),
        "final_confidence": conf,
        "final_fix_decision": fix,
        "caps_applied": caps_applied,
    }


def promote_rival_on_merge(L: E.Ledger61, investigator_leader_id: str) -> dict[str, Any]:
    """
    B6 / `When Debate Helps` readout: Objective server-side policy merge over
    ALL verified findings (Investigator + Blind Falsifier). Automatically
    promotes a Falsifier-backed rival if its posterior surpasses Investigator's
    prior leader.
    """
    post = E.posterior(L)
    new_leader = E.leader_of(L)
    promoted = new_leader != investigator_leader_id
    return {
        "previous_leader": investigator_leader_id,
        "merged_leader": new_leader,
        "rival_promoted": promoted,
        "posteriors": {k: round(v, 4) for k, v in post.items()},
        "requires_fresh_gate": promoted,
    }
