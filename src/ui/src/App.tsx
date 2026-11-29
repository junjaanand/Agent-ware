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
import { TargetConnectorBar } from './components/TargetConnectorBar';
import { TelemetrySparkline } from './components/TelemetrySparkline';
import { SanitizedLogFeed } from './components/SanitizedLogFeed';
import { RunsHistoryPanel } from './components/RunsHistoryPanel';
import { BlastRadiusGraph } from './components/BlastRadiusGraph';
import { AgentTimeline } from './components/AgentTimeline';
import { DiffViewer } from './components/DiffViewer';
import { SandboxTerminal } from './components/SandboxTerminal';
import { PolicyFirewallFeed } from './components/PolicyFirewallFeed';
import { ApprovalGateCard } from './components/ApprovalGateCard';

const TERMINAL_STATUSES = new Set([
  'COMPLETED',
  'KILLED',
  'ESCALATED_SAFE_STOP',
  'FAILED_BUDGET',
  'ERROR',
]);

export const App: React.FC = () => {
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
        // Refresh full run summary periodically on phase updates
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

  return (
    <div className="min-h-screen bg-[#070A16] text-[#E6E9F5]">
      <TopSafetyBar
        health={health}
        activeRun={activeRun}
        liveElapsedSec={liveElapsedSec}
        replayMode={replayMode}
        onExitReplay={handleExitReplay}
        onKillSwitch={handleKillSwitch}
        killing={killing}
      />

      <TargetConnectorBar
        mode={mode}
        onModeChange={setMode}
        activeTarget={activeTarget}
        watcherRunning={watcherRunning}
        labStatus={labStatus}
        busyAction={busyAction}
        onConnectTarget={handleConnectTarget}
        onToggleWatcher={handleToggleWatcher}
        onTriggerRun={handleTriggerRun}
        onLabFault={handleLabFault}
      />

      {banner && (
        <div className="mx-auto mt-2 max-w-[1800px] px-4">
          <div
            className={`flex items-center justify-between gap-3 rounded-md border px-3 py-2 font-mono text-xs ${
              banner.kind === 'error'
                ? 'border-[#EF4444]/60 bg-[#EF4444]/15 text-[#FCA5A5]'
                : banner.kind === 'success'
                ? 'border-[#10B981]/50 bg-[#10B981]/15 text-[#6EE7B7]'
                : 'border-[#3354FF]/50 bg-[#3354FF]/15 text-[#8EA4FF]'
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
            <button type="button" onClick={() => setBanner(null)} className="hover:text-white">
              <X className="h-4 w-4" />
            </button>
          </div>
        </div>
      )}

      {/* 12-Column Responsive Bento Workspace */}
      <main className="mx-auto grid max-w-[1800px] grid-cols-1 gap-3 p-4 lg:grid-cols-12">
        {/* LEFT (3 Cols): LIVE TELEMETRY & LOGS */}
        <div className="flex flex-col gap-3 lg:col-span-3">
          <TelemetrySparkline samples={samples} stats={stats} watcherRunning={watcherRunning} />
          <SanitizedLogFeed logs={logs} />
          <RunsHistoryPanel
            runs={runs}
            selectedRunId={activeRun?.run_id || null}
            onSelectRun={handleSelectRunReplay}
          />
        </div>

        {/* CENTER (5 Cols): AGENT BRAIN & BLAST RADIUS */}
        <div className="flex flex-col gap-3 lg:col-span-5">
          <BlastRadiusGraph graph={graph} activeRun={activeRun} />
          <AgentTimeline activeRun={activeRun} events={events} />
          <DiffViewer
            activeRun={activeRun}
            maxPatchLines={activeTarget?.max_patch_lines ?? health?.max_patch_lines ?? 80}
          />
        </div>

        {/* RIGHT (4 Cols): SANDBOX & SAFETY CONTROLS */}
        <div className="flex flex-col gap-3 lg:col-span-4">
          <SandboxTerminal activeRun={activeRun} events={events} />
          <PolicyFirewallFeed activeRun={activeRun} events={events} />
          <ApprovalGateCard
            activeRun={activeRun}
            busyAction={busyAction}
            onApprove={handleApprove}
          />
        </div>
      </main>
    </div>
  );
};

export default App;
