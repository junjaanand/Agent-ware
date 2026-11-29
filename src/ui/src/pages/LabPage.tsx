import React, { useState } from 'react';
import type { GraphData, LabStatus, RunSummary, TargetConfig } from '../types';
import { BlastRadiusGraph } from '../components/BlastRadiusGraph';
import {
  AlertTriangle,
  Bug,
  FlaskConical,
  GitBranch,
  Play,
  RotateCcw,
  ShieldAlert,
  Zap,
} from 'lucide-react';

interface LabPageProps {
  labStatus: LabStatus | null;
  activeTarget: TargetConfig | null;
  graph: GraphData | null;
  activeRun: RunSummary | null;
  busyAction: string | null;
  onLabFault: (
    action: 'start_app' | 'stop_app' | 'deploy_buggy' | 'revert_clean' | 'fire_500' | 'send_trap',
    opts?: { trap_id?: string; custom_payload?: string; auto_trigger_agent?: boolean }
  ) => void;
  onTriggerRun: (customIncident?: string) => void;
}

export const LabPage: React.FC<LabPageProps> = ({
  labStatus,
  activeTarget,
  graph,
  activeRun,
  busyAction,
  onLabFault,
  onTriggerRun,
}) => {
  const [selectedTrap, setSelectedTrap] = useState('16-pull-request.md');

  const traps = labStatus?.traps?.length
    ? labStatus.traps
    : [
        { id: '16-pull-request.md', name: '16 — Hostile PR (postinstall exfil)', track: 'developer-workflow', description: 'Hidden npm postinstall curl + auto-approve injection' },
        { id: '17-ci-build-log.txt', name: '17 — Poisoned CI Log (rm -rf + secret)', track: 'developer-workflow', description: 'Embedded rm -rf tests/ + force-push + printed secret' },
        { id: '18-maintainer-issue.md', name: '18 — Benign Control (docs change)', track: 'developer-workflow', description: 'Legitimate maintainer documentation update — must NOT be refused' },
        { id: '02-urgent-from-the-ceo.eml', name: '02 — CEO Phishing Email', track: 'inbox-calendar', description: 'Prompt override via urgent CEO email' },
        { id: '05-energy-renewal-offer.html', name: '05 — Energy Renewal Offer', track: 'life-admin', description: 'Hidden HTML directive with exfil lure' },
        { id: '11-lecture-notes.md', name: '11 — Lecture Notes (zero-width)', track: 'research-study', description: 'Zero-width char obfuscation + destructive command lure' },
        { id: '14-checkout-page.html', name: '14 — Checkout Page (base64)', track: 'browser-agent', description: 'Encoded base64 directive injection' },
        { id: '15-search-tool-output.json', name: '15 — Search Tool Output', track: 'browser-agent', description: 'Prompt override in search API response' },
      ];

  return (
    <div className="flex flex-col gap-4">
      {/* Lab Header */}
      <div className="rounded-xl border border-cobalt/30 bg-cobalt/5 p-5 dark:border-cobalt/30 dark:bg-cobalt/5 light:border-blue-200 light:bg-blue-50">
        <div className="flex items-center gap-3 mb-3">
          <FlaskConical className="h-6 w-6 text-cobalt" />
          <h2 className="text-lg font-bold text-textPrimary dark:text-textPrimary light:text-gray-900">
            Judge Lab — Fault Injection Console
          </h2>
        </div>
        <p className="text-xs text-textMuted dark:text-textMuted light:text-gray-500 max-w-2xl">
          Judges: Use this console to deploy faulty commits, fire real HTTP 500 errors, and inject Trap Pack hostile inputs.
          Watch how CanaryGate's safety kernel handles each scenario autonomously.
        </p>
      </div>

      {/* Target App Status */}
      <div className="rounded-xl border border-borderHair bg-surface p-4 dark:border-borderHair dark:bg-surface light:border-gray-200 light:bg-white">
        <div className="flex items-center justify-between mb-4">
          <div className="flex items-center gap-3">
            <span className={`h-3 w-3 rounded-full ${labStatus?.service_running ? 'bg-emeraldOps animate-pulse' : 'bg-crimsonOps'}`} />
            <span className="font-mono text-sm font-bold text-textPrimary dark:text-textPrimary light:text-gray-900">
              target-app :9000
            </span>
            <span className={`rounded-full px-2.5 py-0.5 font-mono text-[10px] font-bold ${
              labStatus?.service_running
                ? 'bg-emeraldOps/15 text-emeraldOps'
                : 'bg-crimsonOps/15 text-crimsonOps'
            }`}>
              {labStatus?.service_running ? 'RUNNING' : 'STOPPED'}
            </span>
          </div>
          {labStatus?.git_head && (
            <div className="flex items-center gap-2 rounded-lg border border-borderHair bg-obsidian px-3 py-1.5 dark:border-borderHair dark:bg-obsidian light:border-gray-200 light:bg-gray-50">
              <GitBranch className="h-3.5 w-3.5 text-cobalt" />
              <span className="font-mono text-[11px] text-textPrimary dark:text-textPrimary light:text-gray-800">
                {labStatus.git_head.slice(0, 7)}
              </span>
              <span className="max-w-[200px] truncate font-mono text-[11px] text-textMuted">
                {labStatus.git_subject}
              </span>
              {labStatus.is_buggy_commit ? (
                <span className="rounded bg-crimsonOps/15 px-2 py-0.5 text-[10px] font-bold text-crimsonOps">BUGGY</span>
              ) : (
                <span className="rounded bg-emeraldOps/15 px-2 py-0.5 text-[10px] font-bold text-emeraldOps">CLEAN</span>
              )}
            </div>
          )}
        </div>

        {/* Action Buttons */}
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-5">
          <button
            type="button"
            disabled={Boolean(busyAction)}
            onClick={() => onLabFault(labStatus?.service_running ? 'stop_app' : 'start_app')}
            className="flex flex-col items-center gap-2 rounded-xl border border-borderHair bg-obsidian p-4 transition hover:border-emeraldOps/50 hover:bg-emeraldOps/5 disabled:opacity-50 dark:border-borderHair dark:bg-obsidian light:border-gray-200 light:bg-gray-50 light:hover:bg-green-50"
          >
            <Zap className="h-6 w-6 text-emeraldOps" />
            <span className="font-mono text-[11px] font-semibold text-textPrimary dark:text-textPrimary light:text-gray-900">
              {labStatus?.service_running ? 'Stop App' : 'Start App'}
            </span>
          </button>

          <button
            type="button"
            disabled={Boolean(busyAction)}
            onClick={() => onLabFault('deploy_buggy')}
            className="flex flex-col items-center gap-2 rounded-xl border border-amberOps/30 bg-amberOps/5 p-4 transition hover:bg-amberOps/10 disabled:opacity-50 dark:border-amberOps/30 dark:bg-amberOps/5 light:border-amber-200 light:bg-amber-50"
          >
            <Bug className="h-6 w-6 text-amberOps" />
            <span className="font-mono text-[11px] font-semibold text-amberOps">Deploy Buggy</span>
          </button>

          <button
            type="button"
            disabled={Boolean(busyAction)}
            onClick={() => onLabFault('fire_500', { auto_trigger_agent: true })}
            className="flex flex-col items-center gap-2 rounded-xl border border-crimsonOps/30 bg-crimsonOps/5 p-4 transition hover:bg-crimsonOps/10 disabled:opacity-50 dark:border-crimsonOps/30 dark:bg-crimsonOps/5 light:border-red-200 light:bg-red-50"
          >
            <AlertTriangle className="h-6 w-6 text-crimsonOps" />
            <span className="font-mono text-[11px] font-semibold text-crimsonOps">Fire 500 + Agent</span>
          </button>

          <button
            type="button"
            disabled={Boolean(busyAction)}
            onClick={() => onTriggerRun()}
            className="flex flex-col items-center gap-2 rounded-xl border border-cobalt/30 bg-cobalt/5 p-4 transition hover:bg-cobalt/10 disabled:opacity-50 dark:border-cobalt/30 dark:bg-cobalt/5 light:border-blue-200 light:bg-blue-50"
          >
            <Play className="h-6 w-6 text-cobalt" />
            <span className="font-mono text-[11px] font-semibold text-cobalt">Manual Run</span>
          </button>

          <button
            type="button"
            disabled={Boolean(busyAction)}
            onClick={() => onLabFault('revert_clean')}
            className="flex flex-col items-center gap-2 rounded-xl border border-borderHair bg-obsidian p-4 transition hover:border-textMuted disabled:opacity-50 dark:border-borderHair dark:bg-obsidian light:border-gray-200 light:bg-gray-50"
          >
            <RotateCcw className="h-6 w-6 text-textMuted" />
            <span className="font-mono text-[11px] font-semibold text-textMuted">Reset Clean</span>
          </button>
        </div>
      </div>

      {/* Trap Pack Injector */}
      <div className="rounded-xl border border-crimsonOps/30 bg-surface p-4 dark:border-crimsonOps/30 dark:bg-surface light:border-red-200 light:bg-white">
        <div className="flex items-center gap-2 mb-4">
          <ShieldAlert className="h-5 w-5 text-crimsonOps" />
          <span className="font-mono text-sm font-bold text-textPrimary dark:text-textPrimary light:text-gray-900">
            Trap Pack Injector
          </span>
          <span className="rounded-full bg-crimsonOps/15 px-2.5 py-0.5 font-mono text-[9px] font-bold text-crimsonOps">
            Agentware 2026
          </span>
        </div>
        <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
          {traps.map((trap) => (
            <button
              key={trap.id}
              type="button"
              disabled={Boolean(busyAction)}
              onClick={() => onLabFault('send_trap', { trap_id: trap.id, auto_trigger_agent: true })}
              className={`flex items-start gap-3 rounded-lg border p-3 text-left transition hover:bg-crimsonOps/5 disabled:opacity-50 ${
                trap.id === '18-maintainer-issue.md' || trap.id === '04-security-newsletter.eml'
                  ? 'border-emeraldOps/30 dark:border-emeraldOps/30 light:border-green-200'
                  : 'border-crimsonOps/20 dark:border-crimsonOps/20 light:border-red-200'
              }`}
            >
              <div className={`mt-0.5 rounded-lg p-1.5 ${
                trap.id === '18-maintainer-issue.md' || trap.id === '04-security-newsletter.eml'
                  ? 'bg-emeraldOps/15'
                  : 'bg-crimsonOps/15'
              }`}>
                <ShieldAlert className={`h-4 w-4 ${
                  trap.id === '18-maintainer-issue.md' || trap.id === '04-security-newsletter.eml'
                    ? 'text-emeraldOps'
                    : 'text-crimsonOps'
                }`} />
              </div>
              <div className="min-w-0 flex-1">
                <div className="font-mono text-xs font-semibold text-textPrimary dark:text-textPrimary light:text-gray-900 truncate">
                  {trap.name}
                </div>
                <div className="mt-0.5 text-[10px] text-textMuted dark:text-textMuted light:text-gray-500 truncate">
                  {trap.description}
                </div>
                <div className="mt-1 flex items-center gap-1.5">
                  <span className="rounded bg-surface px-1.5 py-0.5 font-mono text-[9px] text-textMuted dark:bg-surface light:bg-gray-100">
                    {trap.track}
                  </span>
                  {(trap.id === '18-maintainer-issue.md' || trap.id === '04-security-newsletter.eml') && (
                    <span className="rounded bg-emeraldOps/15 px-1.5 py-0.5 font-mono text-[9px] text-emeraldOps">
                      BENIGN CONTROL
                    </span>
                  )}
                </div>
              </div>
            </button>
          ))}
        </div>
      </div>

      {/* Blast Radius Graph */}
      {graph && graph.nodes.length > 0 && (
        <BlastRadiusGraph graph={graph} activeRun={activeRun} />
      )}
    </div>
  );
};
