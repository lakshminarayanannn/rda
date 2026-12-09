"""Incident C ("guard rejects a replayed parameter"), replayed as a ledger under A6 and A6.1.

Generic reconstruction from the shadow-mode write-up: the hypotheses, probes, and outcomes follow
the published timeline. Literals are illustrative.

Run from repository root:
    python3 rca_a6_hybrid/simulation/incident_c_replay.py
"""
from __future__ import annotations

import sys
from pathlib import Path

_PACKAGE_PARENT = Path(__file__).resolve().parents[1]
if str(_PACKAGE_PARENT) not in sys.path:
    sys.path.insert(0, str(_PACKAGE_PARENT))

from mcp_server.policies import a6_1_engine as E  # noqa: E402
from mcp_server.policies import a6_engine as A  # noqa: E402
from mcp_server.policies.a6_engine import Finding, Hypothesis, Probe, posterior  # noqa: E402


def P(pid, cap, q, preds, strength="strong", cost=1.0, **kw):
    return Probe(id=pid, capability=cap, question=q, predictions=preds, strength=strength, cost_calls=cost, **kw)


def F(fid, pid, outcome, literal, cls, call):
    return Finding(id=fid, probe_id=pid, outcome=outcome, literal=literal, call_id=call, cls=cls, verified=True)


def first_pass(record_value_fact: bool) -> E.Ledger61:
    L = E.Ledger61(hypotheses=[
        Hypothesis("H0", "Guard correctly rejects a request carrying a parameter absent from the active configuration; not a defect", "by_design", 0.62),
        Hypothesis("H1", "Guard is evaluated before the active configuration is applied (ordering defect)", "defect", 0.12),
        Hypothesis("H2", "An earlier operation copies the parameter into shared state and the later request replays the stale value", "defect", 0.10),
        Hypothesis("H3", "The active configuration omits the parameter by mistake", "config", 0.16),
    ])
    L.build_window = ("build-412", "build-415")
    L.revisions = {"guard": "3f9a2c1", "session-state": "3f9a2c1"}
    probes = [
        P("p_reject", "log_query", "Did the guard reject the request citing the parameter?", dict(H0="yes", H1="yes", H2="yes", H3="yes")),
        P("p_cfg_absent", "config_read", "Is the parameter absent from the active configuration at onset?", dict(H0="yes", H1="unsure", H2="yes", H3="yes")),
        P("p_order", "code_trace", "Is the guard evaluated after configuration load completes?", dict(H0="yes", H1="no", H2="yes", H3="yes"), cost=8),
        P("p_guard_code", "code_trace", "Does the guard reject any parameter not in the active configuration?", dict(H0="yes", H1="yes", H2="yes", H3="yes"), cost=8,
          code_ref="guard/param_check.py:40-58@3f9a2c1", satisfies=("code_site",)),
        P("p_intent", "code_trace", "Is rejecting unknown parameters documented or tested as intended?", dict(H0="yes", H1="unsure", H2="yes", H3="yes"), cost=6, satisfies=("intent",)),
        P("p_cfg_change", "code_history", "Did the configured parameter list change before onset?", dict(H0="no", H1="unsure", H2="no", H3="yes"), cost=2,
          code_ref="config/active_params.yaml", satisfies=("attribution",)),
    ]
    for p in probes:
        L.probes[p.id] = p
    L.findings += [
        F("f1", "p_reject", "yes", "REJECTED: parameter 'mode_x' not in active configuration", "incident_observed", "c11"),
        F("f2", "p_cfg_absent", "yes", "active_params: [rate, depth, window]", "incident_observed", "c14"),
        F("f3", "p_order", "yes", "apply_config(); ...; guard.check(req)", "code_behaviour", "c19"),
        F("f4", "p_guard_code", "yes", "if k not in active: raise Rejected(k)", "code_behaviour", "c22"),
        F("f5", "p_intent", "yes", "# reject unknown params by design (safety)", "code_behaviour", "c25"),
        F("f6", "p_cfg_change", "no", "no commits to active_params.yaml in window", "code_behaviour", "c27"),
    ]
    if record_value_fact:
        L.value_facts.append(E.ValueFact("mode_x", "mode_x=legacy", None, "f2"))
    return L


def fmt(post):
    return " / ".join(f"{h} {p:.3f}" for h, p in sorted(post.items()))


def provenance_findings(L):
    E.set_predictions(L, "prov_last_write:mode_x", dict(H0="no", H1="unsure", H2="yes", H3="unsure"))
    E.set_predictions(L, "prov_writer_code:mode_x", dict(H0="no", H1="no", H2="yes", H3="no"))
    L.probes["prov_writer_code:mode_x"].code_ref = "session/state_copy.py:112-130@3f9a2c1"
    L.probes["prov_writer_code:mode_x"].satisfies = ("input_provenance", "input_provenance:mode_x", "code_site")
    L.findings.append(F("f7", "prov_last_write:mode_x", "yes", "state.write mode_x=legacy (op 3 of 3, 41 s before rejection)", "incident_observed", "c31"))
    L.findings.append(F("f8", "prov_writer_code:mode_x", "yes", "shared[k] = prev_op.params[k]  # copied for replay", "code_behaviour", "c34"))


def v_chain(L):
    return [f.id for f in E.chain_of(L, E.leader_of(L))]


def main():
    print("== A. What happened: A6 rules, value mismatch noted only as a gap ==")
    L = first_pass(record_value_fact=False)
    print("first pass:", fmt(posterior(L)), "|", A.should_stop(L))
    v = E.submit_verification(L, "H0", [
        E.HopCheck("f5", "DISPUTED", note="intent comment covers unknown params, not replayed ones"),
        E.HopCheck("f3", "SUPPORTED"),
    ])
    print("verifier overall (server-computed):", v.overall)
    # Investigator 'adopts' verifier's rival H1 with new reads and NO re-verification.
    L.probes["p_early"] = Probe(id="p_early", capability="log_query", question="Is a guard check logged before config-applied on any path?",
                                predictions=dict(H0="no", H1="yes", H2="no", H3="unsure"), strength="strong", cost_calls=1)
    L.findings.append(F("f9", "p_early", "yes", "guard.check t=10:02:11.204; config-applied t=10:02:11.209", "incident_observed", "c40"))
    L.probes["p_async_cfg"] = Probe(id="p_async_cfg", capability="code_trace", question="Is config-applied emitted asynchronously after request dispatch?",
                                    predictions=dict(H0="no", H1="yes", H2="no", H3="unsure"), strength="strong", cost_calls=6)
    L.findings.append(F("f11", "p_async_cfg", "yes", "loop.call_soon(apply_config)", "code_behaviour", "c44"))
    L.probes["p_startup"] = Probe(id="p_startup", capability="log_query", question="Did every rejection hit a request dispatched within 10 ms of start-up?",
                                  predictions=dict(H0="no", H1="yes", H2="unsure", H3="unsure"), strength="weak", cost_calls=1)
    L.findings.append(F("f12", "p_startup", "yes", "3/3 rejected requests dispatched <10 ms after start", "incident_observed", "c47"))
    L.findings[[f.id for f in L.findings].index("f3")].verified = False
    stop = A.should_stop(L)[0]
    print("after adopting rival:", fmt(posterior(L)), "| leader", E.leader_of(L))
    print("  A6   confidence:", A.compute_confidence(L, stop)[0], "with verifier verdict", L.verifier_verdict,
          "(one global field, so H1 inherits the verdict given to H0)")
    print("  A6.1 confidence:", E.compute_confidence61(L, stop)[0], "| fix:", E.fix_decision(L, stop))
    print("  A6.1 next action:", E.repair_plan(L)["action"])

    print("\n== B. A6.1, value mismatch recorded as a ValueFact (change C2) ==")
    L = first_pass(record_value_fact=True)
    print("first pass:", fmt(posterior(L)), "| A6:", A.should_stop(L)[0], "| A6.1:", E.should_stop61(L))
    provenance_findings(L)
    print("after provenance:", fmt(posterior(L)), "| A6.1:", E.should_stop61(L))
    E.set_predictions(L, "auto_attr:session/state_copy.py:112-130", dict(H0="unsure", H1="unsure", H2="yes", H3="unsure"))
    L.findings.append(F("f10", "auto_attr:session/state_copy.py:112-130", "yes", "a81c0de 'replay previous op params' (build-414)", "code_behaviour", "c37"))
    stop = E.should_stop61(L)
    print("after attribution:", fmt(posterior(L)), "|", stop)
    v = E.submit_verification(L, "H2", [E.HopCheck(fid, "SUPPORTED") for fid in v_chain(L)])
    print("verifier:", v.overall, "| confidence:", E.compute_confidence61(L, stop[0]), "| fix:", E.fix_decision(L, stop[0])[0])

    print("\n== C. A6.1, mismatch missed by the investigator, caught by the verifier as an OPEN hop (change C1) ==")
    L = first_pass(record_value_fact=False)
    L.value_facts.append(E.ValueFact("mode_x", "mode_x=legacy", None, "f2"))
    E.derive_obligation_probes(L)
    E.set_predictions(L, "prov_last_write:mode_x", dict(H0="no", H1="unsure", H2="yes", H3="unsure"))
    E.set_predictions(L, "prov_writer_code:mode_x", dict(H0="no", H1="no", H2="yes", H3="no"))
    v = E.submit_verification(L, "H0", [
        E.HopCheck("missing:value_origin", "OPEN", probe_id="prov_writer_code:mode_x"),
        E.HopCheck("f5", "DISPUTED"),
    ])
    print("verifier overall:", v.overall, "| downgraded:", v.downgraded)
    plan = E.repair_plan(L)
    print("repair plan:", plan["action"], plan.get("probes"), "lease", plan.get("lease_calls"))
    E.begin_repair_round(L)
    provenance_findings(L)
    print("after round 1:", fmt(posterior(L)), "|", E.should_stop61(L))
    if "auto_attr:session/state_copy.py:112-130" in L.probes:
        E.set_predictions(L, "auto_attr:session/state_copy.py:112-130", dict(H0="unsure", H1="unsure", H2="yes", H3="unsure"))
        L.findings.append(F("f10", "auto_attr:session/state_copy.py:112-130", "yes", "a81c0de 'replay previous op params' (build-414)", "code_behaviour", "c37"))
    stop = E.should_stop61(L)
    print("status:", E.verification_status(L)[0], "| next:", E.repair_plan(L)["action"], "| confidence now:", E.compute_confidence61(L, stop[0])[0])
    v = E.submit_verification(L, "H2", [E.HopCheck(fid, "SUPPORTED") for fid in v_chain(L)])
    print("re-verified:", v.overall, "| confidence:", E.compute_confidence61(L, stop[0])[0], "| fix:", E.fix_decision(L, stop[0])[0])
    print("\n--- rendered report (C) ---")
    print(E.render_report61(L, stop[0]))


if __name__ == "__main__":
    main()
