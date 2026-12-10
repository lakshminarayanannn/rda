"""
Zero-dependency HTTP + Server-Sent Events (SSE) Live Observability Server
for the OSS Parallel Investigator-Verifier RCA Lab.

Usage:
    python3 server.py --port 8765
"""

from __future__ import annotations

import argparse
import json
import mimetypes
import queue
import threading
import time
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from runner import ARMS, ParallelRCARun
from tools import list_available_cases

STATIC_DIR = Path(__file__).resolve().parent / "static"


class LabState:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.runs: dict[str, ParallelRCARun] = {}
        self.scoreboard: list[dict[str, Any]] = []
        self.active_run_id: str | None = None
        # Live Real-LLM Session Hub
        self.live_session: dict[str, Any] | None = None
        self.live_events: list[dict[str, Any]] = []
        self.live_subs: list[queue.Queue] = []
        self.live_scoreboard: list[dict[str, Any]] = []

    def init_live_session(self, info: dict[str, Any]) -> None:
        ev = {"type": "live_init", **info, "ts": round(time.time(), 3)}
        with self.lock:
            self.live_session = info
            self.live_events = [ev]
            subs = list(self.live_subs)
        for q in subs:
            q.put(ev)

    def push_live_event(self, payload: dict[str, Any]) -> None:
        ev = payload.get("event", {})
        meta = payload.get("meta")
        wrapped = {"type": ev.get("type", "live_event"), "event": ev, "meta": meta, "ts": round(time.time(), 3)}
        with self.lock:
            self.live_events.append(wrapped)
            if ev.get("type") == "live_finished" and ev.get("summary"):
                s = ev["summary"]
                self.live_scoreboard = [
                    x for x in self.live_scoreboard if x.get("session_id") != s.get("session_id")
                ]
                self.live_scoreboard.append(s)
            subs = list(self.live_subs)
        for q in subs:
            q.put(wrapped)

    def subscribe_live(self) -> tuple[list[dict[str, Any]], queue.Queue]:
        q: queue.Queue = queue.Queue()
        with self.lock:
            backlog = list(self.live_events)
            self.live_subs.append(q)
        return backlog, q

    def unsubscribe_live(self, q: queue.Queue) -> None:
        with self.lock:
            if q in self.live_subs:
                self.live_subs.remove(q)

    def start_run(self, case_id: str, arm_id: str, speed: float = 60.0) -> ParallelRCARun:
        run = ParallelRCARun(case_id=case_id, arm_id=arm_id, speed=speed)
        with self.lock:
            # Stop any currently running job cleanly
            if self.active_run_id and self.active_run_id in self.runs:
                prev = self.runs[self.active_run_id]
                if prev.status == "running":
                    prev.cancel.set()
            self.runs[run.run_id] = run
            self.active_run_id = run.run_id

        def _bg() -> None:
            res = run.run_sync()
            if run.status == "done" and run.summary:
                with self.lock:
                    # Replace existing entry for same (case_id, arm_id) so scoreboard stays crisp
                    self.scoreboard = [
                        s
                        for s in self.scoreboard
                        if not (
                            s["case_id"] == run.case_id and s["arm_id"] == run.arm_id
                        )
                    ]
                    self.scoreboard.append(run.summary)
                    # Sort in arm order
                    order = list(ARMS.keys())
                    self.scoreboard.sort(
                        key=lambda s: (
                            s["case_id"],
                            order.index(s["arm_id"]) if s["arm_id"] in order else 99,
                        )
                    )

        threading.Thread(target=_bg, name=f"run-{run.run_id}", daemon=True).start()
        return run

    def stop_run(self, run_id: str) -> bool:
        with self.lock:
            run = self.runs.get(run_id)
        if not run:
            return False
        run.cancel.set()
        return True

    def clear_scoreboard(self) -> None:
        with self.lock:
            self.scoreboard.clear()


STATE = LabState()


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: Any) -> None:
        # Keep daemon logs tidy
        pass

    def _send_json(self, data: Any, status: int = 200) -> None:
        raw = json.dumps(data).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(raw)

    def _send_file(self, path: Path) -> None:
        if not path.exists() or not path.is_file():
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        raw = path.read_bytes()
        ctype, _ = mimetypes.guess_type(str(path))
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", f"{ctype or 'application/octet-stream'}; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        p = parsed.path

        if p == "/" or p == "/index.html":
            return self._send_file(STATIC_DIR / "index.html")
        if p == "/api/meta":
            return self._send_json(
                {
                    "cases": list_available_cases(),
                    "arms": list(ARMS.values()),
                    "scoreboard": STATE.scoreboard,
                    "active_run_id": STATE.active_run_id,
                }
            )
        if p == "/api/scoreboard":
            with STATE.lock:
                return self._send_json(
                    {"scoreboard": list(STATE.scoreboard), "live_scoreboard": list(STATE.live_scoreboard)}
                )

        if p == "/api/live/stream":
            return self._stream_live_sse()

        if p == "/api/live/state":
            with STATE.lock:
                return self._send_json(
                    {
                        "session": STATE.live_session,
                        "events_count": len(STATE.live_events),
                        "live_scoreboard": list(STATE.live_scoreboard),
                    }
                )

        if p.startswith("/api/runs/") and p.endswith("/stream"):
            run_id = p.split("/")[3]
            with STATE.lock:
                run = STATE.runs.get(run_id)
            if not run:
                return self._send_json({"error": "run not found"}, status=404)
            return self._stream_sse(run)

        if p.startswith("/api/runs/"):
            run_id = p.split("/")[3]
            with STATE.lock:
                run = STATE.runs.get(run_id)
            if not run:
                return self._send_json({"error": "run not found"}, status=404)
            return self._send_json(
                {"run_id": run.run_id, "status": run.status, "summary": run.summary}
            )

        self.send_error(HTTPStatus.NOT_FOUND)

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        p = parsed.path
        length = int(self.headers.get("Content-Length", "0") or 0)
        body_raw = self.rfile.read(length) if length > 0 else b"{}"
        try:
            body = json.loads(body_raw.decode("utf-8")) if body_raw else {}
        except Exception:
            body = {}

        if p == "/api/runs":
            case_id = body.get("case_id", "zookeeper-3829")
            arm_id = body.get("arm_id", "arm2_blind_falsifier")
            speed = float(body.get("speed", 60.0))
            try:
                run = STATE.start_run(case_id=case_id, arm_id=arm_id, speed=speed)
            except Exception as exc:
                return self._send_json({"error": str(exc)}, status=400)
            return self._send_json(
                {"run_id": run.run_id, "case_id": case_id, "arm_id": arm_id},
                status=201,
            )

        if p.startswith("/api/runs/") and p.endswith("/stop"):
            run_id = p.split("/")[3]
            ok = STATE.stop_run(run_id)
            return self._send_json({"stopped": ok})

        if p == "/api/scoreboard/clear":
            STATE.clear_scoreboard()
            return self._send_json({"cleared": True})

        if p == "/api/live/init":
            STATE.init_live_session(body)
            return self._send_json({"ok": True})

        if p == "/api/live/event":
            STATE.push_live_event(body)
            return self._send_json({"ok": True})

        self.send_error(HTTPStatus.NOT_FOUND)

    def _stream_live_sse(self) -> None:
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "keep-alive")
        self.send_header("X-Accel-Buffering", "no")
        self.end_headers()

        backlog, q = STATE.subscribe_live()
        try:
            for item in backlog:
                self.wfile.write(f"event: live\ndata: {json.dumps(item)}\n\n".encode("utf-8"))
                self.wfile.flush()
            while True:
                try:
                    item = q.get(timeout=2.0)
                    self.wfile.write(f"event: live\ndata: {json.dumps(item)}\n\n".encode("utf-8"))
                    self.wfile.flush()
                except queue.Empty:
                    self.wfile.write(b": keepalive\n\n")
                    self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            pass
        finally:
            STATE.unsubscribe_live(q)

    def _stream_sse(self, run: ParallelRCARun) -> None:
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "keep-alive")
        self.send_header("X-Accel-Buffering", "no")
        self.end_headers()

        backlog, q = run.subscribe()
        try:
            last_seq = 0
            for ev in backlog:
                self._write_sse(ev)
                last_seq = ev["seq"]
                if ev["type"] in ("run_finished", "run_stopped", "run_error"):
                    return
            while True:
                try:
                    ev = q.get(timeout=1.0)
                except queue.Empty:
                    self.wfile.write(b": keepalive\n\n")
                    self.wfile.flush()
                    if run.status in ("done", "stopped", "error"):
                        return
                    continue
                if ev["seq"] <= last_seq:
                    continue
                self._write_sse(ev)
                last_seq = ev["seq"]
                if ev["type"] in ("run_finished", "run_stopped", "run_error"):
                    return
        except (BrokenPipeError, ConnectionResetError):
            pass
        finally:
            run.unsubscribe(q)

    def _write_sse(self, ev: dict[str, Any]) -> None:
        chunk = f"event: {ev['type']}\ndata: {json.dumps(ev)}\n\n".encode("utf-8")
        self.wfile.write(chunk)
        self.wfile.flush()


def main() -> None:
    parser = argparse.ArgumentParser(description="Live OSS Parallel RCA Lab Server")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()

    STATIC_DIR.mkdir(parents=True, exist_ok=True)
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    server.daemon_threads = True
    print(f"OSS Parallel RCA Lab listening at http://{args.host}:{args.port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
