'use client';

import dagre from '@dagrejs/dagre';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';

import { STATE_COLOR, stateLabel } from '@/components/pool-dag/status';
import { Button } from '@/components/ui/button';
import type { Graph, GraphNode } from '@/lib/pool-dag';

const NODE_W = 196;
const NODE_H = 60;
const STRIPE_W = 5;
const MIN_ZOOM = 0.2;
const MAX_ZOOM = 3;
const ZOOM_STEP = 1.2;
const DRAG_PX = 3;
const LABEL_CHARS = 25;
const FALLBACK_W = 800;
const FALLBACK_H = 560;

interface Placed {
  node: GraphNode;
  x: number;
  y: number;
}

interface View {
  x: number;
  y: number;
  k: number;
}

function clampZoom(k: number): number {
  return Math.min(MAX_ZOOM, Math.max(MIN_ZOOM, k));
}

function layoutOf(graph: Graph): { placed: Placed[]; width: number; height: number } {
  const g = new dagre.graphlib.Graph();
  g.setGraph({ rankdir: 'LR', nodesep: 20, ranksep: 44, marginx: 24, marginy: 24 });
  g.setDefaultEdgeLabel(() => ({}));
  for (const node of graph.nodes) g.setNode(node.id, { width: NODE_W, height: NODE_H });
  for (const [from, to] of graph.edges) g.setEdge(from, to);
  dagre.layout(g);
  const placed = graph.nodes.map((node) => {
    const { x, y } = g.node(node.id);
    return { node, x, y };
  });
  const meta = g.graph();
  return { placed, width: meta.width ?? 0, height: meta.height ?? 0 };
}

export function sharedByShown(graph: Graph): Set<string> {
  const inputs = new Map<string, string[]>();
  for (const [from, to] of graph.edges) {
    if (!inputs.has(to)) inputs.set(to, []);
    inputs.get(to)!.push(from);
  }
  const reached = new Map<string, number>();
  for (const output of graph.nodes.filter((n) => n.output_of !== null)) {
    const seen = new Set<string>();
    const stack = [output.id];
    while (stack.length > 0) {
      const id = stack.pop() as string;
      if (seen.has(id)) continue;
      seen.add(id);
      stack.push(...(inputs.get(id) ?? []));
    }
    for (const id of seen) reached.set(id, (reached.get(id) ?? 0) + 1);
  }
  return new Set([...reached].filter(([, count]) => count >= 2).map(([id]) => id));
}

function shortLabel(label: string): string {
  return label.length > LABEL_CHARS ? `${label.slice(0, LABEL_CHARS - 1)}…` : label;
}

export function DagCanvas({
  graph,
  selectedId,
  onSelect,
  highlightShared,
}: {
  graph: Graph;
  selectedId: string | null;
  onSelect: (id: string | null) => void;
  highlightShared: boolean;
}) {
  const svgRef = useRef<SVGSVGElement | null>(null);
  const [view, setView] = useState<View>({ x: 0, y: 0, k: 1 });
  const drag = useRef<{ startX: number; startY: number; viewX: number; viewY: number; moved: boolean } | null>(null);
  const suppressClick = useRef(false);

  const shapeKey = useMemo(
    () =>
      JSON.stringify([
        graph.nodes.map((n) => n.id).sort(),
        graph.edges.map((e) => e.join('>')).sort(),
      ]),
    [graph]
  );
  const layout = useMemo(() => layoutOf(graph), [shapeKey]); // eslint-disable-line react-hooks/exhaustive-deps
  const positions = useMemo(() => new Map(layout.placed.map((p) => [p.node.id, p])), [layout]);
  const shared = useMemo(() => (highlightShared ? sharedByShown(graph) : new Set<string>()), [graph, highlightShared]);

  const fit = useCallback(() => {
    const svg = svgRef.current;
    const width = svg?.clientWidth || FALLBACK_W;
    const height = svg?.clientHeight || FALLBACK_H;
    const k = clampZoom(Math.min(width / (layout.width || 1), height / (layout.height || 1), 1));
    setView({ k, x: (width - layout.width * k) / 2, y: (height - layout.height * k) / 2 });
  }, [layout]);

  useEffect(() => {
    fit();
  }, [fit]);

  useEffect(() => {
    const svg = svgRef.current;
    if (!svg) return undefined;
    const onWheel = (event: WheelEvent) => {
      event.preventDefault();
      const rect = svg.getBoundingClientRect();
      const px = event.clientX - rect.left;
      const py = event.clientY - rect.top;
      setView((v) => {
        const k = clampZoom(v.k * Math.exp(-event.deltaY * 0.0015));
        return { k, x: px - (px - v.x) * (k / v.k), y: py - (py - v.y) * (k / v.k) };
      });
    };
    svg.addEventListener('wheel', onWheel, { passive: false });
    return () => svg.removeEventListener('wheel', onWheel);
  }, []);

  const zoomBy = (factor: number) => {
    const svg = svgRef.current;
    const cx = (svg?.clientWidth || FALLBACK_W) / 2;
    const cy = (svg?.clientHeight || FALLBACK_H) / 2;
    setView((v) => {
      const k = clampZoom(v.k * factor);
      return { k, x: cx - (cx - v.x) * (k / v.k), y: cy - (cy - v.y) * (k / v.k) };
    });
  };

  const onMouseDown = (event: React.MouseEvent) => {
    suppressClick.current = false;
    drag.current = { startX: event.clientX, startY: event.clientY, viewX: view.x, viewY: view.y, moved: false };
  };

  const onMouseMove = (event: React.MouseEvent) => {
    const d = drag.current;
    if (!d) return;
    const dx = event.clientX - d.startX;
    const dy = event.clientY - d.startY;
    if (!d.moved && Math.hypot(dx, dy) < DRAG_PX) return;
    d.moved = true;
    setView((v) => ({ ...v, x: d.viewX + dx, y: d.viewY + dy }));
  };

  const endDrag = () => {
    if (drag.current?.moved) suppressClick.current = true;
    drag.current = null;
  };

  const wasDrag = () => {
    const was = suppressClick.current;
    suppressClick.current = false;
    return was;
  };

  return (
    <div className="relative h-full w-full overflow-hidden">
      <svg
        ref={svgRef}
        role="group"
        aria-label="DAG graph"
        className="h-full w-full cursor-grab select-none active:cursor-grabbing"
        onMouseDown={onMouseDown}
        onMouseMove={onMouseMove}
        onMouseUp={endDrag}
        onMouseLeave={endDrag}
        onClick={() => {
          if (!wasDrag()) onSelect(null);
        }}
      >
        <defs>
          <pattern
            id="dag-dots"
            width={22 * view.k}
            height={22 * view.k}
            x={view.x}
            y={view.y}
            patternUnits="userSpaceOnUse"
          >
            <circle cx={1} cy={1} r={1} fill="hsl(var(--border))" />
          </pattern>
          <marker id="dag-arrow" viewBox="0 0 8 8" refX="7" refY="4" markerWidth="7" markerHeight="7" orient="auto">
            <path d="M0 0 L8 4 L0 8 z" fill="hsl(var(--muted-foreground))" />
          </marker>
          <marker id="dag-arrow-active" viewBox="0 0 8 8" refX="7" refY="4" markerWidth="7" markerHeight="7" orient="auto">
            <path d="M0 0 L8 4 L0 8 z" fill="hsl(var(--primary))" />
          </marker>
        </defs>
        <rect width="100%" height="100%" fill="url(#dag-dots)" />
        <g data-testid="dag-viewport" transform={`translate(${view.x} ${view.y}) scale(${view.k})`}>
          {graph.edges.map(([from, to]) => {
            const a = positions.get(from);
            const b = positions.get(to);
            if (!a || !b) return null;
            const x1 = a.x + NODE_W / 2;
            const x2 = b.x - NODE_W / 2;
            const bend = Math.max(32, (x2 - x1) / 2);
            const active = selectedId === from || selectedId === to;
            return (
              <path
                key={`${from}>${to}`}
                data-edge={`${from}>${to}`}
                data-active={active}
                d={`M${x1} ${a.y} C${x1 + bend} ${a.y} ${x2 - bend} ${b.y} ${x2} ${b.y}`}
                fill="none"
                stroke={active ? 'hsl(var(--primary))' : 'hsl(var(--muted-foreground) / 0.45)'}
                strokeWidth={active ? 2 : 1.25}
                markerEnd={active ? 'url(#dag-arrow-active)' : 'url(#dag-arrow)'}
              />
            );
          })}
          {layout.placed.map(({ node: shape, x, y }) => {
            const node = graph.nodes.find((n) => n.id === shape.id) ?? shape;
            const selected = selectedId === node.id;
            const isShared = shared.has(node.id);
            const select = () => onSelect(node.id);
            return (
              <g
                key={node.id}
                data-node-id={node.id}
                data-state={node.state}
                data-selected={selected}
                data-shared-by-shown={isShared}
                role="button"
                tabIndex={0}
                aria-pressed={selected}
                aria-label={`${node.label}, ${stateLabel(node.state, node.kind)}`}
                className="cursor-pointer"
                transform={`translate(${x - NODE_W / 2} ${y - NODE_H / 2})`}
                onClick={(event) => {
                  event.stopPropagation();
                  if (!wasDrag()) select();
                }}
                onKeyDown={(event) => {
                  if (event.key === 'Enter' || event.key === ' ') {
                    event.preventDefault();
                    select();
                  }
                }}
              >
                <title>{node.label}</title>
                <rect
                  width={NODE_W}
                  height={NODE_H}
                  rx={4}
                  fill={node.kind === 'field' ? 'hsl(var(--muted))' : 'hsl(var(--card))'}
                  stroke={
                    selected
                      ? 'hsl(var(--primary))'
                      : node.kind === 'output'
                        ? 'hsl(var(--foreground))'
                        : isShared
                          ? 'hsl(var(--muted-foreground))'
                          : 'hsl(var(--border))'
                  }
                  strokeWidth={selected ? 2 : isShared ? 1.5 : 1}
                  strokeDasharray={isShared ? '5 3' : undefined}
                />
                <path
                  d={`M4 0 H${STRIPE_W} V${NODE_H} H4 A4 4 0 0 1 0 ${NODE_H - 4} V4 A4 4 0 0 1 4 0 z`}
                  fill={STATE_COLOR[node.state]}
                />
                <text x={16} y={25} fontSize={12} fontWeight={600} fill="hsl(var(--foreground))">
                  {shortLabel(node.label)}
                </text>
                <text x={16} y={45} fontSize={11} fill="hsl(var(--muted-foreground))">
                  {stateLabel(node.state, node.kind)}
                </text>
                {node.shared_count > 1 && (
                  <text x={NODE_W - 10} y={45} fontSize={11} fontWeight={600} textAnchor="end" fill="hsl(var(--muted-foreground))">
                    ×{node.shared_count}
                  </text>
                )}
              </g>
            );
          })}
        </g>
      </svg>
      <div className="absolute bottom-3 right-3 flex items-center gap-1 rounded border bg-card p-1">
        <Button variant="ghost" size="sm" aria-label="Zoom out" className="h-7 w-7 px-0" onClick={() => zoomBy(1 / ZOOM_STEP)}>
          −
        </Button>
        <span data-testid="dag-zoom" className="w-11 text-center text-xs tabular-nums text-muted-foreground">
          {Math.round(view.k * 100)}%
        </span>
        <Button variant="ghost" size="sm" aria-label="Zoom in" className="h-7 w-7 px-0" onClick={() => zoomBy(ZOOM_STEP)}>
          +
        </Button>
        <Button variant="ghost" size="sm" className="h-7 px-2" onClick={fit}>
          Fit
        </Button>
      </div>
    </div>
  );
}
