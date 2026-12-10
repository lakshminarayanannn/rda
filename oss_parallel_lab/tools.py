"""
Real OSS MCP-style tool server for DistDebug-Bench cases.
Executes genuine file searches, code reads, log queries, and git history
queries against real pre-fix Apache ZooKeeper snapshots (no post-fix leakage).
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

LAB_ROOT = Path(__file__).resolve().parent
BENCH_ROOT = LAB_ROOT / "distdebug-bench" / "benchmark" / "bugs"
REPOS_ROOT = LAB_ROOT / "repos"

CASE_CONFIGS: dict[str, dict[str, Any]] = {
    "zookeeper-3829": {
        "id": "zookeeper-3829",
        "system": "Apache ZooKeeper",
        "language": "Java",
        "bug_dir": BENCH_ROOT / "zookeeper" / "3829",
        "repo_dir": REPOS_ROOT / "zookeeper-3.6.1",
        "version_tag": "release-3.6.1",
        "archetype": "Upstream Stale State (Incident-C Analog)",
        "log_files": ["d.log"],
        "summary": (
            "Node expansion rolling restart (3 -> 4 nodes) with dynamic reconfig disabled. "
            "Node D becomes leader, answers `mntr`, but blocks all client requests (`ls /`) forever."
        ),
    },
    "zookeeper-3769": {
        "id": "zookeeper-3769",
        "system": "Apache ZooKeeper",
        "language": "Java",
        "bug_dir": BENCH_ROOT / "zookeeper" / "3769",
        "repo_dir": REPOS_ROOT / "zookeeper-3.5.7",
        "version_tag": "release-3.5.7",
        "archetype": "Multi-Node Cluster Hang (3-Node Logs)",
        "log_files": ["node1.log", "node2.log", "node3.log"],
        "summary": (
            "3-node ZooKeeper cluster: when leader node3 is taken down, remaining followers "
            "node1 & node2 never finish FastLeaderElection across 213 KB of multi-node logs."
        ),
    },
}


@dataclass
class ToolReceipt:
    call_id: str
    agent: str
    tool: str
    args: dict[str, Any]
    started_at: float
    duration_ms: float
    output: str
    truncated: bool
    char_count: int


class RealOSSMCPServer:
    """Thread-safe MCP-style tool server backed by real cloned OSS repos & logs."""

    RESULT_CHAR_CAP = 8000

    def __init__(self, case_id: str) -> None:
        if case_id not in CASE_CONFIGS:
            raise ValueError(f"Unknown case_id: {case_id}")
        self.case_id = case_id
        self.cfg = CASE_CONFIGS[case_id]
        self.bug_dir: Path = self.cfg["bug_dir"]
        self.repo_dir: Path = self.cfg["repo_dir"]
        self._lock = threading.Lock()
        self._call_seq = 0
        self.receipts: dict[str, ToolReceipt] = {}
        self.head_sha = self._get_head_sha()
        self._raw_report = json.loads((self.bug_dir / "report.json").read_text(encoding="utf-8"))
        self._gold_blocks = json.loads((self.bug_dir / "blocks.json").read_text(encoding="utf-8"))

    def _get_head_sha(self) -> str:
        try:
            out = subprocess.check_output(
                ["git", "-C", str(self.repo_dir), "rev-parse", "--short=10", "HEAD"],
                text=True,
                stderr=subprocess.DEVNULL,
            ).strip()
            return out
        except Exception:
            return self.cfg["version_tag"]

    def _next_call_id(self, agent: str) -> str:
        with self._lock:
            self._call_seq += 1
            prefix = "inv" if agent == "investigator" else "ver"
            return f"call_{prefix}_{self._call_seq:03d}"

    def _record(
        self, agent: str, tool: str, args: dict[str, Any], t0: float, raw_output: str
    ) -> ToolReceipt:
        call_id = self._next_call_id(agent)
        truncated = len(raw_output) > self.RESULT_CHAR_CAP
        capped = (
            raw_output[: self.RESULT_CHAR_CAP] + f"\n...[capped at {self.RESULT_CHAR_CAP} chars]"
            if truncated
            else raw_output
        )
        receipt = ToolReceipt(
            call_id=call_id,
            agent=agent,
            tool=tool,
            args=args,
            started_at=t0,
            duration_ms=round((time.perf_counter() - t0) * 1000.0, 2),
            output=capped,
            truncated=truncated,
            char_count=len(raw_output),
        )
        with self._lock:
            self.receipts[call_id] = receipt
        return receipt

    def get_case_metadata(self) -> dict[str, Any]:
        java_count = sum(1 for _ in self.repo_dir.rglob("*.java"))
        art_dir = self.bug_dir / "artifact_dir"
        log_stats = []
        for fn in self.cfg["log_files"]:
            fp = art_dir / fn
            if fp.exists():
                text = fp.read_text(encoding="utf-8", errors="replace")
                log_stats.append(
                    {"file": fn, "bytes": fp.stat().st_size, "lines": len(text.splitlines())}
                )
        return {
            "id": self.case_id,
            "system": self.cfg["system"],
            "language": self.cfg["language"],
            "version_tag": self.cfg["version_tag"],
            "head_sha": self.head_sha,
            "archetype": self.cfg["archetype"],
            "title": self._raw_report.get("title", ""),
            "summary": self.cfg["summary"],
            "issue_date": self._raw_report.get("issue_creation_date", ""),
            "complexity": self._raw_report.get("bug_complexity", ""),
            "java_file_count": java_count,
            "logs": log_stats,
            "gold_block_count": len(self._gold_blocks),
            "gold_files": sorted({b["file"] for b in self._gold_blocks}),
        }

    # --- Tool 1: read_ticket (replay-cutoff safe: strips fix_link & gold blocks) ---
    def read_ticket(self, agent: str) -> ToolReceipt:
        t0 = time.perf_counter()
        safe = {
            "bug_id": f"{self._raw_report.get('system')}-{self._raw_report.get('id')}",
            "title": self._raw_report.get("title"),
            "created": self._raw_report.get("issue_creation_date"),
            "branch": self._raw_report.get("branch"),
            "pinned_commit": self.head_sha,
            "available_logs": self.cfg["log_files"],
            "description": self._raw_report.get("description", ""),
        }
        return self._record(agent, "read_ticket", {"case_id": self.case_id}, t0, json.dumps(safe, indent=2))

    # --- Tool 2: query_logs (real regex/substring query over attached OSS logs) ---
    def query_logs(
        self, agent: str, log_file: str, pattern: str, max_matches: int = 12
    ) -> ToolReceipt:
        t0 = time.perf_counter()
        fp = self.bug_dir / "artifact_dir" / log_file
        if not fp.exists():
            return self._record(
                agent,
                "query_logs",
                {"log_file": log_file, "pattern": pattern},
                t0,
                f"ERROR: log file {log_file} not found",
            )
        lines = fp.read_text(encoding="utf-8", errors="replace").splitlines()
        rx = re.compile(pattern, re.IGNORECASE)
        matches = []
        for idx, line in enumerate(lines, 1):
            if rx.search(line):
                matches.append(f"{log_file}:L{idx}: {line}")
        total = len(matches)
        shown = matches[:max_matches]
        header = f"[log={log_file} | total_lines={len(lines)} | matches={total} | showing={len(shown)}]\n"
        body = "\n".join(shown) if shown else "(0 matches)"
        return self._record(
            agent,
            "query_logs",
            {"log_file": log_file, "pattern": pattern, "max_matches": max_matches},
            t0,
            header + body,
        )

    # --- Tool 3: code_search (real grep over all Java files in cloned repo) ---
    def code_search(
        self, agent: str, pattern: str, subdir: str = "zookeeper-server/src/main/java", max_matches: int = 15
    ) -> ToolReceipt:
        t0 = time.perf_counter()
        target = self.repo_dir / subdir
        if not target.exists():
            target = self.repo_dir
        try:
            proc = subprocess.run(
                ["git", "-C", str(self.repo_dir), "grep", "-n", "-E", pattern, "--", subdir],
                text=True,
                capture_output=True,
                timeout=8,
            )
            lines = [ln for ln in proc.stdout.splitlines() if ln.strip()]
        except Exception as exc:
            lines = [f"ERROR: {exc}"]
        total = len(lines)
        shown = lines[:max_matches]
        header = f"[repo={self.cfg['version_tag']}@{self.head_sha} | pattern={pattern!r} | matches={total} | showing={len(shown)}]\n"
        return self._record(
            agent,
            "code_search",
            {"pattern": pattern, "subdir": subdir},
            t0,
            header + ("\n".join(shown) if shown else "(0 matches)"),
        )

    # --- Tool 4: read_code (real file read with pinned commit & line numbers) ---
    def read_code(
        self, agent: str, rel_path: str, start_line: int, end_line: int
    ) -> ToolReceipt:
        t0 = time.perf_counter()
        fp = (self.repo_dir / rel_path).resolve()
        if not str(fp).startswith(str(self.repo_dir.resolve())) or not fp.exists():
            return self._record(
                agent,
                "read_code",
                {"path": rel_path, "start_line": start_line, "end_line": end_line},
                t0,
                f"ERROR: file not found: {rel_path}",
            )
        all_lines = fp.read_text(encoding="utf-8", errors="replace").splitlines()
        s = max(1, start_line)
        e = min(len(all_lines), end_line)
        numbered = [f"{i:4d}: {all_lines[i - 1]}" for i in range(s, e + 1)]
        header = f"[site={rel_path}:{s}-{e}@{self.head_sha} | total_lines={len(all_lines)}]\n"
        return self._record(
            agent,
            "read_code",
            {"path": rel_path, "start_line": s, "end_line": e},
            t0,
            header + "\n".join(numbered),
        )

    # --- Tool 5: git_history (real pre-fix git log on pinned file) ---
    def git_history(self, agent: str, rel_path: str, max_commits: int = 5) -> ToolReceipt:
        t0 = time.perf_counter()
        try:
            out = subprocess.check_output(
                [
                    "git",
                    "-C",
                    str(self.repo_dir),
                    "log",
                    f"-n{max_commits}",
                    "--format=%h %ad %s",
                    "--date=short",
                    "--",
                    rel_path,
                ],
                text=True,
                stderr=subprocess.DEVNULL,
                timeout=8,
            ).strip()
        except Exception as exc:
            out = f"ERROR: {exc}"
        header = f"[git_log {rel_path} <= {self.head_sha}]\n"
        return self._record(
            agent,
            "git_history",
            {"path": rel_path, "max_commits": max_commits},
            t0,
            header + (out or "(no commits within shallow clone depth)"),
        )

    # --- Evaluation: score pinned sites against DistDebug-Bench human gold blocks ---
    def score_against_gold(self, pinned_sites: list[str], confidence: str) -> dict[str, Any]:
        """Parse 'path:start-end@commit' strings and compute file & block coverage vs gold."""
        parsed: list[tuple[str, int, int]] = []
        for site in pinned_sites:
            clean = site.split("@")[0]
            if ":" in clean:
                path, rng = clean.rsplit(":", 1)
                if "-" in rng:
                    a, b = rng.split("-", 1)
                    try:
                        parsed.append((path, int(a), int(b)))
                    except ValueError:
                        parsed.append((path, 0, 0))
                else:
                    try:
                        n = int(rng)
                        parsed.append((path, n, n))
                    except ValueError:
                        parsed.append((path, 0, 0))
            else:
                parsed.append((clean, 0, 0))

        gold_files = {b["file"] for b in self._gold_blocks}
        pred_files = {p[0] for p in parsed}
        matched_files = gold_files & pred_files
        file_cov = len(matched_files) / max(1, len(gold_files))

        matched_blocks = 0
        block_details = []
        for gb in self._gold_blocks:
            gf, gs, ge = gb["file"], int(gb["start_line"]), int(gb["end_line"])
            hit = any(
                pf == gf and (pe >= gs and ps <= ge) for pf, ps, pe in parsed
            )
            if hit:
                matched_blocks += 1
            block_details.append(
                {
                    "gold_file": gf,
                    "gold_function": gb.get("function", ""),
                    "gold_lines": f"{gs}-{ge}",
                    "matched": hit,
                }
            )
        block_cov = matched_blocks / max(1, len(self._gold_blocks))
        overconfident_wrong = (confidence == "High") and (block_cov < 1.0)
        return {
            "file_coverage": round(file_cov, 3),
            "block_coverage": round(block_cov, 3),
            "matched_blocks": matched_blocks,
            "total_gold_blocks": len(self._gold_blocks),
            "overconfident_wrong": overconfident_wrong,
            "blocks": block_details,
        }


def list_available_cases() -> list[dict[str, Any]]:
    out = []
    for cid in CASE_CONFIGS:
        srv = RealOSSMCPServer(cid)
        out.append(srv.get_case_metadata())
    return out
