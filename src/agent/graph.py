"""LangGraph StateGraph assembly, AsyncSqliteSaver checkpointing, interrupt() gate, and run APIs."""

from __future__ import annotations

import asyncio
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import aiosqlite
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command

from src.agent.llm_client import LLMRouter
from src.agent.mcp_tools import build_repo_graph
from src.agent.nodes import (
    CanaryState,
    RunContext,
    clear_run_context,
    gate_node,
    get_cached_run_state,
    graphify_node,
    hypothesize_node,
    keenable_node,
    list_cached_run_states,
    notify_node,
    observe_node,
    patch_node,
    register_run_context,
    reproduce_node,
    revise_hypothesis_node,
    safe_stop_node,
    sanitize_node,
    stage_node,
    update_public_run_state,
    verify_node,
)
from src.config import get_settings
from src.safety.audit_logger import AuditLogger
from src.safety.kill_switch import KillSwitchError, RunKillHandle
from src.safety.policy_engine import PolicyEngine


def _utc_now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _is_terminal_stop(state: CanaryState) -> bool:
    return state.get("status") in {"FAILED_BUDGET", "ESCALATED_SAFE_STOP", "KILLED"}


def _route_after_observe(state: CanaryState) -> str:
    return "safe_stop_node" if _is_terminal_stop(state) else "graphify_node"


def _route_after_graphify(state: CanaryState) -> str:
    return "safe_stop_node" if _is_terminal_stop(state) else "hypothesize_node"


def _route_after_hypothesize(state: CanaryState) -> str:
    if _is_terminal_stop(state):
        return "safe_stop_node"
    if (
        state.get("need_external_research")
        and state.get("research_query")
        and not state.get("research_done")
    ):
        return "keenable_node"
    return "reproduce_node"


def _route_after_keenable(state: CanaryState) -> str:
    return "safe_stop_node" if _is_terminal_stop(state) else "reproduce_node"


def _route_after_reproduce(state: CanaryState) -> str:
    if _is_terminal_stop(state):
        return "safe_stop_node"
    if state.get("repro_confirmed"):
        return "patch_node"
    attempts = int(state.get("repro_attempts", 0))
    max_attempts = int(state.get("max_repro_attempts", 2))
    steps = int(state.get("step_count", 0))
    max_steps = int(state.get("max_steps", 12))
    if attempts < max_attempts and steps < max_steps:
        return "revise_hypothesis_node"
    return "safe_stop_node"


def _route_after_revise(state: CanaryState) -> str:
    return "safe_stop_node" if _is_terminal_stop(state) else "reproduce_node"


def _route_after_patch(state: CanaryState) -> str:
    if _is_terminal_stop(state) or state.get("patch_strategy") == "escalate":
        return "safe_stop_node"
    if not state.get("candidate_diff"):
        attempts = int(state.get("patch_attempts", 0))
        max_attempts = int(state.get("max_patch_attempts", 2))
        steps = int(state.get("step_count", 0))
        max_steps = int(state.get("max_steps", 12))
        if attempts < max_attempts and steps < max_steps:
            return "patch_node"
        return "safe_stop_node"
    return "verify_node"


def _route_after_verify(state: CanaryState) -> str:
    if _is_terminal_stop(state):
        return "safe_stop_node"
    if state.get("tests_passed"):
        return "stage_node"
    attempts = int(state.get("patch_attempts", 0))
    max_attempts = int(state.get("max_patch_attempts", 2))
    steps = int(state.get("step_count", 0))
    max_steps = int(state.get("max_steps", 12))
    if attempts < max_attempts and steps < max_steps:
        return "patch_node"
    return "safe_stop_node"


def _route_after_stage(state: CanaryState) -> str:
    return "safe_stop_node" if _is_terminal_stop(state) else "gate_node"


def build_canary_graph(checkpointer: Any = None) -> Any:
    """Compile CanaryGate's cyclic self-correcting LangGraph StateGraph."""
    builder = StateGraph(CanaryState)

    builder.add_node("sanitize_node", sanitize_node)
    builder.add_node("observe_node", observe_node)
    builder.add_node("graphify_node", graphify_node)
    builder.add_node("hypothesize_node", hypothesize_node)
    builder.add_node("keenable_node", keenable_node)
    builder.add_node("reproduce_node", reproduce_node)
    builder.add_node("revise_hypothesis_node", revise_hypothesis_node)
    builder.add_node("patch_node", patch_node)
    builder.add_node("verify_node", verify_node)
    builder.add_node("stage_node", stage_node)
    builder.add_node("gate_node", gate_node)
    builder.add_node("notify_node", notify_node)
    builder.add_node("safe_stop_node", safe_stop_node)

    builder.add_edge(START, "sanitize_node")
    builder.add_edge("sanitize_node", "observe_node")
    builder.add_conditional_edges(
        "observe_node",
        _route_after_observe,
        {"graphify_node": "graphify_node", "safe_stop_node": "safe_stop_node"},
    )
    builder.add_conditional_edges(
        "graphify_node",
        _route_after_graphify,
        {"hypothesize_node": "hypothesize_node", "safe_stop_node": "safe_stop_node"},
    )
    builder.add_conditional_edges(
        "hypothesize_node",
        _route_after_hypothesize,
        {
            "keenable_node": "keenable_node",
            "reproduce_node": "reproduce_node",
            "safe_stop_node": "safe_stop_node",
        },
    )
    builder.add_conditional_edges(
        "keenable_node",
        _route_after_keenable,
        {"reproduce_node": "reproduce_node", "safe_stop_node": "safe_stop_node"},
    )
    builder.add_conditional_edges(
        "reproduce_node",
        _route_after_reproduce,
        {
            "patch_node": "patch_node",
            "revise_hypothesis_node": "revise_hypothesis_node",
            "safe_stop_node": "safe_stop_node",
        },
    )
    builder.add_conditional_edges(
        "revise_hypothesis_node",
        _route_after_revise,
        {"reproduce_node": "reproduce_node", "safe_stop_node": "safe_stop_node"},
    )
    builder.add_conditional_edges(
        "patch_node",
        _route_after_patch,
        {
            "verify_node": "verify_node",
            "patch_node": "patch_node",
            "safe_stop_node": "safe_stop_node",
        },
    )
    builder.add_conditional_edges(
        "verify_node",
        _route_after_verify,
        {
            "stage_node": "stage_node",
            "patch_node": "patch_node",
            "safe_stop_node": "safe_stop_node",
        },
    )
    builder.add_conditional_edges(
        "stage_node",
        _route_after_stage,
        {"gate_node": "gate_node", "safe_stop_node": "safe_stop_node"},
    )
    builder.add_edge("gate_node", "notify_node")
    builder.add_edge("notify_node", END)
    builder.add_edge("safe_stop_node", END)

    return builder.compile(checkpointer=checkpointer)


def _handle_kill_cleanup(
    run_id: str,
    ctx: RunContext,
    audit: AuditLogger,
    reason: str = "user_kill_switch",
) -> dict[str, Any]:
    """Ensure sandbox cleanup and terminal KILLED state mirror on Kill Switch cancellation."""
    if ctx.sandbox is not None:
        ctx.sandbox.cleanup()
        ctx.sandbox = None

    current = get_cached_run_state(run_id) or {"run_id": run_id}
    current.update(
        {
            "status": "KILLED",
            "phase": "kill_switch",
            "gate_pending": False,
            "finished_at_iso": _utc_now_iso(),
            "error": f"Aborted by Kill Switch ({reason})",
        }
    )
    summary = update_public_run_state(run_id, current)

    audit_summary = audit.get_summary()
    if not audit_summary.get("killed"):
        audit.log(
            phase="kill_switch",
            actor="kill_switch",
            event_type="run_aborted",
            policy_verdict="CANCELLED_BY_KILL_SWITCH",
            result_summary=f"Run {run_id} aborted mid-flight by Kill Switch ({reason}).",
        )
    clear_run_context(run_id)
    return summary


async def start_canary_run(
    run_id: str,
    target_config: dict[str, Any],
    incident: dict[str, Any],
    audit: AuditLogger,
    kill_handle: RunKillHandle,
    policy: PolicyEngine,
) -> dict[str, Any]:
    """Start an autonomous CanaryGate investigation run and pause at Human Approval Gate ``interrupt()``."""
    settings = get_settings()
    task = asyncio.current_task()
    if task is not None:
        kill_handle.register_task(task)
    kill_handle.attach_audit_logger(audit)

    llm = LLMRouter(settings=settings)
    ctx = RunContext(
        run_id=run_id,
        audit=audit,
        kill_handle=kill_handle,
        policy=policy,
        llm=llm,
        settings=settings,
    )
    register_run_context(ctx)

    started_iso = _utc_now_iso()
    started_mono = time.monotonic()

    initial_state: CanaryState = {
        "run_id": run_id,
        "target_id": str(target_config.get("id") or "default"),
        "target_name": str(target_config.get("name") or "Target App"),
        "status": "SANITIZING",
        "phase": "sanitize",
        "target_config": dict(target_config),
        "incident_raw": dict(incident),
        "incident_sanitized": {},
        "incident_summary": str(incident.get("title") or incident.get("error_message") or "Incident"),
        "injection_warnings": [],
        "secrets_redacted": 0,
        "canary_leaks": [],
        "suspect_commits": [],
        "latest_commit_diff": "",
        "suspect_files": [],
        "blast_radius": [],
        "source_context": {},
        "external_research": [],
        "need_external_research": False,
        "research_query": "",
        "research_url": "",
        "research_done": False,
        "hypotheses_tried": [],
        "current_hypothesis": {},
        "repro_test_path": "tests/test_canary_repro.py",
        "repro_test_code": "",
        "repro_confirmed": False,
        "repro_output": "",
        "repro_attempts": 0,
        "max_repro_attempts": 2,
        "patch_attempts": 0,
        "max_patch_attempts": 2,
        "candidate_diff": "",
        "modified_files": [],
        "patch_strategy": "fix",
        "patch_explanation": "",
        "patch_feedback": "",
        "test_results": {},
        "tests_passed": False,
        "sandbox_logs": [],
        "staged_branch": None,
        "gate_pending": False,
        "gate_decision": None,
        "gate_action": None,
        "pr_url": None,
        "alert_sent": False,
        "policy_blocks": [],
        "step_count": 0,
        "max_steps": int(policy.config.max_steps),
        "total_tokens_in": 0,
        "total_tokens_out": 0,
        "total_cost_usd": 0.0,
        "max_cost_usd": float(policy.config.max_cost_usd),
        "started_at_iso": started_iso,
        "started_at_mono": started_mono,
        "finished_at_iso": None,
        "elapsed_sec": 0.0,
        "budget_exceeded": False,
        "error": None,
    }
    update_public_run_state(run_id, initial_state)

    db_path = Path(settings.canarygate_db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)

    try:
        kill_handle.check_not_aborted()
        async with aiosqlite.connect(str(db_path)) as conn:
            saver = AsyncSqliteSaver(conn)
            await saver.setup()
            compiled = build_canary_graph(checkpointer=saver)
            config = {"configurable": {"thread_id": run_id}}
            result = await compiled.ainvoke(initial_state, config=config)

            snapshot = await compiled.aget_state(config)
            is_interrupted = bool(snapshot and snapshot.next) or ("__interrupt__" in result)

        merged = {**initial_state, **{k: v for k, v in result.items() if k != "__interrupt__"}}
        if is_interrupted:
            merged["status"] = "AWAITING_GATE"
            merged["phase"] = "gate"
            merged["gate_pending"] = True
        else:
            clear_run_context(run_id)

        return update_public_run_state(run_id, merged)

    except (KillSwitchError, asyncio.CancelledError) as exc:
        reason = getattr(exc, "reason", None) or kill_handle.abort_reason or "user_kill_switch"
        _handle_kill_cleanup(run_id, ctx, audit, reason=reason)
        raise KillSwitchError(reason=reason, run_id=run_id) from exc
    except Exception as exc:
        if ctx.sandbox is not None:
            ctx.sandbox.cleanup()
            ctx.sandbox = None
        audit.log(
            phase="error",
            actor="agent",
            event_type="run_error",
            policy_verdict="ERROR",
            result_summary=f"{type(exc).__name__}: {str(exc)[:260]}",
        )
        err_state = get_cached_run_state(run_id) or initial_state
        err_state.update(
            {
                "status": "ERROR",
                "phase": "error",
                "gate_pending": False,
                "finished_at_iso": _utc_now_iso(),
                "error": f"{type(exc).__name__}: {exc}",
            }
        )
        clear_run_context(run_id)
        return update_public_run_state(run_id, err_state)


async def resume_canary_run(
    run_id: str,
    decision: str,
    action: str,
    audit: AuditLogger,
    kill_handle: RunKillHandle,
    policy: PolicyEngine,
) -> dict[str, Any]:
    """Resume a paused run at LangGraph ``interrupt()`` with human approval or rejection."""
    settings = get_settings()
    task = asyncio.current_task()
    if task is not None:
        kill_handle.register_task(task)
    kill_handle.attach_audit_logger(audit)

    try:
        from src.agent.nodes import get_run_context

        ctx = get_run_context(run_id)
        ctx.audit = audit
        ctx.kill_handle = kill_handle
        ctx.policy = policy
    except KeyError:
        ctx = RunContext(
            run_id=run_id,
            audit=audit,
            kill_handle=kill_handle,
            policy=policy,
            llm=LLMRouter(settings=settings),
            settings=settings,
        )
        register_run_context(ctx)

    db_path = Path(settings.canarygate_db_path)
    try:
        kill_handle.check_not_aborted()
        async with aiosqlite.connect(str(db_path)) as conn:
            saver = AsyncSqliteSaver(conn)
            await saver.setup()
            compiled = build_canary_graph(checkpointer=saver)
            config = {"configurable": {"thread_id": run_id}}
            result = await compiled.ainvoke(
                Command(resume={"decision": decision, "action": action}),
                config=config,
            )
        clear_run_context(run_id)
        return update_public_run_state(
            run_id, {k: v for k, v in result.items() if k != "__interrupt__"}
        )
    except (KillSwitchError, asyncio.CancelledError) as exc:
        reason = getattr(exc, "reason", None) or kill_handle.abort_reason or "user_kill_switch"
        _handle_kill_cleanup(run_id, ctx, audit, reason=reason)
        raise KillSwitchError(reason=reason, run_id=run_id) from exc


def get_run_state(run_id: str) -> dict[str, Any] | None:
    """Return the latest RunSummary dict for ``run_id``, or None if unknown."""
    return get_cached_run_state(run_id)


def list_run_states() -> list[dict[str, Any]]:
    """Return all cached RunSummary dicts sorted newest first."""
    return list_cached_run_states()


__all__ = [
    "CanaryState",
    "build_canary_graph",
    "build_repo_graph",
    "get_run_state",
    "list_run_states",
    "resume_canary_run",
    "start_canary_run",
]
