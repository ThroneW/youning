import { useMemo, useState } from "react";
import { Network, RefreshCw } from "lucide-react";
import type { GraphEntityType, MemoryGraphData, MemoryGraphNode } from "../types";

interface Props {
  graph: MemoryGraphData | null;
  loading: boolean;
  onRefresh: () => Promise<void>;
}

const ENTITY_META: Record<GraphEntityType, { label: string; color: string; bg: string }> = {
  User: { label: "我", color: "#4E6D5C", bg: "#E7F0EB" },
  Person: { label: "人物", color: "#587691", bg: "#EBF1F6" },
  Goal: { label: "目标", color: "#BD8033", bg: "#F9EFE0" },
  Situation: { label: "情境", color: "#B26B6B", bg: "#F8EAEA" },
  Emotion: { label: "情绪", color: "#D47A55", bg: "#FBECE5" },
  Coping: { label: "应对", color: "#468966", bg: "#E7F4ED" },
};

interface PositionedNode extends MemoryGraphNode {
  x: number;
  y: number;
  r: number;
}

function layoutStarMap(nodes: MemoryGraphNode[]): PositionedNode[] {
  if (nodes.length === 0) return [];
  const cx = 160;
  const cy = 135;

  const userIdx = nodes.findIndex((n) => n.entity_type === "User");
  const centerNode = userIdx >= 0 ? nodes[userIdx] : nodes[0];
  const rest = nodes.filter((n) => n.id !== centerNode.id);

  const positioned: PositionedNode[] = [
    {
      ...centerNode,
      x: cx,
      y: cy,
      r: centerNode.entity_type === "User" ? 18 : 15,
    },
  ];

  const innerCount = Math.min(rest.length, 7);
  const innerNodes = rest.slice(0, innerCount);
  const outerNodes = rest.slice(innerCount);

  innerNodes.forEach((node, idx) => {
    const angle = (Math.PI * 2 * idx) / Math.max(1, innerCount) - Math.PI / 2;
    const radius = outerNodes.length > 0 ? 64 : 84;
    positioned.push({
      ...node,
      x: cx + Math.cos(angle) * radius,
      y: cy + Math.sin(angle) * radius,
      r: Math.min(15, 10 + Math.min(node.degree, 4)),
    });
  });

  outerNodes.forEach((node, idx) => {
    const angle =
      (Math.PI * 2 * idx) / Math.max(1, outerNodes.length) - Math.PI / 2 + Math.PI / 7;
    const radius = 112;
    positioned.push({
      ...node,
      x: cx + Math.cos(angle) * radius,
      y: cy + Math.sin(angle) * radius,
      r: Math.min(13, 9 + Math.min(node.degree, 3)),
    });
  });

  return positioned;
}

export function MemoryGraphView({ graph, loading, onRefresh }: Props) {
  const [selectedId, setSelectedId] = useState<string | null>(null);

  const positioned = useMemo(() => layoutStarMap(graph?.nodes || []), [graph]);
  const nodeMap = useMemo(() => {
    const map = new Map<string, PositionedNode>();
    positioned.forEach((n) => map.set(n.id, n));
    return map;
  }, [positioned]);

  const activeNode = selectedId ? nodeMap.get(selectedId) || null : null;

  const connectedEdges = useMemo(() => {
    if (!graph) return [];
    if (!activeNode) return graph.edges.slice(0, 8);
    return graph.edges.filter(
      (e) => e.source === activeNode.id || e.target === activeNode.id
    );
  }, [graph, activeNode]);

  const highlightedIds = useMemo(() => {
    if (!activeNode) return null;
    const set = new Set<string>([activeNode.id]);
    connectedEdges.forEach((e) => {
      set.add(e.source);
      set.add(e.target);
    });
    return set;
  }, [activeNode, connectedEdges]);

  if (!graph || !graph.enabled) {
    return (
      <div className="rounded-2xl border border-dashed border-[#DFD5C7] bg-[#FFFDF9]/80 p-4 text-center text-xs leading-relaxed text-[#8C8176]">
        <Network className="mx-auto mb-2 h-5 w-5 text-[#A79C8F]" />
        <p>关系星图（Neo4j）当前未开启或正在启动中。</p>
        <p className="mt-1 text-[11px] text-[#A2978B]">
          开启 `NEO4J_ENABLED=true` 并启动本地容器后，即可在这里看到你的成长星图。
        </p>
      </div>
    );
  }

  return (
    <div className="space-y-3">
      <div className="flex items-center justify-between">
        <span className="text-[11px] text-[#7D7267]">
          {graph.nodes.length} 个节点 · {graph.edges.length} 条连接
        </span>
        <button
          type="button"
          onClick={() => void onRefresh()}
          title="刷新关系星图"
          className="inline-flex items-center gap-1 rounded-full bg-[#EFE7DB] px-2.5 py-1 text-[11px] text-[#5C5349] transition hover:bg-[#E5DAC9]"
        >
          <RefreshCw className={`h-3 w-3 ${loading ? "animate-spin" : ""}`} />
          <span>刷新</span>
        </button>
      </div>

      {graph.nodes.length === 0 ? (
        <div className="rounded-2xl border border-dashed border-[#DFD5C7] bg-[#FFFDF9]/80 p-4 text-center text-xs leading-relaxed text-[#8C8176]">
          星图还在等待第一颗星点亮。聊完值得记住的经历或手动记一条后，柚宁会在后台悄悄为你织出人物、情绪与解压方式的连接网。
        </div>
      ) : (
        <>
          {/* Color Legend */}
          <div className="flex flex-wrap gap-1.5">
            {(Object.keys(ENTITY_META) as GraphEntityType[]).map((key) => (
              <span
                key={key}
                className="inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[10px] font-medium"
                style={{ backgroundColor: ENTITY_META[key].bg, color: ENTITY_META[key].color }}
              >
                <span
                  className="inline-block h-1.5 w-1.5 rounded-full"
                  style={{ backgroundColor: ENTITY_META[key].color }}
                />
                {ENTITY_META[key].label}
              </span>
            ))}
          </div>

          {/* Interactive Radial SVG Star Map */}
          <div className="overflow-hidden rounded-2xl border border-[#E6DDD0] bg-[#FFFDF9] p-1.5 shadow-2xs">
            <svg
              viewBox="0 0 320 270"
              className="h-60 w-full select-none"
              onClick={() => setSelectedId(null)}
            >
              {graph.edges.map((edge, idx) => {
                const s = nodeMap.get(edge.source);
                const t = nodeMap.get(edge.target);
                if (!s || !t) return null;
                const isLit =
                  !highlightedIds ||
                  (edge.source === activeNode?.id || edge.target === activeNode?.id);
                const strokeWidth = Math.min(3.8, 1.1 + Math.max(0, edge.weight - 1) * 0.85);
                return (
                  <line
                    key={`${edge.source}-${edge.relation}-${edge.target}-${idx}`}
                    x1={s.x}
                    y1={s.y}
                    x2={t.x}
                    y2={t.y}
                    stroke={isLit ? "#B8A896" : "#EAE2D7"}
                    strokeWidth={isLit ? strokeWidth : 0.9}
                    strokeOpacity={isLit ? 0.85 : 0.35}
                  />
                );
              })}

              {positioned.map((node) => {
                const meta = ENTITY_META[node.entity_type] || ENTITY_META.Goal;
                const isSelected = activeNode?.id === node.id;
                const isDimmed = highlightedIds !== null && !highlightedIds.has(node.id);
                const shortLabel =
                  node.name.length > 6 ? `${node.name.slice(0, 6)}…` : node.name;
                return (
                  <g
                    key={node.id}
                    className="cursor-pointer transition-opacity"
                    style={{ opacity: isDimmed ? 0.28 : 1 }}
                    onClick={(e) => {
                      e.stopPropagation();
                      setSelectedId((prev) => (prev === node.id ? null : node.id));
                    }}
                  >
                    {isSelected && (
                      <circle
                        cx={node.x}
                        cy={node.y}
                        r={node.r + 4}
                        fill="none"
                        stroke={meta.color}
                        strokeWidth={1.6}
                        strokeDasharray="3 2"
                      />
                    )}
                    <circle
                      cx={node.x}
                      cy={node.y}
                      r={node.r}
                      fill={meta.color}
                      stroke="#FFFDF9"
                      strokeWidth={1.8}
                    />
                    <text
                      x={node.x}
                      y={node.y + node.r + 11}
                      textAnchor="middle"
                      fontSize="9.5"
                      fill="#4B433B"
                      fontWeight={isSelected ? "600" : "500"}
                    >
                      {shortLabel}
                    </text>
                  </g>
                );
              })}
            </svg>
          </div>

          {/* Focused or Top Relations List */}
          <div className="space-y-1.5">
            <div className="flex items-center justify-between text-[11px] font-medium text-[#6B6055]">
              <span>
                {activeNode ? `与「${activeNode.name}」相关的脉络` : "高频连接脉络（点击星图节点可筛选）"}
              </span>
              {activeNode && (
                <button
                  type="button"
                  onClick={() => setSelectedId(null)}
                  className="text-[10px] text-[#5B7A69] hover:underline"
                >
                  显示全部
                </button>
              )}
            </div>

            {connectedEdges.map((edge, idx) => {
              const sNode = nodeMap.get(edge.source);
              const tNode = nodeMap.get(edge.target);
              return (
                <div
                  key={`${edge.source}-${edge.relation}-${edge.target}-card-${idx}`}
                  className="rounded-xl border border-[#EAE1D4] bg-[#FFFDF9] px-3 py-2 text-[11px] text-[#453E36]"
                >
                  <div className="flex flex-wrap items-center gap-1 font-medium">
                    <span>{sNode?.name || edge.source}</span>
                    <span className="rounded-full bg-[#F3ECE1] px-1.5 py-0.5 text-[10px] text-[#7D6C5B]">
                      {edge.relation_label}
                    </span>
                    <span>{tNode?.name || edge.target}</span>
                    {edge.weight > 1 && (
                      <span className="ml-auto rounded-full bg-[#EEF4F0] px-1.5 py-0.5 text-[10px] font-semibold text-[#3F5E4D]">
                        ×{edge.weight}
                      </span>
                    )}
                  </div>
                  {edge.evidence && (
                    <p className="mt-1 text-[10px] leading-relaxed text-[#8C8176]">
                      {edge.evidence}
                    </p>
                  )}
                </div>
              );
            })}
          </div>
        </>
      )}
    </div>
  );
}
