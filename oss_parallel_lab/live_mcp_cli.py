#!/usr/bin/env python3
"""
Real MCP-style CLI used by live concurrent LLM subagents.

Enforces:
- Hard server-side per-agent call caps (returns BUDGET_EXHAUSTED)
- 8 KB result truncation (forces targeted queries over 1M-line logs & 5,358-file repos)
- Replay cutoff (zero access to gold blocks, fix commits, or ground-truth folder names)
- Mechanical blindness for Arm 2 Blind Parallel Falsifier (`read_ledger --blind`)
- Duplicate-read detection between Investigator & Verifier
- Live HTTP POST streaming of every real LLM tool call to http://127.0.0.1:8765
"""

from __future__ import annotations

import argparse
import fcntl
import json
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
from typing import Any

LAB_ROOT = Path(__file__).resolve().parent
SESSIONS_DIR = LAB_ROOT / "live_sessions"
SESSIONS_DIR.mkdir(parents=True, exist_ok=True)
DASHBOARD_URL = os.environ.get("RCA_DASHBOARD_URL", "http://127.0.0.1:8765")
RESULT_CAP = 8000

# Real measured platform physics (projected xhigh cost/time from actual LLM tool counts)
PRICE_OUT_PER_M = 12.80
PRICE_CW_PER_M = 3.20
PRICE_CR_PER_M = 0.128
COLD_PREFIX_TOK = 28_000
CTX_GROWTH_PER_CALL = 3_400
MEAN_OUT_PER_CALL = 1_720
CALL_OVERHEAD_S = 2.63
MS_PER_OUT_TOK = 0.00627

LIVE_CASES: dict[str, dict[str, Any]] = {
    "kafka-17062-1m": {
        "id": "kafka-17062-1m",
        "kind": "code_and_log",
        "title": "Apache Kafka 3.8.0 (5,358 files) + 1,000,011-line broker log",
        "repo_dir": str(LAB_ROOT / "repos" / "kafka-3.8.0"),
        "log_file": str(LAB_ROOT / "kafka_1m.log"),
        "ticket": {
            "incident_id": "INC-KAFKA-TS-01",
            "system": "Apache Kafka 3.8.0 (Tiered Storage enabled)",
            "repo_scale": "5,358 Java/Scala files (pre-fix release 3.8.0)",
            "log_scale": "1,000,011 broker log lines (155.1 MB) in kafka_1m.log",
            "symptom": (
                "A topic `bug-ts` is configured with tiered storage: retention.bytes=4294967296 (4GB), "
                "local.retention.bytes=1073741824 (1GB), segment.bytes=1073741824 (1GB). "
                "When the remote storage backend became temporarily unavailable and threw errors during segment upload, "
                "Kafka unexpectedly deleted ALL older healthy remote segments and eventually dropped the local segment too "
                "— causing total data loss, even though we expected it to simply pause remote writes and keep data within retention. "
                "Find ALL root-cause code blocks (file, method, exact line ranges) responsible for this bug and prove the exact mechanism from the 1M-line log and source code."
            ),
        },
        "gold_blocks": [
            {
                "file": "core/src/main/java/kafka/log/remote/RemoteLogManager.java",
                "function": "RemoteLogManager.RLMTask.copyLogSegment",
                "start_line": 874,
                "end_line": 875,
            },
            {
                "file": "core/src/main/java/kafka/log/remote/RemoteLogManager.java",
                "function": "RemoteLogManager.RLMTask.buildRetentionSizeData",
                "start_line": 1314,
                "end_line": 1318,
            },
        ],
    },
    "rcaeval-1.4m": {
        "id": "rcaeval-1.4m",
        "kind": "telemetry",
        "title": "RCAEval TrainTicket (1,153,677 spans + 266,174 logs + 372 metrics)",
        "duckdb_path": str(LAB_ROOT / "rcaeval_blind_01" / "telemetry.duckdb"),
        "ticket": {
            "incident_id": "INC-MS-1.4M-01",
            "system": "TrainTicket Microservice Cluster (46 containers, 27 traced services)",
            "telemetry_scale": (
                "1,153,677 distributed trace spans (`traces` table), "
                "266,174 container log lines (`logs` table), "
                "1,441 metric snapshots x 372 columns (`metrics` table). "
                "Time window: epoch seconds 1705921145 to 1705922585 (traces.startTimeMillis in ms)."
            ),
            "symptom": (
                "Users reported sudden severe latency degradation on TrainTicket requests mid-window "
                "(somewhere between epoch 1705921145 and 1705922585). Note: several unrelated services emit routine error logs! "
                "Determine: (1) the EXACT root-cause microservice name, (2) the EXACT fault type "
                "(cpu | mem | disk | delay | loss), (3) the approximate onset epoch timestamp, "
                "(4) proof ruling out noisy red-herring services in logs and ruling out rival fault types via metrics/traces."
            ),
            "tables": {
                "logs": "timestamp (epoch s), container_name, message",
                "traces": "time, traceID, spanID, serviceName, methodName, operationName, parentSpanID, startTimeMillis (epoch ms), startTime, duration (microseconds), statusCode",
                "metrics": "time (epoch s), plus 371 columns like `<service>_cpu`, `<service>_mem`, `<service>_diskio`, `<service>_latency`, `<service>_socket`, etc.",
            },
        },
        "gold_telemetry": {
            "root_service": "ts-auth-service",
            "fault_type": "delay",
            "inject_time": 1705921865,
        },
    },
}


def post_dashboard(path: str, payload: dict[str, Any]) -> None:
    try:
        req = urllib.request.Request(
            f"{DASHBOARD_URL}{path}",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=2.0):
            pass
    except Exception:
        pass


def session_path(sid: str) -> Path:
    return SESSIONS_DIR / f"{sid}.json"


def update_session(sid: str, mutator) -> Any:
    sp = session_path(sid)
    lock_path = SESSIONS_DIR / f"{sid}.lock"
    with open(lock_path, "a+") as lf:
        fcntl.flock(lf.fileno(), fcntl.LOCK_EX)
        try:
            state = json.loads(sp.read_text(encoding="utf-8"))
            res = mutator(state)
            sp.write_text(json.dumps(state, indent=2), encoding="utf-8")
            return res
        finally:
            fcntl.flock(lf.fileno(), fcntl.LOCK_UN)


def cap_text(txt: str) -> tuple[str, bool]:
    if len(txt) <= RESULT_CAP:
        return txt, False
    return txt[:RESULT_CAP] + f"\n...[TRUNCATED AT {RESULT_CAP} CHARS — narrow your query]", True


def projected_xhigh_cost(calls: int, sessions: int = 1) -> dict[str, float]:
    if calls <= 0:
        return {"output": 0.0, "cache_write": 0.0, "cache_read": 0.0, "total": 0.0, "est_min": 0.0}
    out_tok = calls * MEAN_OUT_PER_CALL
    cw_tok = sessions * COLD_PREFIX_TOK + calls * CTX_GROWTH_PER_CALL
    # N * P + N*(N-1)/2 * g
    cr_tok = calls * COLD_PREFIX_TOK + (calls * (calls - 1) // 2) * CTX_GROWTH_PER_CALL
    c_out = (out_tok / 1e6) * PRICE_OUT_PER_M
    c_cw = (cw_tok / 1e6) * PRICE_CW_PER_M
    c_cr = (cr_tok / 1e6) * PRICE_CR_PER_M
    sec = calls * (CALL_OVERHEAD_S + MS_PER_OUT_TOK * MEAN_OUT_PER_CALL)
    return {
        "output": round(c_out, 3),
        "cache_write": round(c_cw, 3),
        "cache_read": round(c_cr, 3),
        "total": round(c_out + c_cw + c_cr, 3),
        "est_min": round(sec / 60.0, 2),
    }


def cmd_init(args: argparse.Namespace) -> None:
    if args.case not in LIVE_CASES:
        raise SystemExit(f"Unknown case {args.case}")
    now = time.time()
    state = {
        "session_id": args.session,
        "case_id": args.case,
        "arm_id": args.arm,
        "arm_label": args.arm_label or args.arm,
        "started_at": now,
        "status": "running",
        "caps": {"investigator": args.inv_cap, "verifier": args.ver_cap},
        "calls": {"investigator": 0, "verifier": 0},
        "active_s": {"investigator": 0.0, "verifier": 0.0},
        "last_call_at": {"investigator": now, "verifier": now},
        "call_seq": 0,
        "seen_signatures": {"investigator": [], "verifier": []},
        "duplicate_reads_by_verifier": 0,
        "findings": [],
        "value_facts": [],
        "flags": [],
        "pinned_sites": [],
        "leader_name": "",
        "events": [],
        "final": None,
    }
    session_path(args.session).write_text(json.dumps(state, indent=2), encoding="utf-8")
    post_dashboard(
        "/api/live/init",
        {
            "session_id": args.session,
            "case_id": args.case,
            "case_title": LIVE_CASES[args.case]["title"],
            "arm_id": args.arm,
            "arm_label": state["arm_label"],
            "caps": state["caps"],
        },
    )
    print(json.dumps({"ok": True, "session_id": args.session, "case": args.case, "arm": args.arm}))


def check_and_charge(sid: str, agent: str, tool: str, sig: str) -> tuple[bool, str, float]:
    def _mut(st: dict[str, Any]):
        if st["calls"][agent] >= st["caps"][agent]:
            return False, f"BUDGET_EXHAUSTED ({agent} reached hard cap {st['caps'][agent]})", 0.0
        st["calls"][agent] += 1
        st["call_seq"] += 1
        cid = f"live_{agent[:3]}_{st['call_seq']:03d}"
        if agent == "verifier" and sig and sig in st["seen_signatures"]["investigator"]:
            st["duplicate_reads_by_verifier"] += 1
        if sig and sig not in st["seen_signatures"][agent]:
            st["seen_signatures"][agent].append(sig)
        rel_s = round(time.time() - st["started_at"], 2)
        st["last_call_at"][agent] = time.time()
        return True, cid, rel_s

    return update_session(sid, _mut)


def finish_call_event(
    sid: str,
    agent: str,
    cid: str,
    tool: str,
    label: str,
    start_s: float,
    tool_ms: float,
    output: str,
    category: str = "code",
    note: str = "",
) -> None:
    def _mut(st: dict[str, Any]):
        end_s = round(time.time() - st["started_at"], 2)
        st["active_s"][agent] = round(st["active_s"][agent] + max(0.5, end_s - start_s), 2)
        ev = {
            "type": "agent_step_done",
            "agent": agent,
            "category": category,
            "label": label,
            "note": note,
            "wasted": False,
            "start_s": start_s,
            "end_s": max(start_s + 0.4, end_s),
            "calls_equiv": 1,
            "call_id": cid,
            "tool": tool,
            "real_tool_ms": round(tool_ms, 1),
            "output_preview": output[:1800],
            "sim_s": end_s,
            "live_real_llm": True,
        }
        st["events"].append(ev)
        inv_p = projected_xhigh_cost(st["calls"]["investigator"], 1)
        ver_p = projected_xhigh_cost(st["calls"]["verifier"], 1 if st["calls"]["verifier"] else 0)
        return ev, {
            "wall_s": end_s,
            "inv_calls": st["calls"]["investigator"],
            "inv_cap": st["caps"]["investigator"],
            "ver_calls": st["calls"]["verifier"],
            "ver_cap": st["caps"]["verifier"],
            "dup_reads": st["duplicate_reads_by_verifier"],
            "proj_xhigh_cost": round(inv_p["total"] + ver_p["total"], 2),
            "proj_inv_min": inv_p["est_min"],
            "proj_ver_min": ver_p["est_min"],
            "findings_count": len(st["findings"]),
            "flags_count": len(st["flags"]),
            "leader_name": st["leader_name"],
            "pinned_sites": st["pinned_sites"],
        }

    ev, meta = update_session(sid, _mut)
    post_dashboard("/api/live/event", {"session_id": sid, "event": ev, "meta": meta})


def run_duckdb_query(duckdb_path: str, sql: str) -> str:
    # Block writes / pragma / copy / external file reads
    low = sql.strip().lower()
    if not (low.startswith("select") or low.startswith("with") or low.startswith("describe") or low.startswith("show")):
        return "ERROR: Only read-only SELECT/WITH/DESCRIBE/SHOW queries are allowed."
    for bad in ("insert ", "update ", "delete ", "drop ", "create ", "copy ", "attach ", "read_csv", "read_parquet", "read_text"):
        if bad in low:
            return f"ERROR: Forbidden SQL clause: {bad.strip()}"
    code = (
        "import duckdb, json, sys\n"
        "con = duckdb.connect(sys.argv[1], read_only=True)\n"
        "cur = con.execute(sys.argv[2])\n"
        "cols = [d[0] for d in cur.description]\n"
        "rows = cur.fetchmany(60)\n"
        "print(' | '.join(cols))\n"
        "print('-' * min(120, len(' | '.join(cols))))\n"
        "for r in rows:\n"
        "    print(' | '.join(str(x) for x in r))\n"
        "if len(rows) == 60:\n"
        "    print('...[showing first 60 rows; add LIMIT/GROUP BY]')\n"
    )
    proc = subprocess.run(
        ["/Users/lakshminarayanan/.local/bin/uv", "run", "--with", "duckdb", "python3", "-c", code, duckdb_path, sql],
        capture_output=True,
        text=True,
        timeout=25,
    )
    if proc.returncode != 0:
        return f"SQL ERROR:\n{proc.stderr[-1500:]}"
    return proc.stdout


def main() -> None:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_init = sub.add_parser("init")
    p_init.add_argument("--session", required=True)
    p_init.add_argument("--case", required=True)
    p_init.add_argument("--arm", required=True)
    p_init.add_argument("--arm-label", default="")
    p_init.add_argument("--inv-cap", type=int, default=20)
    p_init.add_argument("--ver-cap", type=int, default=15)

    def add_common(p: argparse.ArgumentParser) -> None:
        p.add_argument("--session", required=True)
        p.add_argument("--agent", choices=["investigator", "verifier"], required=True)

    p_tkt = sub.add_parser("read_ticket")
    add_common(p_tkt)

    p_log = sub.add_parser("query_logs")
    add_common(p_log)
    p_log.add_argument("--pattern", required=True)
    p_log.add_argument("--limit", type=int, default=20)

    p_cs = sub.add_parser("code_search")
    add_common(p_cs)
    p_cs.add_argument("--pattern", required=True)
    p_cs.add_argument("--subdir", default="")
    p_cs.add_argument("--limit", type=int, default=25)

    p_rc = sub.add_parser("read_code")
    add_common(p_rc)
    p_rc.add_argument("--path", required=True)
    p_rc.add_argument("--start", type=int, required=True)
    p_rc.add_argument("--end", type=int, required=True)

    p_sql = sub.add_parser("query_sql")
    add_common(p_sql)
    p_sql.add_argument("--sql", required=True)
    p_sql.add_argument("--note", default="")

    p_rf = sub.add_parser("record_finding")
    add_common(p_rf)
    p_rf.add_argument("--id", required=True)
    p_rf.add_argument("--summary", required=True)
    p_rf.add_argument("--call-id", required=True)
    p_rf.add_argument("--site", default="")
    p_rf.add_argument("--value-fact", default="")
    p_rf.add_argument("--leader", default="")

    p_rl = sub.add_parser("read_ledger")
    add_common(p_rl)
    p_rl.add_argument("--blind", action="store_true")

    p_fl = sub.add_parser("post_flag")
    add_common(p_fl)
    p_fl.add_argument("--verdict", required=True)
    p_fl.add_argument("--hop", required=True)
    p_fl.add_argument("--probe", required=True)
    p_fl.add_argument("--detail", required=True)

    p_fin = sub.add_parser("finalize")
    add_common(p_fin)
    p_fin.add_argument("--leader", required=True)
    p_fin.add_argument("--confidence", choices=["Low", "Medium", "High"], required=True)
    p_fin.add_argument("--sites", default="")
    p_fin.add_argument("--service", default="")
    p_fin.add_argument("--fault-type", default="")
    p_fin.add_argument("--onset", type=int, default=0)
    p_fin.add_argument("--summary", required=True)

    args = ap.parse_args()
    if args.cmd == "init":
        return cmd_init(args)

    st = json.loads(session_path(args.session).read_text(encoding="utf-8"))
    case = LIVE_CASES[st["case_id"]]

    if args.cmd == "read_ticket":
        ok, cid, s0 = check_and_charge(args.session, args.agent, "read_ticket", "ticket")
        if not ok:
            print(cid); return
        t0 = time.perf_counter()
        out, _ = cap_text(json.dumps(case["ticket"], indent=2))
        finish_call_event(args.session, args.agent, cid, "read_ticket", "read_ticket (stripped replay-safe)", s0, (time.perf_counter()-t0)*1000, out, "log")
        print(f"[{cid}]\n{out}")
        return

    if args.cmd == "query_logs":
        sig = f"log:{args.pattern}"
        ok, cid, s0 = check_and_charge(args.session, args.agent, "query_logs", sig)
        if not ok:
            print(cid); return
        t0 = time.perf_counter()
        if case["kind"] == "code_and_log":
            proc = subprocess.run(
                ["rg", "-n", "-i", "-m", str(args.limit), args.pattern, case["log_file"]],
                capture_output=True, text=True, timeout=15,
            )
            lines = proc.stdout.splitlines()
            raw = f"[file=kafka_1m.log (1,000,011 lines / 155 MB) | pattern={args.pattern!r} | shown={len(lines)}]\n" + ("\n".join(lines) if lines else "(0 matches)")
        else:
            esc = args.pattern.replace("'", "''")
            sql = f"SELECT timestamp, container_name, message FROM logs WHERE regexp_matches(lower(message), lower('{esc}')) LIMIT {args.limit}"
            raw = run_duckdb_query(case["duckdb_path"], sql)
        out, _ = cap_text(raw)
        cat = "rival" if args.agent == "verifier" and "blind" in st["arm_id"] else ("verify" if args.agent == "verifier" else "log")
        finish_call_event(args.session, args.agent, cid, "query_logs", f"query_logs({args.pattern[:36]})", s0, (time.perf_counter()-t0)*1000, out, cat)
        print(f"[{cid}]\n{out}")
        return

    if args.cmd == "code_search":
        sig = f"cs:{args.pattern}:{args.subdir}"
        ok, cid, s0 = check_and_charge(args.session, args.agent, "code_search", sig)
        if not ok:
            print(cid); return
        t0 = time.perf_counter()
        target = Path(case["repo_dir"]) / args.subdir if args.subdir else Path(case["repo_dir"])
        proc = subprocess.run(
            ["rg", "-n", "-m", "5", args.pattern, str(target)],
            capture_output=True, text=True, timeout=15,
        )
        lines = [ln.replace(case["repo_dir"] + "/", "") for ln in proc.stdout.splitlines()][: args.limit]
        raw = f"[repo=kafka-3.8.0 (5,358 files) | pattern={args.pattern!r} | shown={len(lines)}]\n" + ("\n".join(lines) if lines else "(0 matches)")
        out, _ = cap_text(raw)
        cat = "rival" if args.agent == "verifier" and "blind" in st["arm_id"] else ("verify" if args.agent == "verifier" else "code")
        finish_call_event(args.session, args.agent, cid, "code_search", f"code_search({args.pattern[:34]})", s0, (time.perf_counter()-t0)*1000, out, cat)
        print(f"[{cid}]\n{out}")
        return

    if args.cmd == "read_code":
        sig = f"rc:{args.path}:{args.start}-{args.end}"
        ok, cid, s0 = check_and_charge(args.session, args.agent, "read_code", sig)
        if not ok:
            print(cid); return
        t0 = time.perf_counter()
        repo = Path(case["repo_dir"]).resolve()
        fp = (repo / args.path).resolve()
        if not str(fp).startswith(str(repo)) or not fp.exists():
            raw = f"ERROR: file not found: {args.path}"
        else:
            all_lines = fp.read_text(encoding="utf-8", errors="replace").splitlines()
            s = max(1, args.start)
            e = min(len(all_lines), args.end)
            body = "\n".join(f"{i:4d}: {all_lines[i-1]}" for i in range(s, e + 1))
            raw = f"[site={args.path}:{s}-{e} | total_lines={len(all_lines)}]\n{body}"
        out, _ = cap_text(raw)
        cat = "rival" if args.agent == "verifier" and "blind" in st["arm_id"] else ("verify" if args.agent == "verifier" else "code")
        finish_call_event(args.session, args.agent, cid, "read_code", f"read_code({Path(args.path).name}:{args.start}-{args.end})", s0, (time.perf_counter()-t0)*1000, out, cat)
        print(f"[{cid}]\n{out}")
        return

    if args.cmd == "query_sql":
        sig = f"sql:{' '.join(args.sql.split())[:120]}"
        ok, cid, s0 = check_and_charge(args.session, args.agent, "query_sql", sig)
        if not ok:
            print(cid); return
        t0 = time.perf_counter()
        raw = run_duckdb_query(case["duckdb_path"], args.sql)
        out, _ = cap_text(raw)
        cat = "rival" if args.agent == "verifier" and "blind" in st["arm_id"] else ("verify" if args.agent == "verifier" else "log")
        lbl = args.note[:42] if args.note else f"SQL: {args.sql.strip()[:38]}"
        finish_call_event(args.session, args.agent, cid, "query_sql", lbl, s0, (time.perf_counter()-t0)*1000, out, cat, note=args.sql[:140])
        print(f"[{cid}]\n{out}")
        return

    if args.cmd == "record_finding":
        def _mut(s: dict[str, Any]):
            f = {
                "id": args.id,
                "agent": args.agent,
                "call_id": args.call_id,
                "summary": args.summary,
                "site": args.site,
                "t_s": round(time.time() - s["started_at"], 2),
            }
            s["findings"].append(f)
            if args.site and args.site not in s["pinned_sites"]:
                s["pinned_sites"].append(args.site)
            if args.leader:
                s["leader_name"] = args.leader
            if args.value_fact and "|" in args.value_fact:
                parts = args.value_fact.split("|", 2)
                s["value_facts"].append({"key": parts[0], "observed": parts[1], "configured": parts[2] if len(parts) > 2 else ""})
            return f

        f = update_session(args.session, _mut)
        post_dashboard("/api/live/event", {
            "session_id": args.session,
            "event": {
                "type": "ledger_finding",
                "agent": args.agent,
                "finding_id": f["id"],
                "probe_id": f["id"],
                "question": f["summary"],
                "outcome": "yes",
                "cls": "incident_observed",
                "call_id": f["call_id"],
                "literal": f["site"] or f["summary"],
                "sim_s": f["t_s"],
            },
        })
        print(json.dumps({"recorded": f["id"], "site": f["site"]}))
        return

    if args.cmd == "read_ledger":
        st_now = json.loads(session_path(args.session).read_text(encoding="utf-8"))
        if args.blind:
            view = {
                "mode": "BLIND_FALSIFIER_VIEW (Investigator prose hidden)",
                "leader_name": st_now["leader_name"],
                "value_facts": st_now["value_facts"],
                "pinned_sites_claimed": st_now["pinned_sites"],
                "flags": st_now["flags"],
                "findings_count": len(st_now["findings"]),
            }
        else:
            view = {
                "mode": "FULL_LEDGER_VIEW",
                "leader_name": st_now["leader_name"],
                "value_facts": st_now["value_facts"],
                "pinned_sites": st_now["pinned_sites"],
                "findings": st_now["findings"],
                "flags": st_now["flags"],
                "calls": st_now["calls"],
                "caps": st_now["caps"],
            }
        print(json.dumps(view, indent=2))
        return

    if args.cmd == "post_flag":
        def _mut(s: dict[str, Any]):
            fl = {
                "agent": args.agent,
                "verdict": args.verdict,
                "hop": args.hop,
                "probe": args.probe,
                "detail": args.detail,
                "sim_s": round(time.time() - s["started_at"], 2),
            }
            s["flags"].append(fl)
            return fl

        fl = update_session(args.session, _mut)
        post_dashboard("/api/live/event", {"session_id": args.session, "event": {"type": "verifier_flag", **fl}})
        print(json.dumps({"posted_flag": fl["verdict"], "hop": fl["hop"]}))
        return

    if args.cmd == "finalize":
        sites = [x.strip() for x in args.sites.split(",") if x.strip()]
        def _mut(s: dict[str, Any]):
            for x in sites:
                if x not in s["pinned_sites"]:
                    s["pinned_sites"].append(x)
            wall_s = round(time.time() - s["started_at"], 2)
            # Score against hidden ground truth!
            if case["kind"] == "code_and_log":
                parsed = []
                for ps in s["pinned_sites"]:
                    clean = ps.split("@")[0]
                    if ":" in clean:
                        fp, rng = clean.rsplit(":", 1)
                        if "-" in rng:
                            a, b = rng.split("-", 1)
                            try:
                                parsed.append((fp, int(a), int(b)))
                            except ValueError:
                                pass
                        else:
                            try:
                                n = int(rng)
                                parsed.append((fp, n, n))
                            except ValueError:
                                pass
                matched = 0
                details = []
                for gb in case["gold_blocks"]:
                    hit = any(pf.endswith(gb["file"]) and pe >= gb["start_line"] and ps <= gb["end_line"] for pf, ps, pe in parsed)
                    if hit:
                        matched += 1
                    details.append({**gb, "matched": hit})
                gold = {
                    "matched_blocks": matched,
                    "total_gold_blocks": len(case["gold_blocks"]),
                    "block_coverage": round(matched / len(case["gold_blocks"]), 3),
                    "overconfident_wrong": args.confidence == "High" and matched < len(case["gold_blocks"]),
                    "blocks": details,
                }
            else:
                gt = case["gold_telemetry"]
                svc_ok = gt["root_service"].lower() in (args.service + " " + args.leader).lower()
                flt_ok = gt["fault_type"].lower() in (args.fault_type + " " + args.leader + " " + args.summary).lower()
                onset_err = abs(args.onset - gt["inject_time"]) if args.onset else 9999
                onset_ok = onset_err <= 90
                score_n = int(svc_ok) + int(flt_ok) + int(onset_ok)
                gold = {
                    "matched_blocks": score_n,
                    "total_gold_blocks": 3,
                    "block_coverage": round(score_n / 3.0, 3),
                    "service_correct": svc_ok,
                    "fault_type_correct": flt_ok,
                    "onset_error_s": onset_err,
                    "overconfident_wrong": args.confidence == "High" and not (svc_ok and flt_ok),
                    "ground_truth": gt,
                }

            inv_p = projected_xhigh_cost(s["calls"]["investigator"], 1)
            ver_p = projected_xhigh_cost(s["calls"]["verifier"], 1 if s["calls"]["verifier"] else 0)
            summary = {
                "session_id": s["session_id"],
                "case_id": s["case_id"],
                "arm_id": s["arm_id"],
                "arm_label": s["arm_label"],
                "real_wall_s": wall_s,
                "inv_calls": s["calls"]["investigator"],
                "ver_calls": s["calls"]["verifier"],
                "dup_reads": s["duplicate_reads_by_verifier"],
                "proj_xhigh_cost": round(inv_p["total"] + ver_p["total"], 2),
                "proj_xhigh_serial_min": round(inv_p["est_min"] + ver_p["est_min"], 1),
                "leader": args.leader,
                "confidence": args.confidence,
                "pinned_sites": s["pinned_sites"],
                "flags_count": len(s["flags"]),
                "findings_count": len(s["findings"]),
                "summary": args.summary,
                "gold": gold,
            }
            s["status"] = "done"
            s["final"] = summary
            return summary

        summary = update_session(args.session, _mut)
        post_dashboard("/api/live/event", {"session_id": args.session, "event": {"type": "live_finished", "summary": summary}})
        print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
