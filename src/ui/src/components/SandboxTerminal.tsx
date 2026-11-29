import React, { useEffect, useRef } from 'react';
import { TerminalSquare } from 'lucide-react';
import type { AuditEvent, RunSummary } from '../types';

interface SandboxTerminalProps {
  activeRun: RunSummary | null;
  events: AuditEvent[];
}

export const SandboxTerminal: React.FC<SandboxTerminalProps> = ({ activeRun, events }) => {
  const bottomRef = useRef<HTMLDivElement | null>(null);

  const lines: Array<{ text: string; kind: 'cmd' | 'pass' | 'fail' | 'info' }> = [];

  if (activeRun?.sandbox_logs?.length) {
    activeRun.sandbox_logs.forEach((line) => {
      const low = line.toLowerCase();
      lines.push({
        text: line,
        kind: line.startsWith('$')
          ? 'cmd'
          : low.includes('passed') || low.includes('ok')
          ? 'pass'
          : low.includes('failed') || low.includes('error') || low.includes('killed')
          ? 'fail'
          : 'info',
      });
    });
  } else {
    events
      .filter(
        (e) =>
          e.actor === 'sandbox' ||
          e.tool_name === 'sandbox_run' ||
          (e.phase || '').toLowerCase().includes('repro') ||
          (e.phase || '').toLowerCase().includes('verif') ||
          e.actor === 'kill_switch'
      )
      .forEach((e) => {
        const text = `[${e.phase}] ${e.tool_name ? `$ ${e.tool_name} -> ` : ''}${e.result_summary || ''}`;
        const low = text.toLowerCase();
        lines.push({
          text,
          kind:
            e.actor === 'kill_switch' || low.includes('cancel') || low.includes('failed') || low.includes('error')
              ? 'fail'
              : low.includes('passed') || low.includes('verified')
              ? 'pass'
              : e.tool_name
              ? 'cmd'
              : 'info',
        });
      });
  }

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [lines.length]);

  return (
    <div className="rounded-lg border border-[#1E2647] bg-[#0C1124] p-3">
      <div className="mb-2 flex items-center justify-between">
        <div className="flex items-center gap-1.5">
          <TerminalSquare className="h-3.5 w-3.5 text-[#F59E0B]" />
          <h3 className="text-xs font-semibold uppercase tracking-wider text-[#E6E9F5]">
            Isolated Sandbox Output
          </h3>
        </div>
        <span
          className={`rounded px-1.5 py-0.5 font-mono text-[10px] ${
            activeRun?.status === 'KILLED'
              ? 'bg-[#EF4444]/15 text-[#EF4444]'
              : activeRun?.tests_passed
              ? 'bg-[#10B981]/15 text-[#10B981]'
              : activeRun?.repro_confirmed
              ? 'bg-[#F59E0B]/15 text-[#FBBF24]'
              : 'bg-[#1E2647]/60 text-[#7D86A6]'
          }`}
        >
          {activeRun?.status === 'KILLED'
            ? 'SIGKILL / ABORTED'
            : activeRun?.tests_passed
            ? 'SUITE PASSED'
            : activeRun?.repro_confirmed
            ? 'REPRO CONFIRMED'
            : 'STANDBY'}
        </span>
      </div>

      <div className="h-[210px] overflow-y-auto rounded border border-[#1E2647] bg-[#050711] p-2.5 font-mono text-[11px] leading-relaxed">
        {lines.length === 0 ? (
          <div className="flex h-full items-center justify-center text-[#7D86A6]">
            Isolated git worktree / container stdout will stream here...
          </div>
        ) : (
          lines.map((l, idx) => (
            <div
              key={idx}
              className={`whitespace-pre-wrap break-words ${
                l.kind === 'cmd'
                  ? 'font-semibold text-[#8EA4FF]'
                  : l.kind === 'pass'
                  ? 'text-[#10B981]'
                  : l.kind === 'fail'
                  ? 'text-[#EF4444]'
                  : 'text-[#E6E9F5]/85'
              }`}
            >
              {l.text}
            </div>
          ))
        )}
        <div ref={bottomRef} />
      </div>
    </div>
  );
};
