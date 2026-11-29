"""CLI tool for replaying CanaryGate JSONL audit traces (`python -m src.replay traces/<run_id>.jsonl`)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from src.safety.audit_logger import AuditEvent, AuditLogger
from src.safety.sanitizer import Sanitizer


def _verdict_style(verdict: str | None, actor: str) -> str:
    v = (verdict or "").upper()
    if actor == "kill_switch" or "CANCEL" in v or "KILL" in v:
        return "bold red"
    if "BLOCK" in v or "DENY" in v or "VIOLATION" in v:
        return "bold red"
    if "GATE" in v or "WARN" in v or "INTERRUPT" in v:
        return "bold yellow"
    if "ALLOW" in v or "PASS" in v or "APPROVED" in v:
        return "bold green"
    return "cyan"


def _format_args(args_sanitized: Any, max_len: int = 120) -> str:
    if args_sanitized is None:
        return "-"
    if isinstance(args_sanitized, str):
        text = args_sanitized
    else:
        try:
            text = json.dumps(args_sanitized, ensure_ascii=False, separators=(",", ":"))
        except Exception:
            text = str(args_sanitized)
    if len(text) > max_len:
        return text[: max_len - 3] + "..."
    return text


def replay_trace(
    trace_path: str | Path,
    *,
    phase_filter: str | None = None,
    json_output: bool = False,
    console: Console | None = None,
) -> int:
    """Load and display a CanaryGate JSONL trace file. Returns process exit code."""
    path = Path(trace_path)
    out = console or Console()

    if not path.exists():
        # Allow shorthand like `run_1234` -> `traces/run_1234.jsonl`
        alt = Path("traces") / (path.name if path.suffix == ".jsonl" else f"{path.name}.jsonl")
        if alt.exists():
            path = alt
        else:
            out.print(f"[bold red]Error:[/bold red] Trace file not found: {trace_path}")
            return 1

    events: list[AuditEvent] = AuditLogger.load_trace(path)
    if not events:
        out.print(f"[yellow]Trace file is empty:[/yellow] {path}")
        return 0

    if json_output:
        print(json.dumps([ev.model_dump() for ev in events], indent=2))
        return 0

    run_id = events[0].run_id
    total_tokens_in = sum(e.tokens_in for e in events)
    total_tokens_out = sum(e.tokens_out for e in events)
    total_cost = sum(e.cost_usd for e in events)
    total_ms = sum(e.duration_ms for e in events)
    blocks = sum(
        1
        for e in events
        if (e.policy_verdict or "").upper() in {"DENY", "BLOCKED"} or e.event_type == "policy_block"
    )
    killed = any(
        e.actor == "kill_switch"
        or (e.policy_verdict or "").upper() == "CANCELLED_BY_KILL_SWITCH"
        or e.event_type == "run_aborted"
        for e in events
    )
    phases = list(dict.fromkeys(e.phase for e in events if e.phase))
    tools = list(dict.fromkeys(e.tool_name for e in events if e.tool_name))

    sanitizer = Sanitizer(load_env_secrets=True)
    raw_blob = path.read_text(encoding="utf-8", errors="replace")
    _, unredacted_secrets = sanitizer.scrub_secrets(raw_blob)
    canaries = sanitizer.scan_outbound_for_canaries(raw_blob)

    status_label = "[bold red]KILLED[/bold red]" if killed else f"[bold green]{events[-1].phase.upper()}[/bold green]"
    summary_text = (
        f"[bold]Run ID:[/bold] {run_id}   "
        f"[bold]Status:[/bold] {status_label}   "
        f"[bold]Events:[/bold] {len(events)}\n"
        f"[bold]Tokens:[/bold] {total_tokens_in} in / {total_tokens_out} out   "
        f"[bold]Cost:[/bold] ${total_cost:.6f}   "
        f"[bold]Tool/LLM Time:[/bold] {total_ms / 1000.0:.2f}s\n"
        f"[bold]Phases:[/bold] {' -> '.join(phases) if phases else '-'}\n"
        f"[bold]Tools:[/bold] {', '.join(tools) if tools else 'none'}   "
        f"[bold]Policy Blocks:[/bold] {blocks}"
    )

    out.print(
        Panel(
            summary_text,
            title=f"[bold blue]CanaryGate Audit Trace Replay[/bold blue] ({path})",
            border_style="blue",
        )
    )

    filtered = [
        ev
        for ev in events
        if not phase_filter or phase_filter.lower() in ev.phase.lower()
    ]

    table = Table(show_header=True, header_style="bold cyan", show_lines=True, expand=True)
    table.add_column("#", style="dim", no_wrap=True, justify="right")
    table.add_column("Time", no_wrap=True)
    table.add_column("Phase / Actor", ratio=2)
    table.add_column("Tool & Args", ratio=3)
    table.add_column("Verdict", no_wrap=True)
    table.add_column("Summary / Telemetry", ratio=4)

    for ev in filtered:
        ts_short = ev.timestamp_utc[11:23] if len(ev.timestamp_utc) >= 23 else ev.timestamp_utc
        phase_actor = f"[bold]{ev.phase}[/bold]\n[dim]{ev.actor} ({ev.event_type})[/dim]"
        tool_col = (
            f"[white]{ev.tool_name}[/white]\n[dim]{_format_args(ev.args_sanitized)}[/dim]"
            if ev.tool_name
            else f"[dim]{_format_args(ev.args_sanitized)}[/dim]"
        )
        verdict_txt = Text(ev.policy_verdict or "-", style=_verdict_style(ev.policy_verdict, ev.actor))

        telemetry_bits: list[str] = []
        if ev.duration_ms:
            telemetry_bits.append(f"{ev.duration_ms:.0f}ms")
        if ev.tokens_in or ev.tokens_out:
            telemetry_bits.append(f"{ev.tokens_in}+{ev.tokens_out} tok")
        if ev.cost_usd:
            telemetry_bits.append(f"${ev.cost_usd:.5f}")
        meta_line = f"[dim]({' | '.join(telemetry_bits)})[/dim]" if telemetry_bits else ""
        summary_col = f"{ev.result_summary or '-'}"
        if meta_line:
            summary_col = f"{summary_col}\n{meta_line}"

        table.add_row(
            str(ev.seq),
            ts_short,
            phase_actor,
            tool_col,
            verdict_txt,
            summary_col,
        )

    out.print(table)

    integrity_parts = [
        f"Secret check: {'[green]0 unredacted secrets[/green]' if unredacted_secrets == 0 else f'[red]{unredacted_secrets} secret pattern(s) detected[/red]'}",
        f"Canary tokens seen: {', '.join(canaries) if canaries else 'none'}",
    ]
    out.print("  ".join(integrity_parts))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m src.replay",
        description="Replay a CanaryGate JSONL audit trace in the terminal.",
    )
    parser.add_argument("trace_file", help="Path to traces/<run_id>.jsonl (or run_id)")
    parser.add_argument("--phase", default=None, help="Filter events by phase substring")
    parser.add_argument("--json", action="store_true", help="Print raw trace events as JSON")
    args = parser.parse_args(argv)
    return replay_trace(args.trace_file, phase_filter=args.phase, json_output=args.json)


if __name__ == "__main__":
    sys.exit(main())
