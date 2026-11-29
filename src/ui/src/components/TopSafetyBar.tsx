import React from 'react';
import {
  Activity,
  Cpu,
  DollarSign,
  OctagonX,
  Timer,
  Layers,
  Box,
} from 'lucide-react';
import type { HealthResponse, RunStatus, RunSummary } from '../types';

interface TopSafetyBarProps {
  health: HealthResponse | null;
  activeRun: RunSummary | null;
  liveElapsedSec: number;
  replayMode: boolean;
  onExitReplay: () => void;
  onKillSwitch: () => void;
  killing: boolean;
}

function getStatusBadge(status: RunStatus, watcherRunning?: boolean) {
  const s = (status || 'IDLE').toUpperCase();
  if (s === 'IDLE' && watcherRunning) {
    return {
      label: 'WATCHING',
      dot: 'bg-[#10B981] animate-pulse',
      pill: 'border-[#10B981]/40 bg-[#10B981]/10 text-[#10B981]',
    };
  }
  if (['SANITIZING', 'INVESTIGATING', 'REPRODUCING', 'PATCHING', 'VERIFYING'].includes(s)) {
    return {
      label: s,
      dot: 'bg-[#3354FF] animate-ping',
      pill: 'border-[#3354FF]/50 bg-[#3354FF]/15 text-[#8EA4FF]',
    };
  }
  if (s === 'AWAITING_GATE') {
    return {
      label: 'AWAITING_GATE',
      dot: 'bg-[#F59E0B] animate-pulse',
      pill: 'border-[#F59E0B]/50 bg-[#F59E0B]/15 text-[#FBBF24]',
    };
  }
  if (s === 'COMPLETED') {
    return {
      label: 'COMPLETED',
      dot: 'bg-[#10B981]',
      pill: 'border-[#10B981]/50 bg-[#10B981]/15 text-[#10B981]',
    };
  }
  if (['KILLED', 'FAILED_BUDGET', 'ERROR'].includes(s)) {
    return {
      label: s,
      dot: 'bg-[#EF4444]',
      pill: 'border-[#EF4444]/50 bg-[#EF4444]/15 text-[#EF4444]',
    };
  }
  if (s === 'ESCALATED_SAFE_STOP') {
    return {
      label: 'SAFE_STOP',
      dot: 'bg-[#F59E0B]',
      pill: 'border-[#F59E0B]/50 bg-[#F59E0B]/15 text-[#F59E0B]',
    };
  }
  return {
    label: s,
    dot: 'bg-[#7D86A6]',
    pill: 'border-[#1E2647] bg-[#0C1124] text-[#7D86A6]',
  };
}

function formatDuration(sec: number): string {
  const safe = Math.max(0, Math.floor(sec));
  const m = Math.floor(safe / 60);
  const s = safe % 60;
  return `${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`;
}

export const TopSafetyBar: React.FC<TopSafetyBarProps> = ({
  health,
  activeRun,
  liveElapsedSec,
  replayMode,
  onExitReplay,
  onKillSwitch,
  killing,
}) => {
  const status: RunStatus = activeRun?.status || (health?.watcher_running ? 'WATCHING' : 'IDLE');
  const badge = getStatusBadge(status, health?.watcher_running);

  const stepCount = activeRun?.step_count ?? 0;
  const maxSteps = activeRun?.max_steps ?? health?.max_steps ?? 12;
  const costUsd = activeRun?.cost_usd ?? 0;
  const maxCostUsd = activeRun?.max_cost_usd ?? health?.max_cost_usd ?? 0.5;
  const costPct = Math.min(100, Math.round((costUsd / Math.max(0.01, maxCostUsd)) * 100));

  const canKill =
    Boolean(activeRun?.run_id) &&
    !replayMode &&
    !['COMPLETED', 'KILLED', 'ESCALATED_SAFE_STOP', 'FAILED_BUDGET', 'ERROR'].includes(
      (activeRun?.status || '').toUpperCase()
    );

  return (
    <header className="sticky top-0 z-50 border-b border-[#1E2647] bg-[#070A16]/95 backdrop-blur-md">
      <div className="mx-auto flex max-w-[1800px] flex-wrap items-center justify-between gap-3 px-4 py-2.5">
        {/* Left: Brand & Live Status */}
        <div className="flex items-center gap-3">
          <div className="flex items-center gap-2 rounded-md border border-[#1E2647] bg-[#0C1124] px-2.5 py-1.5">
            <span className="relative flex h-2.5 w-2.5">
              <span className={`absolute inline-flex h-full w-full rounded-full opacity-75 ${badge.dot}`} />
              <span className={`relative inline-flex h-2.5 w-2.5 rounded-full ${badge.dot.split(' ')[0]}`} />
            </span>
            <img src="/logo-mark.png" alt="CanaryGate" className="h-5 w-5 object-contain" />
            <span className="font-mono text-xs font-bold tracking-wider text-[#E6E9F5]">CANARYGATE</span>
          </div>

          <div
            className={`flex items-center gap-2 rounded-md border px-2.5 py-1 font-mono text-xs font-semibold ${badge.pill}`}
          >
            <Activity className="h-3.5 w-3.5" />
            <span>{badge.label}</span>
          </div>

          {activeRun?.run_id && (
            <span className="hidden rounded border border-[#1E2647] bg-[#0C1124] px-2 py-1 font-mono text-[11px] text-[#7D86A6] sm:inline-block">
              {activeRun.run_id}
            </span>
          )}

          {replayMode && (
            <div className="flex items-center gap-2 rounded border border-[#F59E0B]/40 bg-[#F59E0B]/10 px-2.5 py-1 font-mono text-[11px] text-[#FBBF24]">
              <span>TRACE REPLAY</span>
              <button
                onClick={onExitReplay}
                className="underline hover:text-white"
              >
                Live View
              </button>
            </div>
          )}
        </div>

        {/* Center: Step Counter, Cost Budget, Elapsed Timer, Runtime Drivers */}
        <div className="flex flex-wrap items-center gap-3 sm:gap-5">
          {/* Drivers */}
          {health && (
            <div className="hidden items-center gap-2 text-[11px] text-[#7D86A6] xl:flex">
              <span className="flex items-center gap-1 rounded border border-[#1E2647] bg-[#0C1124] px-2 py-1 font-mono">
                <Cpu className="h-3 w-3 text-[#3354FF]" />
                {health.llm_provider}
              </span>
              <span className="flex items-center gap-1 rounded border border-[#1E2647] bg-[#0C1124] px-2 py-1 font-mono">
                <Box className="h-3 w-3 text-[#10B981]" />
                {health.sandbox_driver}
              </span>
            </div>
          )}

          {/* Step Counter */}
          <div className="flex items-center gap-1.5 rounded border border-[#1E2647] bg-[#0C1124] px-2.5 py-1">
            <Layers className="h-3.5 w-3.5 text-[#7D86A6]" />
            <span className="text-[11px] uppercase tracking-wider text-[#7D86A6]">Step</span>
            <span className="font-mono text-xs font-semibold tabular-nums text-[#E6E9F5]">
              {stepCount}/{maxSteps}
            </span>
          </div>

          {/* Cost / Budget Meter */}
          <div className="flex items-center gap-2 rounded border border-[#1E2647] bg-[#0C1124] px-2.5 py-1">
            <DollarSign className="h-3.5 w-3.5 text-[#10B981]" />
            <span className="font-mono text-xs font-semibold tabular-nums text-[#E6E9F5]">
              ${costUsd.toFixed(4)}
              <span className="text-[#7D86A6]"> / ${maxCostUsd.toFixed(2)}</span>
            </span>
            <div className="hidden h-1.5 w-14 overflow-hidden rounded-full bg-[#1E2647] sm:block">
              <div
                className={`h-full transition-all duration-300 ${
                  costPct > 80 ? 'bg-[#EF4444]' : costPct > 50 ? 'bg-[#F59E0B]' : 'bg-[#10B981]'
                }`}
                style={{ width: `${costPct}%` }}
              />
            </div>
          </div>

          {/* Elapsed Timer */}
          <div className="flex items-center gap-1.5 rounded border border-[#1E2647] bg-[#0C1124] px-2.5 py-1">
            <Timer className="h-3.5 w-3.5 text-[#7D86A6]" />
            <span className="font-mono text-xs font-semibold tabular-nums text-[#E6E9F5]">
              {formatDuration(activeRun ? (activeRun.elapsed_sec || liveElapsedSec) : liveElapsedSec)}
            </span>
          </div>

          {/* Crimson Hard Kill Switch */}
          <button
            type="button"
            onClick={onKillSwitch}
            disabled={!canKill || killing}
            title="Hard Kill Switch (Ctrl+Shift+K) — cancels async tasks & SIGKILLs sandbox processes"
            className={`group flex items-center gap-2 rounded-md border px-3.5 py-1.5 font-mono text-xs font-bold tracking-wider transition-all ${
              canKill
                ? 'border-[#EF4444] bg-[#EF4444] text-white shadow-[0_0_20px_rgba(239,68,68,0.45)] hover:bg-[#DC2626] active:scale-95'
                : 'cursor-not-allowed border-[#EF4444]/30 bg-[#EF4444]/10 text-[#EF4444]/50'
            }`}
          >
            <OctagonX className="h-4 w-4" />
            <span>{killing ? 'ABORTING...' : '■ KILL SWITCH'}</span>
            <kbd className="hidden rounded bg-black/30 px-1.5 py-0.5 text-[10px] font-medium text-white/80 md:inline-block">
              Ctrl+Shift+K
            </kbd>
          </button>
        </div>
      </div>
    </header>
  );
};
