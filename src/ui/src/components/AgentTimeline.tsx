import React from 'react';
import { CheckCircle2, CircleDot, Clock, RefreshCw, XCircle } from 'lucide-react';
import type { AuditEvent, RunSummary } from '../types';

interface AgentTimelineProps {
  activeRun: RunSummary | null;
  events: AuditEvent[];
}

const PIPELINE_STAGES = [
  { key: 'sanitize', label: 'Sanitize' },
  { key: 'observe', label: 'Observe' },
  { key: 'graphify', label: 'Graphify' },
  { key: 'reproduce', label: 'Repro' },
  { key: 'patch', label: 'Patch' },
  { key: 'verify', label: 'Verify' },
  { key: 'gate', label: 'Gate' },
];

function matchStageIndex(phase: string): number {
  const p = (phase || '').toLowerCase();
  if (p.includes('sanitiz')) return 0;
  if (p.includes('observ')) return 1;
  if (p.includes('graph')) return 2;
  if (p.includes('hypothes') || p.includes('keen') || p.includes('repro') || p.includes('revis')) return 3;
  if (p.includes('patch')) return 4;
  if (p.includes('verif')) return 5;
  if (p.includes('gate') || p.includes('notify') || p.includes('complet')) return 6;
  return -1;
}

export const AgentTimeline: React.FC<AgentTimelineProps> = ({ activeRun, events }) => {
  const currentPhase = activeRun?.phase || activeRun?.status || '';
  const currentIdx = matchStageIndex(currentPhase);
  const isKilled = activeRun?.status === 'KILLED';
  const isDone = activeRun?.status === 'COMPLETED';

  const interestingEvents = events.filter(
    (e) =>
      !['telemetry_tick'].includes(e.event_type) &&
      (e.actor === 'agent' ||
        e.actor === 'human_gate' ||
        e.actor === 'kill_switch' ||
        e.event_type.includes('phase') ||
        e.event_type.includes('hypothesis') ||
        e.event_type.includes('tool'))
  );

  return (
    <div className="rounded-lg border border-[#1E2647] bg-[#0C1124] p-3">
      <div className="mb-2.5 flex items-center justify-between">
        <div className="flex items-center gap-1.5">
          <RefreshCw
            className={`h-3.5 w-3.5 text-[#3354FF] ${
              activeRun && !isDone && !isKilled && activeRun.status !== 'AWAITING_GATE'
                ? 'animate-spin'
                : ''
            }`}
          />
          <h3 className="text-xs font-semibold uppercase tracking-wider text-[#E6E9F5]">
            LangGraph Reasoning & Tool Loop
          </h3>
        </div>
        <span className="font-mono text-[10px] text-[#7D86A6]">
          {interestingEvents.length} trace events
        </span>
      </div>

      {/* Stage Pipeline Bar */}
      <div className="mb-3 grid grid-cols-7 gap-1">
        {PIPELINE_STAGES.map((stage, idx) => {
          let state: 'done' | 'active' | 'killed' | 'pending' = 'pending';
          if (isDone) state = 'done';
          else if (isKilled && idx === currentIdx) state = 'killed';
          else if (idx < currentIdx) state = 'done';
          else if (idx === currentIdx) state = 'active';

          const style =
            state === 'done'
              ? 'border-[#10B981]/50 bg-[#10B981]/15 text-[#10B981]'
              : state === 'active'
              ? 'border-[#3354FF] bg-[#3354FF]/20 text-white glow-cobalt'
              : state === 'killed'
              ? 'border-[#EF4444] bg-[#EF4444]/20 text-[#EF4444]'
              : 'border-[#1E2647] bg-[#070A16] text-[#7D86A6]';

          return (
            <div
              key={stage.key}
              className={`flex items-center justify-center gap-1 rounded border py-1 font-mono text-[10px] font-medium ${style}`}
            >
              {state === 'done' ? (
                <CheckCircle2 className="h-2.5 w-2.5 shrink-0" />
              ) : state === 'killed' ? (
                <XCircle className="h-2.5 w-2.5 shrink-0" />
              ) : state === 'active' ? (
                <CircleDot className="h-2.5 w-2.5 shrink-0" />
              ) : (
                <Clock className="h-2.5 w-2.5 shrink-0 opacity-60" />
              )}
              <span className="truncate">{stage.label}</span>
            </div>
          );
        })}
      </div>

      {/* Event Stream */}
      <div className="h-[195px] space-y-1.5 overflow-y-auto rounded border border-[#1E2647] bg-[#070A16] p-2 font-mono text-[11px]">
        {interestingEvents.length === 0 ? (
          <div className="flex h-full items-center justify-center text-[#7D86A6]">
            Trigger an incident or select a trace to inspect LangGraph execution steps
          </div>
        ) : (
          interestingEvents.map((ev) => {
            const verdict = (ev.policy_verdict || '').toUpperCase();
            const isBlocked =
              verdict.includes('BLOCK') ||
              verdict.includes('DENY') ||
              verdict.includes('CANCEL') ||
              ev.actor === 'kill_switch';
            const isRetry =
              (ev.phase || '').toLowerCase().includes('revis') ||
              (ev.event_type || '').toLowerCase().includes('retry');

            return (
              <div
                key={`${ev.seq}-${ev.timestamp_utc}`}
                className={`rounded border px-2.5 py-1.5 ${
                  isBlocked
                    ? 'border-[#EF4444]/50 bg-[#EF4444]/10'
                    : isRetry
                    ? 'border-[#F59E0B]/40 bg-[#F59E0B]/10'
                    : 'border-[#1E2647] bg-[#0C1124]/60'
                }`}
              >
                <div className="flex flex-wrap items-center justify-between gap-2 text-[10px]">
                  <div className="flex items-center gap-1.5">
                    <span className="text-[#7D86A6]">#{ev.seq}</span>
                    <span className="rounded bg-[#3354FF]/20 px-1.5 py-0.5 font-semibold text-[#8EA4FF]">
                      {ev.phase || ev.event_type}
                    </span>
                    {ev.tool_name && (
                      <span className="rounded border border-[#1E2647] bg-[#070A16] px-1.5 py-0.5 text-[#E6E9F5]">
                        {ev.tool_name}
                      </span>
                    )}
                    {ev.policy_verdict && (
                      <span
                        className={`rounded px-1.5 py-0.5 font-bold ${
                          isBlocked
                            ? 'bg-[#EF4444]/20 text-[#EF4444]'
                            : 'bg-[#10B981]/15 text-[#10B981]'
                        }`}
                      >
                        {ev.policy_verdict}
                      </span>
                    )}
                  </div>
                  <div className="flex items-center gap-2 tabular-nums text-[#7D86A6]">
                    {Boolean(ev.duration_ms) && <span>{ev.duration_ms}ms</span>}
                    {Boolean(ev.cost_usd) && (
                      <span className="text-[#10B981]">${(ev.cost_usd || 0).toFixed(4)}</span>
                    )}
                  </div>
                </div>
                {ev.result_summary && (
                  <div className="mt-1 whitespace-pre-wrap break-words text-[11px] leading-snug text-[#E6E9F5]/90">
                    {ev.result_summary}
                  </div>
                )}
              </div>
            );
          })
        )}
      </div>
    </div>
  );
};
