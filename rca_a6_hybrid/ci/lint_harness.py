#!/usr/bin/env python3
"""
Fail-closed CI linter for rca_a6_hybrid harness integrity.
Zero external dependencies (pure Python 3 stdlib).

Checks:
  1. Required harness files exist.
  2. schema/ledger.schema.json parses as valid JSON.
  3. Every served Markdown file is strictly < 24,000 chars AND < 32,768 UTF-8 bytes
     (prevents the historical 32 KB silent truncation failure).
  4. Every {{section.key}} placeholder in served docs resolves in config/active.yaml.
  5. Safety & cache invariants in config/active.yaml hold (fetch_wait <= 180s,
     high runaway guard instead of tight Investigator cap, <=1 factual patch round,
     0 < cluster_decay_gamma < 1).
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent

REQUIRED_FILES = [
    "AGENTS.md",
    "config/active.yaml",
    "config/capabilities.yaml",
    "config/experts.yaml",
    "config/profiles.yaml",
    "core/kernel.md",
    "roles/investigator.md",
    "roles/verifier.md",
    "schema/ledger.schema.json",
    "report/template.md",
    "skills/_index.yaml",
]

PLACEHOLDER_RE = re.compile(r"\{\{\s*([a-zA-Z0-9_.-]+)\s*\}\}")


def _parse_scalar(raw: str) -> Any:
    val = raw.split("#", 1)[0].strip()
    if not val:
        return None
    if val in ("null", "~"):
        return None
    if val == "true":
        return True
    if val == "false":
        return False
    if val.startswith("{") and val.endswith("}"):
        out: dict[str, Any] = {}
        inner = val[1:-1].strip()
        if inner:
            for item in inner.split(","):
                k, v = item.split(":", 1)
                out[k.strip()] = _parse_scalar(v)
        return out
    if val.startswith("[") and val.endswith("]"):
        inner = val[1:-1].strip()
        if not inner:
            return []
        return [_parse_scalar(x) for x in inner.split(",")]
    if (val.startswith('"') and val.endswith('"')) or (val.startswith("'") and val.endswith("'")):
        return val[1:-1]
    try:
        return int(val)
    except ValueError:
        pass
    try:
        return float(val)
    except ValueError:
        return val


def parse_simple_yaml(path: Path) -> dict[str, Any]:
    """Minimal indentation-based YAML flattener (handles nested maps & inline lists/dicts)."""
    flat: dict[str, Any] = {}
    stack: list[tuple[int, str]] = []
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        stripped = raw_line.strip()
        if not stripped or stripped.startswith("#") or stripped.startswith("- "):
            continue
        if ":" not in stripped:
            continue
        indent = len(raw_line) - len(raw_line.lstrip(" "))
        key_part, val_part = stripped.split(":", 1)
        key = key_part.strip()
        while stack and stack[-1][0] >= indent:
            stack.pop()
        prefix = ".".join([k for _, k in stack] + [key])
        parsed = _parse_scalar(val_part)
        if parsed is None and val_part.split("#", 1)[0].strip() == "":
            stack.append((indent, key))
            flat[prefix] = {}
        else:
            flat[prefix] = parsed
            if isinstance(parsed, dict):
                for sub_k, sub_v in parsed.items():
                    flat[f"{prefix}.{sub_k}"] = sub_v
    return flat


def main() -> int:
    errors: list[str] = []

    # 1. Required files
    for rel in REQUIRED_FILES:
        if not (ROOT / rel).is_file():
            errors.append(f"MISSING required file: {rel}")

    if errors:
        for e in errors:
            print(f"[FAIL] {e}")
        return 1

    # 2. JSON Schema syntax
    try:
        schema = json.loads((ROOT / "schema/ledger.schema.json").read_text(encoding="utf-8"))
        if not isinstance(schema, dict) or "properties" not in schema:
            errors.append("schema/ledger.schema.json missing top-level 'properties'")
    except Exception as exc:
        errors.append(f"schema/ledger.schema.json invalid JSON: {exc}")

    # 3. Parse active.yaml
    cfg = parse_simple_yaml(ROOT / "config/active.yaml")

    # 4. Check served Markdown doc sizes & {{placeholder}} resolution
    served_md: list[Path] = []
    for sub in ("AGENTS.md", "core", "roles", "skills"):
        p = ROOT / sub
        if p.is_file():
            served_md.append(p)
        elif p.is_dir():
            served_md.extend(sorted(p.rglob("*.md")))

    max_chars = int(cfg.get("skills.max_doc_chars", 24000))
    max_bytes = int(cfg.get("skills.max_doc_bytes", 32768))

    for md in served_md:
        text = md.read_text(encoding="utf-8")
        rel = md.relative_to(ROOT)
        n_chars = len(text)
        n_bytes = len(text.encode("utf-8"))
        if n_chars >= max_chars:
            errors.append(f"{rel}: {n_chars} chars >= {max_chars} char limit")
        if n_bytes >= max_bytes:
            errors.append(f"{rel}: {n_bytes} UTF-8 bytes >= {max_bytes} byte limit (32 KB truncation hazard)")
        for ph in PLACEHOLDER_RE.findall(text):
            if ph not in cfg:
                errors.append(f"{rel}: unresolved placeholder '{{{{{ph}}}}}' not in config/active.yaml")

    # 5. Operational & algorithmic safety invariants
    ttl = cfg.get("time.cache_ttl_s", 300)
    wait_max = cfg.get("time.fetch_wait_max_s")
    if not isinstance(wait_max, (int, float)) or wait_max > 180 or wait_max >= ttl - 60:
        errors.append(
            f"config/active.yaml: time.fetch_wait_max_s={wait_max} must be <= 180 and < cache_ttl_s-60 ({ttl-60})"
        )

    runaway = cfg.get("guardrails.investigator_runaway_guard_calls")
    if not isinstance(runaway, (int, float)) or runaway < 150:
        errors.append(
            f"config/active.yaml: guardrails.investigator_runaway_guard_calls={runaway} must be >= 150 (never a tight cap!)"
        )

    patch_rounds = cfg.get("guardrails.max_factual_patch_rounds")
    if not isinstance(patch_rounds, (int, float)) or patch_rounds > 1:
        errors.append(
            f"config/active.yaml: guardrails.max_factual_patch_rounds={patch_rounds} must be <= 1"
        )

    debate_rounds = cfg.get("guardrails.max_interpretation_debate_rounds")
    if not isinstance(debate_rounds, (int, float)) or debate_rounds != 0:
        errors.append(
            f"config/active.yaml: guardrails.max_interpretation_debate_rounds={debate_rounds} must be 0 (zero debate loops!)"
        )

    remed_rounds = cfg.get("guardrails.max_open_hop_remediation_rounds")
    if not isinstance(remed_rounds, (int, float)) or not (1 <= remed_rounds <= 2):
        errors.append(
            f"config/active.yaml: guardrails.max_open_hop_remediation_rounds={remed_rounds} must be in [1, 2]"
        )

    gamma = cfg.get("scoring.cluster_decay_gamma")
    if not isinstance(gamma, (int, float)) or not (0.0 < gamma < 1.0):
        errors.append(
            f"config/active.yaml: scoring.cluster_decay_gamma={gamma} must lie strictly in (0, 1)"
        )

    if errors:
        print(f"HARNESS LINT FAILED ({len(errors)} error(s)):")
        for e in errors:
            print(f"  - {e}")
        return 1

    print(
        f"HARNESS LINT PASSED: {len(REQUIRED_FILES)} core files, "
        f"{len(served_md)} served docs (<{max_chars} chars / <{max_bytes} B), "
        f"all placeholders resolved, all safety & TTL invariants verified."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
