"""
Generic Power Tools for the A6 Hybrid RCA MCP Server:
- batch_calls: concurrent execution of up to 5 independent read-only tool calls
- compare_window: 1-call incident vs healthy-baseline counterfactual comparison
- symbol_bundle: 1-call Python AST/regex function body, line range, callers, and callees
- SandboxClient: read-only data SDK facade returning <= 8000-char digests + full artifact pointers
"""

from __future__ import annotations

import ast
import concurrent.futures
import json
import os
import re
import time
import uuid
from pathlib import Path
from typing import Any, Callable, Mapping, Optional, Sequence

from .async_log_seek import AsyncLogSeekServer, TimestampInput

_MUTATING_PREFIXES = (
    "write_",
    "delete_",
    "remove_",
    "rm_",
    "update_",
    "mutate_",
    "deploy_",
    "exec_",
    "patch_",
    "create_",
)

_SKIP_DIRS = {".git", "__pycache__", ".venv", "venv", "node_modules", ".mypy_cache", ".pytest_cache"}


# --------------------------------------------------------------------------- batch_calls
def batch_calls(
    ops: Sequence[Mapping[str, Any]],
    registry: Mapping[str, Callable[..., Any]],
    max_ops: int = 5,
) -> dict[str, Any]:
    """Execute up to `max_ops` independent read-only tool calls concurrently."""
    if len(ops) > max_ops:
        raise ValueError(f"batch_calls accepts at most {max_ops} ops; got {len(ops)}")

    t0 = time.monotonic()
    if not ops:
        return {"results": [], "elapsed_s": 0.0, "count": 0}

    def run_one(index: int, op: Mapping[str, Any]) -> dict[str, Any]:
        op_id = str(op.get("id", f"op_{index}"))
        tool_name = str(op["tool"])
        raw_args = op.get("args") if "args" in op else op.get("kwargs", {})
        op_t0 = time.monotonic()
        fn = registry.get(tool_name)
        if fn is None:
            return {
                "id": op_id,
                "tool": tool_name,
                "ok": False,
                "error": f"Unknown tool: {tool_name}",
                "elapsed_s": time.monotonic() - op_t0,
            }
        try:
            if isinstance(raw_args, Mapping):
                res = fn(**raw_args)
            elif isinstance(raw_args, (list, tuple)):
                res = fn(*raw_args)
            elif raw_args is None:
                res = fn()
            else:
                res = fn(raw_args)
            return {
                "id": op_id,
                "tool": tool_name,
                "ok": True,
                "result": res,
                "elapsed_s": time.monotonic() - op_t0,
            }
        except Exception as exc:
            return {
                "id": op_id,
                "tool": tool_name,
                "ok": False,
                "error": f"{type(exc).__name__}: {exc}",
                "elapsed_s": time.monotonic() - op_t0,
            }

    results: list[Optional[dict[str, Any]]] = [None] * len(ops)
    workers = min(len(ops), max_ops)
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
        future_map = {
            pool.submit(run_one, idx, op): idx
            for idx, op in enumerate(ops)
        }
        for fut in concurrent.futures.as_completed(future_map):
            idx = future_map[fut]
            results[idx] = fut.result()

    return {
        "results": [r for r in results if r is not None],
        "elapsed_s": time.monotonic() - t0,
        "count": len(ops),
    }


# --------------------------------------------------------------------------- compare_window
def _extract_count_and_sample(payload: Any) -> tuple[int, list[Any]]:
    if isinstance(payload, int):
        return payload, []
    if isinstance(payload, Mapping):
        rows = list(payload.get("rows", [])) if isinstance(payload.get("rows"), (list, tuple)) else []
        if "count" in payload:
            return int(payload["count"]), rows[:5]
        return len(rows), rows[:5]
    if isinstance(payload, (list, tuple)):
        return len(payload), list(payload[:5])
    return (1 if payload else 0), ([payload] if payload else [])


def compare_window(
    query_fn: Callable[[str, str, Any, Any], Any],
    host: str,
    query: str,
    incident_window: tuple[Any, Any],
    baseline_window: tuple[Any, Any],
    refutation_ratio_floor: float = 0.80,
) -> dict[str, Any]:
    """Run a 1-call side-by-side incident vs healthy-baseline comparison with counterfactual signal.

    Returns `exposure_signal = "REFUTES_CAUSE"` when the symptom appears at roughly equal or
    greater frequency in the healthy baseline (baseline_count >= refutation_ratio_floor * incident_count
    when baseline_count > 0), else `"CONSISTENT"`.
    """
    inc_start, inc_end = incident_window
    base_start, base_end = baseline_window

    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        inc_fut = pool.submit(query_fn, host, query, inc_start, inc_end)
        base_fut = pool.submit(query_fn, host, query, base_start, base_end)
        inc_raw = inc_fut.result()
        base_raw = base_fut.result()

    inc_count, inc_sample = _extract_count_and_sample(inc_raw)
    base_count, base_sample = _extract_count_and_sample(base_raw)
    delta = inc_count - base_count

    if base_count > 0:
        ratio = inc_count / base_count
    elif inc_count > 0:
        ratio = float("inf")
    else:
        ratio = 1.0

    if base_count > 0 and (inc_count == 0 or base_count >= refutation_ratio_floor * inc_count):
        exposure_signal = "REFUTES_CAUSE"
    else:
        exposure_signal = "CONSISTENT"

    return {
        "host": host,
        "query": query,
        "incident_window": (inc_start, inc_end),
        "baseline_window": (base_start, base_end),
        "incident_count": inc_count,
        "baseline_count": base_count,
        "delta": delta,
        "ratio": ratio,
        "exposure_signal": exposure_signal,
        "incident_sample": inc_sample,
        "baseline_sample": base_sample,
        "summary": (
            f"incident={inc_count}, baseline={base_count}, delta={delta:+d}, "
            f"signal={exposure_signal}"
        ),
    }


# --------------------------------------------------------------------------- symbol_bundle
def _callee_name(node: ast.expr) -> Optional[str]:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        prefix = _callee_name(node.value)
        return f"{prefix}.{node.attr}" if prefix else node.attr
    return None


def _extract_callees(node: ast.AST) -> list[str]:
    callees: set[str] = set()
    for child in ast.walk(node):
        if isinstance(child, ast.Call):
            name = _callee_name(child.func)
            if name:
                callees.add(name)
    return sorted(callees)


def _find_ast_symbol(
    tree: ast.AST,
    symbol_name: str,
) -> Optional[ast.AST]:
    if "." in symbol_name:
        cls_name, method_name = symbol_name.split(".", 1)
        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef) and node.name == cls_name:
                for item in node.body:
                    if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)) and item.name == method_name:
                        return item
        return None

    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and node.name == symbol_name:
            return node
    return None


def _find_callers_in_file(
    path: Path,
    rel_path: str,
    target_bare: str,
    target_rel_file: str,
    def_line_range: Optional[tuple[int, int]],
) -> list[dict[str, Any]]:
    try:
        source = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    lines = source.splitlines()
    callers: list[dict[str, Any]] = []

    try:
        tree = ast.parse(source, filename=str(path))
    except SyntaxError:
        pattern = re.compile(rf"\b{re.escape(target_bare)}\s*\(")
        for lineno, line in enumerate(lines, start=1):
            if rel_path == target_rel_file and def_line_range and def_line_range[0] <= lineno <= def_line_range[1]:
                continue
            if pattern.search(line):
                callers.append(
                    {
                        "file": rel_path,
                        "line": lineno,
                        "caller": "<module>",
                        "snippet": line.strip(),
                    }
                )
        return callers

    def visit(node: ast.AST, enclosing: str) -> None:
        next_enclosing = enclosing
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            next_enclosing = f"{enclosing}.{node.name}" if enclosing != "<module>" else node.name
        if isinstance(node, ast.Call):
            hit = False
            if isinstance(node.func, ast.Name) and node.func.id == target_bare:
                hit = True
            elif isinstance(node.func, ast.Attribute) and node.func.attr == target_bare:
                hit = True
            if hit:
                lineno = getattr(node, "lineno", 0)
                is_self_def = (
                    rel_path == target_rel_file
                    and def_line_range is not None
                    and lineno == def_line_range[0]
                )
                if not is_self_def and lineno > 0:
                    snippet = lines[lineno - 1].strip() if lineno <= len(lines) else ""
                    callers.append(
                        {
                            "file": rel_path,
                            "line": lineno,
                            "caller": enclosing,
                            "snippet": snippet,
                        }
                    )
        for child in ast.iter_child_nodes(node):
            visit(child, next_enclosing)

    visit(tree, "<module>")
    return callers


def symbol_bundle(
    repo_root: str,
    file_path: str,
    symbol_name: str,
) -> dict[str, Any]:
    """Return function/class body, line range, repo callers, and callees in one call."""
    root = Path(repo_root).resolve()
    target = Path(file_path)
    if not target.is_absolute():
        target = (root / target).resolve()
    else:
        target = target.resolve()

    try:
        rel_target = str(target.relative_to(root))
    except ValueError:
        rel_target = str(target)

    source = target.read_text(encoding="utf-8", errors="replace")
    lines = source.splitlines()

    body = ""
    line_range: Optional[tuple[int, int]] = None
    callees: list[str] = []
    found = False

    try:
        tree = ast.parse(source, filename=str(target))
        sym_node = _find_ast_symbol(tree, symbol_name)
        if sym_node is not None:
            start_l = int(getattr(sym_node, "lineno", 1))
            end_l = int(getattr(sym_node, "end_lineno", start_l))
            line_range = (start_l, end_l)
            body = "\n".join(lines[start_l - 1 : end_l])
            callees = _extract_callees(sym_node)
            found = True
    except SyntaxError:
        bare = symbol_name.split(".")[-1]
        def_pat = re.compile(rf"^\s*(?:async\s+def|def|class)\s+{re.escape(bare)}\b")
        for idx, line in enumerate(lines, start=1):
            if def_pat.match(line):
                end_idx = min(len(lines), idx + 30)
                line_range = (idx, end_idx)
                body = "\n".join(lines[idx - 1 : end_idx])
                callees = sorted(set(re.findall(r"\b([A-Za-z_]\w*)\s*\(", body)) - {bare})
                found = True
                break

    bare_name = symbol_name.split(".")[-1]
    callers: list[dict[str, Any]] = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in _SKIP_DIRS)
        for fname in sorted(filenames):
            if not fname.endswith(".py"):
                continue
            fpath = Path(dirpath) / fname
            rel_p = str(fpath.relative_to(root))
            callers.extend(
                _find_callers_in_file(fpath, rel_p, bare_name, rel_target, line_range)
            )

    return {
        "symbol": symbol_name,
        "file": rel_target,
        "found": found,
        "line_range": line_range,
        "body": body,
        "callees": callees,
        "callers": callers,
    }


# --------------------------------------------------------------------------- SandboxClient
class SandboxClient:
    """Read-only data SDK facade mounted in sandbox scripts.

    Guarantees compact `<= max_digest_chars` digests (default 8000 chars) while persisting
    full payloads to artifact files when `artifact_dir` is configured.
    """

    def __init__(
        self,
        registry: Mapping[str, Callable[..., Any]],
        artifact_dir: Optional[str] = None,
        max_digest_chars: int = 8000,
        log_seek_server: Optional[AsyncLogSeekServer] = None,
    ) -> None:
        self._registry = dict(registry)
        self.max_digest_chars = int(max_digest_chars)
        self.log_seek_server = log_seek_server
        self.artifact_dir = Path(artifact_dir) if artifact_dir is not None else None
        if self.artifact_dir is not None:
            self.artifact_dir.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def _assert_read_only(tool_name: str) -> None:
        lower = tool_name.lower()
        if any(lower.startswith(prefix) for prefix in _MUTATING_PREFIXES):
            raise PermissionError(f"SandboxClient is read-only; refused tool {tool_name!r}")

    def _package(self, label: str, payload: Any) -> dict[str, Any]:
        if isinstance(payload, str):
            serialized = payload
        else:
            serialized = json.dumps(payload, sort_keys=True, default=str)

        artifact_path: Optional[str] = None
        if self.artifact_dir is not None:
            safe_label = re.sub(r"[^A-Za-z0-9_.-]+", "_", label)
            path = self.artifact_dir / f"{safe_label}_{uuid.uuid4().hex[:10]}.txt"
            path.write_text(serialized, encoding="utf-8")
            artifact_path = str(path)

        total_chars = len(serialized)
        if total_chars <= self.max_digest_chars:
            digest = serialized
            truncated = False
        else:
            marker = f"\n...[truncated {total_chars - self.max_digest_chars} chars]"
            keep = max(0, self.max_digest_chars - len(marker))
            digest = serialized[:keep] + marker
            truncated = True

        return {
            "tool": label,
            "digest": digest,
            "truncated": truncated,
            "total_chars": total_chars,
            "artifact_path": artifact_path,
        }

    def read(self, tool_name: str, **kwargs: Any) -> dict[str, Any]:
        """Invoke a registered read-only tool and return a compact digest + artifact pointer."""
        self._assert_read_only(tool_name)
        fn = self._registry.get(tool_name)
        if fn is None:
            raise KeyError(f"Unknown tool: {tool_name}")
        raw = fn(**kwargs)
        return self._package(tool_name, raw)

    def batch(self, ops: Sequence[Mapping[str, Any]], max_ops: int = 5) -> dict[str, Any]:
        """Run a batch of read-only tool calls concurrently and return a bounded digest."""
        for op in ops:
            self._assert_read_only(str(op["tool"]))
        raw = batch_calls(ops, self._registry, max_ops=max_ops)
        packaged = self._package("batch_calls", raw)
        packaged["raw"] = raw
        return packaged

    def compare_window(
        self,
        host: str,
        query: str,
        incident_window: tuple[Any, Any],
        baseline_window: tuple[Any, Any],
        query_tool: str = "query_logs",
    ) -> dict[str, Any]:
        self._assert_read_only(query_tool)
        fn = self._registry.get(query_tool)
        if fn is None:
            raise KeyError(f"Unknown query tool: {query_tool}")
        raw = compare_window(fn, host, query, incident_window, baseline_window)
        packaged = self._package("compare_window", raw)
        packaged["comparison"] = raw
        return packaged

    def symbol_bundle(self, repo_root: str, file_path: str, symbol_name: str) -> dict[str, Any]:
        raw = symbol_bundle(repo_root, file_path, symbol_name)
        packaged = self._package(f"symbol_{symbol_name}", raw)
        packaged["bundle"] = raw
        return packaged

    def seek_logs(
        self,
        host: str,
        file_path: str,
        start_ts: TimestampInput,
        end_ts: TimestampInput,
        pattern: Optional[str] = None,
        replay_cutoff: Optional[TimestampInput] = None,
        max_wait_s: float = 180.0,
    ) -> dict[str, Any]:
        if self.log_seek_server is None:
            raise RuntimeError("No AsyncLogSeekServer configured on SandboxClient")
        started = self.log_seek_server.fetch_start(
            host=host,
            file_path=file_path,
            start_ts=start_ts,
            end_ts=end_ts,
            pattern=pattern,
            replay_cutoff=replay_cutoff,
            max_digest_chars=self.max_digest_chars,
        )
        return self.log_seek_server.fetch_wait(started["taskId"], max_wait_s=max_wait_s)
