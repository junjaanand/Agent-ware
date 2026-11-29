"""Append-only secret-scrubbed JSONL audit logger with async SSE queue fan-out."""

from __future__ import annotations

import asyncio
import logging
import re
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field, ValidationError

from src.safety.sanitizer import Sanitizer

logger = logging.getLogger(__name__)

SAFE_RUN_ID_RE = re.compile(r"[^A-Za-z0-9_.-]")


class AuditEvent(BaseModel):
    """Single immutable audit event persisted to `traces/{run_id}.jsonl`."""

    seq: int
    timestamp_utc: str
    run_id: str
    phase: str
    actor: str
    event_type: str = "step"
    tool_name: str | None = None
    args_sanitized: Any = None
    policy_verdict: str | None = None
    result_summary: str = ""
    tokens_in: int = 0
    tokens_out: int = 0
    cost_usd: float = 0.0
    duration_ms: float = 0.0
    metadata: dict[str, Any] = Field(default_factory=dict)


class AuditLogger:
    """Thread-safe append-only JSONL audit logger with live async SSE subscriber queues."""

    def __init__(
        self,
        run_id: str,
        traces_dir: str | Path = "traces",
        sanitizer: Sanitizer | None = None,
    ) -> None:
        self.run_id = run_id
        self.traces_dir = Path(traces_dir)
        self.traces_dir.mkdir(parents=True, exist_ok=True)
        safe_id = SAFE_RUN_ID_RE.sub("_", run_id).strip(".") or "run"
        self.trace_path = self.traces_dir / f"{safe_id}.jsonl"
        self._sanitizer = sanitizer or Sanitizer(load_env_secrets=True)
        self._lock = threading.Lock()
        self._seq = self._detect_existing_seq()
        self._subscribers: dict[asyncio.Queue[AuditEvent], asyncio.AbstractEventLoop | None] = {}

    def _detect_existing_seq(self) -> int:
        if not self.trace_path.exists():
            return 0
        max_seq = 0
        try:
            with self.trace_path.open("r", encoding="utf-8") as handle:
                for line in handle:
                    stripped = line.strip()
                    if not stripped:
                        continue
                    try:
                        event = AuditEvent.model_validate_json(stripped)
                        max_seq = max(max_seq, event.seq)
                    except (ValidationError, ValueError) as exc:
                        logger.debug("Skipping malformed audit line during seq scan: %s", exc)
                        max_seq += 1
        except OSError:
            return 0
        return max_seq

    def _scrub_value(self, value: Any) -> Any:
        if value is None:
            return None
        if isinstance(value, str):
            scrubbed, _ = self._sanitizer.scrub_secrets(value)
            return scrubbed
        if isinstance(value, dict):
            return {str(k): self._scrub_value(v) for k, v in value.items()}
        if isinstance(value, list):
            return [self._scrub_value(item) for item in value]
        if isinstance(value, tuple):
            return [self._scrub_value(item) for item in value]
        return value

    @staticmethod
    def _safe_queue_put(queue: asyncio.Queue[AuditEvent], event: AuditEvent) -> None:
        try:
            queue.put_nowait(event)
        except asyncio.QueueFull:
            pass

    def subscribe(self, maxsize: int = 1000) -> asyncio.Queue[AuditEvent]:
        """Register and return an asyncio.Queue receiving every future AuditEvent."""
        try:
            loop: asyncio.AbstractEventLoop | None = asyncio.get_running_loop()
        except RuntimeError:
            loop = None
        queue: asyncio.Queue[AuditEvent] = asyncio.Queue(maxsize=maxsize)
        with self._lock:
            self._subscribers[queue] = loop
        return queue

    def unsubscribe(self, queue: asyncio.Queue[AuditEvent]) -> None:
        """Unregister an SSE subscriber queue."""
        with self._lock:
            self._subscribers.pop(queue, None)

    def log(
        self,
        phase: str,
        actor: str,
        event_type: str = "step",
        tool_name: str | None = None,
        args_sanitized: Any = None,
        policy_verdict: str | None = None,
        result_summary: str = "",
        tokens_in: int = 0,
        tokens_out: int = 0,
        cost_usd: float = 0.0,
        duration_ms: float = 0.0,
        metadata: dict[str, Any] | None = None,
    ) -> AuditEvent:
        """Scrub secrets, append event atomically to JSONL, and push to SSE subscribers."""
        scrubbed_args = self._scrub_value(args_sanitized)
        scrubbed_summary = str(self._scrub_value(result_summary or ""))
        scrubbed_meta = self._scrub_value(metadata or {})
        if not isinstance(scrubbed_meta, dict):
            scrubbed_meta = {"value": scrubbed_meta}

        with self._lock:
            self._seq += 1
            event = AuditEvent(
                seq=self._seq,
                timestamp_utc=datetime.now(UTC).isoformat(),
                run_id=self.run_id,
                phase=phase,
                actor=actor,
                event_type=event_type,
                tool_name=tool_name,
                args_sanitized=scrubbed_args,
                policy_verdict=policy_verdict,
                result_summary=scrubbed_summary,
                tokens_in=int(tokens_in),
                tokens_out=int(tokens_out),
                cost_usd=float(cost_usd),
                duration_ms=float(duration_ms),
                metadata=scrubbed_meta,
            )
            line = event.model_dump_json()
            with self.trace_path.open("a", encoding="utf-8") as handle:
                handle.write(line + "\n")
                handle.flush()
            subscribers_snapshot = list(self._subscribers.items())

        try:
            running_loop: asyncio.AbstractEventLoop | None = asyncio.get_running_loop()
        except RuntimeError:
            running_loop = None

        for queue, sub_loop in subscribers_snapshot:
            if sub_loop is not None and sub_loop is not running_loop and sub_loop.is_running():
                sub_loop.call_soon_threadsafe(self._safe_queue_put, queue, event)
            else:
                self._safe_queue_put(queue, event)

        return event

    async def alog(
        self,
        phase: str,
        actor: str,
        event_type: str = "step",
        tool_name: str | None = None,
        args_sanitized: Any = None,
        policy_verdict: str | None = None,
        result_summary: str = "",
        tokens_in: int = 0,
        tokens_out: int = 0,
        cost_usd: float = 0.0,
        duration_ms: float = 0.0,
        metadata: dict[str, Any] | None = None,
    ) -> AuditEvent:
        """Async wrapper around `log`."""
        return self.log(
            phase=phase,
            actor=actor,
            event_type=event_type,
            tool_name=tool_name,
            args_sanitized=args_sanitized,
            policy_verdict=policy_verdict,
            result_summary=result_summary,
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            cost_usd=cost_usd,
            duration_ms=duration_ms,
            metadata=metadata,
        )

    @staticmethod
    def load_trace(path: str | Path) -> list[AuditEvent]:
        """Load and validate an AuditEvent list from a JSONL trace file."""
        trace_file = Path(path)
        if not trace_file.exists():
            return []
        events: list[AuditEvent] = []
        with trace_file.open("r", encoding="utf-8") as handle:
            for line in handle:
                stripped = line.strip()
                if not stripped:
                    continue
                events.append(AuditEvent.model_validate_json(stripped))
        return events

    def get_events(self) -> list[AuditEvent]:
        """Return all persisted AuditEvents for this run."""
        return self.load_trace(self.trace_path)

    def get_summary(self) -> dict[str, Any]:
        """Aggregate metrics, phases, tools, blocks, and kill status from the persisted trace."""
        events = self.get_events()
        phases: list[str] = []
        tools: list[str] = []
        policy_blocks = 0
        killed = False
        total_tokens_in = 0
        total_tokens_out = 0
        total_cost_usd = 0.0
        total_duration_ms = 0.0

        for ev in events:
            if ev.phase and ev.phase not in phases:
                phases.append(ev.phase)
            if ev.tool_name and ev.tool_name not in tools:
                tools.append(ev.tool_name)
            if ev.policy_verdict in {"DENY", "BLOCKED"} or ev.event_type == "policy_block":
                policy_blocks += 1
            if (
                ev.policy_verdict == "CANCELLED_BY_KILL_SWITCH"
                or ev.event_type == "run_aborted"
                or ev.actor == "kill_switch"
            ):
                killed = True
            total_tokens_in += ev.tokens_in
            total_tokens_out += ev.tokens_out
            total_cost_usd += ev.cost_usd
            total_duration_ms += ev.duration_ms

        return {
            "run_id": self.run_id,
            "trace_path": str(self.trace_path),
            "event_count": len(events),
            "total_tokens_in": total_tokens_in,
            "total_tokens_out": total_tokens_out,
            "total_cost_usd": round(total_cost_usd, 6),
            "total_duration_ms": round(total_duration_ms, 3),
            "phases": phases,
            "tools_used": tools,
            "policy_blocks": policy_blocks,
            "killed": killed,
            "last_phase": events[-1].phase if events else None,
            "last_event_type": events[-1].event_type if events else None,
        }
