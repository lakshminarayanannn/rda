"""Comprehensive zero-dependency unit test suite for the A6 Hybrid RCA MCP server."""

from __future__ import annotations

import os
import sys
import tempfile
import threading
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

# Ensure /tmp/rda-fork/rca_a6_hybrid is importable regardless of cwd/PYTHONPATH.
_PACKAGE_PARENT = Path(__file__).resolve().parents[2]
if str(_PACKAGE_PARENT) not in sys.path:
    sys.path.insert(0, str(_PACKAGE_PARENT))

from mcp_server.policies.a6_engine import (  # noqa: E402
    Finding,
    Hypothesis,
    Ledger,
    Probe,
    TimelineEvent,
    cluster_weight,
    compute_confidence,
    expected_info_gain,
    maybe_expand_multicause,
    mechanical_gate,
    onset,
    posterior,
    rank_next,
    render_report,
    should_stop,
    timeline_add,
    timing_check,
)
from mcp_server.tools.async_log_seek import (  # noqa: E402
    AsyncLogSeekServer,
    binary_search_timestamp_offset,
    parse_iso_ts,
)
from mcp_server.tools.guardrails import (  # noqa: E402
    OutOfBandWatchdog,
    ProgressGuard,
    context_reset_threshold,
    should_reset_context,
    wait_polling_beats_rewrite,
)
from mcp_server.tools.power_tools import (  # noqa: E402
    SandboxClient,
    batch_calls,
    compare_window,
    symbol_bundle,
)


class TestA6Engine(unittest.TestCase):
    def test_comparative_scoring_anti_anchoring(self) -> None:
        hyps = [
            Hypothesis("H1", "retry bug drops requests", "defect", 0.60),
            Hypothesis("H2", "designed fallback logging", "by_design", 0.40),
        ]
        probes = {
            "p_shared": Probe(
                "p_shared",
                "log_indexed",
                "Are WARN retry rows present?",
                {"H1": "yes", "H2": "yes"},
                "strong",
                1.0,
            ),
            "p_disc": Probe(
                "p_disc",
                "log_indexed",
                "Did requests complete via fallback?",
                {"H1": "no", "H2": "yes"},
                "strong",
                1.0,
            ),
        }
        ledger = Ledger(hyps, probes)
        before = posterior(ledger)

        # Shared prediction moves posterior by exactly 0.0 (anti-anchoring).
        ledger.findings.append(
            Finding("f1", "p_shared", "yes", "WARN retry exhausted", "c1", "incident_observed", verified=True)
        )
        after_shared = posterior(ledger)
        for hid in before:
            self.assertAlmostEqual(before[hid], after_shared[hid], places=12)
        self.assertAlmostEqual(expected_info_gain(ledger, probes["p_shared"], before), 0.0, places=12)

        # Reported facts and failed-verification findings never score.
        ledger.findings.append(
            Finding("f_rep", "p_disc", "yes", "operator thinks fallback ran", "c2", "reported")
        )
        ledger.findings.append(
            Finding("f_bad", "p_disc", "yes", "hallucinated line", "c3", "incident_observed", verified=False)
        )
        self.assertEqual(posterior(ledger), after_shared)

        # Disputed strong finding is attenuated to weak strength.
        ledger_disputed = Ledger(
            [Hypothesis("H1", "defect", "defect", 0.5), Hypothesis("H2", "design", "by_design", 0.5)],
            probes,
            findings=[
                Finding("fd", "p_disc", "yes", "completed", "c4", "incident_observed", verified=True, dispute=True)
            ],
        )
        ledger_undisputed = Ledger(
            [Hypothesis("H1", "defect", "defect", 0.5), Hypothesis("H2", "design", "by_design", 0.5)],
            probes,
            findings=[
                Finding("fu", "p_disc", "yes", "completed", "c4", "incident_observed", verified=True, dispute=False)
            ],
        )
        p_disp = posterior(ledger_disputed)["H2"]
        p_full = posterior(ledger_undisputed)["H2"]
        self.assertGreater(p_disp, 0.5)
        self.assertLess(p_disp, p_full)
        self.assertAlmostEqual(p_disp, 1.0 / (1.0 + 0.30), places=6)
        self.assertAlmostEqual(p_full, 1.0 / (1.0 + 0.10), places=6)

    def test_cluster_capped_updating_defeats_4_clue_mirage(self) -> None:
        # Verify geometric decay and bounded series sum <= 1 / (1 - gamma).
        gamma = 0.25
        weights = [cluster_weight(k, gamma=gamma) for k in range(8)]
        self.assertEqual(weights[:4], [1.0, 0.25, 0.0625, 0.015625])
        self.assertLessEqual(sum(weights), 1.0 / (1.0 - gamma) + 1e-12)

        hyps = [
            Hypothesis("H_mirage", "noisy retry warning is root cause", "defect", 0.50),
            Hypothesis("H_true", "real upstream timeout with fallback", "environment", 0.50),
        ]

        # 4 correlated strong clues from ONE noisy artifact cluster all pointing at H_mirage,
        # countered by 2 independent strong clues pointing at H_true.
        clustered_probes: dict[str, Probe] = {}
        naive_probes: dict[str, Probe] = {}
        findings: list[Finding] = []
        for i in range(4):
            pid = f"p_mirage_{i}"
            clustered_probes[pid] = Probe(
                pid,
                "log_indexed",
                f"Mirage clue {i}",
                {"H_mirage": "yes", "H_true": "no"},
                "strong",
                1.0,
                cluster_id="noisy_retry_cascade",
            )
            naive_probes[pid] = Probe(
                pid,
                "log_indexed",
                f"Mirage clue {i}",
                {"H_mirage": "yes", "H_true": "no"},
                "strong",
                1.0,
                cluster_id=f"independent_mirage_{i}",
            )
            findings.append(
                Finding(f"fm_{i}", pid, "yes", f"WARN retry #{i}", f"cm_{i}", "incident_observed", verified=True)
            )

        for j in range(2):
            pid = f"p_truth_{j}"
            pr = Probe(
                pid,
                "log_indexed",
                f"Independent truth clue {j}",
                {"H_mirage": "no", "H_true": "yes"},
                "strong",
                1.0,
                cluster_id=f"independent_truth_{j}",
            )
            clustered_probes[pid] = pr
            naive_probes[pid] = pr
            findings.append(
                Finding(f"ft_{j}", pid, "yes", f"INFO truth #{j}", f"ct_{j}", "incident_observed", verified=True)
            )

        # Naive i.i.d. Bayes gets fooled by the 4 correlated mirage clues!
        naive_post = posterior(Ledger(hyps, naive_probes, findings=list(findings)))
        self.assertGreater(naive_post["H_mirage"], 0.95)

        # Cluster-capped updating defeats the mirage and identifies H_true!
        capped_post = posterior(Ledger(hyps, clustered_probes, findings=list(findings)))
        self.assertGreater(capped_post["H_true"], 0.80)
        self.assertGreater(capped_post["H_true"], capped_post["H_mirage"])

    def test_two_step_prerequisite_lookahead_and_understand_suggestion(self) -> None:
        hyps = [
            Hypothesis("H1", "stale cache key", "defect", 0.50),
            Hypothesis("H2", "wrong config rollout", "config", 0.50),
        ]
        probes = {
            "p_find_req_id": Probe(
                "p_find_req_id",
                "log_indexed",
                "Extract affected request_id from gateway log",
                {"H1": "yes", "H2": "yes"},  # Zero EIG on its own!
                "strong",
                cost_calls=1.0,
            ),
            "p_trace_req": Probe(
                "p_trace_req",
                "log_raw",
                "Did affected request_id hit stale cache?",
                {"H1": "yes", "H2": "no"},
                "strong",
                cost_calls=1.0,
                requires="p_find_req_id",
            ),
            "p_weak_distractor": Probe(
                "p_weak_distractor",
                "log_indexed",
                "Weak noisy metric check",
                {"H1": "yes", "H2": "no"},
                "weak",
                cost_calls=10.0,
            ),
            "p_unsure_probe": Probe(
                "p_unsure_probe",
                "log_indexed",
                "Does flag X disable fallback?",
                {"H1": "yes", "H2": "unsure"},
                "strong",
                cost_calls=20.0,
                code_ref="service/cache_router.py:42",
            ),
        }
        ledger = Ledger(hyps, probes)
        ranked = rank_next(ledger)
        self.assertTrue(len(ranked) >= 2)

        # Top suggestion MUST pick zero-EIG prerequisite p_find_req_id because it unlocks p_trace_req!
        top = ranked[0]
        self.assertEqual(top.kind, "evidence")
        self.assertEqual(top.probe_id, "p_find_req_id")
        self.assertEqual(top.unlocks, "p_trace_req")
        expected_chain_score = expected_info_gain(ledger, probes["p_trace_req"], posterior(ledger)) / 2.0
        self.assertAlmostEqual(top.score, expected_chain_score, places=12)

        # Understand suggestion should also be present for p_unsure_probe (50% UNSURE mass >= 10%).
        understand_suggs = [s for s in ranked if s.kind == "understand" and s.probe_id == "p_unsure_probe"]
        self.assertEqual(len(understand_suggs), 1)
        self.assertIn("service/cache_router.py:42", understand_suggs[0].reason)

        # Once prerequisite is completed, p_trace_req becomes directly feasible (1-step).
        ledger.findings.append(
            Finding("f_pre", "p_find_req_id", "yes", "req_id=9912", "c0", "incident_observed", verified=True)
        )
        ranked_after = rank_next(ledger)
        self.assertEqual(ranked_after[0].probe_id, "p_trace_req")
        self.assertIsNone(ranked_after[0].unlocks)

    def test_residual_triggered_multicause_expansion(self) -> None:
        hyps = [
            Hypothesis("H1", "cache stampede", "defect", 0.45),
            Hypothesis("H2", "retry multiplier bug", "defect", 0.35),
            Hypothesis("H3", "network partition", "environment", 0.20),
        ]
        probes = {
            "p_cache": Probe(
                "p_cache",
                "log_indexed",
                "Did cache miss rate spike 20x?",
                {"H1": "yes", "H2": "no", "H3": "no"},
                "strong",
                1.0,
            ),
            "p_retry": Probe(
                "p_retry",
                "code_evidence",
                "Did retry loop duplicate outgoing RPCs?",
                {"H1": "no", "H2": "yes", "H3": "no"},
                "strong",
                5.0,
            ),
        }
        ledger = Ledger(hyps, probes)

        # Only one verified finding so far: H1 is NOT contradicted -> must NOT expand!
        ledger.findings.append(
            Finding("f1", "p_cache", "yes", "cache_miss_rate=21x", "c1", "incident_observed", verified=True)
        )
        self.assertIsNone(maybe_expand_multicause(ledger, ("H1", "H2")))

        # Second verified finding contradicts H1 and H3 -> now ALL single hypotheses have >= 1 contradiction!
        ledger.findings.append(
            Finding("f2", "p_retry", "yes", "retry_fanout=4x", "c2", "code_behaviour", verified=True)
        )
        expanded = maybe_expand_multicause(ledger, ("H1", "H2"))
        self.assertIsNotNone(expanded)
        assert expanded is not None
        self.assertEqual(expanded.id, "H1_and_H2")
        self.assertEqual(expanded.kind, "multi_cause")
        self.assertEqual(expanded.conjunctive_of, ("H1", "H2"))

        # Retroactive scoring against ledger history should lift H1_and_H2 to #1!
        post = posterior(ledger)
        self.assertIn("H1_and_H2", post)
        self.assertGreater(post["H1_and_H2"], post["H1"])
        self.assertGreater(post["H1_and_H2"], post["H2"])
        self.assertGreater(post["H1_and_H2"], post["H3"])

        # Re-calling with same pair is idempotent.
        self.assertIsNone(maybe_expand_multicause(ledger, ("H1", "H2")))

    def test_timeline_rejects_code_behaviour_and_post_cutoff(self) -> None:
        ledger = Ledger(
            [Hypothesis("H1", "bug", "defect", 1.0)],
            replay_cutoff=1000.0,
        )
        with self.assertRaises(ValueError):
            timeline_add(ledger, TimelineEvent(500.0, "code", "handler can block", "code_behaviour"))

        with self.assertRaises(ValueError):
            timeline_add(ledger, TimelineEvent(1000.1, "logs", "late event", "incident_observed", anomaly=True))

        timeline_add(ledger, TimelineEvent(900.0, "logs", "first error burst", "incident_observed", anomaly=True))
        timeline_add(ledger, TimelineEvent(800.0, "deploy", "build v42 rolled out", "incident_observed", anomaly=False))
        self.assertEqual([e.t for e in ledger.timeline], [800.0, 900.0])
        first_anom = onset(ledger)
        assert first_anom is not None
        self.assertEqual(first_anom.t, 900.0)
        self.assertTrue(timing_check(ledger, 800.0).startswith("PASS"))
        self.assertTrue(timing_check(ledger, 950.0).startswith("REFUTED"))

    def test_mechanical_gate_confidence_caps_and_deterministic_report(self) -> None:
        hyps = [
            Hypothesis("H1", "retry bug loses requests", "defect", 0.50),
            Hypothesis("H2", "designed fallback serves requests", "by_design", 0.30),
            Hypothesis("H3", "dependency outage", "environment", 0.20),
        ]
        probes = {
            "p_completed": Probe(
                "p_completed",
                "log_indexed",
                "Did requests complete via fallback?",
                {"H1": "no", "H2": "yes", "H3": "no"},
                "strong",
                1.0,
            ),
            "p_dep_ok": Probe(
                "p_dep_ok",
                "log_indexed",
                "Was dependency healthy?",
                {"H1": "yes", "H2": "yes", "H3": "no"},
                "strong",
                1.0,
            ),
            "p_code_site": Probe(
                "p_code_site",
                "code_evidence",
                "Does code route to fallback?",
                {"H1": "no", "H2": "yes", "H3": "unsure"},
                "strong",
                20.0,
                satisfies=("code_site",),
            ),
            "p_intent": Probe(
                "p_intent",
                "code_evidence",
                "Is retry warning documented as expected?",
                {"H1": "no", "H2": "yes", "H3": "no"},
                "weak",
                20.0,
                satisfies=("intent",),
            ),
            "p_attr": Probe(
                "p_attr",
                "code_history",
                "Was path unchanged before onset?",
                {"H1": "no", "H2": "yes", "H3": "no"},
                "weak",
                3.0,
                satisfies=("attribution",),
            ),
        }
        ledger = Ledger(hyps, probes, replay_cutoff=2000.0)
        ledger.findings = [
            Finding("f1", "p_completed", "yes", "INFO id=7781 completed via fallback", "c1", "incident_observed", timestamp=1500.0),
            Finding("f2", "p_dep_ok", "yes", "dep health=OK", "c2", "incident_observed", timestamp=1510.0),
            Finding("f3", "p_code_site", "yes", "route_to_fallback(req)", "c3", "code_behaviour", timestamp=1200.0),
            Finding("f4", "p_intent", "yes", "# expected under load", "c4", "code_behaviour", timestamp=1200.0),
            Finding("f5", "p_attr", "yes", "last commit 2025-11-01", "c5", "code_behaviour", timestamp=1200.0),
            # Paraphrased / unquoted literal + post-cutoff finding to catch with mechanical_gate:
            Finding("f_paraphrase", "p_completed", "no", "paraphrased not in output", "c1", "incident_observed", timestamp=1500.0),
            Finding("f_late", "p_dep_ok", "no", "dep health=OK", "c2", "incident_observed", timestamp=2500.0),
        ]

        tool_outputs = {
            "c1": "2026-12-06T14:00:00Z INFO id=7781 completed via fallback",
            "c2": "2026-12-06T14:00:10Z dep health=OK status=200",
            "c3": "def handle(req):\n    return route_to_fallback(req)",
            "c4": "logger.warning('retry exhausted')  # expected under load",
            "c5": "git log: last commit 2025-11-01",
        }
        problems = mechanical_gate(ledger, lambda cid: tool_outputs.get(cid, ""))
        self.assertEqual(len(problems), 2)
        self.assertFalse(ledger.findings[5].verified)
        self.assertFalse(ledger.findings[6].verified)
        self.assertTrue(all(f.verified is True for f in ledger.findings[:5]))

        # Remove the two rejected rows or keep them (counted() excludes verified=False!).
        status, _ = should_stop(ledger)
        self.assertEqual(status, "stop")

        # Without verifier run -> Medium.
        band_unverified, caps = compute_confidence(ledger, status)
        self.assertEqual(band_unverified, "Medium")
        self.assertTrue(any("verifier" in c for c in caps))

        # With verifier VERIFIED -> High!
        ledger.verifier_verdict = "VERIFIED"
        band_high, caps_high = compute_confidence(ledger, status)
        self.assertEqual(band_high, "High")
        self.assertEqual(caps_high, [])

        # Confidence caps on INTERPRETATION_DISPUTE, UNVERIFIABLE, voi_stop, guard_stop, FACTUAL_ERROR:
        ledger.verifier_verdict = "INTERPRETATION_DISPUTE"
        self.assertEqual(compute_confidence(ledger, "stop")[0], "Medium")

        ledger.verifier_verdict = "UNVERIFIABLE"
        self.assertEqual(compute_confidence(ledger, "stop")[0], "Medium")

        ledger.verifier_verdict = "VERIFIED"
        self.assertEqual(compute_confidence(ledger, "voi_stop")[0], "Medium")
        self.assertEqual(compute_confidence(ledger, "guard_stop")[0], "Low")

        ledger.verifier_verdict = "FACTUAL_ERROR"
        self.assertEqual(compute_confidence(ledger, "stop")[0], "Low")

        # Runaway guard triggers guard_stop at 250 calls.
        ledger.calls_used = 250
        self.assertEqual(should_stop(ledger)[0], "guard_stop")

        # Deterministic Markdown renderer produces byte-identical output across calls.
        ledger.calls_used = 12
        ledger.verifier_verdict = "VERIFIED"
        timeline_add(ledger, TimelineEvent(1500.0, "app.log", "fallback served id=7781", "incident_observed", anomaly=True))
        rep1 = render_report(ledger, "stop")
        rep2 = render_report(ledger, "stop")
        self.assertEqual(rep1, rep2)
        self.assertIn("**Root cause (High):**", rep1)
        self.assertIn("`H2`", rep1)
        self.assertIn("## Alternatives Ruled Out", rep1)


class TestAsyncLogSeek(unittest.TestCase):
    def test_parse_iso_ts_formats_and_stack_traces(self) -> None:
        ts_z = parse_iso_ts("2026-12-06T14:20:00Z INFO hello")
        ts_space = parse_iso_ts("2026-12-06 14:20:00 INFO hello")
        ts_bracket = parse_iso_ts("[2026-12-06T14:20:00.000+00:00] WARN ok")
        self.assertIsNotNone(ts_z)
        self.assertEqual(ts_z, ts_space)
        self.assertEqual(ts_z, ts_bracket)
        self.assertIsNone(parse_iso_ts("Traceback (most recent call last):"))
        self.assertIsNone(parse_iso_ts('  File "/app/worker.py", line 88, in dispatch'))
        self.assertIsNone(parse_iso_ts("\tat com.example.Client.call(Client.java:142)"))
        self.assertIsNone(parse_iso_ts(b"    ValueError: retry budget exhausted"))

    def test_multimb_binary_search_seek_cache_singleflight_and_clamp(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            log_path = Path(tmpdir) / "prod_service.log"
            cache_dir = Path(tmpdir) / "nvme_cache"
            artifact_dir = Path(tmpdir) / "artifacts"

            # Generate a realistic ~5 MB synthetic 24-hour log file with multi-line stack traces.
            base_dt = datetime(2026, 12, 6, 0, 0, 0, tzinfo=timezone.utc)
            window_start_dt = datetime(2026, 12, 6, 14, 20, 0, tzinfo=timezone.utc)
            window_end_dt = datetime(2026, 12, 6, 14, 25, 0, tzinfo=timezone.utc)
            target_pattern = "CRITICAL_TIMEOUT_EVENT"

            expected_entries: list[str] = []
            lines_out: list[str] = []
            filler = "payload=" + ("x" * 160)

            # 21,600 entries at 4-second intervals across 24 hours (~5.0+ MB with stack traces).
            for i in range(21600):
                dt = base_dt + timedelta(seconds=i * 4)
                iso = dt.strftime("%Y-%m-%dT%H:%M:%SZ") if i % 2 == 0 else dt.strftime("%Y-%m-%d %H:%M:%S")
                in_target = window_start_dt <= dt <= window_end_dt

                if in_target and (i % 5 == 0):
                    header = f"{iso} ERROR worker=7 {target_pattern} req_id=target_{i} {filler}"
                    stack = [
                        header,
                        "Traceback (most recent call last):",
                        '  File "/srv/app/rpc.py", line 214, in invoke',
                        f"    raise TimeoutError('upstream deadline exceeded for target_{i}')",
                    ]
                    lines_out.extend(stack)
                    expected_entries.append("\n".join(stack))
                elif i % 30 == 0:
                    # Realistic background multi-line error outside the target window
                    # (including same pattern outside window to prove time filtering!).
                    lines_out.extend(
                        [
                            f"{iso} WARN worker=3 {target_pattern} req_id=outside_{i} {filler}",
                            "Traceback (most recent call last):",
                            '  File "/srv/app/rpc.py", line 180, in poll',
                            "    RuntimeError: transient blip",
                        ]
                    )
                else:
                    lines_out.append(f"{iso} INFO worker=1 req_id=ok_{i} status=200 {filler}")

            log_path.write_text("\n".join(lines_out) + "\n", encoding="utf-8")
            file_size = log_path.stat().st_size
            self.assertGreater(file_size, 4_000_000, "Synthetic log should be multi-MB (>4 MB)")
            self.assertGreaterEqual(len(expected_entries), 15)

            # Verify direct binary_search_timestamp_offset also works cleanly.
            with open(log_path, "rb") as f_raw:
                s_off, s_probes, s_bytes = binary_search_timestamp_offset(
                    f_raw, file_size, window_start_dt, find_end=False
                )
                e_off, e_probes, e_bytes = binary_search_timestamp_offset(
                    f_raw, file_size, window_end_dt, find_end=True
                )
            self.assertLess(s_off, e_off)
            self.assertGreater(s_probes, 0)
            self.assertGreater(e_probes, 0)
            self.assertLess((s_bytes + e_bytes) / file_size, 0.02)

            # 1) Cold fetch via AsyncLogSeekServer.
            server = AsyncLogSeekServer(cache_dir=str(cache_dir), artifact_dir=str(artifact_dir))
            t0 = time.monotonic()
            started = server.fetch_start(
                host="prod-node-01",
                file_path=str(log_path),
                start_ts="2026-12-06T14:20:00Z",
                end_ts="2026-12-06T14:25:00Z",
                pattern=target_pattern,
            )
            start_elapsed_ms = (time.monotonic() - t0) * 1000.0
            self.assertLess(start_elapsed_ms, 50.0)
            self.assertEqual(started["resultType"], "task")
            self.assertEqual(started["status"], "working")
            self.assertFalse(started["cache_hit"])
            self.assertFalse(started["single_flight_hit"])

            # Wait with >180s requested to verify hard clamp to 180.0s!
            waited = server.fetch_wait(started["taskId"], max_wait_s=600.0)
            self.assertEqual(waited["status"], "completed")
            self.assertEqual(waited["effective_max_wait_s"], 180.0)
            self.assertTrue(waited["max_wait_clamped"])
            self.assertLessEqual(len(waited["digest"]), 8000)
            self.assertIsNotNone(waited["artifact_path"])
            self.assertTrue(os.path.exists(waited["artifact_path"]))

            # 100% recall and precision including multi-line stack traces!
            self.assertEqual(waited["matches"], expected_entries)

            # Scanned < 5% of total file bytes (proving binary search jumped instead of streaming!).
            scan_ratio = waited["bytes_scanned"] / file_size
            self.assertLess(
                scan_ratio,
                0.05,
                f"Expected < 5% scanned, got {scan_ratio:.2%} ({waited['bytes_scanned']}/{file_size})",
            )

            # 2) Second identical call hits local NVMe cache immediately with 0 bytes scanned!
            warm = server.fetch_start(
                host="prod-node-01",
                file_path=str(log_path),
                start_ts="2026-12-06T14:20:00Z",
                end_ts="2026-12-06T14:25:00Z",
                pattern=target_pattern,
            )
            self.assertEqual(warm["status"], "completed")
            self.assertTrue(warm["cache_hit"])
            self.assertEqual(warm["network_bytes"], 0)
            self.assertEqual(warm["bytes_scanned"], 0)
            self.assertEqual(warm["match_count"], len(expected_entries))

            # Fresh server instance reading same NVMe cache_dir also gets a warm disk cache hit!
            server_restarted = AsyncLogSeekServer(cache_dir=str(cache_dir), artifact_dir=str(artifact_dir))
            warm_disk = server_restarted.fetch_start(
                host="prod-node-01",
                file_path=str(log_path),
                start_ts="2026-12-06T14:20:00Z",
                end_ts="2026-12-06T14:25:00Z",
                pattern=target_pattern,
            )
            self.assertTrue(warm_disk["cache_hit"])
            self.assertEqual(warm_disk["bytes_scanned"], 0)

            # 3) Concurrent calls coalesce via single-flight deduplication!
            sf_cache_dir = Path(tmpdir) / "sf_cache"
            sf_server = AsyncLogSeekServer(
                cache_dir=str(sf_cache_dir),
                simulated_io_delay_s=0.15,
            )
            r1 = sf_server.fetch_start(
                host="prod-node-01",
                file_path=str(log_path),
                start_ts="2026-12-06T14:20:00Z",
                end_ts="2026-12-06T14:25:00Z",
                pattern=target_pattern,
            )
            r2 = sf_server.fetch_start(
                host="prod-node-01",
                file_path=str(log_path),
                start_ts="2026-12-06T14:20:00Z",
                end_ts="2026-12-06T14:25:00Z",
                pattern=target_pattern,
            )
            self.assertEqual(r1["taskId"], r2["taskId"])
            self.assertTrue(r2["single_flight_hit"])
            st_mid = sf_server.fetch_status(r1["taskId"])
            self.assertTrue(st_mid["single_flight_hit"])
            sf_done = sf_server.fetch_wait(r1["taskId"], max_wait_s=5.0)
            self.assertEqual(sf_done["status"], "completed")
            self.assertEqual(sf_done["match_count"], len(expected_entries))

            # 4) Replay cutoff strictly excludes post-cutoff matches.
            cutoff_start = server.fetch_start(
                host="prod-node-01",
                file_path=str(log_path),
                start_ts="2026-12-06T14:20:00Z",
                end_ts="2026-12-06T14:25:00Z",
                pattern=target_pattern,
                replay_cutoff="2026-12-06T14:22:00Z",
            )
            cutoff_res = server.fetch_wait(cutoff_start["taskId"], max_wait_s=5.0)
            cutoff_epoch = parse_iso_ts("2026-12-06T14:22:00Z")
            assert cutoff_epoch is not None
            self.assertGreater(cutoff_res["match_count"], 0)
            self.assertLess(cutoff_res["match_count"], len(expected_entries))
            for entry in cutoff_res["matches"]:
                entry_ts = parse_iso_ts(entry.splitlines()[0])
                assert entry_ts is not None
                self.assertLessEqual(entry_ts, cutoff_epoch)

            # 5) Clean cancellation of an in-flight job.
            cancel_server = AsyncLogSeekServer(simulated_io_delay_s=2.0)
            c_job = cancel_server.fetch_start(
                host="prod-node-01",
                file_path=str(log_path),
                start_ts="2026-12-06T14:20:00Z",
                end_ts="2026-12-06T14:25:00Z",
            )
            c_res = cancel_server.fetch_cancel(c_job["taskId"])
            self.assertTrue(c_res["cancelled"])
            self.assertEqual(c_res["status"], "cancelled")


class TestPowerToolsAndGuardrails(unittest.TestCase):
    def test_batch_calls_concurrency_and_limits(self) -> None:
        def slow_echo(val: int, delay: float = 0.05) -> int:
            time.sleep(delay)
            return val * 10

        def fail_op() -> None:
            raise RuntimeError("boom")

        registry = {"echo": slow_echo, "fail": fail_op}
        ops = [
            {"id": "a", "tool": "echo", "args": {"val": 1}},
            {"id": "b", "tool": "echo", "args": {"val": 2}},
            {"id": "c", "tool": "echo", "args": {"val": 3}},
            {"id": "d", "tool": "fail", "args": {}},
            {"id": "e", "tool": "missing", "args": {}},
        ]
        out = batch_calls(ops, registry, max_ops=5)
        self.assertEqual(out["count"], 5)
        self.assertEqual([r["id"] for r in out["results"]], ["a", "b", "c", "d", "e"])
        self.assertEqual([r["result"] for r in out["results"][:3]], [10, 20, 30])
        self.assertFalse(out["results"][3]["ok"])
        self.assertIn("RuntimeError: boom", out["results"][3]["error"])
        self.assertFalse(out["results"][4]["ok"])
        # 3 concurrent 50ms ops should finish well under sequential 150ms.
        self.assertLess(out["elapsed_s"], 0.14)

        with self.assertRaises(ValueError):
            batch_calls(ops + [{"tool": "echo", "args": {"val": 4}}], registry, max_ops=5)

    def test_compare_window_counterfactual_signals(self) -> None:
        def query_fn(host: str, query: str, start: float, end: float) -> dict[str, int]:
            if query == "false_alarm":
                return {"count": 40 if start >= 100 else 38}
            return {"count": 45 if start >= 100 else 1}

        refuted = compare_window(query_fn, "h1", "false_alarm", (100, 200), (0, 100))
        self.assertEqual(refuted["incident_count"], 40)
        self.assertEqual(refuted["baseline_count"], 38)
        self.assertEqual(refuted["delta"], 2)
        self.assertEqual(refuted["exposure_signal"], "REFUTES_CAUSE")

        consistent = compare_window(query_fn, "h1", "real_regression", (100, 200), (0, 100))
        self.assertEqual(consistent["incident_count"], 45)
        self.assertEqual(consistent["baseline_count"], 1)
        self.assertEqual(consistent["delta"], 44)
        self.assertEqual(consistent["exposure_signal"], "CONSISTENT")

    def test_symbol_bundle_and_sandbox_client(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            repo = Path(tmpdir) / "repo"
            repo.mkdir()
            (repo / "retry.py").write_text(
                "def emit_metric(name):\n"
                "    return name\n\n"
                "def route_fallback(req):\n"
                "    emit_metric('fallback')\n"
                "    return str(req)\n",
                encoding="utf-8",
            )
            (repo / "handler.py").write_text(
                "from retry import route_fallback\n\n"
                "def handle_request(req):\n"
                "    return route_fallback(req)\n",
                encoding="utf-8",
            )

            bundle = symbol_bundle(str(repo), "retry.py", "route_fallback")
            self.assertTrue(bundle["found"])
            self.assertEqual(bundle["line_range"], (4, 6))
            self.assertIn("def route_fallback(req):", bundle["body"])
            self.assertEqual(bundle["callees"], ["emit_metric", "str"])
            self.assertEqual(len(bundle["callers"]), 1)
            self.assertEqual(bundle["callers"][0]["file"], "handler.py")
            self.assertEqual(bundle["callers"][0]["caller"], "handle_request")

            # SandboxClient digest cap (<= 8000 chars) + full artifact + read-only guard.
            art_dir = Path(tmpdir) / "sandbox_artifacts"
            client = SandboxClient(
                registry={
                    "huge_read": lambda: "A" * 20000,
                    "delete_index": lambda: "nope",
                },
                artifact_dir=str(art_dir),
                max_digest_chars=8000,
            )
            res = client.read("huge_read")
            self.assertTrue(res["truncated"])
            self.assertLessEqual(len(res["digest"]), 8000)
            self.assertEqual(res["total_chars"], 20000)
            self.assertIsNotNone(res["artifact_path"])
            assert res["artifact_path"] is not None
            self.assertEqual(len(Path(res["artifact_path"]).read_text(encoding="utf-8")), 20000)

            with self.assertRaises(PermissionError):
                client.read("delete_index")

    def test_progress_guard_active_vs_stagnant_vs_duplicate_vs_runaway(self) -> None:
        # 1) Active progress past 50 calls is NEVER stopped!
        guard_active = ProgressGuard(start_ts=0.0)
        for i in range(60):
            decision = guard_active.record_call(
                probe_signature=f"unique_probe_{i}",
                made_progress=(i % 4 == 0),
                now_ts=float(i * 10),
            )
            self.assertEqual(decision.status, "OK")
            self.assertIsNone(decision.confidence_ceiling)

        # 2) Stagnation triggers NUDGE_PIVOT at 8 and STOP_STAGNANT at 15.
        guard_stag = ProgressGuard(start_ts=0.0)
        for i in range(1, 16):
            dec = guard_stag.record_call(
                probe_signature=f"probe_{i}",
                made_progress=False,
                now_ts=float(i),
            )
            if i < 8:
                self.assertEqual(dec.status, "OK")
            elif i < 15:
                self.assertEqual(dec.status, "NUDGE_PIVOT")
            else:
                self.assertEqual(dec.status, "STOP_STAGNANT")

        # 3) 3 identical duplicate probe signatures trigger STOP_STAGNANT.
        guard_dup = ProgressGuard(start_ts=0.0)
        self.assertEqual(guard_dup.record_call("same_sig", made_progress=True, now_ts=1.0).status, "OK")
        self.assertEqual(guard_dup.record_call("same_sig", made_progress=True, now_ts=2.0).status, "OK")
        dup_dec = guard_dup.record_call("same_sig", made_progress=True, now_ts=3.0)
        self.assertEqual(dup_dec.status, "STOP_STAGNANT")

        # 4) Runaway guard at 250 calls marks confidence ceiling Low.
        guard_calls = ProgressGuard(start_ts=0.0)
        last_dec = None
        for i in range(250):
            last_dec = guard_calls.record_call(f"p_{i}", made_progress=True, now_ts=float(i))
        assert last_dec is not None
        self.assertEqual(last_dec.status, "RUNAWAY_GUARD_STOP")
        self.assertEqual(last_dec.confidence_ceiling, "Low")

        # 5) Runaway wall-time guard at 120 min (7200 s) marks confidence ceiling Low.
        guard_wall = ProgressGuard(start_ts=0.0)
        wall_dec = guard_wall.record_call("p_late", made_progress=True, now_ts=7200.0)
        self.assertEqual(wall_dec.status, "RUNAWAY_GUARD_STOP")
        self.assertEqual(wall_dec.confidence_ceiling, "Low")

    def test_prompt_cache_reset_and_wait_polling_math(self) -> None:
        # Exact C* = R + (25R + 100H) / K -> C*(K=10, R=30k, H=3k) == 135000.
        c_star = context_reset_threshold(remaining_calls=10, base_prefix=30000, handoff_out=3000)
        self.assertAlmostEqual(c_star, 135000.0, places=9)
        self.assertFalse(should_reset_context(135000, remaining_calls=10, base_prefix=30000, handoff_out=3000))
        self.assertTrue(should_reset_context(135001, remaining_calls=10, base_prefix=30000, handoff_out=3000))
        self.assertFalse(should_reset_context(900000, remaining_calls=0))

        # Wait polling vs cache-expiry rewrite inequality:
        # Large 200k context over 517s avg raw-log wait (2 polls @ 240s) easily beats rewrite.
        self.assertTrue(wait_polling_beats_rewrite(200000, 517.0, output_per_poll_turn=1800))
        # Tiny 10k context over 600s wait: rewriting 10k is cheaper than 2 xhigh poll turns.
        self.assertFalse(wait_polling_beats_rewrite(10000, 600.0, output_per_poll_turn=1800))
        # Extreme 2-hour wait (29 polls) is worse than a single rewrite even at 200k context.
        self.assertFalse(wait_polling_beats_rewrite(200000, 7200.0, output_per_poll_turn=1800))

    def test_out_of_band_watchdog(self) -> None:
        wd = OutOfBandWatchdog(start_ts=1000.0)
        self.assertEqual(wd.check(now_ts=1599.0).action, "OK")
        self.assertEqual(wd.check(now_ts=1600.0).action, "OK")
        self.assertEqual(wd.check(now_ts=1601.0).action, "WRAP_NOW")
        self.assertEqual(wd.check(now_ts=1721.0).action, "SNAPSHOT_AND_TERMINATE")

        # Heartbeat clears stall timer back to OK.
        wd.heartbeat(now_ts=1700.0)
        self.assertEqual(wd.check(now_ts=1800.0).action, "OK")

        # Exceeding 120 min wall time triggers SNAPSHOT_AND_TERMINATE even with fresh heartbeat.
        wd.heartbeat(now_ts=8200.0)
        self.assertEqual(wd.check(now_ts=8201.0).action, "SNAPSHOT_AND_TERMINATE")


if __name__ == "__main__":
    unittest.main()
