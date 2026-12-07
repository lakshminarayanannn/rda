"""
MCP Tasks Async Raw-Log Engine with:
- Byte-offset binary-search timestamp seek (handling multi-line stack traces & buffered out-of-order lines)
- Local NVMe chunk cache (warm hits return immediately with network_bytes=0, bytes_scanned=0)
- Single-flight deduplication (concurrent identical requests coalesce onto one task_id)
- Hard <= 180s fetch_wait clamp protecting the 300s request-start prompt-cache TTL
- Strict replay_cutoff enforcement and clean cancellation
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import threading
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, BinaryIO, Optional, Union

TimestampInput = Union[float, int, str, datetime]

_ISO_TS_RE = re.compile(
    r"^\[?"
    r"(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2}):(\d{2})"
    r"(?:[.,](\d{1,6})\d*)?"
    r"(Z|[+-]\d{2}:?\d{2})?"
)


def parse_iso_ts(line: Union[str, bytes]) -> Optional[float]:
    """Parse a leading ISO-8601 timestamp into UTC epoch seconds.

    Supports formats like:
      - YYYY-MM-DDTHH:MM:SSZ
      - YYYY-MM-DDTHH:MM:SS.123456Z
      - YYYY-MM-DDTHH:MM:SS+00:00
      - YYYY-MM-DD HH:MM:SS
      - [YYYY-MM-DD HH:MM:SS,123]

    Cleanly returns None for continuation/stack-trace lines that do not start
    with a timestamp.
    """
    if isinstance(line, bytes):
        text = line[:64].decode("utf-8", errors="replace")
    else:
        text = line[:64]

    match = _ISO_TS_RE.match(text)
    if not match:
        return None

    year, month, day, hour, minute, second, frac, tz_str = match.groups()
    microsecond = int(frac.ljust(6, "0")) if frac else 0

    tz = timezone.utc
    if tz_str and tz_str != "Z":
        sign = 1 if tz_str[0] == "+" else -1
        digits = tz_str[1:].replace(":", "")
        offset_h = int(digits[:2])
        offset_m = int(digits[2:4])
        tz = timezone(timedelta(minutes=sign * (offset_h * 60 + offset_m)))

    try:
        dt = datetime(
            int(year),
            int(month),
            int(day),
            int(hour),
            int(minute),
            int(second),
            microsecond,
            tzinfo=tz,
        )
    except ValueError:
        return None
    return dt.timestamp()


def coerce_ts(value: TimestampInput) -> float:
    """Convert float/int epoch seconds, datetime, or ISO-8601 string to UTC epoch seconds."""
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, datetime):
        dt = value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)
        return dt.timestamp()
    if isinstance(value, str):
        parsed = parse_iso_ts(value.strip())
        if parsed is None:
            raise ValueError(f"Unparseable ISO-8601 timestamp: {value!r}")
        return parsed
    raise TypeError(f"Unsupported timestamp type: {type(value).__name__}")


def binary_search_timestamp_offset(
    file_obj: BinaryIO,
    file_size: int,
    target_ts: TimestampInput,
    find_end: bool = False,
    chunk_bytes: int = 65536,
) -> tuple[int, int, int]:
    """Locate a safe byte offset bounding `target_ts` via real `file_obj.seek(mid)` binary search.

    Handles multi-line stack traces (non-timestamp lines are skipped forward up to `chunk_bytes`)
    and pads the returned start/end byte offset so slightly out-of-order buffered lines and
    trailing stack traces are not clipped.

    Returns:
        (offset, probes_used, probe_bytes_read)
    """
    if file_size <= 0:
        return 0, 0, 0
    if chunk_bytes <= 0:
        raise ValueError("chunk_bytes must be positive")

    target = coerce_ts(target_ts)
    stop_window = min(chunk_bytes, 4096)
    pad_bytes = min(chunk_bytes, max(4096, min(16384, file_size // 100)))

    def probe_at(pos: int) -> tuple[Optional[int], Optional[int], Optional[float], int, bool]:
        file_obj.seek(pos)
        read_bytes = 0
        if pos > 0:
            partial = file_obj.readline()
            read_bytes += len(partial)
        while read_bytes < chunk_bytes:
            line_start = pos + read_bytes
            raw = file_obj.readline()
            if not raw:
                return None, None, None, read_bytes, True
            read_bytes += len(raw)
            ts = parse_iso_ts(raw)
            if ts is not None:
                return line_start, pos + read_bytes, ts, read_bytes, False
        return None, None, None, read_bytes, False

    lo = 0
    hi = file_size
    probes_used = 0
    probe_bytes_read = 0

    while hi - lo > stop_window:
        mid = (lo + hi) // 2
        line_start, line_end, ts, read_b, hit_eof = probe_at(mid)
        probes_used += 1
        probe_bytes_read += read_b

        if ts is None:
            if hit_eof:
                if find_end:
                    break
                hi = mid
            else:
                next_lo = mid + max(1, read_b)
                if next_lo >= hi:
                    break
                lo = next_lo
            continue

        assert line_end is not None
        if find_end:
            if ts <= target:
                lo = max(mid + 1, line_end)
            else:
                hi = mid
        else:
            if ts < target:
                lo = max(mid + 1, line_end)
            else:
                hi = mid

    if find_end:
        offset = min(file_size, hi + pad_bytes)
    else:
        offset = max(0, lo - pad_bytes)
    return offset, probes_used, probe_bytes_read


def _build_digest(entries: list[str], max_digest_chars: int) -> tuple[str, bool]:
    full = "\n".join(entries)
    if len(full) <= max_digest_chars:
        return full, False
    suffix = f"\n...[truncated {len(full) - max_digest_chars} chars; see artifact_path]"
    keep = max(0, max_digest_chars - len(suffix))
    return full[:keep] + suffix, True


@dataclass
class _LogSeekTask:
    task_id: str
    cache_key: str
    host: str
    file_path: str
    start_ts: float
    end_ts: float
    pattern: Optional[str]
    replay_cutoff: Optional[float]
    max_digest_chars: int
    status: str = "working"  # working | completed | partial | failed | cancelled
    progress: float = 0.0
    partial_matches: list[str] = field(default_factory=list)
    digest: str = ""
    truncated: bool = False
    artifact_path: Optional[str] = None
    probes_used: int = 0
    bytes_scanned: int = 0
    network_bytes: int = 0
    file_size: int = 0
    cache_hit: bool = False
    single_flight_hit: bool = False
    single_flight_subscribers: int = 1
    error: Optional[str] = None
    done_event: threading.Event = field(default_factory=threading.Event)
    cancel_event: threading.Event = field(default_factory=threading.Event)


class AsyncLogSeekServer:
    """Non-blocking MCP Tasks raw-log seek server with NVMe chunk caching and single-flight dedup."""

    MAX_WAIT_S: float = 180.0

    def __init__(
        self,
        cache_dir: Optional[str] = None,
        artifact_dir: Optional[str] = None,
        poll_interval_ms: int = 250,
        chunk_bytes: int = 65536,
        simulated_io_delay_s: float = 0.0,
    ) -> None:
        self.cache_dir = Path(cache_dir) if cache_dir is not None else None
        if artifact_dir is not None:
            self.artifact_dir: Optional[Path] = Path(artifact_dir)
        elif self.cache_dir is not None:
            self.artifact_dir = self.cache_dir / "artifacts"
        else:
            self.artifact_dir = None

        if self.cache_dir is not None:
            self.cache_dir.mkdir(parents=True, exist_ok=True)
        if self.artifact_dir is not None:
            self.artifact_dir.mkdir(parents=True, exist_ok=True)

        self.poll_interval_ms = int(poll_interval_ms)
        self.chunk_bytes = int(chunk_bytes)
        self.simulated_io_delay_s = float(simulated_io_delay_s)

        self._lock = threading.Lock()
        self._tasks: dict[str, _LogSeekTask] = {}
        self._inflight: dict[str, str] = {}
        self._mem_cache: dict[str, dict[str, Any]] = {}

    def _make_cache_key(
        self,
        host: str,
        file_path: str,
        start_ts: float,
        end_ts: float,
        pattern: Optional[str],
        replay_cutoff: Optional[float],
    ) -> str:
        abs_path = os.path.abspath(file_path)
        try:
            st = os.stat(abs_path)
            sig = f"{st.st_size}:{st.st_mtime_ns}"
        except OSError:
            sig = "missing"
        raw = json.dumps(
            [host, abs_path, sig, start_ts, end_ts, pattern or "", replay_cutoff],
            separators=(",", ":"),
        )
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    def _read_nvme_cache(self, cache_key: str) -> Optional[dict[str, Any]]:
        cached = self._mem_cache.get(cache_key)
        if cached is not None:
            return cached
        if self.cache_dir is None:
            return None
        cache_file = self.cache_dir / f"chunk_{cache_key}.json"
        if not cache_file.exists():
            return None
        try:
            data = json.loads(cache_file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None
        self._mem_cache[cache_key] = data
        return data

    def _write_nvme_cache(self, cache_key: str, payload: dict[str, Any]) -> None:
        self._mem_cache[cache_key] = payload
        if self.cache_dir is None:
            return
        cache_file = self.cache_dir / f"chunk_{cache_key}.json"
        tmp_file = self.cache_dir / f"chunk_{cache_key}.{uuid.uuid4().hex}.part"
        tmp_file.write_text(json.dumps(payload), encoding="utf-8")
        os.replace(tmp_file, cache_file)

    def _write_artifact(self, task_id: str, entries: list[str]) -> Optional[str]:
        if self.artifact_dir is None:
            return None
        art_path = self.artifact_dir / f"{task_id}.log"
        art_path.write_text("\n".join(entries), encoding="utf-8")
        return str(art_path)

    def fetch_start(
        self,
        host: str,
        file_path: str,
        start_ts: TimestampInput,
        end_ts: TimestampInput,
        pattern: Optional[str] = None,
        replay_cutoff: Optional[TimestampInput] = None,
        max_digest_chars: int = 8000,
    ) -> dict[str, Any]:
        """Start an async log-seek job (returns in <50ms), hitting NVMe cache or single-flight when possible."""
        start_epoch = coerce_ts(start_ts)
        end_epoch = coerce_ts(end_ts)
        cutoff_epoch = coerce_ts(replay_cutoff) if replay_cutoff is not None else None
        effective_end = min(end_epoch, cutoff_epoch) if cutoff_epoch is not None else end_epoch

        cache_key = self._make_cache_key(
            host=host,
            file_path=file_path,
            start_ts=start_epoch,
            end_ts=effective_end,
            pattern=pattern,
            replay_cutoff=cutoff_epoch,
        )

        with self._lock:
            cached = self._read_nvme_cache(cache_key)
            if cached is not None:
                task_id = f"seek_{uuid.uuid4().hex[:12]}"
                matches = list(cached["matches"])
                digest, truncated = _build_digest(matches, max_digest_chars)
                art_path = cached.get("artifact_path")
                if art_path is None or not os.path.exists(art_path):
                    art_path = self._write_artifact(task_id, matches)
                task = _LogSeekTask(
                    task_id=task_id,
                    cache_key=cache_key,
                    host=host,
                    file_path=file_path,
                    start_ts=start_epoch,
                    end_ts=effective_end,
                    pattern=pattern,
                    replay_cutoff=cutoff_epoch,
                    max_digest_chars=max_digest_chars,
                    status="completed",
                    progress=1.0,
                    partial_matches=matches,
                    digest=digest,
                    truncated=truncated,
                    artifact_path=art_path,
                    probes_used=0,
                    bytes_scanned=0,
                    network_bytes=0,
                    file_size=int(cached.get("file_size", 0)),
                    cache_hit=True,
                    single_flight_hit=False,
                )
                task.done_event.set()
                self._tasks[task_id] = task
                return {
                    "resultType": "task",
                    "taskId": task_id,
                    "status": "completed",
                    "pollIntervalMs": self.poll_interval_ms,
                    "cache_hit": True,
                    "single_flight_hit": False,
                    "network_bytes": 0,
                    "bytes_scanned": 0,
                    "probes_used": 0,
                    "match_count": len(matches),
                    "digest": digest,
                    "artifact_path": art_path,
                }

            existing_id = self._inflight.get(cache_key)
            if existing_id is not None:
                existing = self._tasks.get(existing_id)
                if existing is not None and existing.status == "working":
                    existing.single_flight_hit = True
                    existing.single_flight_subscribers += 1
                    return {
                        "resultType": "task",
                        "taskId": existing.task_id,
                        "status": existing.status,
                        "pollIntervalMs": self.poll_interval_ms,
                        "cache_hit": False,
                        "single_flight_hit": True,
                    }

            task_id = f"seek_{uuid.uuid4().hex[:12]}"
            task = _LogSeekTask(
                task_id=task_id,
                cache_key=cache_key,
                host=host,
                file_path=file_path,
                start_ts=start_epoch,
                end_ts=effective_end,
                pattern=pattern,
                replay_cutoff=cutoff_epoch,
                max_digest_chars=max_digest_chars,
            )
            self._tasks[task_id] = task
            self._inflight[cache_key] = task_id

        worker = threading.Thread(
            target=self._run_seek_task,
            args=(task,),
            name=f"a6-log-seek-{task_id}",
            daemon=True,
        )
        worker.start()

        return {
            "resultType": "task",
            "taskId": task_id,
            "status": "working",
            "pollIntervalMs": self.poll_interval_ms,
            "cache_hit": False,
            "single_flight_hit": False,
        }

    def _run_seek_task(self, task: _LogSeekTask) -> None:
        try:
            if self.simulated_io_delay_s > 0.0:
                deadline = time.monotonic() + self.simulated_io_delay_s
                while time.monotonic() < deadline:
                    if task.cancel_event.is_set():
                        self._finalize_cancelled(task)
                        return
                    time.sleep(min(0.01, max(0.0, deadline - time.monotonic())))

            if task.cancel_event.is_set():
                self._finalize_cancelled(task)
                return

            if task.start_ts > task.end_ts:
                art_path = self._write_artifact(task.task_id, [])
                with self._lock:
                    task.status = "completed"
                    task.progress = 1.0
                    task.artifact_path = art_path
                    self._inflight.pop(task.cache_key, None)
                    task.done_event.set()
                return

            regex = re.compile(task.pattern) if task.pattern else None
            file_size = os.path.getsize(task.file_path)

            with open(task.file_path, "rb") as f:
                start_off, probes_s, bytes_s = binary_search_timestamp_offset(
                    f,
                    file_size,
                    task.start_ts,
                    find_end=False,
                    chunk_bytes=self.chunk_bytes,
                )
                if task.cancel_event.is_set():
                    self._finalize_cancelled(task)
                    return

                end_off, probes_e, bytes_e = binary_search_timestamp_offset(
                    f,
                    file_size,
                    task.end_ts,
                    find_end=True,
                    chunk_bytes=self.chunk_bytes,
                )
                if task.cancel_event.is_set():
                    self._finalize_cancelled(task)
                    return

                if end_off < start_off:
                    end_off = start_off

                probes_total = probes_s + probes_e
                bytes_total = bytes_s + bytes_e

                with self._lock:
                    task.file_size = file_size
                    task.probes_used = probes_total
                    task.bytes_scanned = bytes_total

                # Align cleanly to the start of a full line at or right after start_off.
                if start_off > 0:
                    f.seek(start_off - 1)
                    skipped = f.readline()
                    bytes_total += len(skipped)
                else:
                    f.seek(0)

                matches: list[str] = []
                cur_ts: Optional[float] = None
                cur_lines: list[str] = []
                span = max(1, end_off - start_off)
                lines_since_checkpoint = 0
                extra_after_end = 0

                def flush_entry() -> None:
                    nonlocal cur_ts, cur_lines
                    if cur_ts is not None and cur_lines:
                        if task.start_ts <= cur_ts <= task.end_ts:
                            entry_text = "\n".join(cur_lines)
                            if regex is None or regex.search(entry_text):
                                matches.append(entry_text)
                    cur_ts = None
                    cur_lines = []

                while True:
                    if task.cancel_event.is_set():
                        self._finalize_cancelled(task)
                        return

                    pos_before = f.tell()
                    if pos_before >= end_off and cur_ts is None:
                        break
                    if pos_before >= end_off and extra_after_end >= self.chunk_bytes:
                        break

                    raw = f.readline()
                    if not raw:
                        break
                    bytes_total += len(raw)
                    if pos_before >= end_off:
                        extra_after_end += len(raw)

                    line_str = raw.decode("utf-8", errors="replace").rstrip("\r\n")
                    ts = parse_iso_ts(raw)
                    if ts is not None:
                        flush_entry()
                        if pos_before >= end_off:
                            break
                        cur_ts = ts
                        cur_lines = [line_str]
                    else:
                        if cur_ts is not None:
                            cur_lines.append(line_str)

                    lines_since_checkpoint += 1
                    if lines_since_checkpoint >= 64:
                        lines_since_checkpoint = 0
                        prog = min(0.99, max(0.0, (f.tell() - start_off) / span))
                        with self._lock:
                            task.progress = prog
                            task.bytes_scanned = bytes_total
                            task.partial_matches = list(matches)

                flush_entry()

            digest, truncated = _build_digest(matches, task.max_digest_chars)
            art_path = self._write_artifact(task.task_id, matches)

            cache_payload = {
                "matches": matches,
                "artifact_path": art_path,
                "file_size": file_size,
            }

            with self._lock:
                if task.cancel_event.is_set() or task.status == "cancelled":
                    task.status = "cancelled"
                    self._inflight.pop(task.cache_key, None)
                    task.done_event.set()
                    return
                self._write_nvme_cache(task.cache_key, cache_payload)
                task.partial_matches = matches
                task.digest = digest
                task.truncated = truncated
                task.artifact_path = art_path
                task.bytes_scanned = bytes_total
                task.network_bytes = bytes_total
                task.progress = 1.0
                task.status = "completed"
                self._inflight.pop(task.cache_key, None)
                task.done_event.set()
        except Exception as exc:  # pragma: no cover - defensive runtime isolation
            with self._lock:
                task.status = "failed"
                task.error = str(exc)
                self._inflight.pop(task.cache_key, None)
                task.done_event.set()

    def _finalize_cancelled(self, task: _LogSeekTask) -> None:
        with self._lock:
            task.status = "cancelled"
            self._inflight.pop(task.cache_key, None)
            task.done_event.set()

    def _snapshot(self, task: _LogSeekTask, override_status: Optional[str] = None) -> dict[str, Any]:
        status = override_status or task.status
        matches = list(task.partial_matches)
        if status == "completed":
            digest = task.digest
            truncated = task.truncated
        else:
            digest, truncated = _build_digest(matches, task.max_digest_chars)
        return {
            "taskId": task.task_id,
            "status": status,
            "progress": task.progress,
            "partial_matches": matches,
            "match_count": len(matches),
            "digest": digest,
            "truncated": truncated,
            "artifact_path": task.artifact_path,
            "probes_used": task.probes_used,
            "bytes_scanned": task.bytes_scanned,
            "network_bytes": task.network_bytes,
            "file_size": task.file_size,
            "cache_hit": task.cache_hit,
            "single_flight_hit": task.single_flight_hit,
            "single_flight_subscribers": task.single_flight_subscribers,
            "error": task.error,
        }

    def fetch_status(self, task_id: str) -> dict[str, Any]:
        """Return durable status, progress, checkpointed partial matches, and telemetry."""
        with self._lock:
            task = self._tasks.get(task_id)
            if task is None:
                raise KeyError(f"Unknown task_id: {task_id}")
            return self._snapshot(task)

    def fetch_wait(self, task_id: str, max_wait_s: float = 180.0) -> dict[str, Any]:
        """Wait up to hard-clamped max_wait_s <= 180.0s, returning completed digest or partial rows."""
        with self._lock:
            task = self._tasks.get(task_id)
            if task is None:
                raise KeyError(f"Unknown task_id: {task_id}")

        requested_wait = float(max_wait_s)
        effective_wait = max(0.0, min(requested_wait, self.MAX_WAIT_S))
        clamped = requested_wait > self.MAX_WAIT_S

        finished = task.done_event.wait(timeout=effective_wait)
        with self._lock:
            override = None if finished or task.status != "working" else "partial"
            snap = self._snapshot(task, override_status=override)
            snap["effective_max_wait_s"] = effective_wait
            snap["max_wait_clamped"] = clamped
            snap["matches"] = list(task.partial_matches)
            return snap

    def fetch_cancel(self, task_id: str) -> dict[str, Any]:
        """Cleanly cancel an in-flight log-seek job."""
        with self._lock:
            task = self._tasks.get(task_id)
            if task is None:
                raise KeyError(f"Unknown task_id: {task_id}")
            already_terminal = task.status in ("completed", "failed", "cancelled")
            if not already_terminal:
                task.cancel_event.set()

        if not already_terminal:
            task.done_event.wait(timeout=1.0)
            with self._lock:
                if task.status == "working":
                    task.status = "cancelled"
                    self._inflight.pop(task.cache_key, None)
                    task.done_event.set()

        with self._lock:
            return {
                "taskId": task.task_id,
                "status": task.status,
                "cancelled": task.status == "cancelled",
            }
