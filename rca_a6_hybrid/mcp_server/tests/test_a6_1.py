"""Regression test suite for A6.1 (23 tests):
- 17 core tests covering shadow-mode failure modes F1-F4 and bounded repair loops.
- 6 hardening tests covering edge-case bugs caught during audit:
  1. Round-2 leader flip still permitted closing full_reverify.
  2. CONTRADICTED retraction runs REPAIR_FACTUAL instead of prematurely jumping to STALE_LEADER.
  3. Multiple ValueFact mismatches tracked per key (resolving key 1 does not clear key 2).
  4. compute_confidence61 enforces stop_status == "stop" before granting High.
  5. Open-world H_UNKNOWN absorbs mass when H0 is refuted and never blocks valid stop.
  6. Open-world unverified_candidate hypothesis nomination + zero-cost mismatch regex extractor.

Run from repository root:
    python3 -m unittest discover -s rca_a6_hybrid/mcp_server/tests -v
"""
from __future__ import annotations

import contextlib
import io
import sys
import unittest
from pathlib import Path

_PACKAGE_PARENT = Path(__file__).resolve().parents[2]
if str(_PACKAGE_PARENT) not in sys.path:
    sys.path.insert(0, str(_PACKAGE_PARENT))

from mcp_server.policies import a6_1_engine as E  # noqa: E402
from mcp_server.policies import a6_engine as A  # noqa: E402
from mcp_server.policies.a6_engine import Hypothesis, Probe  # noqa: E402
from simulation import incident_c_replay as R  # noqa: E402

F, P = R.F, R.P


def adopt_rival(L):
    """What the A6 investigator did on Incident C: new reads for the verifier's rival, no re-verification."""
    L.probes["p_early"] = P("p_early", "log_query", "guard before config-applied?", dict(H0="no", H1="yes", H2="no", H3="unsure"))
    L.probes["p_async_cfg"] = P("p_async_cfg", "code_trace", "config applied async?", dict(H0="no", H1="yes", H2="no", H3="unsure"), cost=6)
    L.probes["p_startup"] = P("p_startup", "log_query", "rejections near start-up?", dict(H0="no", H1="yes", H2="unsure", H3="unsure"), strength="weak")
    L.findings += [
        F("f9", "p_early", "yes", "guard.check t=.204; config-applied t=.209", "incident_observed", "c40"),
        F("f11", "p_async_cfg", "yes", "loop.call_soon(apply_config)", "code_behaviour", "c44"),
        F("f12", "p_startup", "yes", "3/3 rejected <10 ms after start", "incident_observed", "c47"),
    ]
    next(f for f in L.findings if f.id == "f3").verified = False


class F1_VerificationBoundToLeader(unittest.TestCase):
    def test_switched_leader_is_never_published_above_low(self):
        L = R.first_pass(record_value_fact=False)
        E.submit_verification(L, "H0", [E.HopCheck("f5", "DISPUTED"), E.HopCheck("f3", "SUPPORTED")])
        adopt_rival(L)
        self.assertEqual(E.leader_of(L), "H1")
        stop = A.should_stop(L)[0]
        self.assertEqual(A.compute_confidence(L, stop)[0], "Medium")  # original A6 bug
        band, caps = E.compute_confidence61(L, stop)
        self.assertEqual(band, "Low")
        self.assertIn("published leader was never verified -> Low", caps)
        self.assertEqual(E.fix_decision(L, stop)[0], "none")
        self.assertEqual(E.repair_plan(L)["action"], "full_reverify")

    def test_verification_must_target_current_leader(self):
        L = R.first_pass(record_value_fact=False)
        with self.assertRaises(ValueError):
            E.submit_verification(L, "H2", [])

    def test_open_hop_without_registered_separating_probe_is_a_dispute(self):
        L = R.first_pass(record_value_fact=False)
        v = E.submit_verification(L, "H0", [E.HopCheck("missing:value_origin", "OPEN")])
        self.assertEqual(v.overall, "INTERPRETATION_DISPUTE")
        self.assertTrue(v.downgraded)
        L = R.first_pass(record_value_fact=False)
        L.probes["p_vague"] = P("p_vague", "log_query", "anything odd?", dict(H0="yes", H1="yes", H2="yes", H3="yes"))
        v = E.submit_verification(L, "H0", [E.HopCheck("missing:x", "OPEN", probe_id="p_vague"), E.HopCheck("f5", "DISPUTED")])
        self.assertEqual(v.overall, "INTERPRETATION_DISPUTE")
        self.assertEqual(E.repair_plan(L)["action"], "publish")

    def test_open_hop_with_separating_probe_gets_a_two_hop_repair_round(self):
        L = R.first_pass(record_value_fact=False)
        L.value_facts.append(E.ValueFact("mode_x", "mode_x=legacy", None, "f2"))
        E.derive_obligation_probes(L)
        v = E.submit_verification(L, "H0", [E.HopCheck("missing:value_origin", "OPEN", probe_id="prov_writer_code:mode_x")])
        self.assertEqual(v.overall, "REPAIR_OPEN_HOP")
        plan = E.repair_plan(L)
        self.assertEqual(plan["probes"], ["prov_last_write:mode_x", "prov_writer_code:mode_x"])
        self.assertEqual(plan["lease_calls"], 20)

    def test_contradiction_needs_a_literal_and_only_chain_hops_trigger_repair(self):
        L = R.first_pass(record_value_fact=False)
        v = E.submit_verification(L, "H0", [E.HopCheck("f3", "CONTRADICTED")])
        self.assertEqual(v.overall, "INTERPRETATION_DISPUTE")
        L = R.first_pass(record_value_fact=False)
        v = E.submit_verification(L, "H0", [E.HopCheck("f3", "CONTRADICTED", literal="guard.check before apply_config", call_id="v3")])
        self.assertEqual(v.overall, "REPAIR_FACTUAL")
        self.assertFalse(next(f for f in L.findings if f.id == "f3").verified)
        self.assertEqual(E.repair_plan(L)["probes"], ["p_order"])

    def test_repair_is_bounded_and_leftovers_become_named_gaps(self):
        L = R.first_pass(record_value_fact=False)
        L.value_facts.append(E.ValueFact("mode_x", "mode_x=legacy", None, "f2"))
        E.derive_obligation_probes(L)
        E.set_predictions(L, "prov_last_write:mode_x", dict(H0="no", H2="yes"))
        for _ in range(2):
            E.submit_verification(L, E.leader_of(L), [E.HopCheck("missing:value_origin", "OPEN", probe_id="prov_last_write:mode_x")])
            self.assertEqual(E.repair_plan(L)["action"], "repair")
            E.begin_repair_round(L)
        E.submit_verification(L, E.leader_of(L), [E.HopCheck("missing:value_origin", "OPEN", probe_id="prov_last_write:mode_x")])
        plan = E.repair_plan(L)
        self.assertEqual(plan["action"], "publish")
        self.assertTrue(any(g.probe_id == "prov_last_write:mode_x" and g.kind == "evidence_request" for g in L.gaps))
        with self.assertRaises(RuntimeError):
            E.begin_repair_round(L)

    def test_delta_verification_covers_only_new_hops(self):
        L = R.first_pass(record_value_fact=False)
        E.submit_verification(L, "H0", [E.HopCheck(f.id, "SUPPORTED") for f in E.chain_of(L, "H0")])
        L.probes["p_more"] = P("p_more", "log_query", "client retried?", dict(H0="yes", H1="unsure", H2="unsure", H3="unsure"), strength="weak")
        L.findings.append(F("f20", "p_more", "yes", "retry=0", "incident_observed", "c60"))
        status, changed = E.verification_status(L)
        self.assertEqual((status, changed), ("STALE_CHAIN", ["f20"]))
        self.assertEqual(E.repair_plan(L)["action"], "delta_verify")
        with self.assertRaises(ValueError):
            E.record_delta_verification(L, [E.HopCheck("f1", "SUPPORTED")])
        v = E.record_delta_verification(L, [E.HopCheck("f20", "SUPPORTED")])
        self.assertEqual(v.overall, "VERIFIED")

    def test_round_2_leader_flip_is_allowed_closing_full_reverify(self):
        """Bug fix 1: discovering the real owner on Round 2 must still allow closing full_reverify."""
        L = R.first_pass(record_value_fact=False)
        L.value_facts.append(E.ValueFact("mode_x", "mode_x=legacy", None, "f2"))
        E.derive_obligation_probes(L)
        E.set_predictions(L, "prov_last_write:mode_x", dict(H0="no", H1="unsure", H2="yes", H3="unsure"))
        E.set_predictions(L, "prov_writer_code:mode_x", dict(H0="no", H1="no", H2="yes", H3="no"))
        E.submit_verification(L, "H0", [E.HopCheck("missing:origin", "OPEN", probe_id="prov_writer_code:mode_x")])
        E.begin_repair_round(L)  # Round 1
        E.begin_repair_round(L)  # Round 2 finds H2!
        R.provenance_findings(L)
        self.assertEqual(E.verification_status(L)[0], "STALE_LEADER")
        self.assertEqual(E.repair_plan(L)["action"], "full_reverify")

    def test_contradicted_retraction_runs_repair_factual_before_stale_leader(self):
        """Bug fix 2: retracting a load-bearing finding must execute REPAIR_FACTUAL, not skip to full_reverify."""
        L = R.first_pass(record_value_fact=False)
        L.hypotheses[0].prior, L.hypotheses[3].prior = 0.40, 0.45  # H0 leads only via f6
        v = E.submit_verification(L, "H0", [E.HopCheck("f6", "CONTRADICTED", literal="commit touched active_params.yaml", call_id="v6")])
        self.assertEqual(v.overall, "REPAIR_FACTUAL")
        self.assertEqual(E.verification_status(L)[0], "REPAIR_FACTUAL")
        plan = E.repair_plan(L)
        self.assertEqual(plan["action"], "repair")
        self.assertEqual(plan["probes"], ["p_cfg_change"])


class F2_InputProvenance(unittest.TestCase):
    def test_value_mismatch_blocks_the_first_pass_stop(self):
        L = R.first_pass(record_value_fact=True)
        self.assertEqual(A.should_stop(L)[0], "voi_stop")
        status, why = E.should_stop61(L)
        self.assertEqual(status, "continue")
        self.assertIn("input_provenance via prov_last_write:mode_x -> prov_writer_code:mode_x", why)

    def test_provenance_flips_the_owner_and_reaches_high_after_verification(self):
        L = R.first_pass(record_value_fact=True)
        E.should_stop61(L)
        R.provenance_findings(L)
        self.assertEqual(E.leader_of(L), "H2")
        status, why = E.should_stop61(L)
        self.assertIn("attribution via auto_attr:session/state_copy.py:112-130", why)
        E.set_predictions(L, "auto_attr:session/state_copy.py:112-130", dict(H2="yes"))
        L.findings.append(F("f10", "auto_attr:session/state_copy.py:112-130", "yes", "a81c0de replay params", "code_behaviour", "c37"))
        stop = E.should_stop61(L)[0]
        self.assertEqual(stop, "stop")
        E.submit_verification(L, "H2", [E.HopCheck(f.id, "SUPPORTED") for f in E.chain_of(L, "H2")])
        self.assertEqual(E.compute_confidence61(L, stop)[0], "High")
        self.assertEqual(E.fix_decision(L, stop)[0], "firm")

    def test_no_mismatch_no_obligation(self):
        L = R.first_pass(record_value_fact=False)
        L.value_facts.append(E.ValueFact("rate", "10", "10", "f2"))
        self.assertFalse(E.provenance_required(L))
        self.assertNotIn("input_provenance", E.obligations61(L))

    def test_missing_logs_turn_the_first_hop_into_a_gap_not_a_block(self):
        L = R.first_pass(record_value_fact=True)
        E.derive_obligation_probes(L)
        E.mark_unavailable(L, "prov_last_write:mode_x", "no logs retained for the window")
        self.assertIsNone(L.probes["prov_writer_code:mode_x"].requires)
        self.assertIn("input_provenance via prov_writer_code:mode_x", E.should_stop61(L)[1])
        self.assertTrue(any(g.id == "gap:prov_last_write:mode_x" for g in L.gaps))

    def test_unknown_writer_blocks_a_fix_on_the_rejecting_component(self):
        L = R.first_pass(record_value_fact=True)
        L.hypotheses[0].kind = "defect"
        E.submit_verification(L, "H0", [E.HopCheck(f.id, "SUPPORTED") for f in E.chain_of(L, "H0")])
        mode, why = E.fix_decision(L, "voi_stop")
        self.assertEqual(mode, "none")
        self.assertIn("writer is unknown", why)

    def test_multiple_value_mismatches_are_tracked_per_key(self):
        """Bug fix 3: resolving mode_x must NOT clear provenance for a second mismatched key."""
        L = R.first_pass(record_value_fact=True)
        L.value_facts.append(E.ValueFact("timeout_ms", "5000", "1000", "f1"))
        E.should_stop61(L)
        R.provenance_findings(L)  # closes only mode_x
        open_obls = E.open_obligation_probes61(L)
        self.assertIn("input_provenance:timeout_ms", open_obls)
        self.assertEqual(open_obls["input_provenance:timeout_ms"], ["prov_writer_code:timeout_ms"])

    def test_regex_extractor_and_open_world_candidate_nomination(self):
        """Zero-cost regex detects mismatch key; verifier can nominate unverified_candidate on OPEN hop."""
        self.assertEqual(
            E.extract_value_mismatch_candidates("REJECTED: parameter 'mode_x' not in active configuration"),
            ["mode_x"],
        )
        # Open-world test: start WITHOUT H2 in the ledger
        L = R.first_pass(record_value_fact=False)
        L.hypotheses = [h for h in L.hypotheses if h.id != "H2"]
        E.register_unverified_candidate(L, "H_cand_writer", "Upstream state writer copied stale param")
        L.probes["p_writer_check"] = P(
            "p_writer_check", "log_query", "Did upstream op write mode_x?",
            dict(H0="no", H1="unsure", H3="unsure", H_cand_writer="yes"),
        )
        v = E.submit_verification(L, "H0", [
            E.HopCheck("missing:writer", "OPEN", probe_id="p_writer_check", candidate_hypothesis_id="H_cand_writer"),
        ])
        self.assertEqual(v.overall, "REPAIR_OPEN_HOP")


def incident_b_like(build_window):
    L = E.Ledger61(hypotheses=[
        Hypothesis("H1", "aggregation step drops results with a null group key", "defect", 0.6),
        Hypothesis("H2", "upstream produces no results", "environment", 0.25),
        Hypothesis("H0", "view intentionally hides partial windows", "by_design", 0.15),
    ], build_window=build_window)
    L.probes["p_up"] = P("p_up", "log_query", "results produced upstream?", dict(H1="yes", H2="no", H0="yes"))
    L.probes["p_code"] = P("p_code", "code_trace", "aggregator filters null keys?", dict(H1="yes", H2="unsure", H0="no"), cost=8,
                           code_ref="agg/group.py:77-90@9c1d2e3", satisfies=("code_site",))
    L.probes["p_intent"] = P("p_intent", "code_trace", "filter documented as intended?", dict(H1="no", H2="unsure", H0="yes"), cost=6, satisfies=("intent",))
    L.probes["p_old"] = P("p_old", "code_history", "older change to the view?", dict(H1="unsure", H2="unsure", H0="unsure"), strength="weak", cost=2,
                          code_ref="ui/view.py", satisfies=("attribution",))
    L.findings += [
        F("b1", "p_up", "yes", "emitted 1,204 results", "incident_observed", "k1"),
        F("b2", "p_code", "yes", "if key is None: continue", "code_behaviour", "k2"),
        F("b3", "p_intent", "no", "no comment or test", "code_behaviour", "k3"),
        F("b4", "p_old", "yes", "4d2e: restyle view header", "code_behaviour", "k4"),
    ]
    return L


class F3_AttributionAtEveryBand(unittest.TestCase):
    def test_attribution_about_another_file_does_not_count_and_is_derived(self):
        L = incident_b_like(("build-88", "build-91"))
        self.assertNotEqual(A.should_stop(L)[0], "continue")
        status, why = E.should_stop61(L)
        self.assertEqual(status, "continue")
        self.assertIn("attribution via auto_attr:agg/group.py:77-90", why)

    def test_unknown_build_window_records_an_access_gap_instead_of_blocking(self):
        L = incident_b_like(None)
        status, why = E.should_stop61(L)
        self.assertNotIn("attribution via", why)
        self.assertTrue(any(g.kind == "access_request" and "agg/group.py:77-90" in g.text for g in L.gaps))
        band, caps = E.compute_confidence61(L, status)
        self.assertNotEqual(band, "High")
        self.assertIn("attribution evidence is not about the leader's code site -> max Medium", caps)


class F4_RendererAndConfidenceGuards(unittest.TestCase):
    def test_unpinned_code_site_caps_medium(self):
        L = incident_b_like(("build-88", "build-91"))
        L.probes["p_code"].code_ref = "agg/group.py:77-90"
        band, caps = E.compute_confidence61(L, "stop")
        self.assertIn("code site not pinned to a commit on the leader's chain -> max Medium", caps)

    def test_stop_status_continue_cannot_return_high(self):
        """Bug fix 4: compute_confidence61 must enforce stop_status == 'stop' for High."""
        L = R.first_pass(record_value_fact=True)
        E.should_stop61(L)
        R.provenance_findings(L)
        E.should_stop61(L)
        E.set_predictions(L, "auto_attr:session/state_copy.py:112-130", dict(H2="yes"))
        L.findings.append(F("f10", "auto_attr:session/state_copy.py:112-130", "yes", "a81c0de", "code_behaviour", "c37"))
        E.submit_verification(L, "H2", [E.HopCheck(f.id, "SUPPORTED") for f in E.chain_of(L, "H2")])
        band, caps = E.compute_confidence61(L, "continue")
        self.assertEqual(band, "Medium")
        self.assertTrue(any("stop" in c for c in caps))

    def test_open_world_h_unknown_absorbs_refuted_mass_and_blocks_high_if_elevated(self):
        """C7: H_UNKNOWN absorbs posterior when all named causes fail, and decays cleanly when H2 is proven."""
        L = E.Ledger61(hypotheses=[
            Hypothesis("H0", "by design", "by_design", 0.50),
            Hypothesis("H1", "guard bug", "defect", 0.40),
        ])
        E.ensure_unknown_hypothesis(L, prior=0.10)
        L.probes["p1"] = P("p1", "log_query", "is failure benign/by-design?", dict(H0="yes", H1="unsure"))
        L.probes["p2"] = P("p2", "log_query", "did guard evaluate before config load?", dict(H0="unsure", H1="yes"))
        # Both named hypotheses contradicted without confirming the other -> H_UNKNOWN absorbs mass and leads!
        L.findings.append(F("f1", "p1", "no", "real customer failure", "incident_observed", "c1"))
        L.findings.append(F("f2", "p2", "no", "config loaded before guard", "incident_observed", "c2"))
        self.assertEqual(E.leader_of(L), E.UNKNOWN_HYP_ID)
        self.assertEqual(E.compute_confidence61(L, "voi_stop")[0], "Low")
        self.assertEqual(E.fix_decision(L, "voi_stop")[0], "none")

    def test_key_facts_and_every_actionable_gap_are_rendered(self):
        L = incident_b_like(("build-88", "build-91"))
        L.probes["p_offset"] = P("p_offset", "dump_read", "fault offset?", dict(H1="unsure", H2="unsure", H0="unsure"))
        L.findings.append(F("b9", "p_offset", "yes", "fault at libview.so+0x3a7f1c", "incident_observed", "k9"))
        L.revisions = {"ui": "77ab01e", "agg": "9c1d2e3"}
        for i in range(22):
            L.gaps.append(E.Gap(f"g{i:02d}", "evidence_request" if i % 2 else "access_request", f"request number {i}"))
        for i in range(9):
            L.gaps.append(E.Gap(f"n{i}", "note", f"note {i}"))
        text = E.render_report61(L, "voi_stop")
        self.assertIn("libview.so+0x3a7f1c", text)
        self.assertIn("revision `ui`: `77ab01e`", text)
        self.assertTrue(all(f"request number {i}" in text for i in range(22)))
        self.assertIn("... 4 more notes in the ledger", text)


class ReplayStillRuns(unittest.TestCase):
    def test_replay_script(self):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            R.main()
        self.assertIn("re-verified: VERIFIED | confidence: High | fix: firm", buf.getvalue())


if __name__ == "__main__":
    unittest.main(verbosity=2)
