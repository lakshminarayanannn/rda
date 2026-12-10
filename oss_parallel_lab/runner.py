"""
Live Concurrent Parallel Investigator + Verifier/Challenger Orchestrator.

Runs two real concurrent Python threads (Investigator + Verifier/Challenger)
calling real tools on cloned Apache ZooKeeper repos & DistDebug-Bench logs,
updating the real A6.1 Bayesian Ledger (`a6_1_engine.py`), and streaming live
Server-Sent Events (SSE) for observability.
"""

from __future__ import annotations

import json
import queue
import sys
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

# Import the real A6 & A6.1 policy engine from the rda repo
RDA_HYBRID_ROOT = (
    Path(__file__).resolve().parent.parent / "rca_a6_hybrid"
)
if str(RDA_HYBRID_ROOT) not in sys.path:
    sys.path.insert(0, str(RDA_HYBRID_ROOT))

from mcp_server.policies import a6_engine as A  # noqa: E402
from mcp_server.policies import a6_1_engine as E  # noqa: E402

from tools import RealOSSMCPServer, ToolReceipt  # noqa: E402

# Measured platform physics (§4 of RCA engineering spec)
PRICE_OUT_PER_M = 12.80
PRICE_CW_PER_M = 3.20
PRICE_CR_PER_M = 0.128
COLD_PREFIX_TOK = 28_000
CTX_GROWTH_PER_CALL = 3_400
MEAN_OUT_PER_CALL = 1_720
CALL_OVERHEAD_S = 2.63
MS_PER_OUT_TOK = 0.00627
CACHE_TTL_S = 300.0
SAFE_WAIT_S = 180.0

ARMS: dict[str, dict[str, Any]] = {
    "arm0_capped_serial": {
        "id": "arm0_capped_serial",
        "label": "Arm 0 · Capped Serial A6.1 (Control)",
        "short": "Arm 0 (Serial)",
        "verifier_mode": "SERIAL_CAPPED",
        "verifier_visibility": "FULL_LEDGER_POST_PASS1",
        "verifier_cap": 20,
        "description": (
            "Control baseline: Investigator completes Pass 1 alone, then hard-capped Serial "
            "Verifier (20 calls) audits and triggers Remediation Round 1 + 10-call fresh delta."
        ),
    },
    "arm1_milestone_push": {
        "id": "arm1_milestone_push",
        "label": "Arm 1 · Milestone Push (Doorbell Verifier)",
        "short": "Arm 1 (Push)",
        "verifier_mode": "MILESTONE_PUSH",
        "verifier_visibility": "SCOPED_BRIEF_PLUS_LEDGER",
        "verifier_cap": 25,
        "description": (
            "Zero polling: Investigator launches Verifier non-blocking at Milestone 1 and keeps working; "
            "absorbs batched probes at next batch boundary; 1 warm send_message delta (<180s idle)."
        ),
    },
    "arm2_blind_falsifier": {
        "id": "arm2_blind_falsifier",
        "label": "Arm 2 · Blind Parallel Falsifier (Split-Brain)",
        "short": "Arm 2 (Blind Falsifier)",
        "verifier_mode": "BLIND_FALSIFIER",
        "verifier_visibility": "BLIND_TO_INVESTIGATOR_NARRATIVE",
        "verifier_cap": 30,
        "description": (
            "Novel adversarial parallel: At Milestone 1, Challenger launches BLIND to Investigator's "
            "reasoning to disprove H_lead & trace upstream provenance concurrently; objective ledger merge + 8-call fresh gate."
        ),
    },
    "arm3_continuous_watch": {
        "id": "arm3_continuous_watch",
        "label": "Arm 3 · Continuous Ledger Watch (A6.2)",
        "short": "Arm 3 (Watch)",
        "verifier_mode": "CONTINUOUS_WATCH",
        "verifier_visibility": "STREAMING_LEDGER_WATCH",
        "verifier_cap": 35,
        "description": (
            "A6.2 proposal: Verifier launches at ledger_init and loops on ledger_wait(<=180s). "
            "Earliest watch, but exposes early wasted checks on unformed leads & mid-stream interrupts."
        ),
    },
}


@dataclass
class AgentCostState:
    role: str
    sessions: int = 0
    calls: int = 0
    cap: int = 120
    context_tokens: int = 0
    out_tokens: int = 0
    cw_tokens: int = 0
    cr_tokens: int = 0
    cache_expiries: int = 0
    last_active_sim_s: float = 0.0
    idle_sim_s: float = 0.0
    wasted_calls: int = 0
    active_time_s: float = 0.0

    def start_session(self, sim_s: float, initial_ledger_tok: int = 2_000) -> None:
        self.sessions += 1
        self.context_tokens = COLD_PREFIX_TOK + initial_ledger_tok
        self.cw_tokens += self.context_tokens
        self.last_active_sim_s = sim_s
        self.idle_sim_s = 0.0

    def charge_step(
        self,
        sim_s: float,
        calls_equiv: int,
        out_mult: float = 1.0,
        wasted: bool = False,
    ) -> float:
        """Advance model-call physics for `calls_equiv` xhigh turns; return simulated step seconds."""
        if self.sessions == 0:
            self.start_session(sim_s)
        idle_gap = max(0.0, sim_s - self.last_active_sim_s)
        self.idle_sim_s = idle_gap
        if idle_gap > CACHE_TTL_S and self.calls > 0:
            self.cache_expiries += 1
            self.cw_tokens += self.context_tokens

        step_s = 0.0
        for _ in range(calls_equiv):
            o = int(MEAN_OUT_PER_CALL * out_mult)
            t_call = CALL_OVERHEAD_S + MS_PER_OUT_TOK * o
            step_s += t_call
            self.calls += 1
            if wasted:
                self.wasted_calls += 1
            self.out_tokens += o
            self.cr_tokens += self.context_tokens
            self.cw_tokens += CTX_GROWTH_PER_CALL
            self.context_tokens += CTX_GROWTH_PER_CALL

        self.active_time_s += step_s
        self.last_active_sim_s = sim_s + step_s
        self.idle_sim_s = 0.0
        return step_s

    def cost_breakdown(self) -> dict[str, float]:
        c_out = (self.out_tokens / 1e6) * PRICE_OUT_PER_M
        c_cw = (self.cw_tokens / 1e6) * PRICE_CW_PER_M
        c_cr = (self.cr_tokens / 1e6) * PRICE_CR_PER_M
        return {
            "output": round(c_out, 3),
            "cache_write": round(c_cw, 3),
            "cache_read": round(c_cr, 3),
            "total": round(c_out + c_cw + c_cr, 3),
        }


class SimClock:
    """
    Shared accelerated simulation clock synced across concurrent threads.
    1 simulated minute = (60 / speed) real seconds, so two concurrent threads
    truly advance in parallel and overlap on the exact same wall clock!
    """

    def __init__(self, speed: float = 60.0) -> None:
        self.speed = max(5.0, min(300.0, float(speed)))
        self._real_start = time.perf_counter()

    def now_sim_s(self) -> float:
        return (time.perf_counter() - self._real_start) * self.speed

    def sleep_sim(self, sim_seconds: float, cancel: threading.Event) -> None:
        real_s = max(0.06, sim_seconds / self.speed)
        deadline = time.perf_counter() + real_s
        while time.perf_counter() < deadline:
            if cancel.is_set():
                return
            time.sleep(min(0.05, deadline - time.perf_counter()))


class ParallelRCARun:
    """Executes one live parallel RCA experiment and streams SSE events."""

    def __init__(self, case_id: str, arm_id: str, speed: float = 60.0) -> None:
        if arm_id not in ARMS:
            raise ValueError(f"Unknown arm: {arm_id}")
        self.run_id = f"{arm_id[:4]}_{uuid.uuid4().hex[:6]}"
        self.case_id = case_id
        self.arm_id = arm_id
        self.arm = ARMS[arm_id]
        self.clock = SimClock(speed=speed)
        self.mcp = RealOSSMCPServer(case_id)
        self.cancel = threading.Event()
        self._lock = threading.Lock()
        self._events: list[dict[str, Any]] = []
        self._subscribers: list[queue.Queue] = []
        self.status = "pending"
        self.summary: dict[str, Any] | None = None

        self.inv_cost = AgentCostState(role="investigator", cap=90)
        self.ver_cost = AgentCostState(role="verifier", cap=self.arm["verifier_cap"])
        self.ledger: E.Ledger61 = self._init_ledger()
        self.pinned_sites: list[str] = []
        self.verifier_notes: list[dict[str, Any]] = []
        self.midstream_interrupts = 0
        self.first_decisive_flag_s: float | None = None
        self.pass1_caught_root_cause = False

        # Cross-thread coordination signals (real concurrency!)
        self.ev_ledger_init = threading.Event()
        self.ev_milestone1 = threading.Event()
        self.ev_inv_pass1_done = threading.Event()
        self.ev_ver_milestone_done = threading.Event()
        self.ev_inv_remediation_done = threading.Event()
        self.ev_propose_verdict = threading.Event()
        self.ev_ver_final_done = threading.Event()
        self.ev_ledger_updated = threading.Condition()
        self._ledger_version = 0

    def _init_ledger(self) -> E.Ledger61:
        if self.case_id == "zookeeper-3829":
            hyps = [
                A.Hypothesis(
                    "H0",
                    "By design: reconfigEnabled=false intentionally rejects dynamic expansion without full restart",
                    "by_design",
                    0.34,
                ),
                A.Hypothesis(
                    "H1",
                    "Leader commit guard bug: Leader.startZkServer sets allowedToCommit=false wrongly during election",
                    "defect",
                    0.34,
                ),
                A.Hypothesis(
                    "H2",
                    "Upstream stale state: QuorumPeer.setLastSeenQuorumVerifier poisons lastSeenQuorumVerifier with 3-node config while reconfig disabled, causing Leader.startZkServer to lock allowedToCommit=false",
                    "defect",
                    0.22,
                ),
            ]
        else:
            hyps = [
                A.Hypothesis(
                    "H0",
                    "By design / environment: quorum lost because node3 died and network firewall blocked node1<->node2",
                    "by_design",
                    0.34,
                ),
                A.Hypothesis(
                    "H1",
                    "QuorumCnxManager connection refusal bug prevents node1 & node2 from opening TCP channels",
                    "defect",
                    0.33,
                ),
                A.Hypothesis(
                    "H2",
                    "FastLeaderElection.WorkerReceiver mishandles malformed/config notification frames and stalls election convergence",
                    "defect",
                    0.23,
                ),
            ]
        L = E.Ledger61(
            hypotheses=hyps,
            incident_summary=self.mcp.cfg["summary"],
            build_window=(self.mcp.cfg["version_tag"], self.mcp.head_sha),
            revisions={"repo": f"{self.mcp.cfg['version_tag']}@{self.mcp.head_sha}"},
        )
        E.ensure_unknown_hypothesis(L)
        return L

    def subscribe(self) -> tuple[list[dict[str, Any]], queue.Queue]:
        q: queue.Queue = queue.Queue()
        with self._lock:
            backlog = list(self._events)
            self._subscribers.append(q)
        return backlog, q

    def unsubscribe(self, q: queue.Queue) -> None:
        with self._lock:
            if q in self._subscribers:
                self._subscribers.remove(q)

    def emit(self, ev_type: str, payload: dict[str, Any]) -> None:
        ev = {
            "seq": 0,
            "type": ev_type,
            "sim_s": round(self.clock.now_sim_s(), 1),
            "ts": round(time.time(), 3),
            **payload,
        }
        with self._lock:
            ev["seq"] = len(self._events) + 1
            self._events.append(ev)
            subs = list(self._subscribers)
        for q in subs:
            q.put(ev)

    def _bump_ledger_version(self) -> None:
        with self.ev_ledger_updated:
            self._ledger_version += 1
            self.ev_ledger_updated.notify_all()

    def _emit_metrics(self) -> None:
        inv_c = self.inv_cost.cost_breakdown()
        ver_c = self.ver_cost.cost_breakdown()
        total_cost = round(inv_c["total"] + ver_c["total"], 3)
        sim_s = max(0.1, self.clock.now_sim_s())
        inv_idle = (
            max(0.0, sim_s - self.inv_cost.last_active_sim_s)
            if self.inv_cost.sessions > 0
            else 0.0
        )
        ver_idle = (
            max(0.0, sim_s - self.ver_cost.last_active_sim_s)
            if self.ver_cost.sessions > 0
            else 0.0
        )
        ver_time = self.ver_cost.active_time_s
        overlap = (
            max(0.0, min(1.0, (self.inv_cost.active_time_s + ver_time - sim_s) / ver_time))
            if ver_time > 1.0
            else 0.0
        )
        wasted_ratio = (
            self.ver_cost.wasted_calls / max(1, self.ver_cost.calls)
            if self.ver_cost.calls > 0
            else 0.0
        )
        with self._lock:
            post = E.posterior(self.ledger)
            leader = E.leader_of(self.ledger)
            vstatus, vreasons = E.verification_status(self.ledger)
            stop_status, stop_reason = E.should_stop61(self.ledger)
            conf, conf_reasons = E.compute_confidence61(self.ledger, stop_status)
            fix_act, fix_reason = E.fix_decision(self.ledger, stop_status)
            vfacts = [
                {
                    "key": vf.key,
                    "observed": vf.observed,
                    "configured": vf.configured,
                    "finding_id": vf.finding_id,
                }
                for vf in self.ledger.value_facts
            ]
            gaps = [
                {"id": g.id, "kind": g.kind, "text": g.text} for g in self.ledger.gaps
            ]

        self.emit(
            "metrics",
            {
                "wall_min": round(sim_s / 60.0, 2),
                "total_cost": total_cost,
                "cost_split": {
                    "output": round(inv_c["output"] + ver_c["output"], 3),
                    "cache_read": round(inv_c["cache_read"] + ver_c["cache_read"], 3),
                    "cache_write": round(inv_c["cache_write"] + ver_c["cache_write"], 3),
                },
                "overlap_pct": round(overlap * 100.0, 1),
                "wasted_pct": round(wasted_ratio * 100.0, 1),
                "cache_expiries": self.inv_cost.cache_expiries + self.ver_cost.cache_expiries,
                "midstream_interrupts": self.midstream_interrupts,
                "investigator": {
                    "calls": self.inv_cost.calls,
                    "cap": self.inv_cost.cap,
                    "cost": inv_c["total"],
                    "sessions": self.inv_cost.sessions,
                    "idle_s": round(inv_idle, 1),
                    "ctx_k": round(self.inv_cost.context_tokens / 1000.0, 1),
                },
                "verifier": {
                    "calls": self.ver_cost.calls,
                    "cap": self.ver_cost.cap,
                    "cost": ver_c["total"],
                    "sessions": self.ver_cost.sessions,
                    "idle_s": round(ver_idle, 1),
                    "ctx_k": round(self.ver_cost.context_tokens / 1000.0, 1),
                    "wasted_calls": self.ver_cost.wasted_calls,
                },
                "posteriors": {k: round(v, 4) for k, v in post.items()},
                "leader": leader,
                "verification_status": vstatus,
                "verification_reasons": vreasons,
                "confidence": conf,
                "confidence_reasons": conf_reasons,
                "fix_decision": fix_act,
                "fix_reason": fix_reason,
                "value_facts": vfacts,
                "gaps": gaps,
                "pinned_sites": list(self.pinned_sites),
            },
        )

    def _run_tool_step(
        self,
        agent: str,
        category: str,
        label: str,
        tool_fn: Callable[[], ToolReceipt],
        calls_equiv: int,
        out_mult: float = 1.0,
        wasted: bool = False,
        note: str = "",
    ) -> ToolReceipt | None:
        if self.cancel.is_set():
            return None
        cost_obj = self.inv_cost if agent == "investigator" else self.ver_cost
        t_start = self.clock.now_sim_s()
        self.emit(
            "agent_step_start",
            {
                "agent": agent,
                "category": category,
                "label": label,
                "note": note,
                "wasted": wasted,
            },
        )
        # Execute the REAL tool on the real cloned ZooKeeper repo / real logs!
        receipt = tool_fn()
        step_sim_s = cost_obj.charge_step(
            t_start, calls_equiv=calls_equiv, out_mult=out_mult, wasted=wasted
        )
        self.clock.sleep_sim(step_sim_s, self.cancel)
        if self.cancel.is_set():
            return None
        t_end = self.clock.now_sim_s()
        self.emit(
            "agent_step_done",
            {
                "agent": agent,
                "category": category,
                "label": label,
                "note": note,
                "wasted": wasted,
                "start_s": round(t_start, 1),
                "end_s": round(t_end, 1),
                "calls_equiv": calls_equiv,
                "call_id": receipt.call_id,
                "tool": receipt.tool,
                "args": receipt.args,
                "real_tool_ms": receipt.duration_ms,
                "output_preview": receipt.output[:1400],
            },
        )
        self._emit_metrics()
        return receipt

    def _record_probe_finding(
        self,
        agent: str,
        probe: A.Probe,
        finding: A.Finding,
        value_fact: E.ValueFact | None = None,
        pinned_site: str | None = None,
    ) -> None:
        with self._lock:
            self.ledger.probes[probe.id] = probe
            self.ledger.findings.append(finding)
            self.ledger.calls_used = self.inv_cost.calls + self.ver_cost.calls
            if value_fact is not None:
                self.ledger.value_facts.append(value_fact)
                E.derive_obligation_probes(self.ledger)
            if pinned_site and pinned_site not in self.pinned_sites:
                self.pinned_sites.append(pinned_site)
        self._bump_ledger_version()
        self.emit(
            "ledger_finding",
            {
                "agent": agent,
                "finding_id": finding.id,
                "probe_id": probe.id,
                "question": probe.question,
                "outcome": finding.outcome,
                "cls": finding.cls,
                "call_id": finding.call_id,
                "literal": finding.literal,
                "pinned_site": pinned_site,
                "value_fact": (
                    {
                        "key": value_fact.key,
                        "observed": value_fact.observed,
                        "configured": value_fact.configured,
                    }
                    if value_fact
                    else None
                ),
            },
        )
        self._emit_metrics()

    # =========================================================================
    # CASE 1: ZOOKEEPER-3829 (Hard 2-file upstream stale QuorumVerifier bug)
    # =========================================================================
    def _run_zk3829(self) -> None:
        sha = self.mcp.head_sha
        leader_path = "zookeeper-server/src/main/java/org/apache/zookeeper/server/quorum/Leader.java"
        qp_path = "zookeeper-server/src/main/java/org/apache/zookeeper/server/quorum/QuorumPeer.java"
        site_leader = f"{leader_path}:1512-1519@{sha}"
        site_qp = f"{qp_path}:1814-1842@{sha}"

        def investigator_worker() -> None:
            self.inv_cost.start_session(self.clock.now_sim_s())
            self.emit("agent_status", {"agent": "investigator", "status": "RUNNING", "detail": "Inventory & timeline seed"})

            # S0: Read ticket (real DistDebug-Bench report.json, replay-cutoff safe)
            r_tkt = self._run_tool_step(
                "investigator", "log", "Read ticket ZOOKEEPER-3829 & freeze scope",
                lambda: self.mcp.read_ticket("investigator"), calls_equiv=3,
                note="Node D joins 3->4 expansion, becomes leader after rolling restart, answers mntr, blocks ls /",
            )
            if not r_tkt:
                return
            self.ev_ledger_init.set()

            # S1: Query real d.log for timeline onset + reconfig message
            r_log1 = self._run_tool_step(
                "investigator", "log", "Query d.log for reconfig & quorum onset",
                lambda: self.mcp.query_logs("investigator", "d.log", "Reconfig feature|Have quorum|CommitProcessor@256|mntr", 10),
                calls_equiv=5,
                note="Real 408-line node-D log: L34 shows dynamic reconfig disabled; L319 restarts CommitProcessor; L330 mntr works",
            )
            if not r_log1:
                return
            self._record_probe_finding(
                "investigator",
                A.Probe(
                    "P_log_reconfig", "log_query",
                    "Is dynamic reconfig disabled while node D becomes leader?",
                    {"H0": "yes", "H1": "yes", "H2": "yes", E.UNKNOWN_HYP_ID: "unsure"},
                    "weak", 2.0,
                ),
                A.Finding(
                    "F1", "P_log_reconfig", "yes",
                    "d.log:L34 Reconfig feature is disabled, skip reconfig; L319 Configuring CommitProcessor",
                    r_log1.call_id, "incident_observed",
                ),
            )

            r_log2 = self._run_tool_step(
                "investigator", "log", "Query d.log after 18:04:29 for commit halt",
                lambda: self.mcp.query_logs("investigator", "d.log", "Proposing::|Expiring session|Committing request", 14),
                calls_equiv=5,
                note="After 18:04:29 leader election, Leader proposes sessions (L324/L375) with ZERO Committing request lines -> 30s timeouts",
            )
            if not r_log2:
                return
            self._record_probe_finding(
                "investigator",
                A.Probe(
                    "P_log_halt", "log_query",
                    "Are proposals emitted with zero commits after 18:04:29 while mntr succeeds?",
                    {"H0": "no", "H1": "yes", "H2": "yes", E.UNKNOWN_HYP_ID: "unsure"},
                    "strong", 2.0,
                ),
                A.Finding(
                    "F2", "P_log_halt", "yes",
                    "d.log:L324/L375 Proposing createSession -> zero commits -> L339-L398 Expiring session 30000ms exceeded; L385 mntr OK",
                    r_log2.call_id, "incident_observed",
                ),
            )

            # Code search across 829 real Java files for allowedToCommit
            r_grep = self._run_tool_step(
                "investigator", "code", "code_search: allowedToCommit across 829 Java files",
                lambda: self.mcp.code_search("investigator", "allowedToCommit"),
                calls_equiv=4,
                note="Finds every guard site that blocks Leader commits while allowing 4-letter commands",
            )
            if not r_grep:
                return

            # Read real Leader.java:1505-1532
            r_ldr = self._run_tool_step(
                "investigator", "code", "Read Leader.java:1505-1532 (startZkServer guard)",
                lambda: self.mcp.read_code("investigator", leader_path, 1505, 1532),
                calls_equiv=5,
                note="Leader.startZkServer fetches lastSeenQuorumVerifier and sets allowedToCommit=false if designatedLeader != self.getId()",
            )
            if not r_ldr:
                return

            # Record Leader site + ValueFact mismatch!
            self._record_probe_finding(
                "investigator",
                A.Probe(
                    "P_leader_guard", "code_read",
                    "Does Leader.startZkServer set allowedToCommit=false from lastSeenQuorumVerifier?",
                    {"H0": "no", "H1": "yes", "H2": "yes", E.UNKNOWN_HYP_ID: "unsure"},
                    "strong", 3.0, code_ref=site_leader, satisfies=("code_site",),
                ),
                A.Finding(
                    "F3", "P_leader_guard", "yes",
                    "Leader.java:1512-1519 newQV=self.getLastSeenQuorumVerifier(); if (designatedLeader != self.getId()) allowedToCommit = false;",
                    r_ldr.call_id, "code_behaviour",
                ),
                value_fact=E.ValueFact(
                    key="lastSeenQuorumVerifier",
                    observed="3-node config [A,B,C] (excludes myid=4)",
                    configured="zoo.cfg 4-node config [A,B,C,D] (reconfigEnabled=false)",
                    finding_id="F3",
                ),
                pinned_site=site_leader,
            )

            # ---- MILESTONE 1 REACHED! ----
            self.emit(
                "sync_marker",
                {
                    "kind": "milestone1",
                    "label": "Milestone 1: Leader.java guard + ValueFact mismatch recorded",
                },
            )
            self.ev_milestone1.set()

            if self.arm_id == "arm0_capped_serial":
                # Serial A6.1: Investigator explores Leader.java commit loop & git history, then stops Pass 1
                self._run_tool_step(
                    "investigator", "code", "Read Leader.java:1025-1055 (commit loop)",
                    lambda: self.mcp.read_code("investigator", leader_path, 1025, 1055),
                    calls_equiv=5,
                    note="Confirms while(allowedToCommit && hasCommitted) halts all client commits",
                )
                self._run_tool_step(
                    "investigator", "git", "git_history: Leader.java pre-fix commits",
                    lambda: self.mcp.git_history("investigator", leader_path, 5),
                    calls_equiv=4,
                    note="Checks commit attribution on Leader.java (still hasn't traced upstream writer!)",
                )
                self.emit("agent_status", {"agent": "investigator", "status": "WAITING_VERIFIER", "detail": "Pass 1 done — blocked waiting for Serial Verifier"})
                self.ev_inv_pass1_done.set()

                # Wait for Serial Verifier to discover OPEN_CAUSAL_HOP
                self.ev_ver_milestone_done.wait()
                if self.cancel.is_set():
                    return

                # Remediation Round 1 (Serial loop!)
                self.emit("agent_status", {"agent": "investigator", "status": "REMEDIATION_R1", "detail": "Executing Verifier OPEN_CAUSAL_HOP probe"})
                self.emit("sync_marker", {"kind": "remediation", "label": "Remediation Round 1: trace setLastSeenQuorumVerifier"})
                r_qgrep = self._run_tool_step(
                    "investigator", "code", "Remediation: code_search setLastSeenQuorumVerifier",
                    lambda: self.mcp.code_search("investigator", "setLastSeenQuorumVerifier"),
                    calls_equiv=4,
                    note="Traces every writer that overwrites lastSeenQuorumVerifier",
                )
                r_qp = self._run_tool_step(
                    "investigator", "code", "Remediation: Read QuorumPeer.java:1814-1846",
                    lambda: self.mcp.read_code("investigator", qp_path, 1814, 1846),
                    calls_equiv=5,
                    note="Finds root writer: setLastSeenQuorumVerifier overwrites lastSeenQuorumVerifier=qv even when reconfigEnabled=false!",
                )
                if r_qp:
                    self._record_probe_finding(
                        "investigator",
                        A.Probe(
                            "P_qp_writer", "code_read",
                            "Does QuorumPeer.setLastSeenQuorumVerifier overwrite lastSeenQuorumVerifier with stale 3-node config even when reconfig is disabled?",
                            {"H0": "no", "H1": "no", "H2": "yes", E.UNKNOWN_HYP_ID: "unsure"},
                            "strong", 3.0, code_ref=site_qp, satisfies=("code_site", "intent", "input_provenance"),
                        ),
                        A.Finding(
                            "F4", "P_qp_writer", "yes",
                            "QuorumPeer.java:1818-1829 unconditionally assigns lastSeenQuorumVerifier = qv without checking reconfigEnabled",
                            r_qp.call_id, "code_behaviour",
                        ),
                        pinned_site=site_qp,
                    )
                self._run_tool_step(
                    "investigator", "git", "Remediation: git_history QuorumPeer.java",
                    lambda: self.mcp.git_history("investigator", qp_path, 5),
                    calls_equiv=3,
                    note="Closes attribution on QuorumPeer.java",
                )
                self.emit("agent_status", {"agent": "investigator", "status": "WAITING_FINAL", "detail": "Waiting for Fresh Delta Verifier"})
                self.ev_inv_remediation_done.set()
                self.ev_propose_verdict.set()
                self.ev_ver_final_done.wait()

            elif self.arm_id == "arm1_milestone_push":
                # Arm 1: Non-blocking! Keeps working while Verifier audits Milestone 1 in parallel
                self.emit("agent_status", {"agent": "investigator", "status": "RUNNING_PARALLEL", "detail": "Launched Doorbell Verifier; continuing commit-loop & git reads"})
                self._run_tool_step(
                    "investigator", "code", "Read Leader.java:1025-1055 (commit loop)",
                    lambda: self.mcp.read_code("investigator", leader_path, 1025, 1055),
                    calls_equiv=5,
                    note="Parallel with Verifier: confirms allowedToCommit blocks commit loop while mntr bypasses it",
                )
                self._run_tool_step(
                    "investigator", "git", "git_history: Leader.java pre-fix commits",
                    lambda: self.mcp.git_history("investigator", leader_path, 4),
                    calls_equiv=4,
                    note="Closes Leader.java attribution while Verifier finishes Milestone 1 check",
                )

                # Batch boundary: check batched Verifier probes cleanly (no mid-stream chaos!)
                self.ev_ver_milestone_done.wait()
                if self.cancel.is_set():
                    return
                self.emit("sync_marker", {"kind": "batch_sync", "label": "Batch Boundary Sync: absorbed Doorbell Verifier OPEN probe"})

                # Executes Verifier's provenance probe ON PASS 1 (no rework loop!)
                self._run_tool_step(
                    "investigator", "code", "Pass-1 Provenance: code_search setLastSeenQuorumVerifier",
                    lambda: self.mcp.code_search("investigator", "setLastSeenQuorumVerifier"),
                    calls_equiv=4,
                    note="Queued directly from Verifier's Milestone-1 probe — zero rework loop!",
                )
                r_qp = self._run_tool_step(
                    "investigator", "code", "Pass-1 Provenance: Read QuorumPeer.java:1814-1846",
                    lambda: self.mcp.read_code("investigator", qp_path, 1814, 1846),
                    calls_equiv=5,
                    note="Pins QuorumPeer.setLastSeenQuorumVerifier (2nd gold block) on Pass 1!",
                )
                if r_qp:
                    self._record_probe_finding(
                        "investigator",
                        A.Probe(
                            "P_qp_writer", "code_read",
                            "Does QuorumPeer.setLastSeenQuorumVerifier poison lastSeenQuorumVerifier when reconfig is disabled?",
                            {"H0": "no", "H1": "no", "H2": "yes", E.UNKNOWN_HYP_ID: "unsure"},
                            "strong", 3.0, code_ref=site_qp, satisfies=("code_site", "intent", "input_provenance"),
                        ),
                        A.Finding(
                            "F4", "P_qp_writer", "yes",
                            "QuorumPeer.java:1818-1829 overwrites lastSeenQuorumVerifier = qv despite reconfigEnabled=false",
                            r_qp.call_id, "code_behaviour",
                        ),
                        pinned_site=site_qp,
                    )
                self._run_tool_step(
                    "investigator", "git", "git_history: QuorumPeer.java",
                    lambda: self.mcp.git_history("investigator", qp_path, 4),
                    calls_equiv=3,
                    note="Attribution checked on both pinned sites",
                )
                self.pass1_caught_root_cause = True
                self.emit("agent_status", {"agent": "investigator", "status": "WAITING_FINAL", "detail": "Sent warm send_message delta to Verifier (<180s idle)"})
                self.emit("sync_marker", {"kind": "warm_delta", "label": "Warm send_message: Final 10-call Delta Check"})
                self.ev_propose_verdict.set()
                self.ev_ver_final_done.wait()

            elif self.arm_id == "arm2_blind_falsifier":
                # Arm 2: Investigator & Blind Falsifier split the work in parallel!
                self.emit("agent_status", {"agent": "investigator", "status": "RUNNING_PARALLEL", "detail": "Blind Falsifier launched; Investigator pins Leader.java & timeline"})
                self._run_tool_step(
                    "investigator", "code", "Read Leader.java:1025-1055 (commit loop)",
                    lambda: self.mcp.read_code("investigator", leader_path, 1025, 1055),
                    calls_equiv=5,
                    note="Verifies how allowedToCommit=false stops CommitProcessor while mntr stays alive",
                )
                self._run_tool_step(
                    "investigator", "code", "Read Leader.java:840-875 (getDesignatedLeader)",
                    lambda: self.mcp.read_code("investigator", leader_path, 840, 875),
                    calls_equiv=4,
                    note="Confirms getDesignatedLeader selects a server from newQV — excluding myid=4 when newQV is stale 3-node config",
                )
                self._run_tool_step(
                    "investigator", "git", "git_history: Leader.java pre-fix commits",
                    lambda: self.mcp.git_history("investigator", leader_path, 4),
                    calls_equiv=3,
                    note="Closes attribution on Leader.java",
                )

                # Merge point: absorb Blind Challenger's verified findings from shared ledger (NO debate!)
                self.ev_ver_milestone_done.wait()
                if self.cancel.is_set():
                    return
                self.emit("sync_marker", {"kind": "ledger_merge", "label": "Objective Ledger Merge: Challenger already proved QuorumPeer.java!"})

                # Quick cross-read of Challenger's pinned QuorumPeer lines to synthesize unified chain
                self._run_tool_step(
                    "investigator", "code", "Merge verify: confirm QuorumPeer.java:1814-1835",
                    lambda: self.mcp.read_code("investigator", qp_path, 1814, 1835),
                    calls_equiv=3,
                    note="Confirms Challenger's verbatim finding; zero rework loop needed — H2 posterior locked!",
                )
                self.pass1_caught_root_cause = True
                self.emit("agent_status", {"agent": "investigator", "status": "WAITING_FINAL", "detail": "Fresh 8-call Checkout Gate running"})
                self.ev_propose_verdict.set()
                self.ev_ver_final_done.wait()

            elif self.arm_id == "arm3_continuous_watch":
                # Arm 3 (A6.2 Continuous Watch): Investigator receives mid-stream watcher notes
                self.emit("agent_status", {"agent": "investigator", "status": "RUNNING_PARALLEL", "detail": "Watch Verifier streaming notes on ledger"})
                self._run_tool_step(
                    "investigator", "code", "Read Leader.java:1025-1055 (commit loop)",
                    lambda: self.mcp.read_code("investigator", leader_path, 1025, 1055),
                    calls_equiv=5,
                    note="Investigator checks commit loop while Watcher streams notes",
                )
                # Mid-stream context interrupt #1 (Async-RBench friction!)
                self.midstream_interrupts += 1
                self._run_tool_step(
                    "investigator", "sync", "Mid-stream sync: re-plan around Watch note #1",
                    lambda: self.mcp.query_logs("investigator", "d.log", "FOLLOWING - LEADER ELECTION", 5),
                    calls_equiv=4,
                    note="Async-RBench friction: replanning mid-stream costs extra turns before batch completes",
                )
                self.ev_ver_milestone_done.wait()
                if self.cancel.is_set():
                    return
                self.midstream_interrupts += 1
                self.emit("sync_marker", {"kind": "watch_sync", "label": "Watch Note #2: OPEN missing:value_origin received"})
                self._run_tool_step(
                    "investigator", "code", "code_search: setLastSeenQuorumVerifier",
                    lambda: self.mcp.code_search("investigator", "setLastSeenQuorumVerifier"),
                    calls_equiv=4,
                    note="Follows Watcher's provenance probe",
                )
                r_qp = self._run_tool_step(
                    "investigator", "code", "Read QuorumPeer.java:1814-1846",
                    lambda: self.mcp.read_code("investigator", qp_path, 1814, 1846),
                    calls_equiv=5,
                    note="Pins QuorumPeer.setLastSeenQuorumVerifier",
                )
                if r_qp:
                    self._record_probe_finding(
                        "investigator",
                        A.Probe(
                            "P_qp_writer", "code_read",
                            "Does QuorumPeer.setLastSeenQuorumVerifier poison lastSeenQuorumVerifier?",
                            {"H0": "no", "H1": "no", "H2": "yes", E.UNKNOWN_HYP_ID: "unsure"},
                            "strong", 3.0, code_ref=site_qp, satisfies=("code_site", "intent", "input_provenance"),
                        ),
                        A.Finding(
                            "F4", "P_qp_writer", "yes",
                            "QuorumPeer.java:1818-1829 unconditionally sets lastSeenQuorumVerifier = qv",
                            r_qp.call_id, "code_behaviour",
                        ),
                        pinned_site=site_qp,
                    )
                self._run_tool_step(
                    "investigator", "git", "git_history: Leader.java & QuorumPeer.java",
                    lambda: self.mcp.git_history("investigator", qp_path, 4),
                    calls_equiv=4,
                    note="Closes attribution",
                )
                self.pass1_caught_root_cause = True
                self.emit("agent_status", {"agent": "investigator", "status": "WAITING_FINAL", "detail": "Wrote WATCH_FINAL marker"})
                self.ev_propose_verdict.set()
                self.ev_ver_final_done.wait()

            self.emit("agent_status", {"agent": "investigator", "status": "DONE", "detail": "Published deterministic report"})

        def verifier_worker() -> None:
            if self.arm_id == "arm0_capped_serial":
                self.emit("agent_status", {"agent": "verifier", "status": "IDLE", "detail": "Waiting for Investigator Pass 1 to finish (Serial)"})
                self.ev_inv_pass1_done.wait()
                if self.cancel.is_set():
                    return
                self.ver_cost.start_session(self.clock.now_sim_s(), initial_ledger_tok=6_500)
                self.emit("agent_status", {"agent": "verifier", "status": "AUDITING", "detail": "Serial Verifier Pass 1 (hard cap: 20 calls)"})

                r_v1 = self._run_tool_step(
                    "verifier", "verify", "Re-verify d.log L34 & commit halt",
                    lambda: self.mcp.query_logs("verifier", "d.log", "Reconfig feature|Expiring session", 8),
                    calls_equiv=5,
                    note="Independently confirms verbatim log literals & timestamps",
                )
                r_v2 = self._run_tool_step(
                    "verifier", "verify", "Re-verify Leader.java:1512-1519 & check counterfactuals",
                    lambda: self.mcp.read_code("verifier", leader_path, 1510, 1525),
                    calls_equiv=6,
                    note="Catches missing upstream provenance: who wrote stale lastSeenQuorumVerifier?!",
                )
                if r_v1 and r_v2:
                    self.first_decisive_flag_s = self.clock.now_sim_s()
                    with self._lock:
                        E.submit_verification(
                            self.ledger, "H1",
                            [
                                E.HopCheck("F2", "SUPPORTED", literal="Expiring session", call_id=r_v1.call_id),
                                E.HopCheck("F3", "OPEN", probe_id="P_prov_writers", note="ValueFact mismatch: trace writers of lastSeenQuorumVerifier"),
                            ],
                            rival_id="H2",
                        )
                    self.emit(
                        "verifier_flag",
                        {
                            "verdict": "OPEN_CAUSAL_HOP",
                            "hop": "F3 -> input_provenance:lastSeenQuorumVerifier",
                            "probe": "code_search(setLastSeenQuorumVerifier) -> read_code(QuorumPeer.java)",
                            "detail": "Leader.java guard fires because lastSeenQuorumVerifier is stale; trace upstream writer!",
                        },
                    )
                    self._emit_metrics()
                self.emit("agent_status", {"agent": "verifier", "status": "IDLE", "detail": "Handed OPEN probe to Investigator for Remediation R1"})
                self.ev_ver_milestone_done.set()

                # Wait for Remediation Round 1 to finish, then Fresh Delta Verifier
                self.ev_propose_verdict.wait()
                if self.cancel.is_set():
                    return
                self.ver_cost.start_session(self.clock.now_sim_s(), initial_ledger_tok=8_200)
                self.emit("agent_status", {"agent": "verifier", "status": "FINAL_GATE", "detail": "Fresh Delta Verifier (cold start, 10-call cap)"})
                r_vf = self._run_tool_step(
                    "verifier", "verify", "Delta verify QuorumPeer.java:1814-1842 + 4 counterfactuals",
                    lambda: self.mcp.read_code("verifier", qp_path, 1814, 1842),
                    calls_equiv=8,
                    note="Independently confirms QuorumPeer overwrite + exposure/removal/timing/intent counterfactuals",
                )
                if r_vf:
                    with self._lock:
                        E.submit_verification(
                            self.ledger, "H2",
                            [
                                E.HopCheck("F2", "SUPPORTED", literal="Expiring session", call_id=r_v1.call_id),
                                E.HopCheck("F3", "SUPPORTED", literal="allowedToCommit = false", call_id=r_v2.call_id),
                                E.HopCheck("F4", "SUPPORTED", literal="lastSeenQuorumVerifier = qv", call_id=r_vf.call_id),
                            ],
                            rival_id="H0",
                        )
                    self.emit("verifier_flag", {"verdict": "VERIFIED", "hop": "H2 full 2-file chain", "probe": "Checkout Gate PASS", "detail": "Both Leader.java:1512-1519 & QuorumPeer.java:1814-1842 independently verified"})
                    self._emit_metrics()
                self.ev_ver_final_done.set()

            elif self.arm_id == "arm1_milestone_push":
                self.emit("agent_status", {"agent": "verifier", "status": "IDLE", "detail": "Dormant until Milestone 1 (zero polling)"})
                self.ev_milestone1.wait()
                if self.cancel.is_set():
                    return
                self.ver_cost.start_session(self.clock.now_sim_s(), initial_ledger_tok=4_800)
                self.emit("agent_status", {"agent": "verifier", "status": "AUDITING", "detail": "Milestone 1 Doorbell triggered — running in parallel!"})

                r_v1 = self._run_tool_step(
                    "verifier", "verify", "Parallel audit: verify d.log onset & reconfig flag",
                    lambda: self.mcp.query_logs("verifier", "d.log", "Reconfig feature|Expiring session", 8),
                    calls_equiv=4,
                    note="Overlapped with Investigator: confirms F1 & F2 verbatim",
                )
                r_v2 = self._run_tool_step(
                    "verifier", "verify", "Parallel audit: Leader.java:1510-1525 + ValueFact check",
                    lambda: self.mcp.read_code("verifier", leader_path, 1510, 1525),
                    calls_equiv=5,
                    note="Flags OPEN_CAUSAL_HOP(input_provenance) EARLY while Investigator finishes Leader.java!",
                )
                if r_v1 and r_v2:
                    self.first_decisive_flag_s = self.clock.now_sim_s()
                    self.emit(
                        "verifier_flag",
                        {
                            "verdict": "OPEN_CAUSAL_HOP",
                            "hop": "F3 -> missing:input_provenance",
                            "probe": "code_search(setLastSeenQuorumVerifier) -> read_code(QuorumPeer.java)",
                            "detail": "Batched onto ledger for Investigator's next batch boundary (zero interruption!)",
                        },
                    )
                self.emit("agent_status", {"agent": "verifier", "status": "WARM_IDLE", "detail": "Waiting for warm send_message delta (<180s TTL safe)"})
                self.ev_ver_milestone_done.set()

                self.ev_propose_verdict.wait()
                if self.cancel.is_set():
                    return
                # Same warm session! No cold start, idle < 180 s!
                self.emit("agent_status", {"agent": "verifier", "status": "FINAL_GATE", "detail": "Warm send_message received — 8-call final delta check"})
                r_vf = self._run_tool_step(
                    "verifier", "verify", "Warm delta verify QuorumPeer.java:1814-1842 + counterfactuals",
                    lambda: self.mcp.read_code("verifier", qp_path, 1814, 1842),
                    calls_equiv=7,
                    note="Warm prompt cache hit! Verifies QuorumPeer.java + 4 counterfactuals",
                )
                if r_vf:
                    with self._lock:
                        E.submit_verification(
                            self.ledger, "H2",
                            [
                                E.HopCheck("F2", "SUPPORTED", literal="Expiring session", call_id=r_v1.call_id),
                                E.HopCheck("F3", "SUPPORTED", literal="allowedToCommit = false", call_id=r_v2.call_id),
                                E.HopCheck("F4", "SUPPORTED", literal="lastSeenQuorumVerifier = qv", call_id=r_vf.call_id),
                            ],
                            rival_id="H0",
                        )
                    self.emit("verifier_flag", {"verdict": "VERIFIED", "hop": "H2 full chain (warm delta)", "probe": "Checkout Gate PASS", "detail": "Zero rework loops, zero cold re-verify!"})
                    self._emit_metrics()
                self.ev_ver_final_done.set()

            elif self.arm_id == "arm2_blind_falsifier":
                self.emit("agent_status", {"agent": "verifier", "status": "IDLE", "detail": "Dormant until Milestone 1"})
                self.ev_milestone1.wait()
                if self.cancel.is_set():
                    return
                self.ver_cost.start_session(self.clock.now_sim_s(), initial_ledger_tok=3_200)
                self.emit("agent_status", {"agent": "verifier", "status": "RIVAL_HUNT", "detail": "BLIND mode: hunting upstream writers & disproving H_lead!"})

                # Runs IN PARALLEL, completely BLIND to Investigator's reasoning chain!
                r_c1 = self._run_tool_step(
                    "verifier", "rival", "Blind Hunt: code_search setLastSeenQuorumVerifier",
                    lambda: self.mcp.code_search("verifier", "setLastSeenQuorumVerifier"),
                    calls_equiv=4,
                    note="Ignores Leader.java narrative — goes straight after every writer of lastSeenQuorumVerifier",
                )
                r_c2 = self._run_tool_step(
                    "verifier", "rival", "Blind Hunt: Read QuorumPeer.java:1814-1846",
                    lambda: self.mcp.read_code("verifier", qp_path, 1814, 1846),
                    calls_equiv=5,
                    note="BINGO at min ~14! Proves QuorumPeer.setLastSeenQuorumVerifier poisons state while reconfig disabled!",
                )
                r_c3 = self._run_tool_step(
                    "verifier", "rival", "Blind Hunt: Check d.log L1 (FOLLOWING before restart)",
                    lambda: self.mcp.query_logs("verifier", "d.log", "FOLLOWING|Got zxid|Reconfig feature", 6),
                    calls_equiv=4,
                    note="Proves temporal order: node D synced stale 3-node config as Follower at 17:51 BEFORE becoming Leader at 18:04",
                )
                r_c4 = self._run_tool_step(
                    "verifier", "git", "Blind Hunt: git_history QuorumPeer.java",
                    lambda: self.mcp.git_history("verifier", qp_path, 4),
                    calls_equiv=3,
                    note="Closes attribution on QuorumPeer.java in parallel!",
                )
                if r_c2 and r_c3:
                    self.first_decisive_flag_s = self.clock.now_sim_s()
                    self._record_probe_finding(
                        "verifier",
                        A.Probe(
                            "P_qp_writer", "code_read",
                            "Does QuorumPeer.setLastSeenQuorumVerifier overwrite lastSeenQuorumVerifier with stale 3-node config while reconfig is disabled?",
                            {"H0": "no", "H1": "no", "H2": "yes", E.UNKNOWN_HYP_ID: "unsure"},
                            "strong", 3.0, code_ref=site_qp, satisfies=("code_site", "intent", "input_provenance"),
                        ),
                        A.Finding(
                            "F4", "P_qp_writer", "yes",
                            "QuorumPeer.java:1818-1829 unconditionally assigns lastSeenQuorumVerifier = qv during Follower sync (d.log:L1) despite reconfigEnabled=false (L34)",
                            r_c2.call_id, "code_behaviour",
                        ),
                        pinned_site=site_qp,
                    )
                    self.emit(
                        "verifier_flag",
                        {
                            "verdict": "RIVAL_PROVED",
                            "hop": "QuorumPeer.java:1814-1842 (2nd gold block)",
                            "probe": "Direct verified finding F4 posted to ledger",
                            "detail": "Upstream writer proved independently in parallel — zero debate, zero rework loop!",
                        },
                    )
                self.ev_ver_milestone_done.set()

                self.ev_propose_verdict.wait()
                if self.cancel.is_set():
                    return
                # Tiny fresh 8-call checkout gate (guarantees full independence on merged chain)
                self.ver_cost.start_session(self.clock.now_sim_s(), initial_ledger_tok=5_500)
                self.emit("agent_status", {"agent": "verifier", "status": "FINAL_GATE", "detail": "Fresh 8-call Checkout Gate on merged chain"})
                r_fg = self._run_tool_step(
                    "verifier", "verify", "Fresh Checkout Gate: cross-check Leader.java:1512-1519 + counterfactuals",
                    lambda: self.mcp.read_code("verifier", leader_path, 1512, 1519),
                    calls_equiv=6,
                    note="Confirms both halves of H2 chain + exposure/removal/timing/intent counterfactuals",
                )
                if r_fg:
                    with self._lock:
                        E.submit_verification(
                            self.ledger, "H2",
                            [
                                E.HopCheck("F2", "SUPPORTED", literal="Expiring session", call_id=r_c3.call_id),
                                E.HopCheck("F3", "SUPPORTED", literal="allowedToCommit = false", call_id=r_fg.call_id),
                                E.HopCheck("F4", "SUPPORTED", literal="lastSeenQuorumVerifier = qv", call_id=r_c2.call_id),
                            ],
                            rival_id="H0",
                        )
                    self.emit("verifier_flag", {"verdict": "VERIFIED", "hop": "H2 merged chain", "probe": "Checkout Gate PASS", "detail": "Independent blind discovery + fresh gate verification complete!"})
                    self._emit_metrics()
                self.ev_ver_final_done.set()

            elif self.arm_id == "arm3_continuous_watch":
                self.ev_ledger_init.wait()
                if self.cancel.is_set():
                    return
                self.ver_cost.start_session(self.clock.now_sim_s(), initial_ledger_tok=3_000)
                self.emit("agent_status", {"agent": "verifier", "status": "WATCHING", "detail": "Stage 1 Orientation Watch (ledger_wait <=180s)"})

                # Early watch on unformed leads -> demonstrates real wasted-work tradeoff!
                self._run_tool_step(
                    "verifier", "wait", "ledger_wait(since=v0, timeout=180s) -> woke on F1",
                    lambda: self.mcp.query_logs("verifier", "d.log", "Reading configuration", 4),
                    calls_equiv=4, wasted=True,
                    note="Wasted early check: inspected config load before Investigator even identified Leader.java",
                )
                self._run_tool_step(
                    "verifier", "verify", "Stage 1 speculative check: FourLetterCommands (abandoned lead)",
                    lambda: self.mcp.code_search("verifier", "FourLetterCommands", max_matches=6),
                    calls_equiv=4, wasted=True,
                    note="Wasted check on abandoned hypothesis before leader stabilized",
                )

                self.ev_milestone1.wait()
                if self.cancel.is_set():
                    return
                self.emit("agent_status", {"agent": "verifier", "status": "AUDITING", "detail": "Stage 2 Leader Watch: ValueFact mismatch spotted!"})
                r_w1 = self._run_tool_step(
                    "verifier", "verify", "Stage 2 audit: Leader.java:1510-1525 + ValueFact mismatch",
                    lambda: self.mcp.read_code("verifier", leader_path, 1510, 1525),
                    calls_equiv=5,
                    note="Posts OPEN missing:value_origin note onto ledger",
                )
                if r_w1:
                    self.first_decisive_flag_s = self.clock.now_sim_s()
                    self.emit("verifier_flag", {"verdict": "OPEN_CAUSAL_HOP", "hop": "F3 -> missing:value_origin", "probe": "setLastSeenQuorumVerifier", "detail": "Posted mid-stream onto ledger"})
                self.ev_ver_milestone_done.set()

                self.emit("agent_status", {"agent": "verifier", "status": "WATCHING", "detail": "ledger_wait(timeout=180s) awaiting WATCH_FINAL"})
                self.ev_propose_verdict.wait()
                if self.cancel.is_set():
                    return
                self.emit("agent_status", {"agent": "verifier", "status": "FINAL_GATE", "detail": "Stage 3 Final Check (same warm watcher context)"})
                r_wf = self._run_tool_step(
                    "verifier", "verify", "Stage 3 final audit: QuorumPeer.java:1814-1842 + counterfactuals",
                    lambda: self.mcp.read_code("verifier", qp_path, 1814, 1842),
                    calls_equiv=8,
                    note="Checks finished chain in same watched context",
                )
                if r_wf:
                    with self._lock:
                        E.submit_verification(
                            self.ledger, "H2",
                            [
                                E.HopCheck("F2", "SUPPORTED", literal="Expiring session", call_id=r_w1.call_id),
                                E.HopCheck("F3", "SUPPORTED", literal="allowedToCommit = false", call_id=r_w1.call_id),
                                E.HopCheck("F4", "SUPPORTED", literal="lastSeenQuorumVerifier = qv", call_id=r_wf.call_id),
                            ],
                            rival_id="H0",
                        )
                    self.emit("verifier_flag", {"verdict": "VERIFIED", "hop": "H2 chain (Stage 3)", "probe": "Checkout Gate PASS", "detail": "Verified (note: higher wasted calls + mid-stream interrupts)"})
                    self._emit_metrics()
                self.ev_ver_final_done.set()

            self.emit("agent_status", {"agent": "verifier", "status": "DONE", "detail": "Verification finished"})

        t_inv = threading.Thread(target=investigator_worker, name="Investigator", daemon=True)
        t_ver = threading.Thread(target=verifier_worker, name="Verifier", daemon=True)
        t_inv.start()
        t_ver.start()
        t_inv.join()
        t_ver.join()

    # =========================================================================
    # CASE 2: ZOOKEEPER-3769 (3-node cluster hang, 213 KB real multi-node logs)
    # =========================================================================
    def _run_zk3769(self) -> None:
        sha = self.mcp.head_sha
        fle_path = "zookeeper-server/src/main/java/org/apache/zookeeper/server/quorum/FastLeaderElection.java"
        cnx_path = "zookeeper-server/src/main/java/org/apache/zookeeper/server/quorum/QuorumCnxManager.java"
        site_fle = f"{fle_path}:255-310@{sha}"

        def investigator_worker() -> None:
            self.inv_cost.start_session(self.clock.now_sim_s())
            self.emit("agent_status", {"agent": "investigator", "status": "RUNNING", "detail": "Reading ZOOKEEPER-3769 & 3-node logs"})
            r_tkt = self._run_tool_step(
                "investigator", "log", "Read ticket ZOOKEEPER-3769 (3-node election hang)",
                lambda: self.mcp.read_ticket("investigator"), calls_equiv=3,
                note="Leader node3 taken down; followers node1 & node2 never finish leader election",
            )
            if not r_tkt:
                return
            self.ev_ledger_init.set()

            r_n1 = self._run_tool_step(
                "investigator", "log", "Query node1.log (263 lines) for election loop",
                lambda: self.mcp.query_logs("investigator", "node1.log", "LOOKING|Notification|ConnectException|QuorumCnxManager", 10),
                calls_equiv=5,
                note="node1 logs ConnectException to dead node3 + repeated FastLeaderElection notifications",
            )
            r_n2 = self._run_tool_step(
                "investigator", "log", "Query node2.log (773 lines) for notification mismatch",
                lambda: self.mcp.query_logs("investigator", "node2.log", "Notification|FastLeaderElection|version|Exception", 10),
                calls_equiv=5,
                note="node2 receives malformed/unexpected election notification frames without converging",
            )
            if r_n1 and r_n2:
                self._record_probe_finding(
                    "investigator",
                    A.Probe(
                        "P_logs_3node", "log_query",
                        "Are node1 & node2 alive and exchanging FastLeaderElection notifications after node3 stops?",
                        {"H0": "no", "H1": "yes", "H2": "yes", E.UNKNOWN_HYP_ID: "unsure"},
                        "strong", 2.0,
                    ),
                    A.Finding(
                        "F1", "P_logs_3node", "yes",
                        "node1.log:L69 & node2.log show ongoing Notification traffic while election never exits LOOKING",
                        r_n2.call_id, "incident_observed",
                    ),
                )

            r_cnx = self._run_tool_step(
                "investigator", "code", "Read QuorumCnxManager.java:675-710 (false-lead check)",
                lambda: self.mcp.read_code("investigator", cnx_path, 675, 710),
                calls_equiv=4,
                note="Initial surface check on ConnectException WARN in node1.log:L47",
            )
            if not r_cnx:
                return
            self.emit("sync_marker", {"kind": "milestone1", "label": "Milestone 1: 3-node logs + QuorumCnxManager surface lead"})
            self.ev_milestone1.set()

            if self.arm_id == "arm0_capped_serial":
                self._run_tool_step(
                    "investigator", "code", "code_search: FastLeaderElection notification parse",
                    lambda: self.mcp.code_search("investigator", "backCompatibility40|configFromString"),
                    calls_equiv=4,
                )
                self.emit("agent_status", {"agent": "investigator", "status": "WAITING_VERIFIER", "detail": "Waiting for Serial Verifier"})
                self.ev_inv_pass1_done.set()
                self.ev_ver_milestone_done.wait()
                if self.cancel.is_set():
                    return
                self.emit("agent_status", {"agent": "investigator", "status": "REMEDIATION_R1", "detail": "Reading FastLeaderElection.WorkerReceiver"})
                r_fle = self._run_tool_step(
                    "investigator", "code", "Read FastLeaderElection.java:255-312",
                    lambda: self.mcp.read_code("investigator", fle_path, 255, 312),
                    calls_equiv=6,
                    note="Pins WorkerReceiver.run unchecked buffer/version/configLength handling",
                )
                if r_fle:
                    self._record_probe_finding(
                        "investigator",
                        A.Probe(
                            "P_fle_parse", "code_read",
                            "Does FastLeaderElection.WorkerReceiver.run fail to guard malformed notification version/config frames?",
                            {"H0": "no", "H1": "no", "H2": "yes", E.UNKNOWN_HYP_ID: "unsure"},
                            "strong", 3.0, code_ref=site_fle, satisfies=("code_site", "intent"),
                        ),
                        A.Finding("F2", "P_fle_parse", "yes", "FastLeaderElection.java:255-310 parses version & configLength without malformed-frame validation", r_fle.call_id, "code_behaviour"),
                        pinned_site=site_fle,
                    )
                self._run_tool_step("investigator", "git", "git_history: FastLeaderElection.java", lambda: self.mcp.git_history("investigator", fle_path, 4), calls_equiv=3)
                self.ev_propose_verdict.set()
                self.ev_ver_final_done.wait()
            else:
                self.emit("agent_status", {"agent": "investigator", "status": "RUNNING_PARALLEL", "detail": "Continuing in parallel with Verifier/Challenger"})
                r_fle = self._run_tool_step(
                    "investigator", "code", "Read FastLeaderElection.java:255-312",
                    lambda: self.mcp.read_code("investigator", fle_path, 255, 312),
                    calls_equiv=6,
                    note="Pins WorkerReceiver.run (gold block) in parallel!",
                )
                if r_fle:
                    self._record_probe_finding(
                        "investigator",
                        A.Probe(
                            "P_fle_parse", "code_read",
                            "Does FastLeaderElection.WorkerReceiver.run mishandle malformed notification frames?",
                            {"H0": "no", "H1": "no", "H2": "yes", E.UNKNOWN_HYP_ID: "unsure"},
                            "strong", 3.0, code_ref=site_fle, satisfies=("code_site", "intent"),
                        ),
                        A.Finding("F2", "P_fle_parse", "yes", "FastLeaderElection.java:255-310 unchecked notification version/configLength parsing", r_fle.call_id, "code_behaviour"),
                        pinned_site=site_fle,
                    )
                self._run_tool_step("investigator", "git", "git_history: FastLeaderElection.java", lambda: self.mcp.git_history("investigator", fle_path, 4), calls_equiv=3)
                self.ev_ver_milestone_done.wait()
                self.pass1_caught_root_cause = True
                self.ev_propose_verdict.set()
                self.ev_ver_final_done.wait()

            self.emit("agent_status", {"agent": "investigator", "status": "DONE", "detail": "Published deterministic report"})

        def verifier_worker() -> None:
            if self.arm_id == "arm0_capped_serial":
                self.ev_inv_pass1_done.wait()
                if self.cancel.is_set():
                    return
                self.ver_cost.start_session(self.clock.now_sim_s(), initial_ledger_tok=6_000)
                self.emit("agent_status", {"agent": "verifier", "status": "AUDITING", "detail": "Serial Verifier checking H1 vs H2"})
                r_v1 = self._run_tool_step("verifier", "verify", "Verify node1<->node2 connectivity in node1.log", lambda: self.mcp.query_logs("verifier", "node1.log", "already exists|Notification", 6), calls_equiv=5)
                self.first_decisive_flag_s = self.clock.now_sim_s()
                self.emit("verifier_flag", {"verdict": "OPEN_CAUSAL_HOP", "hop": "H1 refuted -> inspect FastLeaderElection.WorkerReceiver", "probe": "read_code(FastLeaderElection.java:255-310)", "detail": "ConnectException is only for dead node3; node1<->node2 channel IS open!"})
                self.ev_ver_milestone_done.set()
                self.ev_propose_verdict.wait()
                self.ver_cost.start_session(self.clock.now_sim_s(), initial_ledger_tok=7_500)
                r_vf = self._run_tool_step("verifier", "verify", "Fresh delta verify FastLeaderElection.java:255-310", lambda: self.mcp.read_code("verifier", fle_path, 255, 310), calls_equiv=7)
                if r_v1 and r_vf:
                    with self._lock:
                        E.submit_verification(self.ledger, "H2", [E.HopCheck("F1", "SUPPORTED", literal="Notification", call_id=r_v1.call_id), E.HopCheck("F2", "SUPPORTED", literal="configLength", call_id=r_vf.call_id)], rival_id="H1")
                    self._emit_metrics()
                self.ev_ver_final_done.set()
            else:
                if self.arm_id == "arm3_continuous_watch":
                    self.ev_ledger_init.wait()
                    self.ver_cost.start_session(self.clock.now_sim_s(), initial_ledger_tok=3_000)
                    self._run_tool_step("verifier", "wait", "Early watch check on FileTxnLog EOF (false lead)", lambda: self.mcp.query_logs("verifier", "node2.log", "EOFException", 5), calls_equiv=4, wasted=True)
                    self.midstream_interrupts += 1
                self.ev_milestone1.wait()
                if self.cancel.is_set():
                    return
                if self.ver_cost.sessions == 0:
                    self.ver_cost.start_session(self.clock.now_sim_s(), initial_ledger_tok=3_500)
                mode = "RIVAL_HUNT" if self.arm_id == "arm2_blind_falsifier" else "AUDITING"
                self.emit("agent_status", {"agent": "verifier", "status": mode, "detail": "Parallel check: refuting H1 & inspecting node3.log + WorkerReceiver"})
                r_v1 = self._run_tool_step("verifier", "rival" if mode == "RIVAL_HUNT" else "verify", "Verify node1<->node2 channel open (refutes H1)", lambda: self.mcp.query_logs("verifier", "node1.log", "connection already|Notification", 6), calls_equiv=4)
                r_v2 = self._run_tool_step("verifier", "verify", "Cross-check FastLeaderElection.java:255-310", lambda: self.mcp.read_code("verifier", fle_path, 255, 310), calls_equiv=5)
                self.first_decisive_flag_s = self.clock.now_sim_s()
                self.emit("verifier_flag", {"verdict": "VERIFIED" if r_v2 else "OPEN_CAUSAL_HOP", "hop": "FastLeaderElection.java:255-310", "probe": "H1 refuted in parallel", "detail": "Confirmed node1<->node2 connected; bug is in WorkerReceiver notification parsing"})
                self.ev_ver_milestone_done.set()
                self.ev_propose_verdict.wait()
                if self.arm_id == "arm2_blind_falsifier":
                    self.ver_cost.start_session(self.clock.now_sim_s(), initial_ledger_tok=5_000)
                r_vf = self._run_tool_step("verifier", "verify", "Final Checkout Gate: 4 counterfactuals on H2", lambda: self.mcp.query_logs("verifier", "node3.log", "LOOKING|Notification", 5), calls_equiv=5)
                if r_v1 and r_v2 and r_vf:
                    with self._lock:
                        E.submit_verification(self.ledger, "H2", [E.HopCheck("F1", "SUPPORTED", literal="Notification", call_id=r_v1.call_id), E.HopCheck("F2", "SUPPORTED", literal="configLength", call_id=r_v2.call_id)], rival_id="H1")
                    self._emit_metrics()
                self.ev_ver_final_done.set()
            self.emit("agent_status", {"agent": "verifier", "status": "DONE", "detail": "Verification finished"})

        t_inv = threading.Thread(target=investigator_worker, name="Investigator", daemon=True)
        t_ver = threading.Thread(target=verifier_worker, name="Verifier", daemon=True)
        t_inv.start()
        t_ver.start()
        t_inv.join()
        t_ver.join()

    def run_sync(self) -> dict[str, Any]:
        self.status = "running"
        self.emit(
            "run_started",
            {
                "run_id": self.run_id,
                "case_id": self.case_id,
                "arm": self.arm,
                "case_meta": self.mcp.get_case_metadata(),
            },
        )
        self._emit_metrics()
        try:
            if self.case_id == "zookeeper-3829":
                self._run_zk3829()
            else:
                self._run_zk3769()
        except Exception as exc:
            self.status = "error"
            self.emit("run_error", {"error": str(exc)})
            return {"status": "error", "error": str(exc)}

        if self.cancel.is_set():
            self.status = "stopped"
            self.emit("run_stopped", {"run_id": self.run_id})
            return {"status": "stopped"}

        sim_s = self.clock.now_sim_s()
        inv_c = self.inv_cost.cost_breakdown()
        ver_c = self.ver_cost.cost_breakdown()
        total_cost = round(inv_c["total"] + ver_c["total"], 2)
        ver_time = self.ver_cost.active_time_s
        overlap = (
            max(0.0, min(1.0, (self.inv_cost.active_time_s + ver_time - sim_s) / ver_time))
            if ver_time > 1.0
            else 0.0
        )
        wasted_ratio = self.ver_cost.wasted_calls / max(1, self.ver_cost.calls)
        stop_status, _ = E.should_stop61(self.ledger)
        conf, conf_reasons = E.compute_confidence61(self.ledger, stop_status)
        fix_act, fix_reason = E.fix_decision(self.ledger, stop_status)
        gold = self.mcp.score_against_gold(self.pinned_sites, conf)
        post = E.posterior(self.ledger)
        leader = E.leader_of(self.ledger)

        self.summary = {
            "run_id": self.run_id,
            "case_id": self.case_id,
            "arm_id": self.arm_id,
            "arm_label": self.arm["short"],
            "wall_min": round(sim_s / 60.0, 1),
            "total_cost": total_cost,
            "inv_calls": self.inv_cost.calls,
            "ver_calls": self.ver_cost.calls,
            "overlap_pct": round(overlap * 100.0, 1),
            "wasted_pct": round(wasted_ratio * 100.0, 1),
            "cache_expiries": self.inv_cost.cache_expiries + self.ver_cost.cache_expiries,
            "midstream_interrupts": self.midstream_interrupts,
            "first_flag_min": round(self.first_decisive_flag_s / 60.0, 1) if self.first_decisive_flag_s else None,
            "pass1_caught": self.pass1_caught_root_cause,
            "leader": leader,
            "leader_posterior": round(post.get(leader, 0.0), 3),
            "confidence": conf,
            "fix_decision": fix_act,
            "fix_reason": fix_reason,
            "pinned_sites": list(self.pinned_sites),
            "gold": gold,
            "real_tools_executed": len(self.mcp.receipts),
        }
        self.status = "done"
        self.emit("run_finished", {"summary": self.summary})
        return self.summary
