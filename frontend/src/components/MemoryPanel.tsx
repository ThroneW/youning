import { FormEvent, useCallback, useEffect, useState } from "react";
import { BookHeart, Network, Pencil, Plus, RefreshCw, Search, SlidersHorizontal, Trash2, X } from "lucide-react";
import { apiMemories } from "../api/client";
import type { MemoryGraphData, MemoryType, UserMemory, UserProfile } from "../types";
import { MemoryGraphView } from "./MemoryGraphView";

interface Props {
  profile: UserProfile;
  memories: UserMemory[];
  onRefreshMemories: (q?: string) => Promise<void>;
  onOpenProfileModal: () => void;
  onCloseMobile?: () => void;
}

const MEMORY_TYPE_LABEL: Record<MemoryType, string> = {
  event: "经历",
  fact: "关于我",
  preference: "偏好",
  relationship: "重要的人",
  milestone: "成长瞬间",
};

export function MemoryPanel({
  profile,
  memories,
  onRefreshMemories,
  onOpenProfileModal,
  onCloseMobile,
}: Props) {
  const [search, setSearch] = useState("");
  const [adding, setAdding] = useState(false);
  const [newContent, setNewContent] = useState("");
  const [newType, setNewType] = useState<MemoryType>("fact");
  const [newEmotion, setNewEmotion] = useState("");
  const [editingId, setEditingId] = useState<string | null>(null);
  const [editText, setEditText] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [refreshing, setRefreshing] = useState(false);
  const [activeTab, setActiveTab] = useState<"notes" | "graph">("notes");
  const [graphData, setGraphData] = useState<MemoryGraphData | null>(null);
  const [graphLoading, setGraphLoading] = useState(false);

  const loadGraph = useCallback(async () => {
    setGraphLoading(true);
    try {
      const { graph } = await apiMemories.graph();
      setGraphData(graph);
    } catch {
      setGraphData({ enabled: false, nodes: [], edges: [] });
    } finally {
      setGraphLoading(false);
    }
  }, []);

  useEffect(() => {
    if (activeTab === "graph") {
      void loadGraph();
    }
  }, [activeTab, memories.length, loadGraph]);

  const handleManualRefresh = async () => {
    if (refreshing) return;
    setRefreshing(true);
    try {
      await onRefreshMemories(search);
      if (activeTab === "graph") {
        await loadGraph();
      }
    } finally {
      setRefreshing(false);
    }
  };

  const handleAdd = async (e: FormEvent) => {
    e.preventDefault();
    if (!newContent.trim()) return;
    setSubmitting(true);
    try {
      await apiMemories.create({
        content: newContent.trim(),
        memory_type: newType,
        emotion_tag: newEmotion.trim(),
        importance: 0.8,
      });
      setNewContent("");
      setNewEmotion("");
      setAdding(false);
      await onRefreshMemories(search);
    } finally {
      setSubmitting(false);
    }
  };

  const handleSaveEdit = async (id: string) => {
    if (!editText.trim()) return;
    setSubmitting(true);
    try {
      await apiMemories.update(id, { content: editText.trim() });
      setEditingId(null);
      await onRefreshMemories(search);
    } finally {
      setSubmitting(false);
    }
  };

  const handleDelete = async (id: string) => {
    await apiMemories.remove(id);
    await onRefreshMemories(search);
  };

  return (
    <aside className="flex h-full w-full flex-col border-l border-[#EAE1D4] bg-[#F7F2EA]">
      <div className="flex items-center justify-between border-b border-[#EAE1D4] px-4 py-3.5">
        <div className="flex items-center gap-2">
          <BookHeart className="h-4 w-4 text-[#5B7A69]" />
          <h2 className="text-sm font-semibold text-[#2F2A25]">她眼中的我</h2>
        </div>
        {onCloseMobile && (
          <button
            type="button"
            onClick={onCloseMobile}
            className="rounded-lg p-1 text-[#7A7066] hover:bg-[#ECE4D8] lg:hidden"
          >
            <X className="h-4 w-4" />
          </button>
        )}
      </div>

      <div className="flex-1 space-y-4 overflow-y-auto p-4">
        {/* Profile summary card */}
        <div className="rounded-2xl border border-[#E6DDD0] bg-[#FFFDF9] p-3.5 shadow-2xs">
          <div className="flex items-start justify-between gap-2">
            <div>
              <div className="text-sm font-semibold text-[#2F2A25]">
                {profile.preferred_name || "朋友"}
              </div>
              <div className="mt-0.5 text-xs text-[#7D7267]">
                {profile.life_stage} ·{" "}
                {profile.relation_style === "junior_sister" ? "学妹陪伴感" : "学姐陪伴感"}
              </div>
            </div>
            <button
              type="button"
              onClick={onOpenProfileModal}
              className="inline-flex items-center gap-1 rounded-full bg-[#F3ECE1] px-2.5 py-1 text-[11px] font-medium text-[#5C5349] transition hover:bg-[#E8DEC9]"
            >
              <SlidersHorizontal className="h-3 w-3" />
              <span>调整</span>
            </button>
          </div>

          {profile.core_topics && profile.core_topics.length > 0 && (
            <div className="mt-2.5 flex flex-wrap gap-1.5">
              {profile.core_topics.map((topic) => (
                <span
                  key={topic}
                  className="rounded-full bg-[#EEF4F0] px-2.5 py-0.5 text-[11px] text-[#3F5E4D]"
                >
                  #{topic}
                </span>
              ))}
            </div>
          )}

          {profile.goals && profile.goals.length > 0 && (
            <div className="mt-2 flex flex-wrap gap-1.5">
              {profile.goals.map((goal) => (
                <span
                  key={goal}
                  className="rounded-full bg-[#FDF2EC] px-2.5 py-0.5 text-[11px] text-[#9E5233]"
                >
                  🎯 {goal}
                </span>
              ))}
            </div>
          )}

          {profile.key_people && profile.key_people.length > 0 && (
            <div className="mt-2 text-[11px] text-[#7D7267]">
              重要的人：{profile.key_people.join(" · ")}
            </div>
          )}
        </div>

        {/* Memory notebook / Star-map tab switcher */}
        <div>
          <div className="mb-3 grid grid-cols-2 gap-1 rounded-xl bg-[#ECE3D6] p-1">
            <button
              type="button"
              onClick={() => setActiveTab("notes")}
              className={`rounded-lg py-1 text-xs font-medium transition ${
                activeTab === "notes"
                  ? "bg-[#FFFDF9] text-[#2F2A25] shadow-2xs"
                  : "text-[#7A7066] hover:text-[#4F473F]"
              }`}
            >
              记忆本（{memories.length}）
            </button>
            <button
              type="button"
              onClick={() => setActiveTab("graph")}
              className={`inline-flex items-center justify-center gap-1 rounded-lg py-1 text-xs font-medium transition ${
                activeTab === "graph"
                  ? "bg-[#FFFDF9] text-[#2F2A25] shadow-2xs"
                  : "text-[#7A7066] hover:text-[#4F473F]"
              }`}
            >
              <Network className="h-3 w-3 text-[#5B7A69]" />
              <span>关系星图</span>
            </button>
          </div>

          {activeTab === "graph" ? (
            <MemoryGraphView
              graph={graphData}
              loading={graphLoading}
              onRefresh={loadGraph}
            />
          ) : (
            <>
              <div className="mb-2 flex items-center justify-between">
                <div className="flex items-center gap-1.5">
                  <span className="text-xs font-semibold text-[#5C5349]">
                    过往片段
                  </span>
                  <button
                    type="button"
                    onClick={() => void handleManualRefresh()}
                    title="刷新记忆与档案"
                    className="rounded-full p-1 text-[#8B7F74] transition hover:bg-[#ECE4D8] hover:text-[#4F473F]"
                  >
                    <RefreshCw className={`h-3 w-3 ${refreshing ? "animate-spin" : ""}`} />
                  </button>
                </div>
                <button
                  type="button"
                  onClick={() => setAdding((v) => !v)}
                  className="inline-flex items-center gap-1 rounded-full bg-[#5B7A69] px-2.5 py-1 text-[11px] font-medium text-white transition hover:bg-[#4B6858]"
                >
                  <Plus className="h-3 w-3" />
                  <span>记一条</span>
                </button>
              </div>

          <div className="relative mb-3">
            <Search className="pointer-events-none absolute left-3 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-[#9B9084]" />
            <input
              type="text"
              value={search}
              onChange={(e) => {
                const v = e.target.value;
                setSearch(v);
                void onRefreshMemories(v);
              }}
              placeholder="搜索她记住的事…"
              className="w-full rounded-xl border border-[#E4DACD] bg-[#FFFDF9] py-1.5 pl-8 pr-3 text-xs outline-none focus:border-[#5B7A69]"
            />
          </div>

          {adding && (
            <form
              onSubmit={handleAdd}
              className="mb-3 space-y-2 rounded-2xl border border-[#DFD5C7] bg-[#FFFDF9] p-3"
            >
              <textarea
                rows={2}
                value={newContent}
                onChange={(e) => setNewContent(e.target.value)}
                placeholder="例如：我这学期在准备考研，最怕晚上一个人焦虑…"
                className="w-full resize-none rounded-xl border border-[#E5DCD0] bg-[#FAF7F2] p-2 text-xs outline-none focus:border-[#5B7A69] focus:bg-white"
              />
              <div className="flex items-center gap-2">
                <select
                  value={newType}
                  onChange={(e) => setNewType(e.target.value as MemoryType)}
                  className="rounded-lg border border-[#E4DACD] bg-white px-2 py-1 text-[11px] text-[#4E463E] outline-none"
                >
                  {Object.entries(MEMORY_TYPE_LABEL).map(([k, label]) => (
                    <option key={k} value={k}>
                      {label}
                    </option>
                  ))}
                </select>
                <input
                  type="text"
                  value={newEmotion}
                  onChange={(e) => setNewEmotion(e.target.value)}
                  placeholder="情绪标签（可选）"
                  className="min-w-0 flex-1 rounded-lg border border-[#E4DACD] bg-white px-2 py-1 text-[11px] outline-none"
                />
              </div>
              <div className="flex justify-end gap-1.5">
                <button
                  type="button"
                  onClick={() => setAdding(false)}
                  className="rounded-lg px-2.5 py-1 text-[11px] text-[#7D7267] hover:bg-[#F3ECE1]"
                >
                  取消
                </button>
                <button
                  type="submit"
                  disabled={submitting}
                  className="rounded-lg bg-[#5B7A69] px-3 py-1 text-[11px] font-medium text-white disabled:opacity-50"
                >
                  保存
                </button>
              </div>
            </form>
          )}

          {memories.length === 0 ? (
            <div className="rounded-2xl border border-dashed border-[#DFD5C7] bg-[#FFFDF9]/70 p-4 text-center text-xs leading-relaxed text-[#8C8176]">
              记忆本还是空的。聊过值得记住的经历、偏好或成长瞬间后，柚宁会悄悄帮你沉淀在这里，你也可以随时手动记一条。
            </div>
          ) : (
            <div className="space-y-2">
              {memories.map((mem) => (
                <div
                  key={mem.id}
                  className="group rounded-2xl border border-[#E8DFD2] bg-[#FFFDF9] p-3 text-xs shadow-2xs"
                >
                  <div className="mb-1.5 flex items-center justify-between gap-2">
                    <div className="flex items-center gap-1.5">
                      <span className="rounded-full bg-[#EFE7DB] px-2 py-0.5 text-[10px] font-medium text-[#6B6055]">
                        {MEMORY_TYPE_LABEL[mem.memory_type] || mem.memory_type}
                      </span>
                      {mem.emotion_tag && (
                        <span className="rounded-full bg-[#FAEAE2] px-2 py-0.5 text-[10px] text-[#A85634]">
                          {mem.emotion_tag}
                        </span>
                      )}
                    </div>
                    <div className="flex items-center gap-1 opacity-0 transition group-hover:opacity-100">
                      <button
                        type="button"
                        onClick={() => {
                          setEditingId(mem.id);
                          setEditText(mem.content);
                        }}
                        title="修改记忆"
                        className="rounded p-1 text-[#7D7267] hover:bg-[#F3ECE1]"
                      >
                        <Pencil className="h-3 w-3" />
                      </button>
                      <button
                        type="button"
                        onClick={() => void handleDelete(mem.id)}
                        title="遗忘这条记忆"
                        className="rounded p-1 text-[#A85634] hover:bg-[#FCEAE2]"
                      >
                        <Trash2 className="h-3 w-3" />
                      </button>
                    </div>
                  </div>

                  {editingId === mem.id ? (
                    <div className="space-y-2">
                      <textarea
                        rows={2}
                        value={editText}
                        onChange={(e) => setEditText(e.target.value)}
                        className="w-full rounded-xl border border-[#D8CEBF] bg-[#FAF7F2] p-2 text-xs outline-none"
                      />
                      <div className="flex justify-end gap-1.5">
                        <button
                          type="button"
                          onClick={() => setEditingId(null)}
                          className="rounded-lg px-2 py-1 text-[11px] text-[#7D7267]"
                        >
                          取消
                        </button>
                        <button
                          type="button"
                          disabled={submitting}
                          onClick={() => void handleSaveEdit(mem.id)}
                          className="rounded-lg bg-[#5B7A69] px-2.5 py-1 text-[11px] text-white"
                        >
                          保存
                        </button>
                      </div>
                    </div>
                  ) : (
                    <p className="leading-relaxed text-[#3E3730]">{mem.content}</p>
                  )}
                </div>
              ))}
            </div>
          )}
            </>
          )}
        </div>
      </div>

      <div className="border-t border-[#EAE1D4] px-4 py-2.5 text-[11px] leading-relaxed text-[#8F8478]">
        你对所有记忆拥有 100% 控制权，删除后会立刻彻底遗忘。
      </div>
    </aside>
  );
}
