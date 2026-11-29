"""Sub-second run cancellation, subprocess tree termination, and Docker container kill switch."""

from __future__ import annotations

import asyncio
import logging
import os
import shutil
import signal
import subprocess
import sys
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from src.safety.audit_logger import AuditLogger

logger = logging.getLogger(__name__)


class KillSwitchError(asyncio.CancelledError):
    """Raised immediately when an active run is stopped by the Kill Switch."""

    def __init__(self, reason: str = "user_kill_switch", run_id: str | None = None) -> None:
        self.reason = reason
        self.run_id = run_id
        message = (
            f"Run {run_id} aborted by Kill Switch: {reason}"
            if run_id
            else f"Aborted by Kill Switch: {reason}"
        )
        super().__init__(message)


class RunKillHandle:
    """Per-run handle tracking active asyncio tasks, subprocesses, containers, and pending tools."""

    def __init__(self, run_id: str, audit_logger: AuditLogger | None = None) -> None:
        self.run_id = run_id
        self.audit_logger = audit_logger
        self.abort_event = asyncio.Event()
        self.thread_abort_event = threading.Event()
        self.abort_reason: str | None = None
        self.aborted_at: str | None = None
        self._aborted = False
        self._lock = threading.Lock()
        self.tasks: list[asyncio.Task[Any]] = []
        self.active_processes: list[Any] = []
        self.active_containers: list[str] = []
        self.pending_tools: list[str] = []
        self.cleanup_paths: list[Path] = []

    @property
    def is_aborted(self) -> bool:
        """Return True once the Kill Switch has been triggered for this run."""
        return self._aborted or self.thread_abort_event.is_set() or self.abort_event.is_set()

    def attach_audit_logger(self, audit_logger: AuditLogger) -> None:
        """Attach an AuditLogger so trigger() records terminal cancellation events."""
        self.audit_logger = audit_logger

    def register_task(self, task: asyncio.Task[Any]) -> None:
        """Register an asyncio Task to be cancelled immediately on Kill Switch trigger."""
        with self._lock:
            if task not in self.tasks:
                self.tasks.append(task)
        if self.is_aborted and not task.done():
            task.cancel(msg=f"KILL_SWITCH:{self.abort_reason or 'user_kill_switch'}")

    def set_task(self, task: asyncio.Task[Any]) -> None:
        """Alias for register_task."""
        self.register_task(task)

    def register_process(self, proc: Any) -> None:
        """Register an active Popen or asyncio.subprocess.Process for immediate termination."""
        with self._lock:
            if proc not in self.active_processes:
                self.active_processes.append(proc)
        if self.is_aborted:
            self._kill_process_sync(proc)

    def unregister_process(self, proc: Any) -> None:
        """Remove a completed process from the active registry."""
        with self._lock:
            if proc in self.active_processes:
                self.active_processes.remove(proc)

    def register_container(self, container_id: str) -> None:
        """Register an active Docker container ID/name for immediate `docker kill`."""
        cid = container_id.strip()
        if not cid:
            return
        with self._lock:
            if cid not in self.active_containers:
                self.active_containers.append(cid)

    def unregister_container(self, container_id: str) -> None:
        """Remove a stopped container ID from the active registry."""
        cid = container_id.strip()
        with self._lock:
            if cid in self.active_containers:
                self.active_containers.remove(cid)

    def register_pending_tool(self, tool_name: str) -> None:
        """Track an in-flight/queued tool call so cancellation marks it in the audit trail."""
        with self._lock:
            self.pending_tools.append(tool_name)

    def clear_pending_tool(self, tool_name: str) -> None:
        """Remove a finished tool call from pending_tools."""
        with self._lock:
            if tool_name in self.pending_tools:
                self.pending_tools.remove(tool_name)

    def register_cleanup_path(self, path: str | Path) -> None:
        """Register a temporary sandbox worktree/folder to remove on Kill Switch."""
        p = Path(path)
        with self._lock:
            if p not in self.cleanup_paths:
                self.cleanup_paths.append(p)

    def check_not_aborted(self) -> None:
        """Raise KillSwitchError immediately if this run has been aborted."""
        if self.is_aborted:
            raise KillSwitchError(
                reason=self.abort_reason or "user_kill_switch",
                run_id=self.run_id,
            )

    @staticmethod
    def _is_proc_running(proc: Any) -> bool:
        poll = getattr(proc, "poll", None)
        if callable(poll):
            return poll() is None
        return getattr(proc, "returncode", None) is None

    @staticmethod
    def _kill_process_sync(proc: Any) -> bool:
        """Synchronously terminate a process and its entire child process tree."""
        pid = getattr(proc, "pid", None)
        if pid is None:
            return False

        killed = False
        if sys.platform == "win32":
            try:
                res = subprocess.run(
                    ["taskkill", "/F", "/T", "/PID", str(pid)],
                    capture_output=True,
                    timeout=5,
                    check=False,
                )
                killed = res.returncode == 0
            except (OSError, subprocess.SubprocessError) as exc:
                logger.debug("taskkill failed for PID %s: %s", pid, exc)
            if RunKillHandle._is_proc_running(proc):
                try:
                    proc.kill()
                    killed = True
                except OSError as exc:
                    logger.debug("proc.kill failed for PID %s: %s", pid, exc)
        else:
            try:
                pgid = os.getpgid(pid)
                # Never signal our own process group if the child shared it.
                if pgid != os.getpgrp():
                    os.killpg(pgid, signal.SIGKILL)
                else:
                    os.kill(pid, signal.SIGKILL)
                killed = True
            except ProcessLookupError:
                killed = False
            except OSError as exc:
                logger.debug("killpg/kill failed for PID %s: %s", pid, exc)
                try:
                    proc.kill()
                    killed = True
                except OSError as inner_exc:
                    logger.debug("Fallback proc.kill failed for PID %s: %s", pid, inner_exc)
        return killed

    @staticmethod
    async def _kill_process_async(proc: Any) -> bool:
        """Terminate a process tree asynchronously without blocking the event loop."""
        pid = getattr(proc, "pid", None)
        if pid is None or not RunKillHandle._is_proc_running(proc):
            return False

        if sys.platform == "win32":
            killed = False
            try:
                killer = await asyncio.create_subprocess_exec(
                    "taskkill",
                    "/F",
                    "/T",
                    "/PID",
                    str(pid),
                    stdout=asyncio.subprocess.DEVNULL,
                    stderr=asyncio.subprocess.DEVNULL,
                )
                await asyncio.wait_for(killer.wait(), timeout=3.0)
                killed = killer.returncode == 0
            except (OSError, TimeoutError) as exc:
                logger.debug("async taskkill failed for PID %s: %s", pid, exc)
            if RunKillHandle._is_proc_running(proc):
                try:
                    proc.kill()
                    killed = True
                except OSError as exc:
                    logger.debug("async fallback proc.kill failed for PID %s: %s", pid, exc)
            return killed

        return RunKillHandle._kill_process_sync(proc)

    @staticmethod
    async def _kill_container_async(container_id: str) -> bool:
        """Execute immediate `docker kill <container_id>` if docker CLI is available."""
        try:
            proc = await asyncio.create_subprocess_exec(
                "docker",
                "kill",
                container_id,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
            )
            await asyncio.wait_for(proc.wait(), timeout=3.0)
            return proc.returncode == 0
        except (OSError, TimeoutError) as exc:
            logger.debug("docker kill failed for %s: %s", container_id, exc)
            return False

    async def abort(self, reason: str = "user_kill_switch") -> dict[str, Any]:
        """Set abort flags, cancel tasks, kill process trees and containers, and return summary."""
        already_aborted = self.is_aborted
        if not already_aborted:
            self._aborted = True
            self.abort_reason = reason
            self.aborted_at = datetime.now(UTC).isoformat()
            self.thread_abort_event.set()
            try:
                self.abort_event.set()
            except RuntimeError:
                pass

        with self._lock:
            tasks_snapshot = list(self.tasks)
            procs_snapshot = list(self.active_processes)
            containers_snapshot = list(self.active_containers)
            pending_snapshot = list(self.pending_tools)
            cleanup_snapshot = list(self.cleanup_paths)

        tasks_cancelled = 0
        for task in tasks_snapshot:
            if not task.done():
                task.cancel(msg=f"KILL_SWITCH:{reason}")
                tasks_cancelled += 1

        killed_pids: list[int] = []
        for proc in procs_snapshot:
            pid = getattr(proc, "pid", None)
            if await self._kill_process_async(proc) and isinstance(pid, int):
                killed_pids.append(pid)

        containers_killed = 0
        for cid in containers_snapshot:
            if await self._kill_container_async(cid):
                containers_killed += 1

        for path in cleanup_snapshot:
            try:
                if path.exists():
                    shutil.rmtree(path, ignore_errors=True)
            except OSError as exc:
                logger.debug("Cleanup failed for %s: %s", path, exc)

        if self.audit_logger is not None and not already_aborted:
            for pending_tool in pending_snapshot:
                self.audit_logger.log(
                    phase="kill_switch",
                    actor="kill_switch",
                    event_type="tool_cancelled",
                    tool_name=pending_tool,
                    policy_verdict="CANCELLED_BY_KILL_SWITCH",
                    result_summary=f"Pending tool '{pending_tool}' cancelled by Kill Switch ({reason}).",
                )
            self.audit_logger.log(
                phase="kill_switch",
                actor="kill_switch",
                event_type="run_aborted",
                policy_verdict="CANCELLED_BY_KILL_SWITCH",
                result_summary=(
                    f"Run aborted immediately: {tasks_cancelled} task(s) cancelled, "
                    f"{len(killed_pids)} process tree(s) killed, {containers_killed} container(s) killed."
                ),
                metadata={
                    "reason": reason,
                    "killed_pids": killed_pids,
                    "containers_killed": containers_killed,
                },
            )

        with self._lock:
            self.active_processes.clear()
            self.active_containers.clear()
            self.pending_tools.clear()

        return {
            "run_id": self.run_id,
            "status": "KILLED",
            "reason": self.abort_reason or reason,
            "aborted_at": self.aborted_at,
            "tasks_cancelled": tasks_cancelled,
            "processes_killed": len(killed_pids),
            "killed_pids": killed_pids,
            "containers_killed": containers_killed,
            "cancelled_pending_tools": pending_snapshot,
            "already_aborted": already_aborted,
        }


class KillSwitchCoordinator:
    """Central registry managing RunKillHandles across all active CanaryGate runs."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._handles: dict[str, RunKillHandle] = {}

    def create_handle(
        self,
        run_id: str,
        audit_logger: AuditLogger | None = None,
    ) -> RunKillHandle:
        """Create and register a new RunKillHandle for `run_id`."""
        handle = RunKillHandle(run_id=run_id, audit_logger=audit_logger)
        with self._lock:
            self._handles[run_id] = handle
        return handle

    def get_handle(self, run_id: str) -> RunKillHandle | None:
        """Return the RunKillHandle for `run_id`, or None if not registered."""
        with self._lock:
            return self._handles.get(run_id)

    def remove_handle(self, run_id: str) -> None:
        """Unregister a finished run handle."""
        with self._lock:
            self._handles.pop(run_id, None)

    def list_handles(self) -> dict[str, RunKillHandle]:
        """Return a shallow copy of registered run handles."""
        with self._lock:
            return dict(self._handles)

    async def trigger(self, run_id: str, reason: str = "user_kill_switch") -> dict[str, Any]:
        """Trigger immediate kill switch for `run_id` and return execution summary."""
        handle = self.get_handle(run_id)
        if handle is None:
            return {
                "run_id": run_id,
                "status": "NOT_FOUND",
                "reason": reason,
                "aborted_at": None,
                "tasks_cancelled": 0,
                "processes_killed": 0,
                "killed_pids": [],
                "containers_killed": 0,
                "cancelled_pending_tools": [],
                "already_aborted": False,
            }
        return await handle.abort(reason=reason)
