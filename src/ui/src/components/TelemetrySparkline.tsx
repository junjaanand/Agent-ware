import React from 'react';
import { Activity } from 'lucide-react';
import type { TelemetryPoint } from '../types';

interface TelemetrySparklineProps {
  samples: TelemetryPoint[];
  stats: { total: number; errors_5xx: number; avg_latency_ms: number };
  watcherRunning: boolean;
}

export const TelemetrySparkline: React.FC<TelemetrySparklineProps> = ({
  samples,
  stats,
  watcherRunning,
}) => {
  const recent = samples.slice(-30);
  const width = 320;
  const height = 76;
  const maxLat = Math.max(50, ...recent.map((s) => s.latency_ms || 10));

  const points = recent.map((s, idx) => {
    const x = recent.length <= 1 ? width / 2 : (idx / (recent.length - 1)) * (width - 16) + 8;
    const norm = Math.min(1, (s.latency_ms || 0) / maxLat);
    const y = height - 10 - norm * (height - 22);
    return { x, y, sample: s };
  });

  const polyline = points.map((p) => `${p.x.toFixed(1)},${p.y.toFixed(1)}`).join(' ');
  const errRate = stats.total > 0 ? ((stats.errors_5xx / stats.total) * 100).toFixed(1) : '0.0';

  return (
    <div className="rounded-lg border border-[#1E2647] bg-[#0C1124] p-3">
      <div className="mb-2 flex items-center justify-between">
        <div className="flex items-center gap-1.5">
          <Activity className="h-3.5 w-3.5 text-[#3354FF]" />
          <h3 className="text-xs font-semibold uppercase tracking-wider text-[#E6E9F5]">
            HTTP Health & 5xx Spike
          </h3>
        </div>
        <span
          className={`rounded px-1.5 py-0.5 font-mono text-[10px] ${
            watcherRunning
              ? 'bg-[#10B981]/15 text-[#10B981]'
              : 'bg-[#1E2647]/60 text-[#7D86A6]'
          }`}
        >
          {watcherRunning ? 'LIVE POLLING' : 'PAUSED'}
        </span>
      </div>

      {/* Metrics row */}
      <div className="mb-2 grid grid-cols-3 gap-2 font-mono text-[11px] tabular-nums">
        <div className="rounded border border-[#1E2647] bg-[#070A16] px-2 py-1">
          <div className="text-[10px] text-[#7D86A6]">AVG LATENCY</div>
          <div className="font-semibold text-[#E6E9F5]">{Math.round(stats.avg_latency_ms)} ms</div>
        </div>
        <div className="rounded border border-[#1E2647] bg-[#070A16] px-2 py-1">
          <div className="text-[10px] text-[#7D86A6]">5XX SPIKES</div>
          <div className={`font-semibold ${stats.errors_5xx > 0 ? 'text-[#EF4444]' : 'text-[#10B981]'}`}>
            {stats.errors_5xx} ({errRate}%)
          </div>
        </div>
        <div className="rounded border border-[#1E2647] bg-[#070A16] px-2 py-1">
          <div className="text-[10px] text-[#7D86A6]">PROBES</div>
          <div className="font-semibold text-[#E6E9F5]">{stats.total}</div>
        </div>
      </div>

      {/* SVG Sparkline */}
      <div className="rounded border border-[#1E2647] bg-[#070A16] p-1.5">
        {recent.length === 0 ? (
          <div className="flex h-[76px] items-center justify-center font-mono text-[11px] text-[#7D86A6]">
            Start Watch or Fire HTTP 500 to stream telemetry
          </div>
        ) : (
          <svg viewBox={`0 0 ${width} ${height}`} className="h-[76px] w-full overflow-visible">
            <line x1="0" y1={height - 10} x2={width} y2={height - 10} stroke="#1E2647" strokeDasharray="3 3" />
            <line x1="0" y1="14" x2={width} y2="14" stroke="#1E2647" strokeDasharray="3 3" />
            {points.length > 1 && (
              <polyline
                fill="none"
                stroke="#3354FF"
                strokeWidth="1.75"
                points={polyline}
              />
            )}
            {points.map((pt, i) => {
              const isErr = pt.sample.status_code >= 500 || pt.sample.status_code === 0;
              return (
                <circle
                  key={`${pt.sample.ts}-${i}`}
                  cx={pt.x}
                  cy={pt.y}
                  r={isErr ? 3.8 : 2.2}
                  fill={isErr ? '#EF4444' : '#10B981'}
                  stroke="#070A16"
                  strokeWidth="1"
                >
                  <title>{`${pt.sample.endpoint} -> HTTP ${pt.sample.status_code} (${Math.round(pt.sample.latency_ms)}ms)`}</title>
                </circle>
              );
            })}
          </svg>
        )}
      </div>
    </div>
  );
};
