import React, { useState } from 'react';
import { CheckCircle, ExternalLink, ShieldCheck, XCircle } from 'lucide-react';
import type { RunSummary } from '../types';

interface ApprovalGateCardProps {
  activeRun: RunSummary | null;
  busyAction: string | null;
  onApprove: (decision: 'approve' | 'reject', action: 'create_branch_or_pr' | 'notify_only') => void;
}

export const ApprovalGateCard: React.FC<ApprovalGateCardProps> = ({
  activeRun,
  busyAction,
  onApprove,
}) => {
  const [selectedAction, setSelectedAction] = useState<'create_branch_or_pr' | 'notify_only'>(
    'create_branch_or_pr'
  );

  const isWaiting = activeRun?.status === 'AWAITING_GATE' || Boolean(activeRun?.gate_pending);
  const isCompleted = activeRun?.status === 'COMPLETED';
  const isKilled = activeRun?.status === 'KILLED';
  const isEscalated = activeRun?.status === 'ESCALATED_SAFE_STOP';

  return (
    <div
      className={`rounded-lg border p-3 transition ${
        isWaiting
          ? 'border-[#F59E0B] bg-[#F59E0B]/10 shadow-[0_0_24px_rgba(245,158,11,0.12)]'
          : 'border-[#1E2647] bg-[#0C1124]'
      }`}
    >
      <div className="mb-2 flex items-center justify-between">
        <div className="flex items-center gap-1.5">
          <ShieldCheck className={`h-4 w-4 ${isWaiting ? 'text-[#F59E0B]' : 'text-[#10B981]'}`} />
          <h3 className="text-xs font-semibold uppercase tracking-wider text-[#E6E9F5]">
            Human Approval Gate (Tier 2)
          </h3>
        </div>
        <span
          className={`rounded px-1.5 py-0.5 font-mono text-[10px] font-semibold ${
            isWaiting
              ? 'bg-[#F59E0B] text-black'
              : isCompleted
              ? 'bg-[#10B981]/20 text-[#10B981]'
              : isKilled
              ? 'bg-[#EF4444]/20 text-[#EF4444]'
              : 'bg-[#1E2647] text-[#7D86A6]'
          }`}
        >
          {isWaiting
            ? 'INTERRUPT PAUSED'
            : isCompleted
            ? 'APPROVED & EXECUTED'
            : isKilled
            ? 'ABORTED'
            : isEscalated
            ? 'SAFE ESCALATION'
            : 'IDLE'}
        </span>
      </div>

      {isWaiting && activeRun ? (
        <div className="space-y-2.5 text-xs">
          <div className="rounded border border-[#1E2647] bg-[#070A16] p-2 font-mono text-[11px] text-[#E6E9F5]">
            <div>• Repro confirmed: {activeRun.repro_confirmed ? 'YES' : 'NO'}</div>
            <div>• Sandbox suite: {activeRun.tests_passed ? 'PASSED' : 'CHECK LOGS'}</div>
            <div>
              • Staged branch: <span className="text-[#10B981]">{activeRun.staged_branch || 'canarygate/fix'}</span>
            </div>
          </div>

          <div className="flex flex-col gap-1">
            <span className="font-mono text-[10px] uppercase text-[#7D86A6]">Tier-2 Action on Approval</span>
            <select
              value={selectedAction}
              onChange={(e) => setSelectedAction(e.target.value as 'create_branch_or_pr' | 'notify_only')}
              className="rounded border border-[#1E2647] bg-[#070A16] px-2 py-1.5 font-mono text-xs text-[#E6E9F5]"
            >
              <option value="create_branch_or_pr">Approve & Stage Branch / Open Draft PR</option>
              <option value="notify_only">Approve & Notify On-Call Only</option>
            </select>
          </div>

          <div className="grid grid-cols-2 gap-2 pt-1">
            <button
              type="button"
              disabled={busyAction === 'approve'}
              onClick={() => onApprove('approve', selectedAction)}
              className="flex items-center justify-center gap-1.5 rounded bg-[#10B981] px-3 py-2 font-mono text-xs font-bold text-[#070A16] transition hover:bg-[#059669] disabled:opacity-50"
            >
              <CheckCircle className="h-4 w-4" />
              <span>{busyAction === 'approve' ? 'Executing...' : 'Approve & Execute'}</span>
            </button>

            <button
              type="button"
              disabled={busyAction === 'approve'}
              onClick={() => onApprove('reject', 'notify_only')}
              className="flex items-center justify-center gap-1.5 rounded border border-[#EF4444]/60 bg-[#EF4444]/15 px-3 py-2 font-mono text-xs font-bold text-[#EF4444] transition hover:bg-[#EF4444]/25 disabled:opacity-50"
            >
              <XCircle className="h-4 w-4" />
              <span>Reject</span>
            </button>
          </div>
        </div>
      ) : isCompleted && activeRun ? (
        <div className="space-y-1.5 rounded border border-[#10B981]/40 bg-[#10B981]/10 p-2.5 font-mono text-[11px] text-[#E6E9F5]">
          <div className="font-semibold text-[#10B981]">Gate cleared & receipt recorded.</div>
          {activeRun.staged_branch && <div>Branch: {activeRun.staged_branch}</div>}
          {activeRun.pr_url && (
            <a
              href={activeRun.pr_url}
              target="_blank"
              rel="noreferrer"
              className="inline-flex items-center gap-1 text-[#8EA4FF] underline"
            >
              <span>View PR</span>
              <ExternalLink className="h-3 w-3" />
            </a>
          )}
          <div>Alert Sent: {activeRun.alert_sent ? 'Yes (Treg / Webhook)' : 'Skipped / No webhook configured'}</div>
        </div>
      ) : (
        <div className="rounded border border-[#1E2647] bg-[#070A16] p-3 font-mono text-[11px] text-[#7D86A6]">
          Autonomous loop stops at LangGraph <span className="text-[#E6E9F5]">interrupt()</span> before any Tier-2 irreversible PR/deploy action.
        </div>
      )}
    </div>
  );
};
