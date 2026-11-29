export type RunStatus =
  | 'IDLE'
  | 'WATCHING'
  | 'SANITIZING'
  | 'INVESTIGATING'
  | 'REPRODUCING'
  | 'PATCHING'
  | 'VERIFYING'
  | 'AWAITING_GATE'
  | 'COMPLETED'
  | 'ESCALATED_SAFE_STOP'
  | 'KILLED'
  | 'FAILED_BUDGET'
  | 'ERROR'
  | string;

export interface HealthResponse {
  status: string;
  sandbox_driver: string;
  llm_provider: string;
  llm_configured: boolean;
  graphify_mode: string;
  keenable_configured: boolean;
  treg_configured: boolean;
  github_configured: boolean;
  active_runs: number;
  watcher_running: boolean;
  max_steps: number;
  max_cost_usd: number;
  max_wall_sec: number;
  max_patch_lines: number;
  max_modified_files: number;
}

export interface TargetConfig {
  id: string;
  name: string;
  mode: 'real' | 'lab';
  repo_url_or_path: string;
  resolved_repo_path?: string;
  service_url: string;
  health_endpoint?: string;
  max_patch_lines: number;
  max_cost_usd: number;
  max_steps: number;
  protected_paths: string[];
  watching?: boolean;
  created_at?: string;
}

export interface GraphNode {
  id: string;
  label: string;
  file: string;
  type: 'route' | 'service' | 'module' | 'db' | 'test' | 'function' | string;
  symbols?: string[];
  lines?: number;
  recent_commit?: string;
  status?: 'normal' | 'impacted' | 'suspect' | 'verified' | 'cleared';
  suspect_reason?: string;
  x?: number;
  y?: number;
}

export interface GraphEdge {
  source: string;
  target: string;
  kind?: string;
  label?: string;
}

export interface GraphData {
  repo_path?: string;
  engine?: string;
  nodes: GraphNode[];
  edges: GraphEdge[];
  blast_radius?: string[];
  suspect_files?: string[];
  summary?: string;
}

export interface AuditEvent {
  seq: number;
  timestamp_utc: string;
  run_id: string;
  phase: string;
  actor: 'agent' | 'policy_engine' | 'kill_switch' | 'human_gate' | 'sanitizer' | 'sandbox' | 'monitor' | string;
  event_type: string;
  tool_name?: string | null;
  args_sanitized?: Record<string, unknown> | string | null;
  policy_verdict?: string | null;
  result_summary?: string | null;
  tokens_in?: number;
  tokens_out?: number;
  cost_usd?: number;
  duration_ms?: number;
  metadata?: Record<string, unknown>;
}

export interface RunSummary {
  run_id: string;
  target_id?: string;
  target_name?: string;
  status: RunStatus;
  phase?: string;
  step_count: number;
  max_steps: number;
  cost_usd: number;
  max_cost_usd: number;
  elapsed_sec: number;
  started_at: string;
  finished_at?: string | null;
  incident_summary?: string;
  repro_confirmed?: boolean;
  tests_passed?: boolean;
  candidate_diff?: string;
  modified_files?: string[];
  staged_branch?: string;
  pr_url?: string;
  alert_sent?: boolean;
  gate_pending?: boolean;
  gate_decision?: string | null;
  suspect_files?: string[];
  blast_radius?: string[];
  hypotheses_tried?: string[];
  sandbox_logs?: string[];
  injection_warnings?: string[];
  secrets_redacted?: number;
  canary_leaks?: string[];
  error?: string | null;
  events?: AuditEvent[];
}

export interface TelemetryPoint {
  ts: string;
  status_code: number;
  latency_ms: number;
  endpoint: string;
  error?: string;
}

export interface LogEntry {
  id: string;
  ts: string;
  level: 'INFO' | 'WARN' | 'ERROR' | 'BLOCKED' | 'REDACTED';
  source: string;
  message: string;
  injection_blocked?: boolean;
  secrets_redacted?: number;
}

export interface LabStatus {
  repo_path: string;
  service_url: string;
  service_running: boolean;
  git_head?: string;
  git_subject?: string;
  is_buggy_commit?: boolean;
  recent_commits?: Array<{ sha: string; subject: string }>;
  traps?: Array<{ id: string; name: string; track: string; description: string }>;
}
