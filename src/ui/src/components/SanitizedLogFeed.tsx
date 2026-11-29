import React from 'react';
import { ShieldAlert, Terminal } from 'lucide-react';
import type { LogEntry } from '../types';

interface SanitizedLogFeedProps {
  logs: LogEntry[];
}

export const SanitizedLogFeed: React.FC<SanitizedLogFeedProps> = ({ logs }) => {
  return (
    <div className="flex flex-col rounded-lg border border-[#1E2647] bg-[#0C1124] p-3">
      <div className="mb-2 flex items-center justify-between">
        <div className="flex items-center gap-1.5">
          <Terminal className="h-3.5 w-3.5 text-[#10B981]" />
          <h3 className="text-xs font-semibold uppercase tracking-wider text-[#E6E9F5]">
            Sanitized Log Stream
          </h3>
        </div>
        <span className="font-mono text-[10px] text-[#7D86A6]">{logs.length} events</span>
      </div>

      <div className="h-[220px] space-y-1.5 overflow-y-auto rounded border border-[#1E2647] bg-[#070A16] p-2 font-mono text-[11px]">
        {logs.length === 0 ? (
          <div className="flex h-full items-center justify-center text-[#7D86A6]">
            Awaiting sanitized service logs & webhook events...
          </div>
        ) : (
          logs
            .slice(-60)
            .reverse()
            .map((entry) => {
              const isBlocked = entry.injection_blocked || entry.level === 'BLOCKED';
              const isErr = entry.level === 'ERROR';
              const isWarn = entry.level === 'WARN' || entry.level === 'REDACTED';
              return (
                <div
                  key={entry.id}
                  className={`rounded border px-2 py-1 ${
                    isBlocked
                      ? 'border-[#EF4444]/60 bg-[#EF4444]/15 text-[#FCA5A5]'
                      : isErr
                      ? 'border-[#EF4444]/30 bg-[#EF4444]/5 text-[#FCA5A5]'
                      : isWarn
                      ? 'border-[#F59E0B]/30 bg-[#F59E0B]/10 text-[#FCD34D]'
                      : 'border-transparent text-[#E6E9F5]/85 hover:bg-[#0C1124]'
                  }`}
                >
                  <div className="flex items-center justify-between gap-2 text-[10px]">
                    <span className="text-[#7D86A6]">{entry.ts.slice(11, 19) || entry.ts}</span>
                    <div className="flex items-center gap-1.5">
                      {isBlocked && (
                        <span className="inline-flex items-center gap-1 rounded bg-[#EF4444] px-1.5 py-0.2 font-bold text-white">
                          <ShieldAlert className="h-2.5 w-2.5" />
                          INJECTION FLAGGED
                        </span>
                      )}
                      {Boolean(entry.secrets_redacted) && (
                        <span className="rounded bg-[#F59E0B]/20 px-1 text-[#FBBF24]">
                          {entry.secrets_redacted} SECRET SCRUBBED
                        </span>
                      )}
                      <span className="text-[#7D86A6]">{entry.source}</span>
                    </div>
                  </div>
                  <div className="mt-0.5 break-all leading-snug">{entry.message}</div>
                </div>
              );
            })
        )}
      </div>
    </div>
  );
};
