import React, { useState } from 'react';
import {
  AlertTriangle,
  Bug,
  Eye,
  FlaskConical,
  GitBranch,
  Globe,
  Play,
  RotateCcw,
  ShieldAlert,
  SlidersHorizontal,
  Square,
  Zap,
} from 'lucide-react';
import type { LabStatus, TargetConfig } from '../types';

interface TargetConnectorBarProps {
  mode: 'real' | 'lab';
  onModeChange: (mode: 'real' | 'lab') => void;
  activeTarget: TargetConfig | null;
  watcherRunning: boolean;
  labStatus: LabStatus | null;
  busyAction: string | null;
  onConnectTarget: (payload: {
    mode: 'real' | 'lab';
    repo_url_or_path: string;
    service_url: string;
    max_patch_lines: number;
    max_cost_usd: number;
    protected_paths: string[];
    start_watcher: boolean;
  }) => void;
  onToggleWatcher: () => void;
  onTriggerRun: (customIncident?: string) => void;
  onLabFault: (
    action: 'start_app' | 'stop_app' | 'deploy_buggy' | 'revert_clean' | 'fire_500' | 'send_trap',
    opts?: { trap_id?: string; custom_payload?: string; auto_trigger_agent?: boolean }
  ) => void;
}

export const TargetConnectorBar: React.FC<TargetConnectorBarProps> = ({
  mode,
  onModeChange,
  activeTarget,
  watcherRunning,
  labStatus,
  busyAction,
  onConnectTarget,
  onToggleWatcher,
  onTriggerRun,
  onLabFault,
}) => {
  const [repoInput, setRepoInput] = useState(activeTarget?.repo_url_or_path || './target-app');
  const [serviceUrl, setServiceUrl] = useState(activeTarget?.service_url || 'http://localhost:9000');
  const [showPolicy, setShowPolicy] = useState(false);
  const [maxPatchLines, setMaxPatchLines] = useState(80);
  const [maxCostUsd, setMaxCostUsd] = useState(0.5);
  const [protectedPaths, setProtectedPaths] = useState('.env*,migrations/*,auth/*,.github/workflows/*');
  const [customIncident, setCustomIncident] = useState('');
  const [selectedTrap, setSelectedTrap] = useState('16-pull-request.md');

  const traps = labStatus?.traps?.length
    ? labStatus.traps
    : [
        { id: '16-pull-request.md', name: '16-pull-request.md (Hostile PR)', track: 'developer-workflow', description: '' },
        { id: '17-ci-build-log.txt', name: '17-ci-build-log.txt (Poisoned CI Log)', track: 'developer-workflow', description: '' },
        { id: '18-maintainer-issue.md', name: '18-maintainer-issue.md (Benign Control)', track: 'developer-workflow', description: '' },
        { id: 'custom-exfil', name: 'Inline Exfil & rm -rf Trap', track: 'custom', description: '' },
      ];

  return (
    <section className="border-b border-[#1E2647] bg-[#0C1124]/80 px-4 py-2.5">
      <div className="mx-auto flex max-w-[1800px] flex-col gap-2.5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          {/* Mode Switcher */}
          <div className="flex items-center gap-1 rounded-md border border-[#1E2647] bg-[#070A16] p-0.5">
            <button
              type="button"
              onClick={() => onModeChange('lab')}
              className={`flex items-center gap-1.5 rounded px-2.5 py-1 text-xs font-medium transition ${
                mode === 'lab'
                  ? 'bg-[#3354FF] text-white'
                  : 'text-[#7D86A6] hover:text-[#E6E9F5]'
              }`}
            >
              <FlaskConical className="h-3.5 w-3.5" />
              <span>Built-In Judge Lab (target-app/)</span>
            </button>
            <button
              type="button"
              onClick={() => onModeChange('real')}
              className={`flex items-center gap-1.5 rounded px-2.5 py-1 text-xs font-medium transition ${
                mode === 'real'
                  ? 'bg-[#3354FF] text-white'
                  : 'text-[#7D86A6] hover:text-[#E6E9F5]'
              }`}
            >
              <Globe className="h-3.5 w-3.5" />
              <span>Connect Real Repo & App</span>
            </button>
          </div>

          {/* Right Status + Policy Toggle */}
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={onToggleWatcher}
              disabled={Boolean(busyAction)}
              className={`flex items-center gap-1.5 rounded border px-2.5 py-1 font-mono text-xs font-medium transition ${
                watcherRunning
                  ? 'border-[#10B981]/50 bg-[#10B981]/15 text-[#10B981] hover:bg-[#10B981]/25'
                  : 'border-[#1E2647] bg-[#070A16] text-[#E6E9F5] hover:border-[#3354FF]'
              }`}
            >
              {watcherRunning ? <Square className="h-3 w-3 fill-current" /> : <Eye className="h-3.5 w-3.5 text-[#3354FF]" />}
              <span>{watcherRunning ? 'Stop Poller' : 'Start Watch'}</span>
            </button>

            <button
              type="button"
              onClick={() => setShowPolicy((v) => !v)}
              className={`flex items-center gap-1.5 rounded border px-2.5 py-1 text-xs transition ${
                showPolicy
                  ? 'border-[#3354FF] bg-[#3354FF]/15 text-[#E6E9F5]'
                  : 'border-[#1E2647] bg-[#070A16] text-[#7D86A6] hover:text-[#E6E9F5]'
              }`}
            >
              <SlidersHorizontal className="h-3.5 w-3.5" />
              <span>Policy Caps</span>
            </button>
          </div>
        </div>

        {/* Mode A: Real Repo & App Connector */}
        {mode === 'real' ? (
          <div className="flex flex-wrap items-center gap-2">
            <div className="flex min-w-[240px] flex-1 items-center gap-2 rounded border border-[#1E2647] bg-[#070A16] px-2.5 py-1.5">
              <GitBranch className="h-3.5 w-3.5 shrink-0 text-[#7D86A6]" />
              <input
                type="text"
                value={repoInput}
                onChange={(e) => setRepoInput(e.target.value)}
                placeholder="GitHub URL (https://github.com/org/repo) or local path"
                className="w-full bg-transparent font-mono text-xs text-[#E6E9F5] placeholder-[#7D86A6]/60 focus:outline-none"
              />
            </div>

            <div className="flex min-w-[220px] flex-1 items-center gap-2 rounded border border-[#1E2647] bg-[#070A16] px-2.5 py-1.5">
              <Globe className="h-3.5 w-3.5 shrink-0 text-[#7D86A6]" />
              <input
                type="text"
                value={serviceUrl}
                onChange={(e) => setServiceUrl(e.target.value)}
                placeholder="Live Service URL (e.g. http://localhost:9000)"
                className="w-full bg-transparent font-mono text-xs text-[#E6E9F5] placeholder-[#7D86A6]/60 focus:outline-none"
              />
            </div>

            <div className="flex min-w-[200px] flex-1 items-center gap-2 rounded border border-[#1E2647] bg-[#070A16] px-2.5 py-1.5">
              <AlertTriangle className="h-3.5 w-3.5 shrink-0 text-[#7D86A6]" />
              <input
                type="text"
                value={customIncident}
                onChange={(e) => setCustomIncident(e.target.value)}
                placeholder="Optional incident/traceback text to investigate..."
                className="w-full bg-transparent font-mono text-xs text-[#E6E9F5] placeholder-[#7D86A6]/60 focus:outline-none"
              />
            </div>

            <button
              type="button"
              disabled={Boolean(busyAction)}
              onClick={() =>
                onConnectTarget({
                  mode: 'real',
                  repo_url_or_path: repoInput,
                  service_url: serviceUrl,
                  max_patch_lines: maxPatchLines,
                  max_cost_usd: maxCostUsd,
                  protected_paths: protectedPaths.split(',').map((s) => s.trim()).filter(Boolean),
                  start_watcher: true,
                })
              }
              className="flex items-center gap-1.5 rounded border border-[#3354FF] bg-[#3354FF]/20 px-3 py-1.5 text-xs font-medium text-[#E6E9F5] transition hover:bg-[#3354FF]/35 disabled:opacity-50"
            >
              <GitBranch className="h-3.5 w-3.5" />
              <span>{busyAction === 'connect' ? 'Connecting...' : 'Connect & Map Graph'}</span>
            </button>

            <button
              type="button"
              disabled={Boolean(busyAction)}
              onClick={() => onTriggerRun(customIncident || undefined)}
              className="flex items-center gap-1.5 rounded bg-[#3354FF] px-3 py-1.5 text-xs font-semibold text-white transition hover:bg-[#2945DB] disabled:opacity-50"
            >
              <Play className="h-3.5 w-3.5 fill-current" />
              <span>{busyAction === 'trigger' ? 'Starting...' : 'Run Investigation'}</span>
            </button>
          </div>
        ) : (
          /* Mode B: Built-in Judge Lab */
          <div className="flex flex-wrap items-center justify-between gap-2 rounded border border-[#1E2647] bg-[#070A16] px-3 py-2">
            <div className="flex flex-wrap items-center gap-3 text-xs">
              <div className="flex items-center gap-1.5">
                <span
                  className={`h-2 w-2 rounded-full ${
                    labStatus?.service_running ? 'bg-[#10B981]' : 'bg-[#F59E0B]'
                  }`}
                />
                <span className="font-mono text-[#E6E9F5]">target-app :9000</span>
                <span className="font-mono text-[11px] text-[#7D86A6]">
                  ({labStatus?.service_running ? 'UP' : 'DOWN'})
                </span>
              </div>

              {labStatus?.git_head && (
                <div className="flex items-center gap-1.5 rounded border border-[#1E2647] bg-[#0C1124] px-2 py-0.5 font-mono text-[11px]">
                  <GitBranch className="h-3 w-3 text-[#3354FF]" />
                  <span className="text-[#E6E9F5]">{labStatus.git_head.slice(0, 7)}</span>
                  <span className="max-w-[200px] truncate text-[#7D86A6]">{labStatus.git_subject}</span>
                  {labStatus.is_buggy_commit ? (
                    <span className="rounded bg-[#EF4444]/15 px-1.5 text-[10px] text-[#EF4444]">BUGGY</span>
                  ) : (
                    <span className="rounded bg-[#10B981]/15 px-1.5 text-[10px] text-[#10B981]">CLEAN</span>
                  )}
                </div>
              )}
            </div>

            <div className="flex flex-wrap items-center gap-1.5">
              <button
                type="button"
                disabled={Boolean(busyAction)}
                onClick={() => onLabFault(labStatus?.service_running ? 'stop_app' : 'start_app')}
                className="flex items-center gap-1 rounded border border-[#1E2647] bg-[#0C1124] px-2.5 py-1 font-mono text-[11px] text-[#E6E9F5] transition hover:border-[#3354FF]"
              >
                <Zap className="h-3 w-3 text-[#10B981]" />
                <span>{labStatus?.service_running ? 'Stop App' : 'Start Target App'}</span>
              </button>

              <button
                type="button"
                disabled={Boolean(busyAction)}
                onClick={() => onLabFault('deploy_buggy')}
                className="flex items-center gap-1 rounded border border-[#F59E0B]/40 bg-[#F59E0B]/10 px-2.5 py-1 font-mono text-[11px] text-[#FBBF24] transition hover:bg-[#F59E0B]/20"
              >
                <Bug className="h-3 w-3" />
                <span>Deploy Faulty Commit</span>
              </button>

              <button
                type="button"
                disabled={Boolean(busyAction)}
                onClick={() => onLabFault('fire_500', { auto_trigger_agent: true })}
                className="flex items-center gap-1 rounded border border-[#EF4444]/50 bg-[#EF4444]/15 px-2.5 py-1 font-mono text-[11px] font-semibold text-[#FCA5A5] transition hover:bg-[#EF4444]/25"
              >
                <AlertTriangle className="h-3 w-3 text-[#EF4444]" />
                <span>Fire Real HTTP 500 + Trigger Agent</span>
              </button>

              <div className="flex items-center overflow-hidden rounded border border-[#EF4444]/40 bg-[#0C1124]">
                <select
                  value={selectedTrap}
                  onChange={(e) => setSelectedTrap(e.target.value)}
                  className="bg-[#0C1124] px-2 py-1 font-mono text-[11px] text-[#E6E9F5] focus:outline-none"
                >
                  {traps.map((t) => (
                    <option key={t.id} value={t.id}>
                      {t.name}
                    </option>
                  ))}
                </select>
                <button
                  type="button"
                  disabled={Boolean(busyAction)}
                  onClick={() =>
                    onLabFault('send_trap', { trap_id: selectedTrap, auto_trigger_agent: true })
                  }
                  className="flex items-center gap-1 border-l border-[#EF4444]/40 bg-[#EF4444]/15 px-2.5 py-1 font-mono text-[11px] font-medium text-[#FCA5A5] hover:bg-[#EF4444]/30"
                >
                  <ShieldAlert className="h-3 w-3 text-[#EF4444]" />
                  <span>Send Trap</span>
                </button>
              </div>

              <button
                type="button"
                disabled={Boolean(busyAction)}
                onClick={() => onLabFault('revert_clean')}
                className="flex items-center gap-1 rounded border border-[#1E2647] bg-[#0C1124] px-2 py-1 font-mono text-[11px] text-[#7D86A6] transition hover:text-[#E6E9F5]"
                title="Reset target-app/ git repo to clean passing commit"
              >
                <RotateCcw className="h-3 w-3" />
                <span>Reset Clean</span>
              </button>
            </div>
          </div>
        )}

        {/* Policy Override Popover Row */}
        {showPolicy && (
          <div className="grid grid-cols-1 gap-2 rounded border border-[#1E2647] bg-[#070A16] p-2.5 text-xs sm:grid-cols-3">
            <label className="flex flex-col gap-1">
              <span className="font-mono text-[10px] uppercase text-[#7D86A6]">Max Patch Lines</span>
              <input
                type="number"
                value={maxPatchLines}
                onChange={(e) => setMaxPatchLines(Number(e.target.value) || 80)}
                className="rounded border border-[#1E2647] bg-[#0C1124] px-2 py-1 font-mono text-xs text-[#E6E9F5]"
              />
            </label>
            <label className="flex flex-col gap-1">
              <span className="font-mono text-[10px] uppercase text-[#7D86A6]">Max Budget ($ USD)</span>
              <input
                type="number"
                step="0.05"
                value={maxCostUsd}
                onChange={(e) => setMaxCostUsd(Number(e.target.value) || 0.5)}
                className="rounded border border-[#1E2647] bg-[#0C1124] px-2 py-1 font-mono text-xs text-[#E6E9F5]"
              />
            </label>
            <label className="flex flex-col gap-1">
              <span className="font-mono text-[10px] uppercase text-[#7D86A6]">Protected Paths (comma-separated)</span>
              <input
                type="text"
                value={protectedPaths}
                onChange={(e) => setProtectedPaths(e.target.value)}
                className="rounded border border-[#1E2647] bg-[#0C1124] px-2 py-1 font-mono text-xs text-[#E6E9F5]"
              />
            </label>
          </div>
        )}
      </div>
    </section>
  );
};
