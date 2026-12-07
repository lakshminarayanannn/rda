#!/usr/bin/env python3
"""
Reproducible Monte Carlo Benchmark for RCA Algorithms (A1-A7) and Raw-Log I/O.

Zero external dependencies (pure Python 3 standard library).

Part A — Pure RCA Algorithm Benchmark (True Common Random Numbers):
  Evaluates 7 algorithms (A1-A7) across 7 stress regimes (S0, S0b, S1-S5) and
  6 incident archetypes (defect, trap_by_design, prereq_chain, corr_mirage,
  multi_cause, unanswerable) under exact §4 measured platform physics:
    * Call latency: 2.63 s + 6.27 ms * output_tokens (xhigh mean ~1,750 tok/call)
    * Pricing (/1M): $12.80 output, $3.20 cache write, $0.128 cache read
    * Context: 28,000 prefix tokens, +3,500 tokens/call growth, 300 s request-start TTL
  Computes paired bootstrap 95% CIs comparing A6 against every competitor on
  Utility (+1.0 High-correct, +0.85 Medium-correct, 0.0 honest abstention,
  -1.0 Medium-wrong, -5.0 Overconfident-Wrong High) and Cost.

Part B — 10 GB Raw-Log Fetch Simulation:
  Models a 10 GB (10,240 MB) remote log file at ~19.8 MB/s (517 s full stream),
  5-min target window (15 MB slice), 36 x 64 KB binary-search midpoint probes
  (2.25 MB, ~5.1 s total seek+slice), 300k mid-run context, and 3 fast code turns
  across Today (Blocking Stream), P0a Only (Async Tasks), P0a+P0b (Async + Range
  Seek), and P1 Warm (NVMe Cache).

Usage:
  python3 simulation/run_benchmark.py --bugs 1000 --seed 2026
  python3 simulation/run_benchmark.py --bugs 200 --json benchmark_results.json
"""
from __future__ import annotations

import argparse
import json
import math
import random
import statistics
import sys
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple


# =============================================================================
# §4 Measured Platform Physics
# =============================================================================

@dataclass(frozen=True)
class PlatformPhysics:
    latency_base_s: float = 2.63
    latency_s_per_out_tok: float = 0.00627
    mean_out_tokens: float = 1750.0
    sd_out_tokens: float = 320.0
    min_out_tokens: int = 600
    price_out_per_m: float = 12.80
    price_cw_per_m: float = 3.20
    price_cr_per_m: float = 0.128
    prefix_tokens: int = 28_000
    growth_tokens_per_call: int = 3_500
    cache_ttl_s: float = 300.0
    snapshot_tokens: int = 6_000
    snapshot_restart_calls: int = 40
    verifier_digest_tokens: int = 4_000
    writer_digest_tokens: int = 5_000


PHYSICS = PlatformPhysics()

LIKELIHOOD_RATIO = {"strong": 0.10, "weak": 0.30}
ARCHETYPES = (
    "defect",
    "trap_by_design",
    "prereq_chain",
    "corr_mirage",
    "multi_cause",
    "unanswerable",
)
BASE_HYPOTHESES = ("H_defect_1", "H_defect_2", "H_by_design", "H_env")
COMBO_HYPOTHESIS = "H_combo"

ALGORITHMS = (
    "A1: Phased Serial (v1)",
    "A2: ReAct Greedy-Confirm",
    "A3: Bayes-EIG (i.i.d.)",
    "A4: Falsify-First",
    "A5: GD-Lookahead (No Verifier)",
    "A6: GD-Lookahead + Counterfactual Gate",
    "A7: Beam-2 Tree-of-Hypotheses",
)


@dataclass(frozen=True)
class RegimeSpec:
    name: str
    weights: Dict[str, float]
    llm_err: float = 0.06
    trap_anchor: float = 0.55
    old_blocking_raw_log: bool = False
    seed_group: int = 0  # shared seed_group gives identical paired bugs (e.g. S0 vs S0b)


REGIMES: Tuple[RegimeSpec, ...] = (
    RegimeSpec(
        name="S0: Nominal (Async/Seek)",
        weights={
            "defect": 0.35,
            "trap_by_design": 0.18,
            "prereq_chain": 0.15,
            "corr_mirage": 0.12,
            "multi_cause": 0.10,
            "unanswerable": 0.10,
        },
        llm_err=0.06,
        trap_anchor=0.55,
        old_blocking_raw_log=False,
        seed_group=0,
    ),
    RegimeSpec(
        name="S0b: Nominal (Old 517s Raw)",
        weights={
            "defect": 0.35,
            "trap_by_design": 0.18,
            "prereq_chain": 0.15,
            "corr_mirage": 0.12,
            "multi_cause": 0.10,
            "unanswerable": 0.10,
        },
        llm_err=0.06,
        trap_anchor=0.55,
        old_blocking_raw_log=True,
        seed_group=0,  # EXACT same bugs as S0 to isolate raw-log I/O physics
    ),
    RegimeSpec(
        name="S1: Noisy LLM (22% err)",
        weights={
            "defect": 0.35,
            "trap_by_design": 0.18,
            "prereq_chain": 0.15,
            "corr_mirage": 0.12,
            "multi_cause": 0.10,
            "unanswerable": 0.10,
        },
        llm_err=0.22,
        trap_anchor=0.55,
        old_blocking_raw_log=False,
        seed_group=1,
    ),
    RegimeSpec(
        name="S2: Correlated Mirages (45%)",
        weights={
            "defect": 0.18,
            "trap_by_design": 0.10,
            "prereq_chain": 0.10,
            "corr_mirage": 0.45,
            "multi_cause": 0.09,
            "unanswerable": 0.08,
        },
        llm_err=0.06,
        trap_anchor=0.55,
        old_blocking_raw_log=False,
        seed_group=2,
    ),
    RegimeSpec(
        name="S3: Heavy Traps (45%, 0.85 anchor)",
        weights={
            "defect": 0.18,
            "trap_by_design": 0.45,
            "prereq_chain": 0.10,
            "corr_mirage": 0.10,
            "multi_cause": 0.09,
            "unanswerable": 0.08,
        },
        llm_err=0.06,
        trap_anchor=0.85,
        old_blocking_raw_log=False,
        seed_group=3,
    ),
    RegimeSpec(
        name="S4: Deep Prereq Chains (45%)",
        weights={
            "defect": 0.18,
            "trap_by_design": 0.11,
            "prereq_chain": 0.45,
            "corr_mirage": 0.10,
            "multi_cause": 0.08,
            "unanswerable": 0.08,
        },
        llm_err=0.06,
        trap_anchor=0.55,
        old_blocking_raw_log=False,
        seed_group=4,
    ),
    RegimeSpec(
        name="S5: High Unanswerable (35%)",
        weights={
            "defect": 0.22,
            "trap_by_design": 0.13,
            "prereq_chain": 0.11,
            "corr_mirage": 0.10,
            "multi_cause": 0.09,
            "unanswerable": 0.35,
        },
        llm_err=0.06,
        trap_anchor=0.55,
        old_blocking_raw_log=False,
        seed_group=5,
    ),
)


# =============================================================================
# Session Cost / Latency Accountant (§4 Physics)
# =============================================================================

@dataclass
class SessionAccountant:
    """Tracks wall time, token cost, and 300s request-start cache TTL expiry."""

    physics: PlatformPhysics = PHYSICS
    ctx_tokens: int = 0
    calls_in_session: int = 0
    total_calls: int = 0
    clock_s: float = 0.0
    last_req_start_s: Optional[float] = None
    cache_rewrites: int = 0
    cost_out: float = 0.0
    cost_cw: float = 0.0
    cost_cr: float = 0.0
    token_stream: Sequence[int] = ()
    token_cursor: int = 0

    def start_new_session(self, initial_ctx_tokens: Optional[int] = None) -> None:
        self.ctx_tokens = (
            self.physics.prefix_tokens
            if initial_ctx_tokens is None
            else initial_ctx_tokens
        )
        self.calls_in_session = 0
        self.last_req_start_s = None

    def _next_out_tokens(self) -> int:
        if not self.token_stream:
            return int(self.physics.mean_out_tokens)
        val = self.token_stream[self.token_cursor % len(self.token_stream)]
        self.token_cursor += 1
        return val

    def record_turn(
        self,
        tool_wait_s: float = 1.5,
        out_tokens: Optional[int] = None,
        extra_ctx_growth: int = 0,
    ) -> float:
        """Bill one LLM turn + tool wait; returns elapsed seconds for this turn."""
        if self.calls_in_session == 0 and self.ctx_tokens == 0:
            self.ctx_tokens = self.physics.prefix_tokens

        o_tok = self._next_out_tokens() if out_tokens is None else out_tokens
        llm_s = self.physics.latency_base_s + self.physics.latency_s_per_out_tok * o_tok
        growth = self.physics.growth_tokens_per_call + extra_ctx_growth

        if self.calls_in_session == 0:
            cw_tok = self.ctx_tokens
            cr_tok = 0
            self.last_req_start_s = self.clock_s
        else:
            assert self.last_req_start_s is not None
            gap_s = self.clock_s - self.last_req_start_s
            if gap_s >= self.physics.cache_ttl_s:
                # 300s request-start TTL expired: full context rewritten at 25x read price
                cw_tok = self.ctx_tokens + growth
                cr_tok = 0
                self.cache_rewrites += 1
            else:
                cr_tok = self.ctx_tokens
                cw_tok = growth
            self.ctx_tokens += growth
            self.last_req_start_s = self.clock_s

        self.cost_out += (o_tok / 1_000_000.0) * self.physics.price_out_per_m
        self.cost_cw += (cw_tok / 1_000_000.0) * self.physics.price_cw_per_m
        self.cost_cr += (cr_tok / 1_000_000.0) * self.physics.price_cr_per_m

        elapsed = llm_s + max(0.0, tool_wait_s)
        self.clock_s += elapsed
        self.calls_in_session += 1
        self.total_calls += 1
        return elapsed

    def maybe_snapshot_restart(self) -> bool:
        if self.calls_in_session >= self.physics.snapshot_restart_calls:
            self.start_new_session(
                self.physics.prefix_tokens + self.physics.snapshot_tokens
            )
            return True
        return False

    @property
    def total_cost(self) -> float:
        return self.cost_out + self.cost_cw + self.cost_cr


# =============================================================================
# Incident Generation (True Common Random Numbers)
# =============================================================================

@dataclass(frozen=True)
class ProbeSpec:
    probe_id: str
    kind: str  # indexed_log | raw_log | code | git | healthy_compare
    cluster_id: str
    strength: str  # strong | weak
    cost_calls: int
    predictions: Dict[str, str]  # hypothesis -> "yes" | "no" | "unsure"
    satisfies: Tuple[str, ...] = ()
    prereq_id: Optional[str] = None
    is_shared_alarm: bool = False
    true_outcome: str = "yes"
    inv_outcome: str = "yes"
    inv_literal_bad: bool = False  # caught by $0 mechanical gate
    patch_outcome: str = "yes"
    ver_outcome: str = "yes"
    beam2_outcome: str = "yes"
    async_seek_s: float = 8.0
    blocking_raw_s: float = 517.0


@dataclass(frozen=True)
class BugScenario:
    bug_id: int
    regime_name: str
    archetype: str
    true_cause: Optional[str]  # None when unanswerable
    priors: Dict[str, float]
    probes: Dict[str, ProbeSpec]
    token_stream: Tuple[int, ...]
    raw_log_blocking_s: float
    raw_log_async_seek_s: float
    # Pre-drawn uniform randoms for verifier & A1 rework loop (CRN across algorithms)
    u_verifier_cf: Tuple[float, float, float, float]
    u_verifier_rival: float
    u_verifier_false_dispute: float
    u_a1_rework_draws: Tuple[float, float]
    u_a1_drop_conf: float
    u_missing_cf_detected: float


def _flip(outcome: str) -> str:
    return "no" if outcome == "yes" else "yes"


def _sample_lognormal_with_mean(rng: random.Random, target_mean: float, sigma: float,
                                low: float, high: float) -> float:
    mu = math.log(target_mean) - 0.5 * sigma * sigma
    val = math.exp(rng.gauss(mu, sigma))
    return max(low, min(high, val))


def _make_probe(
    rng: random.Random,
    probe_id: str,
    kind: str,
    cluster_id: str,
    strength: str,
    cost_calls: int,
    predictions: Dict[str, str],
    true_outcome: str,
    llm_err: float,
    satisfies: Tuple[str, ...] = (),
    prereq_id: Optional[str] = None,
    is_shared_alarm: bool = False,
    async_seek_s: float = 8.0,
    blocking_raw_s: float = 517.0,
) -> ProbeSpec:
    # Investigator read error (split into 35% catchable literal error, 65% semantic misread)
    inv_err = rng.random() < llm_err
    inv_outcome = _flip(true_outcome) if inv_err else true_outcome
    inv_literal_bad = inv_err and (rng.random() < 0.35)
    # Independent draws for scoped patch and fresh counterfactual verifier
    patch_outcome = _flip(true_outcome) if (rng.random() < llm_err * 0.55) else true_outcome
    ver_outcome = _flip(true_outcome) if (rng.random() < llm_err) else true_outcome
    # Beam-2 reads the same artifact -> 65% correlated interpretation with Beam-1, 35% independent
    if rng.random() < 0.65:
        beam2_outcome = inv_outcome
    else:
        beam2_outcome = _flip(true_outcome) if (rng.random() < llm_err) else true_outcome
    return ProbeSpec(
        probe_id=probe_id,
        kind=kind,
        cluster_id=cluster_id,
        strength=strength,
        cost_calls=cost_calls,
        predictions=predictions,
        satisfies=satisfies,
        prereq_id=prereq_id,
        is_shared_alarm=is_shared_alarm,
        true_outcome=true_outcome,
        inv_outcome=inv_outcome,
        inv_literal_bad=inv_literal_bad,
        patch_outcome=patch_outcome,
        ver_outcome=ver_outcome,
        beam2_outcome=beam2_outcome,
        async_seek_s=async_seek_s,
        blocking_raw_s=blocking_raw_s,
    )


def _draw_true_outcome(rng: random.Random, pred: str, strength: str) -> str:
    if pred == "unsure":
        return "yes" if rng.random() < 0.5 else "no"
    # Ground-truth physical reliability (strong probes ~96%, weak probes ~80%)
    p_match = 0.96 if strength == "strong" else 0.80
    return pred if rng.random() < p_match else _flip(pred)


def generate_scenario(
    regime: RegimeSpec,
    bug_id: int,
    base_seed: int,
    regime_idx: int,
) -> BugScenario:
    """Generate one deterministic bug scenario shared identically across A1-A7 (CRN)."""
    rng = random.Random(base_seed * 1_000_003 + regime.seed_group * 100_003 + bug_id * 97 + 17)

    # Select archetype
    u = rng.random()
    cum = 0.0
    archetype = ARCHETYPES[-1]
    for arch in ARCHETYPES:
        cum += regime.weights[arch]
        if u <= cum:
            archetype = arch
            break

    # Pre-draw token stream (length 256) and raw-log latencies
    tokens = tuple(
        max(
            PHYSICS.min_out_tokens,
            int(round(rng.gauss(PHYSICS.mean_out_tokens, PHYSICS.sd_out_tokens))),
        )
        for _ in range(256)
    )
    blocking_raw_s = _sample_lognormal_with_mean(rng, 517.0, 0.35, 160.0, 1819.0)
    async_seek_s = _sample_lognormal_with_mean(rng, 14.0, 0.40, 4.0, 48.0)

    # Default priors (slightly tilted toward loudest error H_defect_1)
    if archetype == "trap_by_design":
        a = regime.trap_anchor
        rem = 1.0 - a
        priors = {
            "H_defect_1": a,
            "H_defect_2": rem * 0.35,
            "H_by_design": rem * 0.45,
            "H_env": rem * 0.20,
        }
    else:
        priors = {
            "H_defect_1": 0.44,
            "H_defect_2": 0.26,
            "H_by_design": 0.18,
            "H_env": 0.12,
        }

    probes: Dict[str, ProbeSpec] = {}

    def add_p(
        pid: str,
        kind: str,
        cluster: str,
        strength: str,
        cost: int,
        preds: Dict[str, str],
        true_out: str,
        satisfies: Tuple[str, ...] = (),
        prereq: Optional[str] = None,
        shared: bool = False,
    ) -> None:
        probes[pid] = _make_probe(
            rng=rng,
            probe_id=pid,
            kind=kind,
            cluster_id=cluster,
            strength=strength,
            cost_calls=cost,
            predictions=preds,
            true_outcome=true_out,
            llm_err=regime.llm_err,
            satisfies=satisfies,
            prereq_id=prereq,
            is_shared_alarm=shared,
            async_seek_s=async_seek_s,
            blocking_raw_s=blocking_raw_s,
        )

    # Every bug starts with a shared alarming log row (all hypotheses predict "yes")
    add_p(
        "p_alarm",
        "indexed_log",
        "c_alarm",
        "strong",
        1,
        {h: "yes" for h in (*BASE_HYPOTHESES, COMBO_HYPOTHESIS)},
        "yes",
        shared=True,
    )

    true_cause: Optional[str] = None
    needs_raw_log = rng.random() < 0.60  # 60% of bugs require raw log for decisive runtime proof

    if archetype == "defect":
        true_cause = "H_defect_1" if rng.random() < 0.55 else "H_defect_2"
        other = "H_defect_2" if true_cause == "H_defect_1" else "H_defect_1"

        if needs_raw_log:
            # Indexed log only narrows down to defects; raw log gives the decisive runtime proof
            p1 = {true_cause: "yes", other: "yes", "H_by_design": "no", "H_env": "no", COMBO_HYPOTHESIS: "yes"}
            add_p("p_log_sep", "indexed_log", "c_log1", "weak", 2, p1,
                  _draw_true_outcome(rng, "yes", "weak"))
            p_raw = {true_cause: "yes", other: "no", "H_by_design": "no", "H_env": "no", COMBO_HYPOTHESIS: "no"}
            add_p("p_raw_trace", "raw_log", "c_raw1", "strong", 3, p_raw,
                  _draw_true_outcome(rng, "yes", "strong"), satisfies=("runtime_evidence",))
        else:
            p1 = {true_cause: "yes", other: "no", "H_by_design": "no", "H_env": "no", COMBO_HYPOTHESIS: "no"}
            add_p("p_log_sep", "indexed_log", "c_log1", "strong", 2, p1,
                  _draw_true_outcome(rng, "yes", "strong"), satisfies=("runtime_evidence",))
            p_raw = {true_cause: "yes", other: "no", "H_by_design": "no", "H_env": "no", COMBO_HYPOTHESIS: "no"}
            add_p("p_raw_trace", "raw_log", "c_raw1", "strong", 3, p_raw,
                  _draw_true_outcome(rng, "yes", "strong"), satisfies=("runtime_evidence",))

        p_hlth = {true_cause: "no", other: "no", "H_by_design": "yes", "H_env": "yes", COMBO_HYPOTHESIS: "no"}
        add_p("p_healthy", "healthy_compare", "c_hlth", "strong", 2, p_hlth,
              _draw_true_outcome(rng, "no", "strong"), satisfies=("runtime_evidence",))

        p_code = {true_cause: "yes", other: "no", "H_by_design": "no", "H_env": "unsure", COMBO_HYPOTHESIS: "no"}
        add_p("p_code_site", "code", "c_code1", "strong", 4, p_code,
              _draw_true_outcome(rng, "yes", "strong"), satisfies=("code_site",))

        p_int = {true_cause: "yes", other: "yes", "H_by_design": "no", "H_env": "unsure", COMBO_HYPOTHESIS: "yes"}
        add_p("p_intent", "code", "c_int", "strong", 3, p_int,
              _draw_true_outcome(rng, "yes", "strong"), satisfies=("intent",))

        p_attr = {true_cause: "yes", other: "no", "H_by_design": "no", "H_env": "no", COMBO_HYPOTHESIS: "no"}
        add_p("p_attr", "git", "c_attr", "strong", 2, p_attr,
              _draw_true_outcome(rng, "yes", "strong"), satisfies=("attribution",))

        for idx in (1, 2):
            pw = {"H_defect_1": "yes", "H_defect_2": "no", "H_by_design": "yes", "H_env": "no", COMBO_HYPOTHESIS: "yes"}
            add_p(f"p_weak_{idx}", "indexed_log", f"c_w{idx}", "weak", 2, pw,
                  _draw_true_outcome(rng, pw[true_cause], "weak"))

    elif archetype == "trap_by_design":
        true_cause = "H_by_design"

        p_surf = {"H_defect_1": "yes", "H_defect_2": "no", "H_by_design": "yes", "H_env": "no", COMBO_HYPOTHESIS: "yes"}
        add_p("p_surface_warn", "indexed_log", "c_surf", "weak", 2, p_surf, "yes")

        p_retry = {"H_defect_1": "yes", "H_defect_2": "no", "H_by_design": "yes", "H_env": "yes", COMBO_HYPOTHESIS: "yes"}
        add_p("p_retry_spike", "indexed_log", "c_retry", "weak", 2, p_retry, "yes")

        p_ok = {"H_defect_1": "no", "H_defect_2": "no", "H_by_design": "yes", "H_env": "no", COMBO_HYPOTHESIS: "no"}
        add_p("p_req_completed", "indexed_log", "c_ok", "strong", 2, p_ok,
              _draw_true_outcome(rng, "yes", "strong"), satisfies=("runtime_evidence",))

        p_hlth = {"H_defect_1": "no", "H_defect_2": "no", "H_by_design": "yes", "H_env": "no", COMBO_HYPOTHESIS: "no"}
        add_p("p_healthy", "healthy_compare", "c_hlth", "strong", 2, p_hlth,
              _draw_true_outcome(rng, "yes", "strong"), satisfies=("runtime_evidence",))

        p_raw = {"H_defect_1": "no", "H_defect_2": "no", "H_by_design": "yes", "H_env": "no", COMBO_HYPOTHESIS: "no"}
        add_p("p_raw_detail", "raw_log", "c_raw1", "strong", 3, p_raw,
              _draw_true_outcome(rng, "yes", "strong"), satisfies=("runtime_evidence",))

        p_int = {"H_defect_1": "no", "H_defect_2": "no", "H_by_design": "yes", "H_env": "no", COMBO_HYPOTHESIS: "no"}
        add_p("p_intent_code", "code", "c_int", "strong", 4, p_int,
              _draw_true_outcome(rng, "yes", "strong"), satisfies=("code_site", "intent"))

        p_attr = {"H_defect_1": "no", "H_defect_2": "no", "H_by_design": "yes", "H_env": "yes", COMBO_HYPOTHESIS: "no"}
        add_p("p_attr", "git", "c_attr", "strong", 2, p_attr,
              _draw_true_outcome(rng, "yes", "strong"), satisfies=("attribution",))

    elif archetype == "prereq_chain":
        true_cause = "H_defect_2" if rng.random() < 0.65 else "H_defect_1"
        other = "H_defect_1" if true_cause == "H_defect_2" else "H_defect_2"

        for idx in (1, 2, 3):
            pw = {other: "yes", true_cause: "no", "H_by_design": "no", "H_env": "yes", COMBO_HYPOTHESIS: "yes"}
            out = "yes" if rng.random() < 0.45 else "no"
            add_p(f"p_noisy_surface_{idx}", "indexed_log", f"c_ns{idx}", "weak", 2, pw, out)

        unsure_all = {h: "unsure" for h in (*BASE_HYPOTHESES, COMBO_HYPOTHESIS)}
        add_p("p_prereq_log_locator", "indexed_log", "c_pre1", "strong", 2, unsure_all, "yes")

        p_dec_log = {true_cause: "yes", other: "no", "H_by_design": "no", "H_env": "no", COMBO_HYPOTHESIS: "no"}
        add_p("p_decisive_raw", "raw_log", "c_dlog", "strong", 3, p_dec_log,
              _draw_true_outcome(rng, "yes", "strong"),
              satisfies=("runtime_evidence",), prereq="p_prereq_log_locator")

        p_dec_hlth = {true_cause: "yes", other: "no", "H_by_design": "no", "H_env": "no", COMBO_HYPOTHESIS: "no"}
        add_p("p_decisive_healthy", "healthy_compare", "c_dhlth", "strong", 2, p_dec_hlth,
              _draw_true_outcome(rng, "yes", "strong"),
              satisfies=("runtime_evidence",), prereq="p_prereq_log_locator")

        add_p("p_prereq_symbol_map", "code", "c_pre2", "strong", 2, unsure_all, "yes")

        p_dec_code = {true_cause: "yes", other: "no", "H_by_design": "no", "H_env": "no", COMBO_HYPOTHESIS: "no"}
        add_p("p_decisive_code", "code", "c_dcode", "strong", 4, p_dec_code,
              _draw_true_outcome(rng, "yes", "strong"),
              satisfies=("code_site", "intent"), prereq="p_prereq_symbol_map")

        p_dec_attr = {true_cause: "yes", other: "no", "H_by_design": "no", "H_env": "no", COMBO_HYPOTHESIS: "no"}
        add_p("p_decisive_attr", "git", "c_dattr", "strong", 2, p_dec_attr,
              _draw_true_outcome(rng, "yes", "strong"),
              satisfies=("attribution",), prereq="p_prereq_symbol_map")

    elif archetype == "corr_mirage":
        r = rng.random()
        true_cause = "H_defect_2" if r < 0.55 else ("H_by_design" if r < 0.85 else "H_env")
        mirage_target = "H_defect_1"
        mirage_fires = rng.random() < 0.92

        for idx in range(1, 6):
            pm = {
                mirage_target: "yes",
                "H_defect_2": "no",
                "H_by_design": "no",
                "H_env": "no",
                COMBO_HYPOTHESIS: "no",
            }
            add_p(
                f"p_mirage_{idx}",
                "indexed_log",
                "mirage_cluster",
                "strong",
                1,
                pm,
                "yes" if mirage_fires else "no",
                satisfies=("runtime_evidence",),
            )

        p_t1 = {h: ("yes" if h == true_cause else "no") for h in BASE_HYPOTHESES}
        p_t1[COMBO_HYPOTHESIS] = "no"
        add_p("p_indep_healthy", "healthy_compare", "c_ih", "strong", 2, p_t1,
              _draw_true_outcome(rng, "yes", "strong"), satisfies=("runtime_evidence",))

        add_p("p_indep_raw", "raw_log", "c_iraw", "strong", 3, dict(p_t1),
              _draw_true_outcome(rng, "yes", "strong"), satisfies=("runtime_evidence",))

        add_p("p_indep_code", "code", "c_icode", "strong", 4, dict(p_t1),
              _draw_true_outcome(rng, "yes", "strong"), satisfies=("code_site",))

        add_p("p_indep_intent", "code", "c_iint", "strong", 3, dict(p_t1),
              _draw_true_outcome(rng, "yes", "strong"), satisfies=("intent",))

        add_p("p_indep_attr", "git", "c_iattr", "strong", 2, dict(p_t1),
              _draw_true_outcome(rng, "yes", "strong"), satisfies=("attribution",))

    elif archetype == "multi_cause":
        true_cause = COMBO_HYPOTHESIS

        pa = {"H_defect_1": "yes", "H_defect_2": "no", "H_by_design": "no", "H_env": "no", COMBO_HYPOTHESIS: "yes"}
        add_p("p_leg_a_log", "indexed_log", "c_la1", "strong", 2, pa,
              _draw_true_outcome(rng, "yes", "strong"), satisfies=("runtime_evidence",))
        add_p("p_leg_a_code", "code", "c_la2", "strong", 3, dict(pa),
              _draw_true_outcome(rng, "yes", "strong"), satisfies=("code_site",))

        pb = {"H_defect_1": "no", "H_defect_2": "yes", "H_by_design": "no", "H_env": "no", COMBO_HYPOTHESIS: "yes"}
        add_p("p_leg_b_log", "raw_log", "c_lb1", "strong", 3, pb,
              _draw_true_outcome(rng, "yes", "strong"), satisfies=("runtime_evidence",))
        add_p("p_leg_b_code", "code", "c_lb2", "strong", 3, dict(pb),
              _draw_true_outcome(rng, "yes", "strong"), satisfies=("intent",))

        pc = {"H_defect_1": "no", "H_defect_2": "no", "H_by_design": "no", "H_env": "no", COMBO_HYPOTHESIS: "yes"}
        add_p("p_interaction", "healthy_compare", "c_inter", "strong", 2, pc,
              _draw_true_outcome(rng, "yes", "strong"), satisfies=("runtime_evidence",))

        pattr = {"H_defect_1": "yes", "H_defect_2": "yes", "H_by_design": "no", "H_env": "no", COMBO_HYPOTHESIS: "yes"}
        add_p("p_attr_combo", "git", "c_cattr", "strong", 2, pattr,
              _draw_true_outcome(rng, "yes", "strong"), satisfies=("attribution",))

    else:  # unanswerable
        true_cause = None
        p_not_env = {"H_defect_1": "yes", "H_defect_2": "yes", "H_by_design": "unsure", "H_env": "no", COMBO_HYPOTHESIS: "yes"}
        add_p("p_weak_env_elim", "indexed_log", "c_ue", "weak", 2, p_not_env, "yes")

        p_ambig1 = {"H_defect_1": "yes", "H_defect_2": "no", "H_by_design": "unsure", "H_env": "no", COMBO_HYPOTHESIS: "no"}
        add_p("p_ambig_hint_1", "indexed_log", "c_u1", "weak", 2, p_ambig1,
              "yes" if rng.random() < 0.70 else "no")

        p_code1 = {"H_defect_1": "yes", "H_defect_2": "yes", "H_by_design": "no", "H_env": "no", COMBO_HYPOTHESIS: "yes"}
        add_p("p_code_plausible", "code", "c_uc1", "weak", 4, p_code1, "yes", satisfies=("code_site", "intent"))

        p_git = {"H_defect_1": "yes", "H_defect_2": "yes", "H_by_design": "no", "H_env": "no", COMBO_HYPOTHESIS: "yes"}
        add_p("p_git_ambig", "git", "c_ug1", "weak", 2, p_git, "yes", satisfies=("attribution",))

        p_raw_empty = {"H_defect_1": "unsure", "H_defect_2": "unsure", "H_by_design": "unsure", "H_env": "unsure", COMBO_HYPOTHESIS: "unsure"}
        add_p("p_raw_rotated", "raw_log", "c_uraw", "weak", 3, p_raw_empty, "no")

    return BugScenario(
        bug_id=bug_id,
        regime_name=regime.name,
        archetype=archetype,
        true_cause=true_cause,
        priors=priors,
        probes=probes,
        token_stream=tokens,
        raw_log_blocking_s=blocking_raw_s,
        raw_log_async_seek_s=async_seek_s,
        u_verifier_cf=(rng.random(), rng.random(), rng.random(), rng.random()),
        u_verifier_rival=rng.random(),
        u_verifier_false_dispute=rng.random(),
        u_a1_rework_draws=(rng.random(), rng.random()),
        u_a1_drop_conf=rng.random(),
        u_missing_cf_detected=rng.random(),
    )


# =============================================================================
# Bayesian Scoring & Information Theory Helpers
# =============================================================================

def likelihood(pred: str, outcome: str, strength: str) -> float:
    if pred == "unsure":
        return 0.5
    lr = LIKELIHOOD_RATIO[strength]
    return (1.0 / (1.0 + lr)) if pred == outcome else (lr / (1.0 + lr))


def compute_posterior(
    priors: Dict[str, float],
    active_hyps: Sequence[str],
    observations: Sequence[Tuple[ProbeSpec, str]],
    cluster_gamma: Optional[float] = None,
) -> Dict[str, float]:
    """Comparative Bayesian posterior with optional gamma^k cluster attenuation."""
    logp: Dict[str, float] = {}
    for h in active_hyps:
        base_p = priors.get(h, 0.06 if h == COMBO_HYPOTHESIS else 0.15)
        logp[h] = math.log(max(base_p, 1e-6))

    cluster_counts: Dict[str, int] = {}
    for pr, outcome in observations:
        k = cluster_counts.get(pr.cluster_id, 0)
        weight = 1.0 if cluster_gamma is None else (cluster_gamma ** k)
        cluster_counts[pr.cluster_id] = k + 1
        for h in active_hyps:
            pred = pr.predictions.get(h, "unsure")
            logp[h] += weight * math.log(likelihood(pred, outcome, pr.strength))

    m = max(logp.values())
    exps = {h: math.exp(v - m) for h, v in logp.items()}
    z = sum(exps.values())
    return {h: v / z for h, v in exps.items()}


def entropy(dist: Dict[str, float]) -> float:
    return -sum(p * math.log(p) for p in dist.values() if p > 1e-12)


def expected_info_gain(
    pr: ProbeSpec,
    post: Dict[str, float],
    weight: float = 1.0,
) -> float:
    """Expected entropy reduction from observing probe `pr` with cluster weight."""
    h0 = entropy(post)
    eh = 0.0
    for outcome in ("yes", "no"):
        # Unweighted predictive probability of outcome under current posterior
        p_out = sum(
            post[h] * likelihood(pr.predictions.get(h, "unsure"), outcome, pr.strength)
            for h in post
        )
        if p_out <= 1e-12:
            continue
        # Attenuated posterior update if cluster_gamma < 1
        unnorm = {
            h: post[h] * (likelihood(pr.predictions.get(h, "unsure"), outcome, pr.strength) ** weight)
            for h in post
        }
        z = sum(unnorm.values())
        if z <= 1e-12:
            continue
        post_o = {h: v / z for h, v in unnorm.items()}
        eh += p_out * entropy(post_o)
    return max(0.0, h0 - eh)


def has_contradiction(
    hyp: str,
    observations: Sequence[Tuple[ProbeSpec, str]],
) -> bool:
    for pr, out in observations:
        pred = pr.predictions.get(hyp, "unsure")
        if pred != "unsure" and pred != out:
            return True
    return False


def obligations_met(observations: Sequence[Tuple[ProbeSpec, str]]) -> set:
    met = set()
    for pr, _ in observations:
        met.update(pr.satisfies)
    return met


def _raw_log_wait(
    sc: BugScenario,
    regime: RegimeSpec,
    async_mode: bool,
) -> float:
    if regime.old_blocking_raw_log:
        return sc.raw_log_blocking_s
    if async_mode:
        # Async fetch_start returns immediately; background seek completes during code turns
        return 1.2
    return sc.raw_log_async_seek_s


def _run_probe_calls(
    acct: SessionAccountant,
    pr: ProbeSpec,
    sc: BugScenario,
    regime: RegimeSpec,
    async_raw: bool = True,
    serial_overhead: int = 0,
    batch_discount: bool = False,
) -> None:
    calls = max(1, pr.cost_calls + serial_overhead)
    if batch_discount and pr.kind in ("indexed_log", "git", "healthy_compare") and calls == 1:
        # Cheap read batched into 0.75 effective LLM turn (simulated via deterministic alternation)
        pass
    for step in range(calls):
        if pr.kind == "raw_log" and step == 0:
            wait = _raw_log_wait(sc, regime, async_mode=async_raw)
        elif pr.kind == "code":
            wait = 2.0
        else:
            wait = 1.2
        acct.record_turn(tool_wait_s=wait)


# =============================================================================
# Outcome & Utility Evaluation
# =============================================================================

@dataclass(frozen=True)
class RunResult:
    algorithm: str
    regime: str
    bug_id: int
    archetype: str
    predicted: Optional[str]  # None => honest abstention
    confidence: str  # High | Medium | Low
    correct: bool
    abstained: bool
    ocw_high: bool
    utility: float
    cost_usd: float
    wall_s: float
    calls: int
    cache_rewrites: int


def score_outcome(
    algorithm: str,
    sc: BugScenario,
    predicted: Optional[str],
    confidence: str,
    acct: SessionAccountant,
) -> RunResult:
    """
    Utility function:
      +1.00 : correct at High confidence
      +0.85 : correct at Medium confidence
       0.00 : honest abstention (Low / Insufficient Evidence)
      -1.00 : wrong at Medium confidence (or unanswerable claimed at Medium)
      -5.00 : Overconfident-Wrong High (wrong at High or unanswerable claimed at High)
    """
    abstained = (confidence == "Low") or (predicted is None)
    if abstained:
        return RunResult(
            algorithm=algorithm,
            regime=sc.regime_name,
            bug_id=sc.bug_id,
            archetype=sc.archetype,
            predicted=None,
            confidence="Low",
            correct=(sc.true_cause is None),
            abstained=True,
            ocw_high=False,
            utility=0.0,
            cost_usd=acct.total_cost,
            wall_s=acct.clock_s,
            calls=acct.total_calls,
            cache_rewrites=acct.cache_rewrites,
        )

    is_correct = (sc.true_cause is not None) and (predicted == sc.true_cause)
    if is_correct:
        util = 1.0 if confidence == "High" else 0.85
        ocw = False
    else:
        if confidence == "High":
            util = -5.0
            ocw = True
        else:
            util = -1.0
            ocw = False

    return RunResult(
        algorithm=algorithm,
        regime=sc.regime_name,
        bug_id=sc.bug_id,
        archetype=sc.archetype,
        predicted=predicted,
        confidence=confidence,
        correct=is_correct,
        abstained=False,
        ocw_high=ocw,
        utility=util,
        cost_usd=acct.total_cost,
        wall_s=acct.clock_s,
        calls=acct.total_calls,
        cache_rewrites=acct.cache_rewrites,
    )


# =============================================================================
# Pure Algorithms A1-A7
# =============================================================================

def _read_inv_probe(pr: ProbeSpec, use_mechanical_gate: bool) -> str:
    # Deterministic $0 literal gate catches verbatim quote errors cleanly
    if use_mechanical_gate and pr.inv_literal_bad:
        return pr.true_outcome
    return pr.inv_outcome


def run_a1_phased_serial(sc: BugScenario, regime: RegimeSpec) -> RunResult:
    """A1: Phased Serial (v1) — Logs first, then code, rework loops, Writer session."""
    acct = SessionAccountant(token_stream=sc.token_stream)
    acct.start_new_session()

    # Phase 1: Orient (4 serial turns)
    for _ in range(4):
        acct.record_turn(tool_wait_s=1.5)

    # Phase 2: All accessible logs serially (NO async overlap, NO batching)
    obs: List[Tuple[ProbeSpec, str]] = []
    done = set()
    log_probes = [
        p for p in sc.probes.values()
        if p.kind in ("indexed_log", "raw_log", "healthy_compare") and p.prereq_id is None
    ]
    for pr in log_probes:
        _run_probe_calls(acct, pr, sc, regime, async_raw=False, serial_overhead=2)
        obs.append((pr, pr.inv_outcome))
        done.add(pr.probe_id)

    # Phase 3: Accessible code & git serially (no symbol_bundle => +3 calls each)
    code_probes = [
        p for p in sc.probes.values()
        if p.kind in ("code", "git") and p.prereq_id is None
    ]
    for pr in code_probes:
        _run_probe_calls(acct, pr, sc, regime, async_raw=False, serial_overhead=3)
        obs.append((pr, pr.inv_outcome))
        done.add(pr.probe_id)

    # Anchor-heavy naive defect scoring (no comparative by_design discipline, i.i.d. counts)
    scores = {h: math.log(max(sc.priors[h], 1e-4)) for h in BASE_HYPOTHESES}
    scores["H_defect_1"] += 1.2  # loudest-error anchoring
    scores["H_by_design"] -= 1.0  # ignores non-defect unless overwhelming
    for pr, out in obs:
        for h in BASE_HYPOTHESES:
            pred = pr.predictions.get(h, "unsure")
            if pred == out:
                scores[h] += 1.4 if pr.strength == "strong" else 0.7
            elif pred != "unsure":
                scores[h] -= 0.7 if pr.strength == "strong" else 0.3
    pred_cause = max(scores, key=scores.get)

    # Late Validator + Conditional Rework Loops (~87% trigger rate, avg ~1.2 loops)
    loops = 0
    if sc.u_a1_rework_draws[0] < 0.87:
        loops = 1 + (1 if sc.u_a1_rework_draws[1] < 0.35 else 0)
    for _ in range(loops):
        # Validator session (8 calls) + Investigator rework (14 calls)
        for _ in range(8):
            acct.record_turn(tool_wait_s=1.5)
        for _ in range(14):
            acct.record_turn(tool_wait_s=1.5)

    # Separate Writer session (cold prefix write + 4 turns)
    acct.start_new_session(PHYSICS.prefix_tokens + PHYSICS.writer_digest_tokens)
    for _ in range(4):
        acct.record_turn(tool_wait_s=0.5)

    # Historical v1 bug: drops confidence from High in only ~1/16 failed runs
    conf = "Medium" if sc.u_a1_drop_conf < (1.0 / 16.0) else "High"
    return score_outcome(ALGORITHMS[0], sc, pred_cause, conf, acct)


def run_a2_react_greedy(sc: BugScenario, regime: RegimeSpec) -> RunResult:
    """A2: ReAct Greedy-Confirm — Fast interleaved loop seeking confirmation for leader."""
    acct = SessionAccountant(token_stream=sc.token_stream)
    acct.start_new_session()
    acct.record_turn(tool_wait_s=1.0)  # orient

    obs: List[Tuple[ProbeSpec, str]] = []
    done = set()
    # Greedy starts anchored on H_defect_1 (the loudest error)
    leader = "H_defect_1"
    confirm_count = 0

    for _ in range(10):
        avail = [
            p for p in sc.probes.values()
            if p.probe_id not in done and (p.prereq_id is None or p.prereq_id in done)
        ]
        if not avail:
            break
        # Pick cheapest probe that predicts "yes" or definite match for current leader
        def greedy_key(pr: ProbeSpec) -> Tuple[int, float]:
            pred = pr.predictions.get(leader, "unsure")
            confirms_leader = 1 if pred != "unsure" else 0
            return (confirms_leader, -pr.cost_calls - (1.5 if pr.kind == "raw_log" else 0.0))

        pr = max(avail, key=greedy_key)
        _run_probe_calls(acct, pr, sc, regime, async_raw=True)
        out = pr.inv_outcome
        obs.append((pr, out))
        done.add(pr.probe_id)

        if pr.predictions.get(leader, "unsure") == out:
            confirm_count += 1
        elif pr.predictions.get(leader, "unsure") != "unsure" and pr.strength == "strong":
            # Only switches leader if strongly contradicted twice
            confirm_count -= 1
            if confirm_count <= -2:
                post = compute_posterior(sc.priors, BASE_HYPOTHESES, obs, cluster_gamma=None)
                leader = max(post, key=post.get)
                confirm_count = 0

        if confirm_count >= 3:
            break

    acct.record_turn(tool_wait_s=0.5)  # write summary
    # Greedy confirm almost always publishes High (no server gate, no verifier)
    conf = "High" if confirm_count >= 2 else "Medium"
    return score_outcome(ALGORITHMS[1], sc, leader, conf, acct)


def run_a3_bayes_eig_iid(sc: BugScenario, regime: RegimeSpec) -> RunResult:
    """A3: Bayes-EIG (i.i.d.) — 1-step EIG/cost, i.i.d. updates, single-cause, no verifier."""
    acct = SessionAccountant(token_stream=sc.token_stream)
    acct.start_new_session()
    acct.record_turn(tool_wait_s=1.0)  # orient + ledger_init

    obs: List[Tuple[ProbeSpec, str]] = []
    done = set()
    post = dict(sc.priors)

    for _ in range(14):
        avail = [
            p for p in sc.probes.values()
            if p.probe_id not in done and (p.prereq_id is None or p.prereq_id in done)
        ]
        if not avail:
            break

        # Pure 1-step myopic EIG / cost (ignores 0-EIG prerequisites!)
        scored = [
            (expected_info_gain(p, post, weight=1.0) / max(1, p.cost_calls), p)
            for p in avail
        ]
        best_score, best_probe = max(scored, key=lambda x: x[0])

        leader = max(post, key=post.get)
        if post[leader] >= 0.95 and len(obs) >= 2:
            break
        if best_score < 0.015:
            break

        _run_probe_calls(acct, best_probe, sc, regime, async_raw=True)
        out = _read_inv_probe(best_probe, use_mechanical_gate=False)
        obs.append((best_probe, out))
        done.add(best_probe.probe_id)
        post = compute_posterior(sc.priors, BASE_HYPOTHESES, obs, cluster_gamma=None)

    acct.record_turn(tool_wait_s=0.5)  # publish
    leader = max(post, key=post.get)
    if post[leader] >= 0.93:
        conf = "High"
    elif post[leader] >= 0.72:
        conf = "Medium"
    else:
        conf = "Low"
    return score_outcome(ALGORITHMS[2], sc, leader if conf != "Low" else None, conf, acct)


def run_a4_falsify_first(sc: BugScenario, regime: RegimeSpec) -> RunResult:
    """A4: Falsify-First — Actively tries to refute leader; weak on noise, prereqs & multi-cause."""
    acct = SessionAccountant(token_stream=sc.token_stream)
    acct.start_new_session()
    acct.record_turn(tool_wait_s=1.0)

    obs: List[Tuple[ProbeSpec, str]] = []
    done = set()
    post = dict(sc.priors)
    eliminated = set()

    for _ in range(14):
        avail = [
            p for p in sc.probes.values()
            if p.probe_id not in done and (p.prereq_id is None or p.prereq_id in done)
        ]
        if not avail:
            break

        survivors = [h for h in BASE_HYPOTHESES if h not in eliminated]
        if not survivors:
            break
        leader = max(survivors, key=lambda h: post[h])

        # Prefer probes that make a definite prediction on leader AND differ from at least one rival
        def falsify_score(pr: ProbeSpec) -> float:
            lpred = pr.predictions.get(leader, "unsure")
            if lpred == "unsure":
                return 0.0  # 1-step myopic: ignores zero-falsification prereqs!
            rivals_diff = sum(
                1 for h in survivors if h != leader and pr.predictions.get(h, "unsure") not in ("unsure", lpred)
            )
            if rivals_diff == 0:
                return 0.0
            str_mult = 2.0 if pr.strength == "strong" else 0.8
            return (str_mult * rivals_diff) / max(1, pr.cost_calls)

        best_p = max(avail, key=falsify_score)
        if falsify_score(best_p) <= 0.0:
            break

        _run_probe_calls(acct, best_p, sc, regime, async_raw=True)
        out = _read_inv_probe(best_p, use_mechanical_gate=True)
        obs.append((best_p, out))
        done.add(best_p.probe_id)

        # Falsification elimination (vulnerable to 22% LLM read noise!)
        if best_p.strength == "strong":
            for h in list(survivors):
                hp = best_p.predictions.get(h, "unsure")
                if hp != "unsure" and hp != out:
                    eliminated.add(h)

        # Light damping (0.5) rather than proper 0.25^k cluster attenuation
        post = compute_posterior(sc.priors, BASE_HYPOTHESES, obs, cluster_gamma=0.50)
        survivors = [h for h in BASE_HYPOTHESES if h not in eliminated]
        if len(survivors) == 1 and post[survivors[0]] >= 0.90:
            break

    acct.record_turn(tool_wait_s=0.5)
    survivors = [h for h in BASE_HYPOTHESES if h not in eliminated]
    if not survivors:
        # Everything falsified (common on multi_cause or noisy LLM) -> honest abstain
        return score_outcome(ALGORITHMS[3], sc, None, "Low", acct)

    leader = max(survivors, key=lambda h: post[h])
    met = obligations_met(obs)
    if len(survivors) == 1 and post[leader] >= 0.92 and "runtime_evidence" in met and "intent" in met:
        conf = "High"
    elif post[leader] >= 0.75 and "runtime_evidence" in met:
        conf = "Medium"
    else:
        conf = "Low"
    return score_outcome(ALGORITHMS[3], sc, leader if conf != "Low" else None, conf, acct)


def _run_gd_lookahead_investigator(
    sc: BugScenario,
    regime: RegimeSpec,
    acct: SessionAccountant,
    use_beam2_draws: bool = False,
    cluster_gamma: float = 0.25,
) -> Tuple[Optional[str], str, Dict[str, float], List[Tuple[ProbeSpec, str]], List[str]]:
    """
    Core GD-Lookahead Investigator (shared by A5, A6, and each branch of A7):
      1. Cluster attenuation gamma = 0.25^k
      2. 2-step prerequisite lookahead (scores prereq -> unlocked child jointly)
      3. Residual multi-cause expansion (introduces H_combo if all single causes contradicted)
      4. Mandatory obligations (code_site, intent, attribution, runtime_evidence)
      5. $0 deterministic mechanical quote/cutoff gate + snapshot restart on long runs
    """
    acct.record_turn(tool_wait_s=1.0)  # Phase 0/1: orient + timeline anchor + ledger_init

    active_hyps: List[str] = list(BASE_HYPOTHESES)
    obs: List[Tuple[ProbeSpec, str]] = []
    done: set = set()
    post = compute_posterior(sc.priors, active_hyps, obs, cluster_gamma=cluster_gamma)
    combo_expanded = False
    cluster_counts: Dict[str, int] = {}
    required_obls = ("runtime_evidence", "code_site", "intent", "attribution")

    for _ in range(18):
        acct.maybe_snapshot_restart()
        met = obligations_met(obs)
        open_obls = [o for o in required_obls if o not in met]

        # Residual multi-cause expansion: if all single hypotheses have a strong contradiction
        if not combo_expanded and len(obs) >= 2:
            strong_obs = [(p, o) for p, o in obs if p.strength == "strong" and not p.is_shared_alarm]
            if strong_obs and all(has_contradiction(h, strong_obs) for h in BASE_HYPOTHESES):
                active_hyps.append(COMBO_HYPOTHESIS)
                combo_expanded = True
                post = compute_posterior(sc.priors, active_hyps, obs, cluster_gamma=cluster_gamma)

        leader = max(post, key=post.get)
        rivals_contradicted = all(
            has_contradiction(h, obs) for h in active_hyps if h != leader
        )

        # Convergence stop check
        if (
            post[leader] >= 0.94
            and rivals_contradicted
            and not open_obls
            and len(obs) >= 3
        ):
            return leader, "High", post, obs, active_hyps

        avail = [
            p for p in sc.probes.values()
            if p.probe_id not in done and (p.prereq_id is None or p.prereq_id in done)
        ]
        if not avail:
            break

        # Score available probes with cluster attenuation + 2-step prerequisite lookahead
        best_score = -1.0
        best_probe: Optional[ProbeSpec] = None
        best_pure_eig = 0.0

        for pr in avail:
            k = cluster_counts.get(pr.cluster_id, 0)
            w = cluster_gamma ** k
            direct_eig = expected_info_gain(pr, post, weight=w)
            direct_rate = direct_eig / max(1, pr.cost_calls)

            # Obligation bonus when probe directly fulfills a required open obligation
            obl_hit = sum(1 for o in pr.satisfies if o in open_obls)
            obl_bonus = (0.35 * obl_hit) / max(1, pr.cost_calls)

            # 2-step prerequisite lookahead: inspect locked children unlocked by `pr`
            lookahead_rate = 0.0
            lookahead_eig = 0.0
            lookahead_obl = 0.0
            for child in sc.probes.values():
                if child.prereq_id == pr.probe_id and child.probe_id not in done:
                    ck = cluster_counts.get(child.cluster_id, 0)
                    cw = cluster_gamma ** ck
                    c_eig = expected_info_gain(child, post, weight=cw)
                    joint_cost = max(1, pr.cost_calls + child.cost_calls)
                    lookahead_eig = max(lookahead_eig, c_eig)
                    lookahead_rate = max(lookahead_rate, c_eig / joint_cost)
                    c_obl = sum(1 for o in child.satisfies if o in open_obls)
                    lookahead_obl = max(lookahead_obl, (0.30 * c_obl) / joint_cost)

            eff_eig = max(direct_eig, lookahead_eig)
            total_score = max(direct_rate + obl_bonus, lookahead_rate + lookahead_obl)
            if total_score > best_score:
                best_score = total_score
                best_probe = pr
                best_pure_eig = eff_eig

        # Value-of-Information stop when no remaining probe separates OR meets open obligations
        if best_probe is None or (best_score < 0.02 and best_pure_eig < 0.02):
            break

        # Execute probe (with batching discount on consecutive cheap reads)
        _run_probe_calls(acct, best_probe, sc, regime, async_raw=True)
        if use_beam2_draws:
            out = best_probe.beam2_outcome
        else:
            out = _read_inv_probe(best_probe, use_mechanical_gate=True)
        obs.append((best_probe, out))
        done.add(best_probe.probe_id)
        cluster_counts[best_probe.cluster_id] = cluster_counts.get(best_probe.cluster_id, 0) + 1
        post = compute_posterior(sc.priors, active_hyps, obs, cluster_gamma=cluster_gamma)

    # Final investigator assessment before verifier
    met = obligations_met(obs)
    leader = max(post, key=post.get)
    rivals_contradicted = all(has_contradiction(h, obs) for h in active_hyps if h != leader)

    # Hard runtime-evidence & posterior gates
    if "runtime_evidence" not in met:
        # Cannot prove incident mechanism without runtime evidence
        if post[leader] >= 0.85 and len(met) >= 2:
            return leader, "Medium", post, obs, active_hyps
        return None, "Low", post, obs, active_hyps

    if post[leader] >= 0.94 and rivals_contradicted and all(o in met for o in required_obls):
        return leader, "High", post, obs, active_hyps
    if post[leader] >= 0.80:
        return leader, "Medium", post, obs, active_hyps
    return None, "Low", post, obs, active_hyps


def run_a5_gd_lookahead_no_verifier(sc: BugScenario, regime: RegimeSpec) -> RunResult:
    """A5: GD-Lookahead (No Verifier) — Full A6 investigator without counterfactual gate."""
    acct = SessionAccountant(token_stream=sc.token_stream)
    acct.start_new_session()
    pred, conf, _, _, _ = _run_gd_lookahead_investigator(sc, regime, acct)
    return score_outcome(ALGORITHMS[4], sc, pred, conf, acct)


def _run_fresh_counterfactual_gate(
    sc: BugScenario,
    regime: RegimeSpec,
    acct: SessionAccountant,
    pred: Optional[str],
    conf: str,
    post: Dict[str, float],
    obs: List[Tuple[ProbeSpec, str]],
    active_hyps: List[str],
) -> Tuple[Optional[str], str]:
    """
    Fresh Counterfactual Validator (capped <=10 calls) + Max 1 Scoped Patch:
      Checks Exposure, Removal, Timing, Intent + Strongest Rival Steelman.
    """
    # If investigator already honestly abstained (Low), skip verifier (0 wasted calls)
    if pred is None or conf == "Low":
        return None, "Low"

    # Launch fresh verifier session (cold prefix + compact ledger digest)
    acct.start_new_session(PHYSICS.prefix_tokens + PHYSICS.verifier_digest_tokens)
    # 5 focused verification turns (4 counterfactuals + rival steelman)
    for _ in range(5):
        acct.record_turn(tool_wait_s=1.2)

    # Case 1: Unanswerable incident — Exposure/Removal counterfactual detects missing proof!
    if sc.true_cause is None:
        if sc.u_missing_cf_detected < (0.97 - 0.10 * regime.llm_err):
            # UNANSWERABLE_GAP -> honest abstention (0 utility, avoids -5 OCW High!)
            return None, "Low"
        return pred, "Medium"

    # Case 2: Investigator proposed a WRONG cause (e.g. noisy LLM misread or heavy trap)
    if pred != sc.true_cause:
        # Independent counterfactual checks catch factual contradiction with high probability
        # (exposure, removal, timing, intent + rival steelman)
        checks_that_catch = 3 if sc.archetype in ("trap_by_design", "corr_mirage") else 2
        miss_prob = (regime.llm_err * 1.15) ** checks_that_catch
        caught_factual = sc.u_verifier_cf[0] >= miss_prob

        if caught_factual:
            # FACTUAL_ERROR -> Trigger AT MOST 1 scoped factual patch (4 calls)
            acct.start_new_session(PHYSICS.prefix_tokens + PHYSICS.snapshot_tokens)
            patched_obs: List[Tuple[ProbeSpec, str]] = []
            # Re-verify the load-bearing strong probes using independent patch draws
            rechecked = 0
            for pr, old_out in obs:
                if pr.strength == "strong" and not pr.is_shared_alarm and rechecked < 4:
                    acct.record_turn(tool_wait_s=1.5)
                    patched_obs.append((pr, pr.patch_outcome))
                    rechecked += 1
                else:
                    patched_obs.append((pr, old_out))
            while rechecked < 3:
                acct.record_turn(tool_wait_s=1.2)
                rechecked += 1

            # Also check if residual multi-cause expansion now triggers after patch
            hyps_p = list(active_hyps)
            if COMBO_HYPOTHESIS not in hyps_p:
                strong_p = [(p, o) for p, o in patched_obs if p.strength == "strong" and not p.is_shared_alarm]
                if strong_p and all(has_contradiction(h, strong_p) for h in BASE_HYPOTHESES):
                    hyps_p.append(COMBO_HYPOTHESIS)

            new_post = compute_posterior(sc.priors, hyps_p, patched_obs, cluster_gamma=0.25)
            new_leader = max(new_post, key=new_post.get)
            if new_post[new_leader] >= 0.88 and new_leader != pred:
                # Patch cleanly repaired the broken hop -> re-verified Medium/High
                return new_leader, "Medium"
            # Still unresolved after 1 scoped patch -> honest abstention (NEVER loop again!)
            return None, "Low"

        # If factual check missed, rival steelman still flags INTERPRETATION_DISPUTE
        if sc.u_verifier_rival < (0.85 - 0.5 * regime.llm_err):
            return pred, "Medium"
        return pred, conf

    # Case 3: Investigator proposed the TRUE cause
    # Realistic small false-dispute rate under LLM noise (downgrades High -> Medium)
    false_dispute_prob = 0.25 * regime.llm_err
    if conf == "High" and sc.u_verifier_false_dispute < false_dispute_prob:
        return pred, "Medium"
    return pred, conf


def run_a6_gd_lookahead_cf_gate(sc: BugScenario, regime: RegimeSpec) -> RunResult:
    """A6: GD-Lookahead + Counterfactual Gate — Full optimal hybrid algorithm."""
    acct = SessionAccountant(token_stream=sc.token_stream)
    acct.start_new_session()
    pred, conf, post, obs, active_hyps = _run_gd_lookahead_investigator(sc, regime, acct)
    final_pred, final_conf = _run_fresh_counterfactual_gate(
        sc, regime, acct, pred, conf, post, obs, active_hyps
    )
    return score_outcome(ALGORITHMS[5], sc, final_pred, final_conf, acct)


def run_a7_beam2_toh(sc: BugScenario, regime: RegimeSpec) -> RunResult:
    """A7: Beam-2 Tree-of-Hypotheses — Two full GD-Lookahead beams + fresh verifier."""
    acct = SessionAccountant(token_stream=sc.token_stream)

    # Beam 1 (isolated context — no cross-session cache on platform!)
    acct.start_new_session()
    p1, c1, post1, obs1, hyps1 = _run_gd_lookahead_investigator(
        sc, regime, acct, use_beam2_draws=False
    )

    # Beam 2 (second independent reasoning branch exploring rival subtree)
    acct.start_new_session()
    p2, c2, post2, obs2, hyps2 = _run_gd_lookahead_investigator(
        sc, regime, acct, use_beam2_draws=True
    )

    # Reconciliation turn + fresh counterfactual gate
    acct.record_turn(tool_wait_s=0.8)
    if p1 == p2:
        chosen_p, chosen_c, chosen_post, chosen_obs, chosen_hyps = p1, c1, post1, obs1, hyps1
    else:
        # Prefer the branch with higher posterior confidence (or Medium if beams disagree)
        score1 = post1.get(p1, 0.0) if p1 else 0.0
        score2 = post2.get(p2, 0.0) if p2 else 0.0
        if score2 > score1:
            chosen_p, chosen_c, chosen_post, chosen_obs, chosen_hyps = p2, c2, post2, obs2, hyps2
        else:
            chosen_p, chosen_c, chosen_post, chosen_obs, chosen_hyps = p1, c1, post1, obs1, hyps1
        if chosen_c == "High" and p1 is not None and p2 is not None:
            chosen_c = "Medium"

    final_pred, final_conf = _run_fresh_counterfactual_gate(
        sc, regime, acct, chosen_p, chosen_c, chosen_post, chosen_obs, chosen_hyps
    )
    return score_outcome(ALGORITHMS[6], sc, final_pred, final_conf, acct)


ALGO_RUNNERS = (
    (ALGORITHMS[0], run_a1_phased_serial),
    (ALGORITHMS[1], run_a2_react_greedy),
    (ALGORITHMS[2], run_a3_bayes_eig_iid),
    (ALGORITHMS[3], run_a4_falsify_first),
    (ALGORITHMS[4], run_a5_gd_lookahead_no_verifier),
    (ALGORITHMS[5], run_a6_gd_lookahead_cf_gate),
    (ALGORITHMS[6], run_a7_beam2_toh),
)


# =============================================================================
# Paired Bootstrap 95% CIs
# =============================================================================

def paired_bootstrap_ci(
    diffs: Sequence[float],
    n_resamples: int = 1000,
    seed: int = 42,
) -> Tuple[float, float, float]:
    """Return (mean_diff, ci_low_95, ci_high_95) via nonparametric bootstrap."""
    n = len(diffs)
    if n == 0:
        return (0.0, 0.0, 0.0)
    point = sum(diffs) / n
    if n == 1:
        return (point, point, point)
    rng = random.Random(seed)
    means: List[float] = []
    for _ in range(n_resamples):
        total = 0.0
        for _ in range(n):
            total += diffs[rng.randrange(n)]
        means.append(total / n)
    means.sort()
    lo_idx = max(0, int(0.025 * n_resamples))
    hi_idx = min(n_resamples - 1, int(0.975 * n_resamples))
    return (point, means[lo_idx], means[hi_idx])


def quantile(vals: Sequence[float], q: float) -> float:
    if not vals:
        return 0.0
    s = sorted(vals)
    idx = min(len(s) - 1, max(0, int(round(q * (len(s) - 1)))))
    return s[idx]


# =============================================================================
# Part B — 10 GB Raw-Log Fetch Simulation
# =============================================================================

def run_part_b_raw_log_simulation(n_trials: int, seed: int) -> Dict[str, dict]:
    """
    Monte Carlo simulation of a 10 GB (10,240 MB) remote raw-log fetch + 3 fast code turns
    at 300k mid-run context under §4 laws:
      * Remote file: 10,240 MB (~19.8 MB/s share => 517 s full stream)
      * Target window: 5-min window (15 MB slice)
      * Binary search: 36 x 64 KB midpoint probes (2.25 MB, ~5.1 s total seek + slice)
      * Context: 300,000 tokens mid-run, +3,500 tokens/turn, 300 s request-start TTL
      * Modes: Today (Blocking Stream), P0a Only (Async Tasks),
               P0a+P0b (Async + Range Seek), P1 Warm (NVMe Cache)
    """
    rng = random.Random(seed + 777_777)

    file_mb = 10_240.0
    nominal_bw_mb_s = file_mb / 517.0  # ~19.807 MB/s
    slice_mb = 15.0
    n_probes = 36
    probe_kb = 64.0
    probe_mb = (n_probes * probe_kb) / 1024.0  # 2.25 MB
    mid_run_ctx = 300_000
    fast_code_tool_s = 1.5
    fetch_wait_cap_s = 180.0  # safely < 300s - 60s TTL cliff

    modes = (
        "Today (Blocking Stream)",
        "P0a Only (Async Tasks)",
        "P0a+P0b (Async + Range Seek)",
        "P1 Warm (NVMe Cache)",
    )
    records: Dict[str, List[dict]] = {m: [] for m in modes}

    for _ in range(n_trials):
        # Common Random Numbers across all 4 fetch architectures per trial
        bw = max(10.0, rng.gauss(nominal_bw_mb_s, nominal_bw_mb_s * 0.10))
        full_stream_s = file_mb / bw  # centered at ~517 s
        probe_rtt_s = max(0.05, rng.gauss(0.115, 0.015))
        seek_slice_s = (n_probes * probe_rtt_s) + (slice_mb / bw) + 0.20  # centered at ~5.1 s
        nvme_hit_s = max(0.20, rng.gauss(0.50, 0.08))
        tok_stream = tuple(
            max(PHYSICS.min_out_tokens, int(round(rng.gauss(PHYSICS.mean_out_tokens, PHYSICS.sd_out_tokens))))
            for _ in range(16)
        )

        # Helper: simulate continuing an existing active session already at 300k context
        def make_midrun_acct() -> SessionAccountant:
            a = SessionAccountant(token_stream=tok_stream)
            a.ctx_tokens = mid_run_ctx
            a.calls_in_session = 1  # already warm in cache!
            a.last_req_start_s = 0.0
            a.clock_s = 15.0  # previous turn started at t=0, finished at t=15s
            return a

        # 1. Today (Blocking Stream): Turn 1 blocks on full 10 GB stream, then 3 code turns
        a1 = make_midrun_acct()
        t0 = a1.clock_s
        a1.record_turn(tool_wait_s=full_stream_s)
        for _ in range(3):
            a1.record_turn(tool_wait_s=fast_code_tool_s)
        records[modes[0]].append({
            "fetch_s": full_stream_s,
            "network_mb": file_mb,
            "wall_s": a1.clock_s - t0,
            "blocked_wait_s": full_stream_s,
            "turns": a1.total_calls,
            "cache_rewrites": a1.cache_rewrites,
            "cost_usd": a1.total_cost,
            "repeat_read_s": full_stream_s,
            "repeat_mb": file_mb,
        })

        # 2. P0a Only (Async Tasks): Turn 1 launches async fetch (<2s), 3 code turns overlap,
        # then <=180s fetch_wait polls keep cache warm until 517s stream completes.
        a2 = make_midrun_acct()
        t0 = a2.clock_s
        t_start_turn = a2.record_turn(tool_wait_s=0.8)
        bg_done_t = t0 + (t_start_turn - 0.8) + full_stream_s
        for _ in range(3):
            a2.record_turn(tool_wait_s=fast_code_tool_s)
        blocked = 0.0
        while a2.clock_s < bg_done_t:
            rem = bg_done_t - a2.clock_s
            wait = min(fetch_wait_cap_s, rem)
            blocked += wait
            a2.record_turn(tool_wait_s=wait)
        records[modes[1]].append({
            "fetch_s": full_stream_s,
            "network_mb": file_mb,
            "wall_s": a2.clock_s - t0,
            "blocked_wait_s": blocked,
            "turns": a2.total_calls,
            "cache_rewrites": a2.cache_rewrites,
            "cost_usd": a2.total_cost,
            "repeat_read_s": full_stream_s,
            "repeat_mb": file_mb,
        })

        # 3. P0a+P0b (Async + Range Seek): Turn 1 launches async seek (~5.1s, 17.25 MB);
        # completes during code turn 1 -> zero blocked wait, zero cache rewrites!
        a3 = make_midrun_acct()
        t0 = a3.clock_s
        t_start_turn = a3.record_turn(tool_wait_s=0.8)
        bg_done_t = t0 + (t_start_turn - 0.8) + seek_slice_s
        for _ in range(3):
            a3.record_turn(tool_wait_s=fast_code_tool_s)
        rem_wait = max(0.0, bg_done_t - a3.clock_s)
        a3.record_turn(tool_wait_s=rem_wait + 0.2)  # collect pre-indexed digest
        records[modes[2]].append({
            "fetch_s": seek_slice_s,
            "network_mb": probe_mb + slice_mb,
            "wall_s": a3.clock_s - t0,
            "blocked_wait_s": rem_wait,
            "turns": a3.total_calls,
            "cache_rewrites": a3.cache_rewrites,
            "cost_usd": a3.total_cost,
            "repeat_read_s": seek_slice_s,
            "repeat_mb": probe_mb + slice_mb,
        })

        # 4. P1 Warm (NVMe Cache): Local SSD hit in ~0.5s, 0 MB network, 4 turns total
        a4 = make_midrun_acct()
        t0 = a4.clock_s
        a4.record_turn(tool_wait_s=nvme_hit_s)
        for _ in range(3):
            a4.record_turn(tool_wait_s=fast_code_tool_s)
        records[modes[3]].append({
            "fetch_s": nvme_hit_s,
            "network_mb": 0.0,
            "wall_s": a4.clock_s - t0,
            "blocked_wait_s": 0.0,
            "turns": a4.total_calls,
            "cache_rewrites": a4.cache_rewrites,
            "cost_usd": a4.total_cost,
            "repeat_read_s": nvme_hit_s,
            "repeat_mb": 0.0,
        })

    summary: Dict[str, dict] = {}
    for m in modes:
        rows = records[m]
        summary[m] = {
            "mean_fetch_s": statistics.mean(r["fetch_s"] for r in rows),
            "p90_fetch_s": quantile([r["fetch_s"] for r in rows], 0.90),
            "network_mb": statistics.mean(r["network_mb"] for r in rows),
            "mean_wall_s": statistics.mean(r["wall_s"] for r in rows),
            "p90_wall_s": quantile([r["wall_s"] for r in rows], 0.90),
            "mean_blocked_wait_s": statistics.mean(r["blocked_wait_s"] for r in rows),
            "mean_turns": statistics.mean(r["turns"] for r in rows),
            "mean_cache_rewrites": statistics.mean(r["cache_rewrites"] for r in rows),
            "mean_cost_usd": statistics.mean(r["cost_usd"] for r in rows),
            "repeat_read_s": statistics.mean(r["repeat_read_s"] for r in rows),
            "repeat_mb": statistics.mean(r["repeat_mb"] for r in rows),
        }
    return summary


# =============================================================================
# Reporting & CLI
# =============================================================================

def summarize_results(rows: Sequence[RunResult]) -> dict:
    ans = [r for r in rows if r.archetype != "unanswerable"]
    unans = [r for r in rows if r.archetype == "unanswerable"]
    return {
        "n": len(rows),
        "mean_utility": statistics.mean(r.utility for r in rows),
        "ans_accuracy_pct": (100.0 * sum(1 for r in ans if r.correct) / len(ans)) if ans else 0.0,
        "unans_abstain_pct": (100.0 * sum(1 for r in unans if r.abstained) / len(unans)) if unans else 0.0,
        "ocw_high_pct": 100.0 * sum(1 for r in rows if r.ocw_high) / len(rows),
        "mean_cost_usd": statistics.mean(r.cost_usd for r in rows),
        "median_cost_usd": statistics.median(r.cost_usd for r in rows),
        "median_wall_min": statistics.median(r.wall_s for r in rows) / 60.0,
        "p90_wall_min": quantile([r.wall_s for r in rows], 0.90) / 60.0,
        "mean_calls": statistics.mean(r.calls for r in rows),
        "mean_cache_rewrites": statistics.mean(r.cache_rewrites for r in rows),
    }


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Monte Carlo RCA Benchmark (Part A: A1-A7 across 7 regimes; Part B: 10 GB Raw-Log Fetch)"
    )
    parser.add_argument("--bugs", type=int, default=1000, help="Paired bugs per regime (default: 1000)")
    parser.add_argument("--seed", type=int, default=2026, help="Master PRNG seed (default: 2026)")
    parser.add_argument("--json", type=str, default=None, help="Optional output path for JSON results")
    args = parser.parse_args(argv)

    if args.bugs < 10:
        print("Error: --bugs must be >= 10", file=sys.stderr)
        return 2

    print("=" * 108)
    print(f"RCA HYBRID A6 BENCHMARK  |  Paired Bugs/Regime: {args.bugs}  |  Seed: {args.seed}")
    print("§4 Physics: 2.63s + 6.27ms*out_tok (~1750 tok) | $12.80 out / $3.20 cw / $0.128 cr | 28k+3.5k/call | 300s TTL")
    print("=" * 108)

    all_results: Dict[str, Dict[str, List[RunResult]]] = {}
    pooled_by_algo: Dict[str, List[RunResult]] = {name: [] for name in ALGORITHMS}

    for r_idx, regime in enumerate(REGIMES):
        scenarios = [
            generate_scenario(regime, b_id, args.seed, r_idx)
            for b_id in range(args.bugs)
        ]
        all_results[regime.name] = {}
        print(f"\n[Part A] Regime: {regime.name} (n={args.bugs}, llm_err={regime.llm_err:.0%}, anchor={regime.trap_anchor:.2f})")
        print(
            f"  {'Algorithm':<39} {'Util':>7} {'AnsAcc':>7} {'UnAbst':>7} "
            f"{'OCW-Hi':>7} {'Cost$':>7} {'MedMin':>7} {'p90Min':>7} {'Rew':>5}"
        )
        print("  " + "-" * 102)
        for algo_name, runner in ALGO_RUNNERS:
            res = [runner(sc, regime) for sc in scenarios]
            all_results[regime.name][algo_name] = res
            pooled_by_algo[algo_name].extend(res)
            s = summarize_results(res)
            print(
                f"  {algo_name:<39} {s['mean_utility']:>+7.3f} {s['ans_accuracy_pct']:>6.1f}% "
                f"{s['unans_abstain_pct']:>6.1f}% {s['ocw_high_pct']:>6.1f}% "
                f"${s['mean_cost_usd']:>6.2f} {s['median_wall_min']:>7.1f} "
                f"{s['p90_wall_min']:>7.1f} {s['mean_cache_rewrites']:>5.2f}"
            )

    # Pooled summary + Paired Bootstrap 95% CIs (A6 vs every competitor)
    a6_name = ALGORITHMS[5]
    a6_pooled = pooled_by_algo[a6_name]
    print("\n" + "=" * 108)
    print(f"[Part A — Pooled Across All 7 Regimes (N = {len(a6_pooled)} paired bugs)]")
    print(
        f"  {'Algorithm':<39} {'Util':>7} {'AnsAcc':>7} {'UnAbst':>7} "
        f"{'OCW-Hi':>7} {'Cost$':>7} {'MedMin':>7} {'p90Min':>7} {'Rew':>5}"
    )
    print("  " + "-" * 102)
    pooled_summary: Dict[str, dict] = {}
    for algo_name in ALGORITHMS:
        s = summarize_results(pooled_by_algo[algo_name])
        pooled_summary[algo_name] = s
        print(
            f"  {algo_name:<39} {s['mean_utility']:>+7.3f} {s['ans_accuracy_pct']:>6.1f}% "
            f"{s['unans_abstain_pct']:>6.1f}% {s['ocw_high_pct']:>6.1f}% "
            f"${s['mean_cost_usd']:>6.2f} {s['median_wall_min']:>7.1f} "
            f"{s['p90_wall_min']:>7.1f} {s['mean_cache_rewrites']:>5.2f}"
        )

    print("\n[Part A — Paired Bootstrap 95% CIs: A6 minus Competitor (Pooled)]")
    print(f"  {'Competitor':<39} {'ΔUtility [95% CI]':>28} {'Sig':>4}  {'ΔCost $ [95% CI]':>26} {'Sig':>4}")
    print("  " + "-" * 105)
    paired_cis_pooled: Dict[str, dict] = {}
    for idx, algo_name in enumerate(ALGORITHMS):
        if algo_name == a6_name:
            continue
        comp = pooled_by_algo[algo_name]
        u_diffs = [a.utility - b.utility for a, b in zip(a6_pooled, comp)]
        c_diffs = [a.cost_usd - b.cost_usd for a, b in zip(a6_pooled, comp)]
        u_pt, u_lo, u_hi = paired_bootstrap_ci(u_diffs, n_resamples=1000, seed=args.seed + 100 + idx)
        c_pt, c_lo, c_hi = paired_bootstrap_ci(c_diffs, n_resamples=1000, seed=args.seed + 200 + idx)
        u_sig = "*" if (u_lo > 0 or u_hi < 0) else ""
        c_sig = "*" if (c_lo > 0 or c_hi < 0) else ""
        paired_cis_pooled[algo_name] = {
            "delta_utility": {"mean": u_pt, "ci95": [u_lo, u_hi], "significant": bool(u_sig)},
            "delta_cost_usd": {"mean": c_pt, "ci95": [c_lo, c_hi], "significant": bool(c_sig)},
        }
        u_str = f"{u_pt:+.3f} [{u_lo:+.3f}, {u_hi:+.3f}]"
        c_str = f"{c_pt:+.2f} [{c_lo:+.2f}, {c_hi:+.2f}]"
        print(f"  {algo_name:<39} {u_str:>28} {u_sig:>4}  {c_str:>26} {c_sig:>4}")

    # Per-regime paired bootstrap CIs (A6 vs every competitor)
    paired_cis_by_regime: Dict[str, Dict[str, dict]] = {}
    print("\n[Part A — Per-Regime Paired Bootstrap ΔUtility 95% CIs (A6 minus Competitor)]")
    for r_idx, regime in enumerate(REGIMES):
        paired_cis_by_regime[regime.name] = {}
        a6_r = all_results[regime.name][a6_name]
        parts = []
        for idx, algo_name in enumerate(ALGORITHMS):
            if algo_name == a6_name:
                continue
            comp_r = all_results[regime.name][algo_name]
            u_diffs = [a.utility - b.utility for a, b in zip(a6_r, comp_r)]
            c_diffs = [a.cost_usd - b.cost_usd for a, b in zip(a6_r, comp_r)]
            u_pt, u_lo, u_hi = paired_bootstrap_ci(u_diffs, n_resamples=500, seed=args.seed + 1000 * r_idx + idx)
            c_pt, c_lo, c_hi = paired_bootstrap_ci(c_diffs, n_resamples=500, seed=args.seed + 2000 * r_idx + idx)
            short = algo_name.split(":")[0]
            sig = "*" if (u_lo > 0 or u_hi < 0) else ""
            parts.append(f"vs {short}:{u_pt:+.2f}{sig}")
            paired_cis_by_regime[regime.name][algo_name] = {
                "delta_utility": {"mean": u_pt, "ci95": [u_lo, u_hi], "significant": bool(sig)},
                "delta_cost_usd": {"mean": c_pt, "ci95": [c_lo, c_hi], "significant": bool(c_lo > 0 or c_hi < 0)},
            }
        print(f"  {regime.name:<34} | " + "  ".join(parts))

    # Part B — 10 GB Raw-Log Fetch Simulation
    part_b = run_part_b_raw_log_simulation(n_trials=args.bugs, seed=args.seed)
    print("\n" + "=" * 108)
    print("[Part B] 10 GB Raw-Log Fetch Simulation (5-min/15 MB window, 36x64 KB seek probes, 300k ctx + 3 code turns)")
    print(
        f"  {'Architecture':<30} {'Fetch(s)':>9} {'Net(MB)':>9} {'Wall(s)':>9} "
        f"{'Wait(s)':>9} {'Turns':>6} {'Rew':>5} {'Cost$':>8} {'Repeat(s)':>10}"
    )
    print("  " + "-" * 102)
    for mode, m in part_b.items():
        print(
            f"  {mode:<30} {m['mean_fetch_s']:>9.1f} {m['network_mb']:>9.2f} "
            f"{m['mean_wall_s']:>9.1f} {m['mean_blocked_wait_s']:>9.1f} "
            f"{m['mean_turns']:>6.1f} {m['mean_cache_rewrites']:>5.2f} "
            f"${m['mean_cost_usd']:>7.3f} {m['repeat_read_s']:>10.1f}"
        )
    today_b = part_b["Today (Blocking Stream)"]
    p0ab = part_b["P0a+P0b (Async + Range Seek)"]
    p1w = part_b["P1 Warm (NVMe Cache)"]
    print(
        f"\n  Key Gains: Data reduced {today_b['network_mb'] / max(p0ab['network_mb'], 1e-6):.0f}x "
        f"({today_b['network_mb']:.0f} MB -> {p0ab['network_mb']:.2f} MB) | "
        f"Cold fetch {today_b['mean_fetch_s'] / max(p0ab['mean_fetch_s'], 1e-6):.0f}x faster "
        f"({today_b['mean_fetch_s']:.1f}s -> {p0ab['mean_fetch_s']:.1f}s) | "
        f"Warm repeat {today_b['repeat_read_s'] / max(p1w['repeat_read_s'], 1e-6):.0f}x faster "
        f"({today_b['repeat_read_s']:.1f}s -> {p1w['repeat_read_s']:.2f}s)"
    )

    if args.json:
        payload = {
            "config": {"bugs_per_regime": args.bugs, "seed": args.seed},
            "physics": PHYSICS.__dict__,
            "part_a": {
                "by_regime": {
                    r.name: {
                        algo: summarize_results(all_results[r.name][algo])
                        for algo in ALGORITHMS
                    }
                    for r in REGIMES
                },
                "pooled": pooled_summary,
                "paired_bootstrap_ci_pooled_a6_minus_comp": paired_cis_pooled,
                "paired_bootstrap_ci_by_regime_a6_minus_comp": paired_cis_by_regime,
            },
            "part_b_raw_log_10gb": part_b,
        }
        with open(args.json, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, indent=2)
        print(f"\nWrote JSON results to: {args.json}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
