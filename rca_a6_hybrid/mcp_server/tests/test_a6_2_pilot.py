"""
Regression tests for A6.2-BPF v2.0 transport guardrails & pilot policy primitives.
Verifies every peer-review blocker (B1-B6) mechanically.
"""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from mcp_server.policies import a6_engine as A  # noqa: E402
from mcp_server.policies import a6_1_engine as E  # noqa: E402
from mcp_server.policies import a6_2_pilot_primitives as P  # noqa: E402


class B1_RealisticCapsAndStragglerLeases(unittest.TestCase):
    def test_atomic_profile_scales_for_production_and_progress_extends(self) -> None:
        leases = P.make_leases("atomic_tools")
        inv = leases["investigator"]
        chal = leases["blind_falsifier"]
        gate = leases["fresh_gate"]

        self.assertEqual(inv.soft_cap, 200)
        self.assertEqual(inv.hard_cap, 260)
        self.assertEqual(chal.hard_cap, 110)
        self.assertEqual(gate.hard_cap, 25)
        self.assertLessEqual(chal.hard_cap, inv.soft_cap)
        self.assertLessEqual(chal.max_wall_s, inv.max_wall_s)

        # Exhaust soft cap with >= 2 recent verified findings -> progress extension granted
        for i in range(200):
            ok, _ = inv.charge_call(elapsed_wall_s=100.0)
            self.assertTrue(ok)
            if i in (180, 195):
                inv.record_verified_finding()
        ok, msg = inv.charge_call(elapsed_wall_s=200.0)
        self.assertTrue(ok)
        self.assertIn("EXTENDED_CAP", msg)
        self.assertEqual(inv.current_cap, 260)

    def test_straggler_wall_lease_halts_slow_falsifier(self) -> None:
        chal = P.make_leases("atomic_tools")["blind_falsifier"]
        ok, msg = chal.charge_call(elapsed_wall_s=950.0)
        self.assertFalse(ok)
        self.assertIn("WALL_BUDGET_EXHAUSTED", msg)

    def test_falsifier_gets_no_progress_extension(self) -> None:
        chal = P.make_leases("batched_tools")["blind_falsifier"]
        for _ in range(35):
            ok, _ = chal.charge_call(elapsed_wall_s=50.0)
            self.assertTrue(ok)
            chal.record_verified_finding()
        ok, msg = chal.charge_call(elapsed_wall_s=60.0)
        self.assertFalse(ok)
        self.assertIn("BUDGET_EXHAUSTED", msg)


class B2_NoEvidencePreservesStaticInvestigation(unittest.TestCase):
    def test_incident_a_skips_parallel_but_keeps_full_static_and_allows_medium(self) -> None:
        inv = P.EvidenceInventory(
            has_crash_dump=False,
            has_runtime_logs=False,
            has_traces=False,
            has_metrics=False,
            has_source_repo=True,
            ticket_text="Native UI crash at offset 0x4f1a when opening panel; no dump available.",
        )
        plan = P.server_inventory_dispatch(inv)
        self.assertEqual(plan.inventory_class, "NO_RUNTIME_EVIDENCE")
        self.assertFalse(plan.launch_parallel_falsifier)
        self.assertTrue(plan.investigator_full_static_mode)

        # Static-only verified finding can reach Medium, NEVER High!
        res_high = P.evaluate_publish_gate(
            leader_id="H1",
            chain_hash="abc",
            verified_leader_id="H1",
            verified_chain_hash="abc",
            gate_verdict="VERIFIED",
            material_flags=[],
            has_runtime_evidence=False,
            proposed_confidence="High",
            proposed_fix="none",
        )
        self.assertTrue(res_high["allow_publish"])
        self.assertEqual(res_high["final_confidence"], "Medium")
        self.assertIn("STATIC_ONLY_MAX_MEDIUM", res_high["caps_applied"])


class B3_TTLSafeLedgerWait(unittest.TestCase):
    def test_ledger_wait_clamps_strictly_below_300s_ttl_and_falls_back(self) -> None:
        should, timeout_s, action = P.ttl_safe_wait_budget(
            requested_timeout_s=270.0, waits_already_done=0, elapsed_since_last_request_s=20.0
        )
        self.assertTrue(should)
        self.assertLessEqual(timeout_s, 130.0)
        self.assertEqual(action, "WAIT_LEDGER")

        # After 2 waits -> detach & fall back to serial instead of expiring cache
        should2, timeout2, action2 = P.ttl_safe_wait_budget(
            requested_timeout_s=150.0, waits_already_done=2
        )
        self.assertFalse(should2)
        self.assertEqual(timeout2, 0.0)
        self.assertEqual(action2, "DETACH_AND_FALLBACK_SERIAL")


class B4_TrueBlindnessAndServerDerivedMission(unittest.TestCase):
    def test_blind_view_strips_h_lead_and_server_detects_mismatch_without_investigator(self) -> None:
        L = E.Ledger61(
            hypotheses=[
                A.Hypothesis("H0", "By design", "by_design", 0.35),
                A.Hypothesis("H1", "Guard bug", "defect", 0.35),
                A.Hypothesis("H2", "Upstream stale writer", "defect", 0.20),
            ]
        )
        E.ensure_unknown_hypothesis(L)
        inv = P.EvidenceInventory(
            has_runtime_logs=True,
            ticket_text="Guard rejected request carrying parameter not in active configuration.",
        )
        plan = P.server_inventory_dispatch(inv)
        self.assertTrue(plan.launch_parallel_falsifier)
        self.assertTrue(len(plan.server_mismatch_signals) >= 1)

        view = P.blind_ledger_view(L, inv.ticket_text, {"host": "node-4"}, plan)
        self.assertEqual(view["mode"], "TRUE_BLIND_VIEW")
        self.assertNotIn("leader", view)
        self.assertNotIn("H_lead", view)
        self.assertNotIn("posteriors", view)
        self.assertNotIn("findings", view)
        self.assertEqual(len(view["unranked_hypotheses"]), 3)


class B5_ServerMaterializedGateAndResolutionPublish(unittest.TestCase):
    def test_forward_single_agent_hop_always_requires_gate(self) -> None:
        req, reasons = P.gate_required(
            proposed_confidence="Medium",
            proposed_fix_decision="none",
            leader_switched=False,
            winning_hop_authors={"F1": {"investigator"}, "F2": {"investigator", "blind_falsifier"}},
        )
        self.assertTrue(req)
        self.assertTrue(any("single_agent_unchecked_hops:F1" in r for r in reasons))

    def test_server_materializes_surrounding_code_context(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            f = root / "src" / "Guard.java"
            f.parent.mkdir(parents=True)
            f.write_text("\n".join(f"line {i}" for i in range(1, 101)), encoding="utf-8")
            pkt = P.materialize_gate_packet(
                leader_id="H2",
                chain_finding_ids=["c1"],
                receipts={"c1": "raw immutable log line"},
                pinned_sites=["src/Guard.java:50-52@deadbeef"],
                repo_root=root,
                context_lines=30,
            )
            self.assertEqual(pkt["materialized_by"], "mcp_server")
            ex = pkt["pinned_code_excerpts"][0]["server_excerpt"]
            self.assertIn("  20: line 20", ex)
            self.assertIn("  82: line 82", ex)

    def test_unresolved_flag_blocks_publish_and_gate_abstention_forbids_fix(self) -> None:
        open_flag = P.MaterialFlag(id="fl1", verdict="OPEN_CAUSAL_HOP", hop="F3", status="open")
        blocked = P.evaluate_publish_gate(
            leader_id="H2", chain_hash="h2",
            verified_leader_id="H2", verified_chain_hash="h2",
            gate_verdict="VERIFIED", material_flags=[open_flag],
            has_runtime_evidence=True, proposed_confidence="High", proposed_fix="firm",
        )
        self.assertFalse(blocked["allow_publish"])
        self.assertIn("UNRESOLVED_MATERIAL_FLAGS", blocked["reason"])

        # Now resolve flag, but Gate abstains on budget cap -> Medium + fix_decision: none
        open_flag.status = "resolved"
        open_flag.resolution_call_id = "call_inv_099"
        abstained = P.evaluate_publish_gate(
            leader_id="H2", chain_hash="h2",
            verified_leader_id="H2", verified_chain_hash="h2",
            gate_verdict="UNVERIFIED_BUDGET_CAP", material_flags=[open_flag],
            has_runtime_evidence=True, proposed_confidence="High", proposed_fix="firm",
        )
        self.assertTrue(abstained["allow_publish"])
        self.assertEqual(abstained["final_confidence"], "Medium")
        self.assertEqual(abstained["final_fix_decision"], "none")


class B6_ServerRivalPromotionOnMerge(unittest.TestCase):
    def test_falsifier_verified_finding_promotes_rival_over_investigator_leader(self) -> None:
        L = E.Ledger61(
            hypotheses=[
                A.Hypothesis("H0", "By design", "by_design", 0.35),
                A.Hypothesis("H1", "Guard bug", "defect", 0.35),
                A.Hypothesis("H2", "Upstream stale writer", "defect", 0.20),
            ]
        )
        E.ensure_unknown_hypothesis(L)
        p_inv = A.Probe("P1", "code", "Guard rejected?", {"H0": "no", "H1": "yes", "H2": "yes", E.UNKNOWN_HYP_ID: "unsure"}, "strong", 2.0)
        p_chal = A.Probe("P2", "code", "Upstream poisoned state?", {"H0": "no", "H1": "no", "H2": "yes", E.UNKNOWN_HYP_ID: "unsure"}, "strong", 2.0)
        L.probes[p_inv.id] = p_inv
        L.probes[p_chal.id] = p_chal
        L.findings.append(A.Finding("F1", "P1", "yes", "guard rejected", "c1", "incident_observed"))
        self.assertEqual(E.leader_of(L), "H1")

        # Falsifier posts verified upstream-writer finding -> server promotes H2 automatically!
        L.findings.append(A.Finding("V1", "P2", "yes", "upstream writer overwrote state", "c2", "code_behaviour"))
        res = P.promote_rival_on_merge(L, investigator_leader_id="H1")
        self.assertTrue(res["rival_promoted"])
        self.assertEqual(res["merged_leader"], "H2")
        self.assertTrue(res["requires_fresh_gate"])


if __name__ == "__main__":
    unittest.main()
