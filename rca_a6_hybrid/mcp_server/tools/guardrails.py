"""
Server-Side Guardrails, Exact Prompt-Cache Math Helpers, and Out-of-Band Watchdog.

Components:
- ProgressGuard: progress-gated continuation monitor (never stops active ledger progress;
  nudges at 8 no-progress calls, stops on 15 stagnant calls or 3 duplicate probes, and
  enforces a runaway safety guard at 250 calls or 120 min wall time with Low confidence cap).
- context_reset_threshold / should_reset_context: exact C* = R + (25R + 100H) / K reset math.
- wait_polling_beats_rewrite: exact wait-vs-rewrite prompt-cache TTL cost inequality.
- OutOfBandWatchdog: independent heartbeat watchdog emitting WRAP_NOW (>10m stall) or
  SNAPSHOT_AND_TERMINATE (>12m stall or >120m wall time).
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass
from typing import Literal, Optional

GuardStatus = Literal["OK", "NUDGE_PIVOT", "STOP_STAGNANT", "RUNAWAY_GUARD_STOP"]
WatchdogAction = Literal["OK", "WRAP_NOW", "SNAPSHOT_AND_TERMINATE"]

# Exact relative pricing ratios (normalized to cache-read = 1.0):
# Cache Read = $0.128/M (1x), Cache Write = $3.20/M (25x), Output = $12.80/M (100x).
CACHE_WRITE_TO_READ_RATIO: float = 25.0
OUTPUT_TO_READ_RATIO: float = 100.0
REWRITE_PENALTY_RATIO: float = CACHE_WRITE_TO_READ_RATIO - 1.0  # 24x extra over cached read


# --------------------------------------------------------------------------- ProgressGuard
@dataclass
class GuardDecision:
    status: GuardStatus
    reason: str
    confidence_ceiling: Optional[str] = None
    calls_since_last_progress: int = 0
    total_calls: int = 0
    elapsed_s: float = 0.0


class ProgressGuard:
    """Progress-gated continuation monitor.

    Never stops an Investigator making real ledger progress until the runaway guard ceiling
    (default 250 calls or 120 min wall time).
    """

    def __init__(
        self,
        nudge_no_progress_calls: int = 8,
        stop_no_progress_calls: int = 15,
        max_duplicate_probes: int = 3,
        runaway_max_calls: int = 250,
        runaway_max_wall_s: float = 7200.0,
        start_ts: Optional[float] = None,
    ) -> None:
        self.nudge_no_progress_calls = int(nudge_no_progress_calls)
        self.stop_no_progress_calls = int(stop_no_progress_calls)
        self.max_duplicate_probes = int(max_duplicate_probes)
        self.runaway_max_calls = int(runaway_max_calls)
        self.runaway_max_wall_s = float(runaway_max_wall_s)

        self.start_ts: float = time.monotonic() if start_ts is None else float(start_ts)
        self.calls_since_last_progress: int = 0
        self.duplicate_probe_counts: dict[str, int] = {}
        self.total_calls: int = 0
        self.elapsed_s: float = 0.0
        self._last_probe_signature: Optional[str] = None

    def record_call(
        self,
        probe_signature: Optional[str] = None,
        made_progress: bool = False,
        now_ts: Optional[float] = None,
    ) -> GuardDecision:
        """Record one investigator tool call and return the resulting continuation decision."""
        now = time.monotonic() if now_ts is None else float(now_ts)
        self.total_calls += 1
        self.elapsed_s = max(0.0, now - self.start_ts)
        self._last_probe_signature = probe_signature

        if made_progress:
            self.calls_since_last_progress = 0
        else:
            self.calls_since_last_progress += 1

        if probe_signature is not None:
            self.duplicate_probe_counts[probe_signature] = (
                self.duplicate_probe_counts.get(probe_signature, 0) + 1
            )

        return self.evaluate(now_ts=now)

    def evaluate(self, now_ts: Optional[float] = None) -> GuardDecision:
        """Evaluate current guard status without advancing call counters."""
        if now_ts is not None:
            self.elapsed_s = max(0.0, float(now_ts) - self.start_ts)

        if self.total_calls >= self.runaway_max_calls:
            return GuardDecision(
                status="RUNAWAY_GUARD_STOP",
                reason=f"runaway call guard reached ({self.total_calls} >= {self.runaway_max_calls})",
                confidence_ceiling="Low",
                calls_since_last_progress=self.calls_since_last_progress,
                total_calls=self.total_calls,
                elapsed_s=self.elapsed_s,
            )

        if self.elapsed_s >= self.runaway_max_wall_s:
            return GuardDecision(
                status="RUNAWAY_GUARD_STOP",
                reason=f"runaway wall-time guard reached ({self.elapsed_s:.1f}s >= {self.runaway_max_wall_s:.1f}s)",
                confidence_ceiling="Low",
                calls_since_last_progress=self.calls_since_last_progress,
                total_calls=self.total_calls,
                elapsed_s=self.elapsed_s,
            )

        if self._last_probe_signature is not None:
            dup_count = self.duplicate_probe_counts.get(self._last_probe_signature, 0)
            if dup_count >= self.max_duplicate_probes:
                return GuardDecision(
                    status="STOP_STAGNANT",
                    reason=(
                        f"duplicate probe signature {self._last_probe_signature!r} "
                        f"repeated {dup_count} times (>= {self.max_duplicate_probes})"
                    ),
                    confidence_ceiling="Medium",
                    calls_since_last_progress=self.calls_since_last_progress,
                    total_calls=self.total_calls,
                    elapsed_s=self.elapsed_s,
                )

        if self.calls_since_last_progress >= self.stop_no_progress_calls:
            return GuardDecision(
                status="STOP_STAGNANT",
                reason=(
                    f"{self.calls_since_last_progress} consecutive no-progress calls "
                    f"(>= {self.stop_no_progress_calls})"
                ),
                confidence_ceiling="Medium",
                calls_since_last_progress=self.calls_since_last_progress,
                total_calls=self.total_calls,
                elapsed_s=self.elapsed_s,
            )

        if self.calls_since_last_progress >= self.nudge_no_progress_calls:
            return GuardDecision(
                status="NUDGE_PIVOT",
                reason=(
                    f"{self.calls_since_last_progress} consecutive no-progress calls "
                    f"(>= {self.nudge_no_progress_calls}); pivot to a different discriminator"
                ),
                confidence_ceiling=None,
                calls_since_last_progress=self.calls_since_last_progress,
                total_calls=self.total_calls,
                elapsed_s=self.elapsed_s,
            )

        return GuardDecision(
            status="OK",
            reason="progressing normally",
            confidence_ceiling=None,
            calls_since_last_progress=self.calls_since_last_progress,
            total_calls=self.total_calls,
            elapsed_s=self.elapsed_s,
        )


# --------------------------------------------------------------------------- Prompt-cache math
def context_reset_threshold(
    remaining_calls: int,
    base_prefix: float = 30000.0,
    handoff_out: float = 3000.0,
) -> float:
    """Compute exact context reset threshold C* = R + (25*R + 100*H) / K.

    Resetting to a fresh session of size R with handoff output H beats continuing at
    context size C for K remaining calls iff C > C*.
    """
    if remaining_calls <= 0:
        return float("inf")
    r = float(base_prefix)
    h = float(handoff_out)
    k = float(remaining_calls)
    return r + (CACHE_WRITE_TO_READ_RATIO * r + OUTPUT_TO_READ_RATIO * h) / k


def should_reset_context(
    current_ctx: float,
    remaining_calls: int,
    base_prefix: float = 30000.0,
    handoff_out: float = 3000.0,
) -> bool:
    """Return True iff resetting context strictly reduces expected token cost over remaining_calls."""
    return float(current_ctx) > context_reset_threshold(
        remaining_calls=remaining_calls,
        base_prefix=base_prefix,
        handoff_out=handoff_out,
    )


def wait_vs_rewrite_costs(
    context_tokens: float,
    wait_s: float,
    output_per_poll_turn: float,
    safe_gap_s: float = 240.0,
) -> dict[str, float]:
    """Compute exact keep-alive polling cost vs full-context cache-rewrite penalty (in cache-read token equivalents).

    Number of keep-alive poll turns needed to span `wait_s` without exceeding `safe_gap_s`:
        n_polls = max(0, ceil(wait_s / safe_gap_s) - 1)
    Polling cost (cache-read units):
        n_polls * (context_tokens + 100 * output_per_poll_turn)
    Cache-expiry rewrite penalty (cache-read units, i.e., (25 - 1) * C):
        24 * context_tokens
    """
    if safe_gap_s <= 0.0:
        raise ValueError("safe_gap_s must be positive")
    c = max(0.0, float(context_tokens))
    w = max(0.0, float(wait_s))
    o = max(0.0, float(output_per_poll_turn))

    n_polls = max(0, math.ceil(w / safe_gap_s) - 1) if w > 0.0 else 0
    poll_cost_units = n_polls * (c + OUTPUT_TO_READ_RATIO * o)
    rewrite_penalty_units = REWRITE_PENALTY_RATIO * c
    return {
        "n_polls": float(n_polls),
        "poll_cost_units": poll_cost_units,
        "rewrite_penalty_units": rewrite_penalty_units,
    }


def wait_polling_beats_rewrite(
    context_tokens: float,
    wait_s: float,
    output_per_poll_turn: float,
    safe_gap_s: float = 240.0,
) -> bool:
    """Return True iff keep-alive polling every `safe_gap_s` is strictly cheaper than a full cache rewrite.

    Exact inequality (in cache-read units):
        n_polls * (C + 100 * o) < 24 * C
    where n_polls = max(0, ceil(wait_s / safe_gap_s) - 1).
    """
    costs = wait_vs_rewrite_costs(
        context_tokens=context_tokens,
        wait_s=wait_s,
        output_per_poll_turn=output_per_poll_turn,
        safe_gap_s=safe_gap_s,
    )
    if costs["n_polls"] == 0:
        return True
    return costs["poll_cost_units"] < costs["rewrite_penalty_units"]


# --------------------------------------------------------------------------- OutOfBandWatchdog
@dataclass
class WatchdogDecision:
    action: WatchdogAction
    stall_s: float
    wall_s: float
    reason: str


class OutOfBandWatchdog:
    """Out-of-band session heartbeat watchdog.

    Emits:
      - 'WRAP_NOW' when stall > 10 min (600 s)
      - 'SNAPSHOT_AND_TERMINATE' when stall > 12 min (720 s) or wall time > 120 min (7200 s)
      - 'OK' otherwise
    """

    def __init__(
        self,
        start_ts: Optional[float] = None,
        wrap_stall_s: float = 600.0,
        terminate_stall_s: float = 720.0,
        max_wall_s: float = 7200.0,
    ) -> None:
        now = time.monotonic() if start_ts is None else float(start_ts)
        self.start_ts: float = now
        self.last_progress_ts: float = now
        self.wrap_stall_s: float = float(wrap_stall_s)
        self.terminate_stall_s: float = float(terminate_stall_s)
        self.max_wall_s: float = float(max_wall_s)

    def heartbeat(self, now_ts: Optional[float] = None) -> None:
        """Record fresh investigator progress."""
        now = time.monotonic() if now_ts is None else float(now_ts)
        self.last_progress_ts = max(self.last_progress_ts, now)

    def check(self, now_ts: Optional[float] = None) -> WatchdogDecision:
        """Evaluate stall and wall-clock limits and return the watchdog action."""
        now = time.monotonic() if now_ts is None else float(now_ts)
        stall_s = max(0.0, now - self.last_progress_ts)
        wall_s = max(0.0, now - self.start_ts)

        if wall_s > self.max_wall_s:
            return WatchdogDecision(
                action="SNAPSHOT_AND_TERMINATE",
                stall_s=stall_s,
                wall_s=wall_s,
                reason=f"wall time {wall_s:.1f}s exceeds {self.max_wall_s:.1f}s limit",
            )

        if stall_s > self.terminate_stall_s:
            return WatchdogDecision(
                action="SNAPSHOT_AND_TERMINATE",
                stall_s=stall_s,
                wall_s=wall_s,
                reason=f"stall {stall_s:.1f}s exceeds {self.terminate_stall_s:.1f}s terminate limit",
            )

        if stall_s > self.wrap_stall_s:
            return WatchdogDecision(
                action="WRAP_NOW",
                stall_s=stall_s,
                wall_s=wall_s,
                reason=f"stall {stall_s:.1f}s exceeds {self.wrap_stall_s:.1f}s wrap threshold",
            )

        return WatchdogDecision(
            action="OK",
            stall_s=stall_s,
            wall_s=wall_s,
            reason="healthy heartbeat within limits",
        )
