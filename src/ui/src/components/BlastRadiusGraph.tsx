import React, { useMemo, useState } from 'react';
import { GitFork, Info, X } from 'lucide-react';
import type { GraphData, GraphNode, RunSummary } from '../types';

interface BlastRadiusGraphProps {
  graph: GraphData | null;
  activeRun: RunSummary | null;
}

export const BlastRadiusGraph: React.FC<BlastRadiusGraphProps> = ({ graph, activeRun }) => {
  const [selectedNodeId, setSelectedNodeId] = useState<string | null>(null);

  const layout = useMemo(() => {
    const rawNodes = graph?.nodes || [];
    const rawEdges = graph?.edges || [];
    if (rawNodes.length === 0) return { nodes: [], edges: [], width: 640, height: 260 };

    const suspectFiles = new Set([
      ...(graph?.suspect_files || []),
      ...(activeRun?.suspect_files || []),
      ...(activeRun?.modified_files || []),
    ]);
    const blastSet = new Set([...(graph?.blast_radius || []), ...(activeRun?.blast_radius || [])]);

    // Group nodes into semantic columns: routes -> services -> db/other -> tests
    const cols: Record<number, GraphNode[]> = { 0: [], 1: [], 2: [], 3: [] };
    rawNodes.forEach((n) => {
      const f = (n.file || n.id || '').toLowerCase();
      const t = (n.type || '').toLowerCase();
      if (t === 'route' || f.includes('route') || f.includes('main.py')) cols[0].push(n);
      else if (t === 'service' || f.includes('service') || f.includes('pricing')) cols[1].push(n);
      else if (t === 'test' || f.includes('test')) cols[3].push(n);
      else cols[2].push(n);
    });

    const width = 660;
    const height = 260;
    const nonEmptyCols = Object.entries(cols).filter(([, list]) => list.length > 0);
    const colCount = Math.max(1, nonEmptyCols.length);

    const positioned = new Map<string, GraphNode & { px: number; py: number; computedStatus: string }>();

    nonEmptyCols.forEach(([, list], cIdx) => {
      const x = colCount === 1 ? width / 2 : 95 + (cIdx * (width - 190)) / (colCount - 1);
      list.forEach((node, rIdx) => {
        const y =
          list.length === 1
            ? height / 2
            : 46 + (rIdx * (height - 92)) / Math.max(1, list.length - 1);

        const matchesFile = (set: Set<string>) =>
          Array.from(set).some(
            (s) =>
              s === node.file ||
              s === node.id ||
              node.file?.endsWith(s) ||
              s?.endsWith(node.file || '')
          );

        let computedStatus = node.status || 'normal';
        if (matchesFile(suspectFiles)) {
          computedStatus = activeRun?.tests_passed ? 'verified' : 'suspect';
        } else if (matchesFile(blastSet)) {
          computedStatus = 'impacted';
        }

        positioned.set(node.id, {
          ...node,
          px: x,
          py: y,
          computedStatus,
        });
      });
    });

    return {
      nodes: Array.from(positioned.values()),
      edges: rawEdges
        .map((e) => ({
          ...e,
          from: positioned.get(e.source),
          to: positioned.get(e.target),
        }))
        .filter((e) => e.from && e.to),
      width,
      height,
    };
  }, [graph, activeRun]);

  const selectedNode = layout.nodes.find((n) => n.id === selectedNodeId) || null;

  const incoming = selectedNode
    ? layout.edges.filter((e) => e.target === selectedNode.id).map((e) => e.source)
    : [];
  const outgoing = selectedNode
    ? layout.edges.filter((e) => e.source === selectedNode.id).map((e) => e.target)
    : [];

  return (
    <div className="relative rounded-lg border border-[#1E2647] bg-[#0C1124] p-3">
      <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-1.5">
          <GitFork className="h-3.5 w-3.5 text-[#3354FF]" />
          <h3 className="text-xs font-semibold uppercase tracking-wider text-[#E6E9F5]">
            Graphify Blast-Radius Call Graph
          </h3>
          {graph?.engine && (
            <span className="rounded border border-[#1E2647] bg-[#070A16] px-1.5 py-0.5 font-mono text-[10px] text-[#7D86A6]">
              {graph.engine}
            </span>
          )}
        </div>

        {/* Legend */}
        <div className="flex items-center gap-3 font-mono text-[10px] text-[#7D86A6]">
          <span className="flex items-center gap-1">
            <span className="h-2 w-2 rounded-full bg-[#F59E0B]" /> Suspect
          </span>
          <span className="flex items-center gap-1">
            <span className="h-2 w-2 rounded-full bg-[#3354FF]" /> Blast Radius
          </span>
          <span className="flex items-center gap-1">
            <span className="h-2 w-2 rounded-full bg-[#10B981]" /> Verified
          </span>
        </div>
      </div>

      <div className="relative overflow-hidden rounded border border-[#1E2647] bg-[#070A16]">
        {layout.nodes.length === 0 ? (
          <div className="flex h-[240px] items-center justify-center font-mono text-xs text-[#7D86A6]">
            Connect a repository to render AST / Graphify blast-radius map
          </div>
        ) : (
          <svg viewBox={`0 0 ${layout.width} ${layout.height}`} className="h-[245px] w-full">
            <defs>
              <marker id="arrow-muted" markerWidth="6" markerHeight="6" refX="5" refY="3" orient="auto">
                <path d="M0,0 L6,3 L0,6 Z" fill="#3B4778" />
              </marker>
              <marker id="arrow-cobalt" markerWidth="6" markerHeight="6" refX="5" refY="3" orient="auto">
                <path d="M0,0 L6,3 L0,6 Z" fill="#3354FF" />
              </marker>
            </defs>

            {/* Edges */}
            {layout.edges.map((edge, idx) => {
              const from = edge.from!;
              const to = edge.to!;
              const highlighted =
                from.computedStatus !== 'normal' ||
                to.computedStatus !== 'normal' ||
                selectedNodeId === from.id ||
                selectedNodeId === to.id;
              return (
                <g key={`${edge.source}-${edge.target}-${idx}`}>
                  <line
                    x1={from.px}
                    y1={from.py}
                    x2={to.px}
                    y2={to.py}
                    stroke={highlighted ? '#3354FF' : '#26305A'}
                    strokeWidth={highlighted ? 1.8 : 1.1}
                    strokeOpacity={highlighted ? 0.9 : 0.65}
                    markerEnd={highlighted ? 'url(#arrow-cobalt)' : 'url(#arrow-muted)'}
                  />
                </g>
              );
            })}

            {/* Nodes */}
            {layout.nodes.map((node) => {
              const isSelected = node.id === selectedNodeId;
              let stroke = '#1E2647';
              let fill = '#0C1124';
              let badgeColor = '#7D86A6';
              if (node.computedStatus === 'suspect') {
                stroke = '#F59E0B';
                fill = '#2A1B08';
                badgeColor = '#FBBF24';
              } else if (node.computedStatus === 'impacted') {
                stroke = '#3354FF';
                fill = '#0E1945';
                badgeColor = '#8EA4FF';
              } else if (node.computedStatus === 'verified') {
                stroke = '#10B981';
                fill = '#08261D';
                badgeColor = '#10B981';
              }

              const boxW = 132;
              const boxH = 40;
              return (
                <g
                  key={node.id}
                  transform={`translate(${node.px - boxW / 2}, ${node.py - boxH / 2})`}
                  onClick={() => setSelectedNodeId(isSelected ? null : node.id)}
                  className="cursor-pointer"
                >
                  <rect
                    width={boxW}
                    height={boxH}
                    rx="6"
                    fill={fill}
                    stroke={isSelected ? '#E6E9F5' : stroke}
                    strokeWidth={isSelected ? 2 : 1.5}
                  />
                  <circle cx="11" cy="14" r="3.5" fill={badgeColor} />
                  <text
                    x="20"
                    y="17"
                    fill="#E6E9F5"
                    fontSize="10.5"
                    fontFamily="JetBrains Mono, monospace"
                    fontWeight="600"
                  >
                    {(node.label || node.id).slice(0, 16)}
                  </text>
                  <text
                    x="10"
                    y="31"
                    fill="#7D86A6"
                    fontSize="9"
                    fontFamily="JetBrains Mono, monospace"
                  >
                    {(node.file || '').slice(0, 20)}
                  </text>
                </g>
              );
            })}
          </svg>
        )}

        {/* Clickable Node Inspector Drawer */}
        {selectedNode && (
          <div className="border-t border-[#1E2647] bg-[#0C1124]/95 px-3 py-2 text-xs">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2 font-mono">
                <Info className="h-3.5 w-3.5 text-[#3354FF]" />
                <span className="font-semibold text-[#E6E9F5]">{selectedNode.file || selectedNode.id}</span>
                <span className="rounded border border-[#1E2647] bg-[#070A16] px-1.5 py-0.5 text-[10px] uppercase text-[#7D86A6]">
                  {selectedNode.computedStatus}
                </span>
              </div>
              <button
                type="button"
                onClick={() => setSelectedNodeId(null)}
                className="text-[#7D86A6] hover:text-white"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            </div>
            <div className="mt-1.5 flex flex-wrap gap-x-4 gap-y-1 font-mono text-[11px] text-[#7D86A6]">
              {selectedNode.symbols && selectedNode.symbols.length > 0 && (
                <span>
                  Symbols: <span className="text-[#E6E9F5]">{selectedNode.symbols.slice(0, 5).join(', ')}</span>
                </span>
              )}
              <span>
                Callers: <span className="text-[#E6E9F5]">{incoming.length ? incoming.join(', ') : 'entry'}</span>
              </span>
              <span>
                Calls: <span className="text-[#E6E9F5]">{outgoing.length ? outgoing.join(', ') : 'leaf'}</span>
              </span>
              {selectedNode.suspect_reason && (
                <span className="text-[#FBBF24]">Note: {selectedNode.suspect_reason}</span>
              )}
            </div>
          </div>
        )}
      </div>
    </div>
  );
};
