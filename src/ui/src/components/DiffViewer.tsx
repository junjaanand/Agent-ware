import React, { useState } from 'react';
import { Check, Copy, FileCode2, GitBranch } from 'lucide-react';
import type { RunSummary } from '../types';

interface DiffViewerProps {
  activeRun: RunSummary | null;
  maxPatchLines?: number;
}

export const DiffViewer: React.FC<DiffViewerProps> = ({ activeRun, maxPatchLines = 80 }) => {
  const [copied, setCopied] = useState(false);
  const diff = activeRun?.candidate_diff || '';
  const lines = diff ? diff.split('\n') : [];
  const changedLines = lines.filter(
    (l) => (l.startsWith('+') && !l.startsWith('+++')) || (l.startsWith('-') && !l.startsWith('---'))
  ).length;

  const handleCopy = () => {
    if (!diff) return;
    navigator.clipboard.writeText(diff);
    setCopied(true);
    setTimeout(() => setCopied(false), 1500);
  };

  return (
    <div className="rounded-lg border border-[#1E2647] bg-[#0C1124] p-3">
      <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-1.5">
          <FileCode2 className="h-3.5 w-3.5 text-[#10B981]" />
          <h3 className="text-xs font-semibold uppercase tracking-wider text-[#E6E9F5]">
            Proposed Minimal Fix Diff
          </h3>
          {activeRun?.staged_branch && (
            <span className="inline-flex items-center gap-1 rounded border border-[#10B981]/40 bg-[#10B981]/10 px-1.5 py-0.5 font-mono text-[10px] text-[#10B981]">
              <GitBranch className="h-2.5 w-2.5" />
              {activeRun.staged_branch}
            </span>
          )}
        </div>

        <div className="flex items-center gap-2 font-mono text-[10px] text-[#7D86A6]">
          {diff && (
            <span
              className={`rounded border px-1.5 py-0.5 tabular-nums ${
                changedLines <= maxPatchLines
                  ? 'border-[#10B981]/40 bg-[#10B981]/10 text-[#10B981]'
                  : 'border-[#EF4444]/40 bg-[#EF4444]/10 text-[#EF4444]'
              }`}
            >
              {changedLines}/{maxPatchLines} lines
            </span>
          )}
          {diff && (
            <button
              type="button"
              onClick={handleCopy}
              className="flex items-center gap-1 rounded border border-[#1E2647] bg-[#070A16] px-2 py-0.5 text-[#E6E9F5] hover:border-[#3354FF]"
            >
              {copied ? <Check className="h-3 w-3 text-[#10B981]" /> : <Copy className="h-3 w-3" />}
              <span>{copied ? 'Copied' : 'Copy'}</span>
            </button>
          )}
        </div>
      </div>

      <div className="max-h-[190px] overflow-auto rounded border border-[#1E2647] bg-[#070A16] p-2 font-mono text-[11px] leading-relaxed">
        {!diff ? (
          <div className="flex h-[100px] items-center justify-center text-[#7D86A6]">
            No candidate patch generated yet (patches appear only after sandbox repro succeeds)
          </div>
        ) : (
          lines.map((line, i) => {
            let cls = 'text-[#E6E9F5]/80';
            if (line.startsWith('+++') || line.startsWith('---') || line.startsWith('diff ')) {
              cls = 'font-semibold text-[#8EA4FF]';
            } else if (line.startsWith('@@')) {
              cls = 'bg-[#3354FF]/15 text-[#8EA4FF]';
            } else if (line.startsWith('+')) {
              cls = 'bg-[#10B981]/15 text-[#6EE7B7]';
            } else if (line.startsWith('-')) {
              cls = 'bg-[#EF4444]/15 text-[#FCA5A5]';
            }
            return (
              <div key={i} className={`whitespace-pre px-1.5 ${cls}`}>
                {line || ' '}
              </div>
            );
          })
        )}
      </div>
    </div>
  );
};
