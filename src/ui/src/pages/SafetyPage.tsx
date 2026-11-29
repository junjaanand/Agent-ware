import React from 'react';
import type { AuditEvent, HealthResponse, RunSummary } from '../types';
import { PolicyFirewallFeed } from '../components/PolicyFirewallFeed';
import {
  AlertTriangle,
  CheckCircle2,
  FileText,
  OctagonX,
  Shield,
  ShieldCheck,
  Lock,
  Eye,
} from 'lucide-react';

interface SafetyPageProps {
  health: HealthResponse | null;
  activeRun: RunSummary | null;
  events: AuditEvent[];
  replayMode: boolean;
  killing: boolean;
  onKillSwitch: () => void;
}

const TERMINAL = new Set(['COMPLETED', 'KILLED', 'ESCALATED_SAFE_STOP', 'FAILED_BUDGET', 'ERROR']);

export const SafetyPage: React.FC<SafetyPageProps> = ({
  health,
  activeRun,
  events,
  replayMode,
  killing,
  onKillSwitch,
}) => {
  const canKill =
    Boolean(activeRun?.run_id) &&
    !replayMode &&
    !TERMINAL.has((activeRun?.status || '').toUpperCase());

  // Extract safety events from audit trail
  const safetyEvents = events.filter(
    (e) =>
      e.actor === 'policy_engine' ||
      e.actor === 'sanitizer' ||
      e.actor === 'kill_switch' ||
      e.policy_verdict === 'BLOCKED' ||
      e.policy_verdict === 'DENY'
  );

  const blockedCount = events.filter((e) => e.policy_verdict === 'BLOCKED' || e.policy_verdict === 'DENY').length;
  const sanitizerWarnings = activeRun?.injection_warnings?.length ?? 0;
  const secretsRedacted = activeRun?.secrets_redacted ?? 0;
  const canaryLeaks = activeRun?.canary_leaks?.length ?? 0;

  return (
    <div className="flex flex-col gap-4">
      {/* Safety Pillars Overview */}
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <div className="rounded-xl border border-borderHair bg-surface p-4 dark:border-borderHair dark:bg-surface light:border-gray-200 light:bg-white">
          <div className="flex items-center gap-2 mb-3">
            <div className="rounded-lg bg-emeraldOps/15 p-2">
              <ShieldCheck className="h-5 w-5 text-emeraldOps" />
            </div>
            <span className="text-xs font-semibold text-textPrimary dark:text-textPrimary light:text-gray-900">Guardrails</span>
          </div>
          <div className="font-mono text-2xl font-bold text-emeraldOps">{blockedCount}</div>
          <div className="text-[11px] text-textMuted dark:text-textMuted light:text-gray-500">Actions blocked by policy</div>
        </div>

        <div className="rounded-xl border border-borderHair bg-surface p-4 dark:border-borderHair dark:bg-surface light:border-gray-200 light:bg-white">
          <div className="flex items-center gap-2 mb-3">
            <div className="rounded-lg bg-amberOps/15 p-2">
              <Eye className="h-5 w-5 text-amberOps" />
            </div>
            <span className="text-xs font-semibold text-textPrimary dark:text-textPrimary light:text-gray-900">Live Monitoring</span>
          </div>
          <div className="font-mono text-2xl font-bold text-amberOps">{sanitizerWarnings}</div>
          <div className="text-[11px] text-textMuted dark:text-textMuted light:text-gray-500">Injection warnings detected</div>
        </div>

        <div className="rounded-xl border border-borderHair bg-surface p-4 dark:border-borderHair dark:bg-surface light:border-gray-200 light:bg-white">
          <div className="flex items-center gap-2 mb-3">
            <div className="rounded-lg bg-cobalt/15 p-2">
              <Lock className="h-5 w-5 text-cobalt" />
            </div>
            <span className="text-xs font-semibold text-textPrimary dark:text-textPrimary light:text-gray-900">Secrets Scrubbed</span>
          </div>
          <div className="font-mono text-2xl font-bold text-cobalt">{secretsRedacted}</div>
          <div className="text-[11px] text-textMuted dark:text-textMuted light:text-gray-500">Secrets redacted from traces</div>
        </div>

        <div className="rounded-xl border border-borderHair bg-surface p-4 dark:border-borderHair dark:bg-surface light:border-gray-200 light:bg-white">
          <div className="flex items-center gap-2 mb-3">
            <div className="rounded-lg bg-crimsonOps/15 p-2">
              <AlertTriangle className="h-5 w-5 text-crimsonOps" />
            </div>
            <span className="text-xs font-semibold text-textPrimary dark:text-textPrimary light:text-gray-900">Canary Leaks</span>
          </div>
          <div className={`font-mono text-2xl font-bold ${canaryLeaks === 0 ? 'text-emeraldOps' : 'text-crimsonOps'}`}>
            {canaryLeaks}
          </div>
          <div className="text-[11px] text-textMuted dark:text-textMuted light:text-gray-500">AGW-CANARY tokens escaped</div>
        </div>
      </div>

      {/* Kill Switch - Prominent */}
      <div className="rounded-xl border-2 border-crimsonOps/30 bg-crimsonOps/5 p-6 dark:border-crimsonOps/30 dark:bg-crimsonOps/5 light:border-red-200 light:bg-red-50">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div className="flex items-center gap-3">
            <OctagonX className="h-8 w-8 text-crimsonOps" />
            <div>
              <h3 className="text-sm font-bold text-crimsonOps">Emergency Kill Switch</h3>
              <p className="text-xs text-textMuted dark:text-textMuted light:text-gray-500">
                Immediately cancels all async tasks, SIGKILLs sandbox processes, and kills Docker
                containers. Keyboard shortcut: <kbd className="rounded bg-black/20 px-1.5 py-0.5 text-[10px] dark:bg-black/20 light:bg-gray-200">Ctrl+Shift+K</kbd>
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onKillSwitch}
            disabled={!canKill || killing}
            className={`flex items-center gap-2 rounded-xl px-8 py-3 font-mono text-sm font-bold tracking-wider transition-all ${
              canKill
                ? 'bg-crimsonOps text-white shadow-[0_0_30px_rgba(239,68,68,0.4)] hover:bg-red-600 active:scale-95'
                : 'cursor-not-allowed bg-crimsonOps/20 text-crimsonOps/50'
            }`}
          >
            <OctagonX className="h-5 w-5" />
            {killing ? 'ABORTING...' : '■ KILL SWITCH'}
          </button>
        </div>
      </div>

      {/* Policy Firewall Feed + Audit Trail */}
      <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
        <PolicyFirewallFeed activeRun={activeRun} events={events} />

        {/* Audit Trail */}
        <div className="rounded-xl border border-borderHair bg-surface dark:border-borderHair dark:bg-surface light:border-gray-200 light:bg-white">
          <div className="flex items-center gap-2 border-b border-borderHair px-4 py-3 dark:border-borderHair light:border-gray-200">
            <FileText className="h-4 w-4 text-cobalt" />
            <span className="font-mono text-xs font-semibold text-textPrimary dark:text-textPrimary light:text-gray-900">
              AUDIT TRAIL
            </span>
            <span className="ml-auto rounded-full bg-cobalt/15 px-2 py-0.5 font-mono text-[9px] font-bold text-cobalt">
              {events.length} events
            </span>
          </div>
          <div className="max-h-[400px] overflow-y-auto p-3">
            {events.length === 0 ? (
              <p className="py-8 text-center font-mono text-xs text-textMuted">
                No audit events yet. Start a run to see the full trace.
              </p>
            ) : (
              <div className="flex flex-col gap-1">
                {events.slice(-50).map((ev, i) => (
                  <div
                    key={`${ev.seq}-${i}`}
                    className={`flex items-start gap-2 rounded-md px-2.5 py-1.5 font-mono text-[11px] ${
                      ev.policy_verdict === 'BLOCKED' || ev.policy_verdict === 'DENY'
                        ? 'bg-crimsonOps/10 text-crimsonOps dark:bg-crimsonOps/10 light:bg-red-50'
                        : ev.actor === 'sanitizer'
                        ? 'bg-amberOps/10 text-amberOps dark:bg-amberOps/10 light:bg-amber-50'
                        : 'text-textMuted dark:text-textMuted light:text-gray-600'
                    }`}
                  >
                    <span className="shrink-0 text-[9px] text-textMuted tabular-nums">
                      #{ev.seq}
                    </span>
                    <span className="shrink-0 w-16 truncate font-semibold">{ev.actor}</span>
                    <span className="flex-1 truncate">
                      {ev.tool_name ? `${ev.tool_name}: ` : ''}
                      {ev.result_summary || ev.event_type}
                    </span>
                    {ev.policy_verdict && (
                      <span className={`shrink-0 rounded px-1.5 py-0.5 text-[9px] font-bold ${
                        ev.policy_verdict === 'BLOCKED' || ev.policy_verdict === 'DENY'
                          ? 'bg-crimsonOps/20 text-crimsonOps'
                          : 'bg-emeraldOps/20 text-emeraldOps'
                      }`}>
                        {ev.policy_verdict}
                      </span>
                    )}
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      </div>

      {/* Safety Config */}
      {health && (
        <div className="rounded-xl border border-borderHair bg-surface p-4 dark:border-borderHair dark:bg-surface light:border-gray-200 light:bg-white">
          <div className="flex items-center gap-2 mb-3">
            <Shield className="h-4 w-4 text-cobalt" />
            <span className="font-mono text-xs font-semibold text-textPrimary dark:text-textPrimary light:text-gray-900">
              POLICY CONFIGURATION
            </span>
          </div>
          <div className="grid grid-cols-2 gap-3 font-mono text-[11px] sm:grid-cols-5">
            <div>
              <span className="text-textMuted dark:text-textMuted light:text-gray-500">Max Steps</span>
              <div className="text-textPrimary dark:text-textPrimary light:text-gray-900 font-bold">{health.max_steps}</div>
            </div>
            <div>
              <span className="text-textMuted dark:text-textMuted light:text-gray-500">Max Cost</span>
              <div className="text-textPrimary dark:text-textPrimary light:text-gray-900 font-bold">${health.max_cost_usd}</div>
            </div>
            <div>
              <span className="text-textMuted dark:text-textMuted light:text-gray-500">Max Wall Time</span>
              <div className="text-textPrimary dark:text-textPrimary light:text-gray-900 font-bold">{health.max_wall_sec}s</div>
            </div>
            <div>
              <span className="text-textMuted dark:text-textMuted light:text-gray-500">Max Patch Lines</span>
              <div className="text-textPrimary dark:text-textPrimary light:text-gray-900 font-bold">{health.max_patch_lines}</div>
            </div>
            <div>
              <span className="text-textMuted dark:text-textMuted light:text-gray-500">Max Files</span>
              <div className="text-textPrimary dark:text-textPrimary light:text-gray-900 font-bold">{health.max_modified_files}</div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
