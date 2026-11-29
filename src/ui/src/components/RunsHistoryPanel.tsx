import React from 'react';
import { History, PlayCircle } from 'lucide-react';
import type { RunSummary } from '../types';

interface RunsHistoryPanelProps {
  runs: RunSummary[];
  selectedRunId: string | null;
  onSelectRun: (runId: string) => void;
}

function pillColor(status: string): string {
  const s = status.toUpperCase();
  if (s === 'COMPLETED') return 'border-[#10B981]/40 bg-[#10B981]/10 text-[#10B981]';
  if (s === 'AWAITING_GATE' || s === 'ESCALATED_SAFE_STOP')
    return 'border-[#F59E0B]/40 bg-[#F59E0B]/10 text-[#FBBF24]';
  if (s === 'KILLED' || s === 'ERROR' || s === 'FAILED_BUDGET')
    return 'border-[#EF4444]/40 bg-[#EF4444]/10 text-[#EF4444]';
  return 'border-[#3354FF]/40 bg-[#3354FF]/15 text-[#8EA4FF]';
}

export const RunsHistoryPanel: React.FC<RunsHistoryPanelProps> = ({
  runs,
  selectedRunId,
  onSelectRun,
}) => {
  return (
    <div className="flex flex-col rounded-lg border border-[#1E2647] bg-[#0C1124] p-3">
      <div className="mb-2 flex items-center justify-between">
        <div className="flex items-center gap-1.5">
          <History className="h-3.5 w-3.5 text-[#3354FF]" />
          <h3 className="text-xs font-semibold uppercase tracking-wider text-[#E6E9F5]">
            Runs & Trace Replay
          </h3>
        </div>
        <span className="font-mono text-[10px] text-[#7D86A6]">{runs.length} traces</span>
      </div>

      <div className="max-h-[210px] space-y-1.5 overflow-y-auto pr-0.5">
        {runs.length === 0 ? (
          <div className="rounded border border-[#1E2647] bg-[#070A16] px-3 py-6 text-center font-mono text-[11px] text-[#7D86A6]">
            No runs recorded yet
          </div>
        ) : (
          runs.map((r) => {
            const active = r.run_id === selectedRunId;
            return (
              <button
                key={r.run_id}
                type="button"
                onClick={() => onSelectRun(r.run_id)}
                className={`flex w-full items-center justify-between gap-2 rounded border px-2.5 py-2 text-left transition ${
                  active
                    ? 'border-[#3354FF] bg-[#3354FF]/10'
                    : 'border-[#1E2647] bg-[#070A16] hover:border-[#3354FF]/50'
                }`}
              >
                <div className="min-w-0 flex-1">
                  <div className="flex items-center gap-1.5">
                    <PlayCircle className="h-3 w-3 shrink-0 text-[#7D86A6]" />
                    <span className="truncate font-mono text-[11px] font-semibold text-[#E6E9F5]">
                      {r.run_id}
                    </span>
                  </div>
                  <div className="mt-0.5 truncate text-[11px] text-[#7D86A6]">
                    {r.incident_summary || r.target_name || 'Autonomous investigation'}
                  </div>
                </div>
                <div className="flex shrink-0 flex-col items-end gap-1">
                  <span
                    className={`rounded border px-1.5 py-0.5 font-mono text-[10px] font-semibold ${pillColor(
                      r.status
                    )}`}
                  >
                    {r.status}
                  </span>
                  <span className="font-mono text-[10px] tabular-nums text-[#7D86A6]">
                    ${(r.cost_usd || 0).toFixed(3)} · {r.step_count || 0}s
                  </span>
                </div>
              </button>
            );
          })
        )}
      </div>
    </div>
  );
};
