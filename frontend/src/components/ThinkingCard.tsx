import { useState } from "react";
import { BookmarkCheck, BookmarkPlus, Compass, Leaf } from "lucide-react";
import { apiMemories } from "../api/client";
import type { DecisionCard, ReflectionCard } from "../types";

interface Props {
  card: ReflectionCard | DecisionCard;
  onSavedToMemory?: () => void;
}

export function ThinkingCard({ card, onSavedToMemory }: Props) {
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState(false);
  const [saveError, setSaveError] = useState("");

  const handleSaveToMemory = async () => {
    if (saving || saved) return;
    setSaving(true);
    setSaveError("");
    try {
      const content =
        card.type === "reflection_card"
          ? card.memory_summary || `情绪梳理：${card.facts}；新视角：${card.gentle_reframe}`
          : card.memory_summary || `抉择思考：${card.dilemma}；本周最小实验：${card.min_experiment}`;
      await apiMemories.create({
        content: content.slice(0, 500),
        memory_type: card.type === "reflection_card" ? "milestone" : "event",
        emotion_tag: card.type === "reflection_card" ? "释怀" : "清晰",
        importance: 0.85,
      });
      setSaved(true);
      onSavedToMemory?.();
    } catch {
      setSaveError("收藏失败，请稍后重试");
    } finally {
      setSaving(false);
    }
  };

  if (card.type === "reflection_card") {
    return (
      <div className="mt-3.5 rounded-2xl border border-[#DCE6DF] bg-[#F4F8F5] px-4 py-3.5 text-xs text-[#36312B] shadow-2xs">
        <div className="mb-2.5 flex items-center justify-between gap-2">
          <div className="flex items-center gap-1.5 font-semibold text-[#355343]">
            <Leaf className="h-3.5 w-3.5 text-[#5B7A69]" />
            <span>{card.title || "情绪梳理小卡"}</span>
          </div>
          <span className="rounded-full bg-[#E4EFE8] px-2 py-0.5 text-[10px] font-medium text-[#466755]">
            情绪手账
          </span>
        </div>

        <dl className="space-y-2 leading-relaxed">
          <div className="rounded-xl bg-white/80 px-3 py-2">
            <dt className="text-[11px] font-medium text-[#6C7F74]">客观发生了什么</dt>
            <dd className="mt-0.5 text-[#2F2A25]">{card.facts}</dd>
          </div>
          <div className="rounded-xl bg-white/80 px-3 py-2">
            <dt className="text-[11px] font-medium text-[#9A6852]">脑中放大的担忧</dt>
            <dd className="mt-0.5 text-[#2F2A25]">{card.amplified_worry}</dd>
          </div>
          <div className="rounded-xl bg-white/80 px-3 py-2">
            <dt className="text-[11px] font-medium text-[#6C7F74]">你真正在乎的</dt>
            <dd className="mt-0.5 text-[#2F2A25]">{card.underlying_need}</dd>
          </div>
          <div className="rounded-xl border border-[#D8E6DD] bg-[#EEF5F0] px-3 py-2">
            <dt className="text-[11px] font-medium text-[#355343]">一个温柔的新视角</dt>
            <dd className="mt-0.5 font-medium text-[#2A3F33]">{card.gentle_reframe}</dd>
          </div>
        </dl>

        <div className="mt-3 flex items-center justify-between gap-2">
          <span className="text-[11px] text-[#7A8C82]">
            {saveError || "这份梳理已为你保留在聊天记录中"}
          </span>
          <button
            type="button"
            disabled={saving || saved}
            onClick={() => void handleSaveToMemory()}
            className={`inline-flex items-center gap-1 rounded-full px-3 py-1 text-[11px] font-medium transition ${
              saved
                ? "bg-[#E2EFE7] text-[#355343]"
                : "bg-[#5B7A69] text-white hover:bg-[#4B6858] disabled:opacity-50"
            }`}
          >
            {saved ? (
              <>
                <BookmarkCheck className="h-3 w-3" />
                <span>已收进记忆本</span>
              </>
            ) : (
              <>
                <BookmarkPlus className="h-3 w-3" />
                <span>{saving ? "收藏中…" : "收进记忆本"}</span>
              </>
            )}
          </button>
        </div>
      </div>
    );
  }

  return (
    <div className="mt-3.5 rounded-2xl border border-[#EEDCD1] bg-[#FDF7F2] px-4 py-3.5 text-xs text-[#36312B] shadow-2xs">
      <div className="mb-2.5 flex items-center justify-between gap-2">
        <div className="flex items-center gap-1.5 font-semibold text-[#8E482A]">
          <Compass className="h-3.5 w-3.5 text-[#D88563]" />
          <span>{card.title || "抉择思考小卡"}</span>
        </div>
        <span className="rounded-full bg-[#F8E7DD] px-2 py-0.5 text-[10px] font-medium text-[#9D5231]">
          抉择手账
        </span>
      </div>

      <div className="space-y-2.5 leading-relaxed">
        <div className="rounded-xl bg-white/85 px-3 py-2">
          <div className="text-[11px] font-medium text-[#8B7568]">面临的选择</div>
          <div className="mt-0.5 font-medium text-[#2F2A25]">{card.dilemma}</div>
          {card.core_values && card.core_values.length > 0 && (
            <div className="mt-2 flex flex-wrap gap-1.5">
              {card.core_values.map((val) => (
                <span
                  key={val}
                  className="rounded-full bg-[#FAECE3] px-2 py-0.5 text-[10px] font-medium text-[#9B502F]"
                >
                  看重：{val}
                </span>
              ))}
            </div>
          )}
        </div>

        <div className="grid gap-2 sm:grid-cols-2">
          {card.options.map((opt) => (
            <div
              key={opt.name}
              className="rounded-xl border border-[#EFE2D8] bg-white/85 px-3 py-2"
            >
              <div className="font-semibold text-[#3C332B]">{opt.name}</div>
              <p className="mt-1 text-[11px] text-[#4A6756]">优势：{opt.pros}</p>
              <p className="mt-0.5 text-[11px] text-[#9A5A3E]">顾虑：{opt.concern}</p>
            </div>
          ))}
        </div>

        <div className="rounded-xl border border-[#EED6C7] bg-[#FBF0E8] px-3 py-2">
          <div className="text-[11px] font-medium text-[#8E482A]">本周低成本最小实验</div>
          <div className="mt-0.5 font-medium text-[#4A2B1D]">{card.min_experiment}</div>
        </div>
      </div>

      <div className="mt-3 flex items-center justify-between gap-2">
        <span className="text-[11px] text-[#9B8376]">
          {saveError || "先迈出最小一步，不必立刻下终身定论"}
        </span>
        <button
          type="button"
          disabled={saving || saved}
          onClick={() => void handleSaveToMemory()}
          className={`inline-flex items-center gap-1 rounded-full px-3 py-1 text-[11px] font-medium transition ${
            saved
              ? "bg-[#F5E4D9] text-[#8E482A]"
              : "bg-[#D88563] text-white hover:bg-[#C47452] disabled:opacity-50"
          }`}
        >
          {saved ? (
            <>
              <BookmarkCheck className="h-3 w-3" />
              <span>已收进记忆本</span>
            </>
          ) : (
            <>
              <BookmarkPlus className="h-3 w-3" />
              <span>{saving ? "收藏中…" : "收进记忆本"}</span>
            </>
          )}
        </button>
      </div>
    </div>
  );
}
