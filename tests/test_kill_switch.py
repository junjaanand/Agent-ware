"""Unit tests for KillSwitchCoordinator, RunKillHandle, and AuditLogger kill events."""

from __future__ import annotations

import asyncio
import subprocess
import sys
import time
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest

from src.safety.audit_logger import AuditLogger
from src.safety.kill_switch import KillSwitchCoordinator, KillSwitchError


def test_kill_switch_error_inherits_cancelled_error() -> None:
    err = KillSwitchError(reason="manual_stop", run_id="run_1")
    assert isinstance(err, asyncio.CancelledError)
    assert "run_1" in str(err)
    assert err.reason == "manual_stop"


def _spawn_sleeper_popen() -> subprocess.Popen[bytes]:
    kwargs: dict[str, object] = {}
    if sys.platform == "win32":
        kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        kwargs["start_new_session"] = True
    return subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(30)"],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        **kwargs,  # type: ignore[arg-type]
    )


@pytest.mark.asyncio
async def test_kill_switch_cancels_task_kills_subprocess_and_logs_audit(tmp_path: Path) -> None:
    coordinator = KillSwitchCoordinator()
    audit = AuditLogger(run_id="run_kill_test", traces_dir=tmp_path)
    handle = coordinator.create_handle("run_kill_test", audit_logger=audit)

    # Start a real long-running subprocess (sleep 30s) and register it on handle.
    proc = await asyncio.to_thread(_spawn_sleeper_popen)
    handle.register_process(proc)
    handle.register_pending_tool("sandbox_run")

    started = asyncio.Event()
    cancelled_inside = False

    async def fake_agent_loop() -> None:
        nonlocal cancelled_inside
        started.set()
        try:
            while True:
                handle.check_not_aborted()
                await asyncio.sleep(0.05)
        except asyncio.CancelledError:
            cancelled_inside = True
            raise

    task = asyncio.create_task(fake_agent_loop())
    handle.register_task(task)
    await started.wait()

    t0 = time.perf_counter()
    summary = await coordinator.trigger("run_kill_test", reason="operator_abort")
    elapsed = time.perf_counter() - t0

    with pytest.raises(asyncio.CancelledError):
        await task

    # Ensure process is dead immediately without waiting 30s.
    try:
        proc.wait(timeout=2.0)
    except subprocess.TimeoutExpired:
        proc.kill()
        pytest.fail("Subprocess survived Kill Switch!")

    assert cancelled_inside is True
    assert handle.is_aborted is True
    assert handle.abort_event.is_set() is True
    assert handle.thread_abort_event.is_set() is True
    assert elapsed < 3.0
    assert summary["status"] == "KILLED"
    assert summary["tasks_cancelled"] == 1
    assert summary["processes_killed"] >= 1
    assert proc.pid in summary["killed_pids"]
    assert summary["cancelled_pending_tools"] == ["sandbox_run"]

    with pytest.raises(KillSwitchError):
        handle.check_not_aborted()

    events = audit.get_events()
    assert len(events) == 2
    assert events[0].policy_verdict == "CANCELLED_BY_KILL_SWITCH"
    assert events[0].tool_name == "sandbox_run"
    assert events[1].event_type == "run_aborted"
    assert audit.get_summary()["killed"] is True

    # Triggering again is idempotent.
    second = await coordinator.trigger("run_kill_test", reason="operator_abort")
    assert second["already_aborted"] is True


@pytest.mark.asyncio
async def test_kill_switch_kills_registered_docker_containers_and_handles_missing_run() -> None:
    coordinator = KillSwitchCoordinator()
    missing = await coordinator.trigger("nonexistent_run")
    assert missing["status"] == "NOT_FOUND"
    assert missing["tasks_cancelled"] == 0

    handle = coordinator.create_handle("run_docker")
    handle.register_container("cg_sandbox_abc123")

    fake_proc = AsyncMock()
    fake_proc.returncode = 0
    fake_proc.wait = AsyncMock(return_value=0)

    with patch("src.safety.kill_switch.asyncio.create_subprocess_exec", return_value=fake_proc) as mock_exec:
        summary = await coordinator.trigger("run_docker", reason="kill_docker")

    mock_exec.assert_called_once()
    call_args = mock_exec.call_args[0]
    assert call_args[:3] == ("docker", "kill", "cg_sandbox_abc123")
    assert summary["containers_killed"] == 1


@pytest.mark.asyncio
async def test_kill_switch_kills_asyncio_subprocess() -> None:
    coordinator = KillSwitchCoordinator()
    handle = coordinator.create_handle("run_async_subproc")

    creationflags = subprocess.CREATE_NEW_PROCESS_GROUP if sys.platform == "win32" else 0
    proc = await asyncio.create_subprocess_exec(
        sys.executable,
        "-c",
        "import time; time.sleep(30)",
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        creationflags=creationflags,
        start_new_session=(sys.platform != "win32"),
    )
    handle.register_process(proc)

    summary = await coordinator.trigger("run_async_subproc", reason="kill_async_proc")
    assert summary["status"] == "KILLED"
    assert summary["processes_killed"] == 1
    assert proc.pid in summary["killed_pids"]

    await asyncio.wait_for(proc.wait(), timeout=2.0)
    assert proc.returncode is not None
