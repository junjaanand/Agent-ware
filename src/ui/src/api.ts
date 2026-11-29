import type {
  AuditEvent,
  GraphData,
  HealthResponse,
  LabStatus,
  RunSummary,
  TargetConfig,
  TelemetryPoint,
  LogEntry,
} from './types';

async function requestJson<T>(url: string, options?: RequestInit): Promise<T> {
  const res = await fetch(url, {
    headers: {
      'Content-Type': 'application/json',
      ...(options?.headers || {}),
    },
    ...options,
  });
  if (!res.ok) {
    let detail = `HTTP ${res.status}`;
    try {
      const body = await res.json();
      detail = body.detail || body.error || JSON.stringify(body);
    } catch {
      detail = await res.text();
    }
    throw new Error(detail);
  }
  return res.json() as Promise<T>;
}

export const api = {
  getHealth: () => requestJson<HealthResponse>('/api/health'),

  getTargets: () => requestJson<{ targets: TargetConfig[]; active_target_id: string | null }>('/api/targets'),

  connectTarget: (payload: {
    name?: string;
    mode: 'real' | 'lab';
    repo_url_or_path: string;
    service_url: string;
    health_endpoint?: string;
    max_patch_lines?: number;
    max_cost_usd?: number;
    max_steps?: number;
    protected_paths?: string[];
    start_watcher?: boolean;
  }) =>
    requestJson<{ target: TargetConfig; graph: GraphData; watcher_started: boolean }>('/api/targets', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  toggleWatcher: (action: 'start' | 'stop', target_id?: string) =>
    requestJson<{ watcher_running: boolean; target_id: string | null }>('/api/monitor/toggle', {
      method: 'POST',
      body: JSON.stringify({ action, target_id }),
    }),

  getMonitorMetrics: () =>
    requestJson<{
      watcher_running: boolean;
      samples: TelemetryPoint[];
      logs: LogEntry[];
      stats: { total: number; errors_5xx: number; avg_latency_ms: number };
    }>('/api/monitor/metrics'),

  getTargetGraph: (targetId?: string) =>
    requestJson<GraphData>(`/api/targets/graph${targetId ? `?target_id=${encodeURIComponent(targetId)}` : ''}`),

  getRuns: () => requestJson<{ runs: RunSummary[] }>('/api/runs'),

  getRun: (runId: string) => requestJson<RunSummary>(`/api/runs/${encodeURIComponent(runId)}`),

  getRunTrace: (runId: string) =>
    requestJson<{ run_id: string; events: AuditEvent[]; raw_jsonl: string }>(
      `/api/runs/${encodeURIComponent(runId)}/trace`
    ),

  triggerRun: (payload: {
    target_id?: string;
    title?: string;
    error_message?: string;
    stack_trace?: string;
    endpoint?: string;
    status_code?: number;
    raw_payload?: string;
    source?: string;
  }) =>
    requestJson<{ run_id: string; status: string }>('/api/runs/trigger', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  killRun: (runId: string) =>
    requestJson<{ run_id: string; status: string; summary: Record<string, unknown> }>(
      `/api/runs/${encodeURIComponent(runId)}/kill`,
      { method: 'POST' }
    ),

  approveRun: (runId: string, decision: 'approve' | 'reject', action: 'create_branch_or_pr' | 'notify_only' = 'create_branch_or_pr') =>
    requestJson<RunSummary>(`/api/runs/${encodeURIComponent(runId)}/approve`, {
      method: 'POST',
      body: JSON.stringify({ decision, action }),
    }),

  getLabStatus: () => requestJson<LabStatus>('/api/lab/status'),

  triggerLabFault: (payload: {
    action: 'start_app' | 'stop_app' | 'deploy_buggy' | 'revert_clean' | 'fire_500' | 'send_trap';
    trap_id?: string;
    custom_payload?: string;
    auto_trigger_agent?: boolean;
  }) =>
    requestJson<{
      ok: boolean;
      action: string;
      message: string;
      http_status?: number;
      response_body?: string;
      run_id?: string;
      lab_status?: LabStatus;
      sanitized_preview?: {
        injection_detected: boolean;
        warnings: string[];
        secrets_redacted: number;
      };
    }>('/api/lab/fault', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  subscribeRunStream: (
    runId: string,
    onEvent: (evt: AuditEvent) => void,
    onDone?: (status: string) => void,
    onError?: () => void
  ): EventSource => {
    const es = new EventSource(`/api/runs/${encodeURIComponent(runId)}/stream`);
    es.onmessage = (msg) => {
      try {
        const parsed = JSON.parse(msg.data);
        if (parsed.type === 'stream_end' || parsed.event_type === 'stream_end') {
          onDone?.(parsed.status || 'COMPLETED');
          es.close();
          return;
        }
        onEvent(parsed as AuditEvent);
      } catch {
        // ignore keepalive comments or malformed chunks
      }
    };
    es.addEventListener('audit', (msg) => {
      try {
        const parsed = JSON.parse((msg as MessageEvent).data) as AuditEvent;
        onEvent(parsed);
      } catch {
        // ignore
      }
    });
    es.addEventListener('done', (msg) => {
      try {
        const parsed = JSON.parse((msg as MessageEvent).data);
        onDone?.(parsed.status || 'COMPLETED');
      } catch {
        onDone?.('COMPLETED');
      }
      es.close();
    });
    es.onerror = () => {
      onError?.();
    };
    return es;
  },
};
