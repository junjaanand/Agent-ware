import React from 'react';
import {
  Activity,
  Bot,
  Clock,
  FlaskConical,
  LayoutDashboard,
  Moon,
  Shield,
  Sun,
} from 'lucide-react';
import type { RunSummary } from '../types';
import { useTheme } from '../context/ThemeContext';

export type Page = 'dashboard' | 'agent' | 'safety' | 'lab';

interface SidebarProps {
  currentPage: Page;
  onNavigate: (page: Page) => void;
  runs: RunSummary[];
  selectedRunId: string | null;
  onSelectRun: (runId: string) => void;
  activeRunStatus?: string;
}

const NAV_ITEMS: { page: Page; label: string; icon: React.ElementType; description: string }[] = [
  { page: 'dashboard', label: 'Dashboard', icon: LayoutDashboard, description: 'Overview & Connect' },
  { page: 'agent', label: 'Agent', icon: Bot, description: 'Live Workspace' },
  { page: 'safety', label: 'Safety', icon: Shield, description: 'Guardrails & Audit' },
  { page: 'lab', label: 'Judge Lab', icon: FlaskConical, description: 'Fault Injection' },
];

const TERMINAL = new Set(['COMPLETED', 'KILLED', 'ESCALATED_SAFE_STOP', 'FAILED_BUDGET', 'ERROR']);

function statusDot(status: string) {
  const s = (status || '').toUpperCase();
  if (TERMINAL.has(s)) {
    if (s === 'COMPLETED') return 'bg-emeraldOps';
    if (s === 'ESCALATED_SAFE_STOP') return 'bg-amberOps';
    return 'bg-crimsonOps';
  }
  if (s === 'AWAITING_GATE') return 'bg-amberOps animate-pulse';
  return 'bg-cobalt animate-pulse';
}

function timeAgo(iso: string): string {
  const diff = Date.now() - new Date(iso).getTime();
  const sec = Math.floor(diff / 1000);
  if (sec < 60) return `${sec}s ago`;
  const min = Math.floor(sec / 60);
  if (min < 60) return `${min}m ago`;
  const hr = Math.floor(min / 60);
  return `${hr}h ago`;
}

export const Sidebar: React.FC<SidebarProps> = ({
  currentPage,
  onNavigate,
  runs,
  selectedRunId,
  onSelectRun,
}) => {
  const { theme, toggle } = useTheme();

  return (
    <aside className="flex h-full w-[220px] flex-col border-r border-borderHair bg-surface dark:bg-surface light:bg-white light:border-gray-200 shrink-0">
      {/* Brand */}
      <div className="flex items-center gap-2.5 border-b border-borderHair px-4 py-3.5 dark:border-borderHair light:border-gray-200">
        <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-cobalt/15">
          <Shield className="h-4.5 w-4.5 text-cobalt" />
        </div>
        <div>
          <h1 className="font-mono text-sm font-bold tracking-wider text-textPrimary dark:text-textPrimary light:text-gray-900">
            CANARYGATE
          </h1>
          <p className="font-mono text-[10px] text-textMuted dark:text-textMuted light:text-gray-500">
            Night-Ops Control Tower
          </p>
        </div>
      </div>

      {/* Nav */}
      <nav className="flex flex-col gap-0.5 px-2 py-3">
        {NAV_ITEMS.map(({ page, label, icon: Icon, description }) => {
          const active = currentPage === page;
          return (
            <button
              key={page}
              type="button"
              onClick={() => onNavigate(page)}
              className={`group flex items-center gap-2.5 rounded-lg px-3 py-2.5 text-left transition-all ${
                active
                  ? 'bg-cobalt/15 text-cobalt shadow-sm dark:bg-cobalt/15 light:bg-blue-50'
                  : 'text-textMuted hover:bg-obsidian hover:text-textPrimary dark:hover:bg-obsidian light:text-gray-600 light:hover:bg-gray-50 light:hover:text-gray-900'
              }`}
            >
              <Icon className={`h-4 w-4 shrink-0 ${active ? 'text-cobalt' : ''}`} />
              <div className="min-w-0">
                <div className={`text-xs font-semibold ${active ? 'text-cobalt' : ''}`}>{label}</div>
                <div className="text-[10px] text-textMuted dark:text-textMuted light:text-gray-400 truncate">
                  {description}
                </div>
              </div>
            </button>
          );
        })}
      </nav>

      <div className="mx-3 border-t border-borderHair dark:border-borderHair light:border-gray-200" />

      {/* Run History */}
      <div className="flex flex-1 flex-col overflow-hidden px-2 py-3">
        <div className="flex items-center gap-1.5 px-3 pb-2">
          <Clock className="h-3.5 w-3.5 text-textMuted" />
          <span className="font-mono text-[10px] font-semibold uppercase tracking-wider text-textMuted dark:text-textMuted light:text-gray-500">
            Run History
          </span>
          <span className="ml-auto rounded-full bg-cobalt/15 px-1.5 py-0.5 font-mono text-[9px] font-bold text-cobalt">
            {runs.length}
          </span>
        </div>
        <div className="flex-1 overflow-y-auto">
          {runs.length === 0 ? (
            <p className="px-3 py-4 text-center font-mono text-[10px] text-textMuted">
              No runs yet
            </p>
          ) : (
            runs.map((r) => {
              const sel = r.run_id === selectedRunId;
              return (
                <button
                  key={r.run_id}
                  type="button"
                  onClick={() => onSelectRun(r.run_id)}
                  className={`mb-0.5 flex w-full items-center gap-2 rounded-md px-3 py-2 text-left transition ${
                    sel
                      ? 'bg-cobalt/10 ring-1 ring-cobalt/30'
                      : 'hover:bg-obsidian dark:hover:bg-obsidian light:hover:bg-gray-50'
                  }`}
                >
                  <span className={`mt-0.5 h-2 w-2 shrink-0 rounded-full ${statusDot(r.status)}`} />
                  <div className="min-w-0 flex-1">
                    <div className="flex items-center justify-between">
                      <span className="truncate font-mono text-[11px] font-medium text-textPrimary dark:text-textPrimary light:text-gray-800">
                        {r.run_id.slice(0, 12)}
                      </span>
                      <span className="shrink-0 font-mono text-[9px] text-textMuted">
                        {r.started_at ? timeAgo(r.started_at) : ''}
                      </span>
                    </div>
                    <div className="flex items-center gap-1.5">
                      <span className="font-mono text-[9px] text-textMuted">{r.status}</span>
                      {r.cost_usd > 0 && (
                        <span className="font-mono text-[9px] text-emeraldOps">
                          ${r.cost_usd.toFixed(4)}
                        </span>
                      )}
                    </div>
                  </div>
                </button>
              );
            })
          )}
        </div>
      </div>

      {/* Footer: Theme toggle */}
      <div className="border-t border-borderHair px-3 py-3 dark:border-borderHair light:border-gray-200">
        <button
          type="button"
          onClick={toggle}
          className="flex w-full items-center justify-between rounded-lg px-3 py-2 text-xs text-textMuted transition hover:bg-obsidian hover:text-textPrimary dark:hover:bg-obsidian light:text-gray-600 light:hover:bg-gray-100 light:hover:text-gray-900"
        >
          <span className="flex items-center gap-2">
            {theme === 'dark' ? <Moon className="h-3.5 w-3.5" /> : <Sun className="h-3.5 w-3.5" />}
            <span className="font-mono text-[11px]">{theme === 'dark' ? 'Dark Mode' : 'Light Mode'}</span>
          </span>
          <div
            className={`relative h-5 w-9 rounded-full transition-colors ${
              theme === 'dark' ? 'bg-cobalt' : 'bg-gray-300'
            }`}
          >
            <div
              className={`absolute top-0.5 h-4 w-4 rounded-full bg-white shadow transition-transform ${
                theme === 'dark' ? 'translate-x-4' : 'translate-x-0.5'
              }`}
            />
          </div>
        </button>
        <div className="mt-2 flex items-center gap-1.5 px-3">
          <Activity className="h-3 w-3 text-emeraldOps" />
          <span className="font-mono text-[9px] text-textMuted dark:text-textMuted light:text-gray-400">
            v1.0.0 · Agentware 2026
          </span>
        </div>
      </div>
    </aside>
  );
};
