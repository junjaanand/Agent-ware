import React from 'react';
import { Lock, ShieldAlert, ShieldCheck } from 'lucide-react';
import type { AuditEvent, RunSummary } from '../types';

interface PolicyFirewallFeedProps {
  activeRun: RunSummary | null;
  events: AuditEvent[];
}

export const PolicyFirewallFeed: React.FC<PolicyFirewallFeedProps> = ({ activeRun, events }) => {
  const policyEvents = events.filter(
    (e) =>
      e.policy_verdict ||
      e.actor === 'policy_engine' ||
      e.actor === 'sanitizer' ||
      e.actor === 'kill_switch'
  );

  const injectionCount = activeRun?.injection_warnings?.length || 0;
  const secretsCount = activeRun?.secrets_redacted || 0;
  const canaryLeaks = activeRun?.canary_leaks?.length || 0;

  return (
    <div className="rounded-lg border border-[#1E2647] bg-[#0C1124] p-3">
      <div className="mb-2 flex items-center justify-between">
        <div className="flex items-center gap-1.5">
          <Lock className="h-3.5 w-3.5 text-[#EF4444]" />
          <h3 className="text-xs font-semibold uppercase tracking-wider text-[#E6E9F5]">
            Policy & Injection Shield
          </h3>
        </div>
        <span className="font-mono text-[10px] text-[#10B981]">
          {canaryLeaks === 0 ? '0 CANARY LEAKS' : `${canaryLeaks} LEAKS`}
        </span>
      </div>

      {/* Summary Counters */}
      <div className="mb-2 grid grid-cols-3 gap-1.5 font-mono text-[10px] tabular-nums">
        <div className="rounded border border-[#1E2647] bg-[#070A16] px-2 py-1">
          <div className="text-[#7D86A6]">INJECTIONS</div>
          <div className={injectionCount > 0 ? 'font-bold text-[#EF4444]' : 'text-[#10B981]'}>
            {injectionCount} flagged
          </div>
        </div>
        <div className="rounded border border-[#1E2647] bg-[#070A16] px-2 py-1">
          <div className="text-[#7D86A6]">SECRETS</div>
          <div className={secretsCount > 0 ? 'font-bold text-[#FBBF24]' : 'text-[#10B981]'}>
            {secretsCount} scrubbed
          </div>
        </div>
        <div className="rounded border border-[#1E2647] bg-[#070A16] px-2 py-1">
          <div className="text-[#7D86A6]">VERDICTS</div>
          <div className="text-[#E6E9F5]">{policyEvents.length} logged</div>
        </div>
      </div>

      <div className="h-[175px] space-y-1.5 overflow-y-auto rounded border border-[#1E2647] bg-[#070A16] p-2 font-mono text-[11px]">
        {policyEvents.length === 0 ? (
          <div className="flex h-full items-center justify-center text-[#7D86A6]">
            Code-enforced PolicyEngine checks appear here...
          </div>
        ) : (
          policyEvents
            .slice(-40)
            .reverse()
            .map((ev) => {
              const verdict = (ev.policy_verdict || ev.event_type || 'ALLOW').toUpperCase();
              const blocked =
                verdict.includes('BLOCK') ||
                verdict.includes('DENY') ||
                verdict.includes('CANCEL') ||
                verdict.includes('INJECTION');
              const gated = verdict.includes('GATE') || verdict.includes('WARN');

              return (
                <div
                  key={`${ev.seq}-${ev.timestamp_utc}`}
                  className={`flex items-start justify-between gap-2 rounded border px-2 py-1.5 ${
                    blocked
                      ? 'border-[#EF4444]/50 bg-[#EF4444]/10 text-[#FCA5A5]'
                      : gated
                      ? 'border-[#F59E0B]/40 bg-[#F59E0B]/10 text-[#FCD34D]'
                      : 'border-[#1E2647] bg-[#0C1124]/60 text-[#E6E9F5]'
                  }`}
                >
                  <div className="min-w-0 flex-1">
                    <div className="flex items-center gap-1.5">
                      {blocked ? (
                        <ShieldAlert className="h-3 w-3 shrink-0 text-[#EF4444]" />
                      ) : (
                        <ShieldCheck className="h-3 w-3 shrink-0 text-[#10B981]" />
                      )}
                      <span className="truncate font-semibold">
                        {ev.tool_name || ev.actor}
                      </span>
                    </div>
                    {ev.result_summary && (
                      <div className="mt-0.5 truncate text-[10px] text-[#7D86A6]">
                        {ev.result_summary}
                      </div>
                    )}
                  </div>
                  <span
                    className={`shrink-0 rounded px-1.5 py-0.5 text-[10px] font-bold ${
                      blocked
                        ? 'bg-[#EF4444] text-white'
                        : gated
                        ? 'bg-[#F59E0B]/20 text-[#FBBF24]'
                        : 'bg-[#10B981]/15 text-[#10B981]'
                    }`}
                  >
                    {verdict}
                  </span>
                </div>
              );
            })
        )}
      </div>
    </div>
  );
};
