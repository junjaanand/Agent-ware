import React from 'react';
import type {
  AuditEvent,
  GraphData,
  HealthResponse,
  LabStatus,
  LogEntry,
  RunSummary,
  TargetConfig,
  TelemetryPoint,
} from '../types';
import { TargetConnectorBar } from '../components/TargetConnectorBar';
import { TelemetrySparkline } from '../components/TelemetrySparkline';
import { SanitizedLogFeed } from '../components/SanitizedLogFeed';
import { BlastRadiusGraph } from '../components/BlastRadiusGraph';
import {
  Activity,
  Box,
  CheckCircle2,
  Cpu,
  GitBranch,
  Globe,
  Layers,
  Shield,
  XCircle,
  Zap,
} from 'lucide-react';

interface DashboardPageProps {
  health: HealthResponse | null;
  activeTarget: TargetConfig | null;
  graph: GraphData | null;
  labStatus: LabStatus | null;
  watcherRunning: boolean;
  samples: TelemetryPoint[];
  logs: LogEntry[];
  stats: { total: number; errors_5xx: number; avg_latency_ms: number };
  mode: 'real' | 'lab';
  onModeChange: (mode: 'real' | 'lab') => void;
  busyAction: string | null;
  activeRun: RunSummary | null;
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

function StatusChip({ ok, label }: { ok: boolean; label: string }) {
  return (
    <div className="flex items-center gap-2 rounded-lg border border-borderHair bg-obsidian px-3 py-2 dark:border-borderHair dark:bg-obsidian light:border-gray-200 light:bg-white">
      {ok ? (
        <CheckCircle2 className="h-4 w-4 text-emeraldOps" />
      ) : (
        <XCircle className="h-4 w-4 text-crimsonOps" />
      )}
      <span className="font-mono text-xs text-textPrimary dark:text-textPrimary light:text-gray-800">
        {label}
      </span>
    </div>
  );
}

export const DashboardPage: React.FC<DashboardPageProps> = ({
  health,
  activeTarget,
  graph,
  labStatus,
  watcherRunning,
  samples,
  logs,
  stats,
  mode,
  onModeChange,
  busyAction,
  activeRun,
  onConnectTarget,
  onToggleWatcher,
  onTriggerRun,
  onLabFault,
}) => {
  return (
    <div className="flex flex-col gap-4">
      {/* Target Connector */}
      <TargetConnectorBar
        mode={mode}
        onModeChange={onModeChange}
        activeTarget={activeTarget}
        watcherRunning={watcherRunning}
        labStatus={labStatus}
        busyAction={busyAction}
        onConnectTarget={onConnectTarget}
        onToggleWatcher={onToggleWatcher}
        onTriggerRun={onTriggerRun}
        onLabFault={onLabFault}
      />

      {/* Quick Stats Row */}
      {health && (
        <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
          <div className="flex flex-col gap-2 rounded-xl border border-borderHair bg-surface p-4 dark:border-borderHair dark:bg-surface light:border-gray-200 light:bg-white">
            <div className="flex items-center gap-2">
              <div className="rounded-lg bg-cobalt/15 p-2">
                <Cpu className="h-4 w-4 text-cobalt" />
              </div>
              <span className="text-xs font-medium text-textMuted dark:text-textMuted light:text-gray-500">LLM Provider</span>
            </div>
            <span className="font-mono text-lg font-bold text-textPrimary dark:text-textPrimary light:text-gray-900">
              {health.llm_provider}
            </span>
          </div>

          <div className="flex flex-col gap-2 rounded-xl border border-borderHair bg-surface p-4 dark:border-borderHair dark:bg-surface light:border-gray-200 light:bg-white">
            <div className="flex items-center gap-2">
              <div className="rounded-lg bg-emeraldOps/15 p-2">
                <Box className="h-4 w-4 text-emeraldOps" />
              </div>
              <span className="text-xs font-medium text-textMuted dark:text-textMuted light:text-gray-500">Sandbox</span>
            </div>
            <span className="font-mono text-lg font-bold text-textPrimary dark:text-textPrimary light:text-gray-900">
              {health.sandbox_driver}
            </span>
          </div>

          <div className="flex flex-col gap-2 rounded-xl border border-borderHair bg-surface p-4 dark:border-borderHair dark:bg-surface light:border-gray-200 light:bg-white">
            <div className="flex items-center gap-2">
              <div className="rounded-lg bg-amberOps/15 p-2">
                <Activity className="h-4 w-4 text-amberOps" />
              </div>
              <span className="text-xs font-medium text-textMuted dark:text-textMuted light:text-gray-500">Active Runs</span>
            </div>
            <span className="font-mono text-lg font-bold text-textPrimary dark:text-textPrimary light:text-gray-900">
              {health.active_runs}
            </span>
          </div>

          <div className="flex flex-col gap-2 rounded-xl border border-borderHair bg-surface p-4 dark:border-borderHair dark:bg-surface light:border-gray-200 light:bg-white">
            <div className="flex items-center gap-2">
              <div className="rounded-lg bg-cobalt/15 p-2">
                <Layers className="h-4 w-4 text-cobalt" />
              </div>
              <span className="text-xs font-medium text-textMuted dark:text-textMuted light:text-gray-500">Avg Latency</span>
            </div>
            <span className="font-mono text-lg font-bold text-textPrimary dark:text-textPrimary light:text-gray-900">
              {stats.avg_latency_ms.toFixed(0)}ms
            </span>
          </div>
        </div>
      )}

      {/* System Health Chips */}
      {health && (
        <div className="flex flex-wrap gap-2">
          <StatusChip ok={health.llm_configured} label="LLM Configured" />
          <StatusChip ok={health.keenable_configured} label="Keenable API" />
          <StatusChip ok={health.github_configured} label="GitHub Token" />
          <StatusChip ok={health.treg_configured} label="Treg" />
          <StatusChip ok={watcherRunning} label={watcherRunning ? 'Watcher Active' : 'Watcher Paused'} />
        </div>
      )}

      {/* Telemetry + Logs */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        <TelemetrySparkline samples={samples} stats={stats} watcherRunning={watcherRunning} />
        <SanitizedLogFeed logs={logs} />
      </div>

      {/* Blast Radius Graph */}
      {graph && graph.nodes.length > 0 && (
        <BlastRadiusGraph graph={graph} activeRun={activeRun} />
      )}
    </div>
  );
};
