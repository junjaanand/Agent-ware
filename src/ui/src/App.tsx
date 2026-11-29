import React, { useCallback, useEffect, useRef, useState } from 'react';
import { AlertCircle, CheckCircle2, X } from 'lucide-react';
import { api } from './api';
import type {
  AuditEvent,
  GraphData,
  HealthResponse,
  LabStatus,
  LogEntry,
  RunSummary,
  TargetConfig,
  TelemetryPoint,
} from './types';
import { TopSafetyBar } from './components/TopSafetyBar';
import { Sidebar, type Page } from './components/Sidebar';
import { DashboardPage } from './pages/DashboardPage';
import { AgentPage } from './pages/AgentPage';
import { SafetyPage } from './pages/SafetyPage';
import { LabPage } from './pages/LabPage';

const TERMINAL_STATUSES = new Set([
  'COMPLETED',
  'KILLED',
  'ESCALATED_SAFE_STOP',
  'FAILED_BUDGET',
  'ERROR',
]);

export const App: React.FC = () => {
  const [currentPage, setCurrentPage] = useState<Page>('dashboard');
  const [mode, setMode] = useState<'real' | 'lab'>('lab');
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [activeTarget, setActiveTarget] = useState<TargetConfig | null>(null);
  const [graph, setGraph] = useState<GraphData | null>(null);
  const [labStatus, setLabStatus] = useState<LabStatus | null>(null);

  const [watcherRunning, setWatcherRunning] = useState(false);
  const [samples, setSamples] = useState<TelemetryPoint[]>([]);
  const [logs, setLogs] = useState<LogEntry[]>([]);
  const [stats, setStats] = useState({ total: 0, errors_5xx: 0, avg_latency_ms: 0 });

  const [runs, setRuns] = useState<RunSummary[]>([]);
  const [activeRun, setActiveRun] = useState<RunSummary | null>(null);
  const [events, setEvents] = useState<AuditEvent[]>([]);
  const [replayMode, setReplayMode] = useState(false);
  const [liveElapsedSec, setLiveElapsedSec] = useState(0);

  const [busyAction, setBusyAction] = useState<string | null>(null);
  const [killing, setKilling] = useState(false);
  const [banner, setBanner] = useState<{ kind: 'info' | 'error' | 'success'; text: string } | null>(
    null
  );

  const esRef = useRef<EventSource | null>(null);

  const notify = useCallback((kind: 'info' | 'error' | 'success', text: string) => {
    setBanner({ kind, text });
  }, []);

  const refreshBasics = useCallback(async () => {
    try {
      const [h, t, r, m, lab] = await Promise.allSettled([
        api.getHealth(),
        api.getTargets(),
        api.getRuns(),
        api.getMonitorMetrics(),
        api.getLabStatus(),
      ]);
      if (h.status === 'fulfilled') {
        setHealth(h.value);
        setWatcherRunning(h.value.watcher_running);
      }
      if (t.status === 'fulfilled') {
        const found =
          t.value.targets.find((x) => x.id === t.value.active_target_id) ||
          t.value.targets[0] ||
          null;
        setActiveTarget(found);
      }
      if (r.status === 'fulfilled') {
        setRuns(r.value.runs);
      }
      if (m.status === 'fulfilled') {
        setWatcherRunning(m.value.watcher_running);
        setSamples(m.value.samples);
        setLogs(m.value.logs);
        setStats(m.value.stats);
      }
      if (lab.status === 'fulfilled') {
        setLabStatus(lab.value);
      }
    } catch {
      // backend might be booting
    }
  }, []);

  const refreshGraph = useCallback(async (targetId?: string) => {
    try {
      const g = await api.getTargetGraph(targetId);
      setGraph(g);
    } catch {
      // ignore
    }
  }, []);

  useEffect(() => {
    refreshBasics().then(() => refreshGraph());
  }, [refreshBasics, refreshGraph]);

  // Periodic polling for telemetry metrics & runs list
  useEffect(() => {
    const id = setInterval(async () => {
      try {
        const [m, r, h] = await Promise.allSettled([
          api.getMonitorMetrics(),
          api.getRuns(),
          api.getHealth(),
        ]);
        if (m.status === 'fulfilled') {
          setWatcherRunning(m.value.watcher_running);
          setSamples(m.value.samples);
          setLogs(m.value.logs);
          setStats(m.value.stats);
        }
        if (r.status === 'fulfilled') {
          setRuns(r.value.runs);
          if (!replayMode) {
            const currentMatch = activeRun?.run_id
              ? r.value.runs.find((x) => x.run_id === activeRun.run_id)
              : null;
            const newerLive = r.value.runs.find(
              (x) => !TERMINAL_STATUSES.has((x.status || '').toUpperCase())
            );
            if (
              newerLive &&
              newerLive.run_id !== activeRun?.run_id &&
              (!currentMatch || TERMINAL_STATUSES.has((currentMatch.status || '').toUpperCase()))
            ) {
              setActiveRun(newerLive);
              setEvents([]);
              esRef.current?.close();
              esRef.current = null;
              // Auto-navigate to agent page on new run
              setCurrentPage('agent');
            } else if (currentMatch) {
              setActiveRun(currentMatch);
            }
          }
        }
        if (h.status === 'fulfilled') {
          setHealth(h.value);
        }
      } catch {
        // ignore transient poll errors
      }
    }, 2000);
    return () => clearInterval(id);
  }, [activeRun, replayMode]);

  // Live elapsed timer
  useEffect(() => {
    if (
      !activeRun ||
      replayMode ||
      TERMINAL_STATUSES.has((activeRun.status || '').toUpperCase())
    ) {
      return;
    }
    const startMs = activeRun.started_at ? new Date(activeRun.started_at).getTime() : Date.now();
    const id = setInterval(() => {
      setLiveElapsedSec(Math.max(0, Math.floor((Date.now() - startMs) / 1000)));
    }, 1000);
    return () => clearInterval(id);
  }, [activeRun, replayMode]);

  // Subscribe to SSE stream when activeRun changes in live mode
  const attachStream = useCallback((runId: string) => {
    if (esRef.current) {
      esRef.current.close();
      esRef.current = null;
    }
    // Hydrate existing trace first
    api
      .getRunTrace(runId)
      .then((t) => {
        if (t.events?.length) setEvents(t.events);
      })
      .catch(() => {});

    const es = api.subscribeRunStream(
      runId,
      (evt) => {
        setEvents((prev) => {
          if (prev.some((p) => p.seq === evt.seq && p.timestamp_utc === evt.timestamp_utc)) {
            return prev;
          }
          return [...prev, evt];
        });
        api
          .getRun(runId)
          .then((summary) => setActiveRun(summary))
          .catch(() => {});
      },
      () => {
        esRef.current = null;
        api
          .getRun(runId)
          .then((summary) => setActiveRun(summary))
          .catch(() => {});
        refreshBasics();
      }
    );
    esRef.current = es;
  }, [refreshBasics]);

  useEffect(() => {
    if (!replayMode && activeRun?.run_id && !TERMINAL_STATUSES.has(activeRun.status.toUpperCase())) {
      if (!esRef.current) {
        attachStream(activeRun.run_id);
      }
    }
  }, [activeRun?.run_id, activeRun?.status, replayMode, attachStream]);

  useEffect(() => {
    return () => {
      esRef.current?.close();
    };
  }, []);

  const handleKillSwitch = useCallback(async () => {
    if (!activeRun?.run_id || killing || replayMode) return;
    setKilling(true);
    try {
      await api.killRun(activeRun.run_id);
      notify('error', `KILL SWITCH triggered on ${activeRun.run_id} — tasks & sandboxes aborted!`);
      const summary = await api.getRun(activeRun.run_id);
      setActiveRun(summary);
      const trace = await api.getRunTrace(activeRun.run_id);
      setEvents(trace.events || []);
      await refreshBasics();
    } catch (err) {
      notify('error', `Kill failed: ${(err as Error).message}`);
    } finally {
      setKilling(false);
    }
  }, [activeRun, killing, replayMode, notify, refreshBasics]);

  // Keyboard shortcut Ctrl+Shift+K for Kill Switch
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.ctrlKey && e.shiftKey && e.key.toLowerCase() === 'k') {
        e.preventDefault();
        handleKillSwitch();
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [handleKillSwitch]);

  const handleConnectTarget = async (payload: {
    mode: 'real' | 'lab';
    repo_url_or_path: string;
    service_url: string;
    max_patch_lines: number;
    max_cost_usd: number;
    protected_paths: string[];
    start_watcher: boolean;
  }) => {
    setBusyAction('connect');
    try {
      const res = await api.connectTarget(payload);
      setActiveTarget(res.target);
      setGraph(res.graph);
      setWatcherRunning(res.watcher_started);
      notify('success', `Connected target "${res.target.name}" and mapped ${res.graph.nodes.length} graph nodes.`);
      await refreshBasics();
    } catch (err) {
      notify('error', `Connect failed: ${(err as Error).message}`);
    } finally {
      setBusyAction(null);
    }
  };

  const handleToggleWatcher = async () => {
    setBusyAction('watcher');
    try {
      const next = watcherRunning ? 'stop' : 'start';
      const res = await api.toggleWatcher(next, activeTarget?.id);
      setWatcherRunning(res.watcher_running);
      notify('info', res.watcher_running ? 'Live HTTP poller started.' : 'Live HTTP poller paused.');
    } catch (err) {
      notify('error', `Watcher toggle failed: ${(err as Error).message}`);
    } finally {
      setBusyAction(null);
    }
  };

  const handleTriggerRun = async (customIncident?: string) => {
    setBusyAction('trigger');
    setReplayMode(false);
    try {
      const res = await api.triggerRun({
        target_id: activeTarget?.id,
        title: customIncident ? 'Manual Incident Investigation' : 'Canary Health Check & Triage',
        error_message:
          customIncident || 'HTTP 500 detected on target service endpoint during canary check',
        source: 'control_tower_manual',
      });
      setEvents([]);
      const summary = await api.getRun(res.run_id);
      setActiveRun(summary);
      attachStream(res.run_id);
      notify('info', `Started autonomous run ${res.run_id}`);
      setCurrentPage('agent'); // Auto-navigate to agent workspace
      await refreshBasics();
    } catch (err) {
      notify('error', `Trigger failed: ${(err as Error).message}`);
    } finally {
      setBusyAction(null);
    }
  };

  const handleLabFault = async (
    action: 'start_app' | 'stop_app' | 'deploy_buggy' | 'revert_clean' | 'fire_500' | 'send_trap',
    opts?: { trap_id?: string; custom_payload?: string; auto_trigger_agent?: boolean }
  ) => {
    setBusyAction(action);
    try {
      const res = await api.triggerLabFault({ action, ...opts });
      if (res.lab_status) setLabStatus(res.lab_status);
      if (res.run_id) {
        setReplayMode(false);
        setEvents([]);
        const summary = await api.getRun(res.run_id);
        setActiveRun(summary);
        attachStream(res.run_id);
        setCurrentPage('agent'); // Auto-navigate to agent workspace
      }
      notify(res.ok ? 'success' : 'error', res.message);
      await refreshBasics();
      if (action === 'deploy_buggy' || action === 'revert_clean') {
        await refreshGraph(activeTarget?.id);
      }
    } catch (err) {
      notify('error', `Lab action failed: ${(err as Error).message}`);
    } finally {
      setBusyAction(null);
    }
  };

  const handleSelectRunReplay = async (runId: string) => {
    try {
      esRef.current?.close();
      esRef.current = null;
      const [summary, trace] = await Promise.all([api.getRun(runId), api.getRunTrace(runId)]);
      const isLive = !TERMINAL_STATUSES.has((summary.status || '').toUpperCase());
      setReplayMode(!isLive);
      setActiveRun(summary);
      setEvents(trace.events || []);
      if (isLive) {
        attachStream(runId);
      }
      setCurrentPage('agent'); // Navigate to agent page to see the run
    } catch (err) {
      notify('error', `Failed to load trace ${runId}: ${(err as Error).message}`);
    }
  };

  const handleExitReplay = () => {
    setReplayMode(false);
    const live = runs.find((r) => !TERMINAL_STATUSES.has((r.status || '').toUpperCase())) || runs[0] || null;
    if (live) {
      handleSelectRunReplay(live.run_id);
    } else {
      setActiveRun(null);
      setEvents([]);
    }
  };

  const handleApprove = async (
    decision: 'approve' | 'reject',
    action: 'create_branch_or_pr' | 'notify_only'
  ) => {
    if (!activeRun?.run_id) return;
    setBusyAction('approve');
    try {
      const updated = await api.approveRun(activeRun.run_id, decision, action);
      setActiveRun(updated);
      const trace = await api.getRunTrace(activeRun.run_id);
      setEvents(trace.events || []);
      notify(
        decision === 'approve' ? 'success' : 'info',
        decision === 'approve'
          ? `Approved! Tier-2 action (${action}) completed.`
          : 'Run rejected & escalated cleanly.'
      );
      await refreshBasics();
    } catch (err) {
      notify('error', `Approval failed: ${(err as Error).message}`);
    } finally {
      setBusyAction(null);
    }
  };

  const renderPage = () => {
    switch (currentPage) {
      case 'dashboard':
        return (
          <DashboardPage
            health={health}
            activeTarget={activeTarget}
            graph={graph}
            labStatus={labStatus}
            watcherRunning={watcherRunning}
            samples={samples}
            logs={logs}
            stats={stats}
            mode={mode}
            onModeChange={setMode}
            busyAction={busyAction}
            activeRun={activeRun}
            onConnectTarget={handleConnectTarget}
            onToggleWatcher={handleToggleWatcher}
            onTriggerRun={handleTriggerRun}
            onLabFault={handleLabFault}
          />
        );
      case 'agent':
        return (
          <AgentPage
            health={health}
            activeRun={activeRun}
            events={events}
            busyAction={busyAction}
            replayMode={replayMode}
            onApprove={handleApprove}
            onTriggerRun={handleTriggerRun}
          />
        );
      case 'safety':
        return (
          <SafetyPage
            health={health}
            activeRun={activeRun}
            events={events}
            replayMode={replayMode}
            killing={killing}
            onKillSwitch={handleKillSwitch}
          />
        );
      case 'lab':
        return (
          <LabPage
            labStatus={labStatus}
            activeTarget={activeTarget}
            graph={graph}
            activeRun={activeRun}
            busyAction={busyAction}
            onLabFault={handleLabFault}
            onTriggerRun={handleTriggerRun}
          />
        );
    }
  };

  return (
    <div className="flex h-screen overflow-hidden bg-obsidian text-textPrimary dark:bg-obsidian dark:text-textPrimary light:bg-gray-50 light:text-gray-900">
      {/* Sidebar */}
      <Sidebar
        currentPage={currentPage}
        onNavigate={setCurrentPage}
        runs={runs}
        selectedRunId={activeRun?.run_id || null}
        onSelectRun={handleSelectRunReplay}
        activeRunStatus={activeRun?.status}
      />

      {/* Main Content */}
      <div className="flex flex-1 flex-col overflow-hidden">
        {/* Top Safety Bar */}
        <TopSafetyBar
          health={health}
          activeRun={activeRun}
          liveElapsedSec={liveElapsedSec}
          replayMode={replayMode}
          onExitReplay={handleExitReplay}
          onKillSwitch={handleKillSwitch}
          killing={killing}
        />

        {/* Banner */}
        {banner && (
          <div className="px-4 pt-2">
            <div
              className={`flex items-center justify-between gap-3 rounded-lg border px-3 py-2 font-mono text-xs ${
                banner.kind === 'error'
                  ? 'border-crimsonOps/60 bg-crimsonOps/15 text-[#FCA5A5] dark:border-crimsonOps/60 dark:bg-crimsonOps/15 light:border-red-300 light:bg-red-50 light:text-red-700'
                  : banner.kind === 'success'
                  ? 'border-emeraldOps/50 bg-emeraldOps/15 text-[#6EE7B7] dark:border-emeraldOps/50 dark:bg-emeraldOps/15 light:border-green-300 light:bg-green-50 light:text-green-700'
                  : 'border-cobalt/50 bg-cobalt/15 text-[#8EA4FF] dark:border-cobalt/50 dark:bg-cobalt/15 light:border-blue-300 light:bg-blue-50 light:text-blue-700'
              }`}
            >
              <div className="flex items-center gap-2">
                {banner.kind === 'success' ? (
                  <CheckCircle2 className="h-4 w-4 shrink-0" />
                ) : (
                  <AlertCircle className="h-4 w-4 shrink-0" />
                )}
                <span>{banner.text}</span>
              </div>
              <button type="button" onClick={() => setBanner(null)} className="hover:text-white dark:hover:text-white light:hover:text-gray-900">
                <X className="h-4 w-4" />
              </button>
            </div>
          </div>
        )}

        {/* Page Content */}
        <main className="flex-1 overflow-y-auto p-4">
          {renderPage()}
        </main>
      </div>
    </div>
  );
};

export default App;
