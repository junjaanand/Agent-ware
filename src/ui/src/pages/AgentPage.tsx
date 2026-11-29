import React from 'react';
import type { AuditEvent, HealthResponse, RunSummary } from '../types';
import { AgentTimeline } from '../components/AgentTimeline';
import { DiffViewer } from '../components/DiffViewer';
import { SandboxTerminal } from '../components/SandboxTerminal';
import { ApprovalGateCard } from '../components/ApprovalGateCard';
import { Bot, FileCode, Play, Terminal } from 'lucide-react';

interface AgentPageProps {
  health: HealthResponse | null;
  activeRun: RunSummary | null;
  events: AuditEvent[];
  busyAction: string | null;
  replayMode: boolean;
  onApprove: (decision: 'approve' | 'reject', action: 'create_branch_or_pr' | 'notify_only') => void;
  onTriggerRun: (customIncident?: string) => void;
}

export const AgentPage: React.FC<AgentPageProps> = ({
  health,
  activeRun,
  events,
  busyAction,
  replayMode,
  onApprove,
  onTriggerRun,
}) => {
  if (!activeRun) {
    return (
      <div className="flex flex-col items-center justify-center gap-6 py-20">
        <div className="rounded-2xl bg-cobalt/10 p-6">
          <Bot className="h-16 w-16 text-cobalt" />
        </div>
        <div className="text-center">
          <h2 className="text-xl font-bold text-textPrimary dark:text-textPrimary light:text-gray-900">
            No Active Agent Run
          </h2>
          <p className="mt-2 max-w-md text-sm text-textMuted dark:text-textMuted light:text-gray-500">
            Go to the <strong>Dashboard</strong> to connect a target and trigger a run, or use the{' '}
            <strong>Judge Lab</strong> to inject a fault. The agent workspace will show real-time
            progress here.
          </p>
        </div>
        <button
          type="button"
          onClick={() => onTriggerRun()}
          disabled={Boolean(busyAction)}
          className="flex items-center gap-2 rounded-lg bg-cobalt px-5 py-2.5 text-sm font-semibold text-white transition hover:bg-cobalt/80 disabled:opacity-50"
        >
          <Play className="h-4 w-4 fill-current" />
          Quick Run
        </button>
      </div>
    );
  }

  return (
    <div className="flex flex-col gap-4">
      {/* Top status bar for this run */}
      <div className="flex flex-wrap items-center gap-3 rounded-xl border border-borderHair bg-surface px-4 py-3 dark:border-borderHair dark:bg-surface light:border-gray-200 light:bg-white">
        <Bot className="h-5 w-5 text-cobalt" />
        <span className="font-mono text-xs font-bold text-textPrimary dark:text-textPrimary light:text-gray-900">
          {activeRun.run_id}
        </span>
        <span className={`rounded-full px-2.5 py-0.5 font-mono text-[10px] font-bold ${
          activeRun.status === 'COMPLETED'
            ? 'bg-emeraldOps/15 text-emeraldOps'
            : activeRun.status === 'AWAITING_GATE'
            ? 'bg-amberOps/15 text-amberOps'
            : ['KILLED', 'ERROR', 'FAILED_BUDGET'].includes(activeRun.status)
            ? 'bg-crimsonOps/15 text-crimsonOps'
            : 'bg-cobalt/15 text-cobalt'
        }`}>
          {activeRun.status}
        </span>
        {activeRun.cost_usd > 0 && (
          <span className="font-mono text-[11px] text-emeraldOps">${activeRun.cost_usd.toFixed(4)}</span>
        )}
        <span className="font-mono text-[11px] text-textMuted">
          Step {activeRun.step_count}/{activeRun.max_steps}
        </span>
        {replayMode && (
          <span className="rounded border border-amberOps/40 bg-amberOps/10 px-2 py-0.5 font-mono text-[10px] text-amberOps">
            TRACE REPLAY
          </span>
        )}
      </div>

      {/* 2-column layout */}
      <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
        {/* Left: Timeline + Diff */}
        <div className="flex flex-col gap-4">
          <AgentTimeline activeRun={activeRun} events={events} />
          <DiffViewer
            activeRun={activeRun}
            maxPatchLines={health?.max_patch_lines ?? 80}
          />
        </div>

        {/* Right: Sandbox + Approval */}
        <div className="flex flex-col gap-4">
          <SandboxTerminal activeRun={activeRun} events={events} />
          <ApprovalGateCard
            activeRun={activeRun}
            busyAction={busyAction}
            onApprove={onApprove}
          />
        </div>
      </div>
    </div>
  );
};
