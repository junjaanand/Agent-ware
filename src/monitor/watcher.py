"""ServiceWatcher: live HTTP health/endpoint poller, log tailer, and 5xx spike auto-trigger."""

from __future__ import annotations

import asyncio
import time
import uuid
from collections import deque
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

from src.safety.sanitizer import Sanitizer


def _utc_now_iso() -> str:
    return datetime.now(UTC).isoformat()


SpikeCallback = Callable[[str, dict[str, Any]], Awaitable[Any]]


class ServiceWatcher:
    """Monitors a real target HTTP service, tracks rolling latency/5xx metrics, and triggers CanaryGate runs."""

    def __init__(
        self,
        target_id: str,
        service_url: str,
        *,
        health_endpoint: str = "/health",
        poll_interval_sec: float = 4.0,
        window_size: int = 60,
        spike_threshold: int = 2,
        cooldown_sec: float = 45.0,
        log_file_path: str | None = None,
        on_spike: SpikeCallback | None = None,
    ) -> None:
        self.target_id = target_id
        self.service_url = service_url.rstrip("/")
        self.health_endpoint = health_endpoint if health_endpoint.startswith("/") else f"/{health_endpoint}"
        self.poll_interval_sec = max(1.0, float(poll_interval_sec))
        self.spike_threshold = max(1, int(spike_threshold))
        self.cooldown_sec = max(5.0, float(cooldown_sec))
        self.log_file_path = log_file_path
        self.on_spike = on_spike

        self.samples: deque[dict[str, Any]] = deque(maxlen=window_size)
        self.logs: deque[dict[str, Any]] = deque(maxlen=150)
        self._sanitizer = Sanitizer()
        self._task: asyncio.Task[None] | None = None
        self._stop_event = asyncio.Event()
        self._last_trigger_ts: float = 0.0
        self._consecutive_5xx: int = 0
        self._log_offset: int = 0

    @property
    def is_running(self) -> bool:
        return self._task is not None and not self._task.done()

    def start(self) -> None:
        """Start background async HTTP polling loop if not already running."""
        if self.is_running:
            return
        self._stop_event.clear()
        self._task = asyncio.create_task(self._poll_loop(), name=f"watcher-{self.target_id}")

    async def stop(self) -> None:
        """Stop background polling cleanly."""
        self._stop_event.set()
        if self._task is not None and not self._task.done():
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
        self._task = None

    def reconfigure(
        self,
        *,
        target_id: str | None = None,
        service_url: str | None = None,
        health_endpoint: str | None = None,
        log_file_path: str | None = None,
    ) -> None:
        """Update target endpoint details while preserving watcher handle."""
        if target_id:
            self.target_id = target_id
        if service_url:
            self.service_url = service_url.rstrip("/")
        if health_endpoint:
            self.health_endpoint = (
                health_endpoint if health_endpoint.startswith("/") else f"/{health_endpoint}"
            )
        if log_file_path is not None:
            self.log_file_path = log_file_path
            self._log_offset = 0

    def _append_log(
        self,
        *,
        level: str,
        source: str,
        raw_message: str,
    ) -> dict[str, Any]:
        san = self._sanitizer.sanitize(raw_message, source=source)
        entry = {
            "id": uuid.uuid4().hex[:10],
            "ts": _utc_now_iso(),
            "level": "BLOCKED" if san.warnings else ("REDACTED" if san.secrets_redacted else level),
            "source": source,
            "message": san.sanitized_text[:1000],
            "injection_blocked": bool(san.warnings),
            "secrets_redacted": san.secrets_redacted,
        }
        self.logs.append(entry)
        return entry

    def tail_log_file(self) -> list[dict[str, Any]]:
        """Read any newly appended lines from ``log_file_path`` if configured."""
        if not self.log_file_path:
            return []
        path = Path(self.log_file_path)
        if not path.exists() or not path.is_file():
            return []

        new_entries: list[dict[str, Any]] = []
        try:
            size = path.stat().st_size
            if size < self._log_offset:
                self._log_offset = 0
            with path.open("r", encoding="utf-8", errors="replace") as fh:
                fh.seek(self._log_offset)
                chunk = fh.read(32768)
                self._log_offset = fh.tell()
            for line in chunk.splitlines():
                if not line.strip():
                    continue
                lvl = "ERROR" if ("error" in line.lower() or "traceback" in line.lower() or "500" in line) else "INFO"
                new_entries.append(self._append_log(level=lvl, source="log_file", raw_message=line))
        except Exception:
            pass
        return new_entries

    async def record_probe_event(
        self,
        *,
        endpoint: str,
        status_code: int,
        latency_ms: float,
        error_detail: str = "",
        headers: dict[str, str] | None = None,
        response_body: str = "",
        allow_auto_trigger: bool = True,
    ) -> dict[str, Any]:
        """Record a real HTTP probe/request result, emit sanitized logs, and trigger on 5xx spikes."""
        ts = _utc_now_iso()
        sample = {
            "ts": ts,
            "status_code": int(status_code),
            "latency_ms": round(float(latency_ms), 2),
            "endpoint": endpoint,
            "error": error_detail[:240] if error_detail else "",
        }
        self.samples.append(sample)

        level = "ERROR" if status_code >= 500 or status_code == 0 else ("WARN" if status_code >= 400 else "INFO")
        msg = f"{endpoint} -> HTTP {status_code} ({sample['latency_ms']:.1f}ms)"
        if error_detail:
            msg = f"{msg} | {error_detail}"
        if response_body:
            msg = f"{msg} | {response_body[:400]}"
        if headers:
            hdr_str = " ".join(f"{k}={v}" for k, v in list(headers.items())[:6])
            msg = f"{msg} | headers: {hdr_str[:300]}"

        log_entry = self._append_log(level=level, source="http_monitor", raw_message=msg)

        if status_code >= 500:
            self._consecutive_5xx += 1
        elif 200 <= status_code < 400:
            self._consecutive_5xx = 0

        recent_5xx = sum(1 for s in list(self.samples)[-10:] if s["status_code"] >= 500)
        now = time.monotonic()
        if (
            allow_auto_trigger
            and self.on_spike is not None
            and status_code >= 500
            and (self._consecutive_5xx >= self.spike_threshold or recent_5xx >= self.spike_threshold)
            and (now - self._last_trigger_ts) >= self.cooldown_sec
        ):
            self._last_trigger_ts = now
            incident_payload = {
                "title": f"HTTP {status_code} spike on {endpoint}",
                "endpoint": endpoint,
                "status_code": status_code,
                "error_message": error_detail or f"HTTP {status_code} detected by ServiceWatcher",
                "stack_trace": response_body[:3000],
                "raw_payload": log_entry["message"],
                "source": "service_watcher",
            }
            try:
                await self.on_spike(self.target_id, incident_payload)
            except Exception:
                pass

        return sample

    async def poll_once(
        self,
        endpoint: str | None = None,
        *,
        method: str = "GET",
        json_body: dict[str, Any] | None = None,
        allow_auto_trigger: bool = True,
    ) -> dict[str, Any]:
        """Execute a single live HTTP probe against the watched target service."""
        ep = endpoint or self.health_endpoint
        if not ep.startswith("/"):
            ep = f"/{ep}"
        url = f"{self.service_url}{ep}"

        t0 = time.perf_counter()
        status_code = 0
        body_text = ""
        error_detail = ""
        try:
            async with httpx.AsyncClient(timeout=4.0) as client:
                if method.upper() == "POST":
                    resp = await client.post(url, json=json_body or {})
                else:
                    resp = await client.get(url)
                status_code = resp.status_code
                body_text = resp.text[:2000]
                if status_code >= 500:
                    error_detail = f"Server returned HTTP {status_code}"
        except Exception as exc:
            error_detail = f"{type(exc).__name__}: {str(exc)[:160]}"

        latency_ms = (time.perf_counter() - t0) * 1000.0
        self.tail_log_file()
        return await self.record_probe_event(
            endpoint=ep,
            status_code=status_code,
            latency_ms=latency_ms,
            error_detail=error_detail,
            response_body=body_text,
            allow_auto_trigger=allow_auto_trigger,
        )

    async def _poll_loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                await self.poll_once()
            except asyncio.CancelledError:
                raise
            except Exception:
                pass
            try:
                await asyncio.wait_for(self._stop_event.wait(), timeout=self.poll_interval_sec)
            except TimeoutError:
                continue

    def get_metrics(self) -> dict[str, Any]:
        """Return rolling HTTP metrics and sanitized log stream formatted for the Control Tower UI."""
        samples_list = list(self.samples)
        total = len(samples_list)
        errors_5xx = sum(1 for s in samples_list if s["status_code"] >= 500)
        latencies = [s["latency_ms"] for s in samples_list if s["latency_ms"] > 0]
        avg_latency = round(sum(latencies) / len(latencies), 2) if latencies else 0.0

        return {
            "watcher_running": self.is_running,
            "target_id": self.target_id,
            "service_url": self.service_url,
            "samples": samples_list,
            "logs": list(self.logs),
            "stats": {
                "total": total,
                "errors_5xx": errors_5xx,
                "avg_latency_ms": avg_latency,
            },
        }
