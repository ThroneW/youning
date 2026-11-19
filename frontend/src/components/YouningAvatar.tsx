import type { MoodTag } from "../types";

interface Props {
  mood?: MoodTag | null;
  size?: "sm" | "md" | "lg";
  streaming?: boolean;
}

const MOOD_META: Record<
  MoodTag,
  { label: string; gradient: string; ring: string; dot: string }
> = {
  warm: {
    label: "温暖陪伴中",
    gradient: "from-[#E8C5A8] via-[#DFA88C] to-[#7CA08C]",
    ring: "ring-[#D88563]/30",
    dot: "bg-[#D88563]",
  },
  lively: {
    label: "轻快聊天中",
    gradient: "from-[#F2D194] via-[#E89B74] to-[#E2836B]",
    ring: "ring-[#E89B74]/40",
    dot: "bg-[#E2836B]",
  },
  thoughtful: {
    label: "陪你理清思路",
    gradient: "from-[#A9C2B5] via-[#6F9280] to-[#5B7A69]",
    ring: "ring-[#5B7A69]/35",
    dot: "bg-[#5B7A69]",
  },
  gentle_concern: {
    label: "轻声关切中",
    gradient: "from-[#EBD4B7] via-[#D8B08C] to-[#B78B6E]",
    ring: "ring-[#C78F59]/40",
    dot: "bg-[#C78F59]",
  },
  listening: {
    label: "安静倾听中",
    gradient: "from-[#BFD4C7] via-[#89AC98] to-[#5B7A69]",
    ring: "ring-[#6F9280]/35",
    dot: "bg-[#6F9280]",
  },
};

export function getMoodLabel(mood?: MoodTag | null): string {
  return MOOD_META[mood || "warm"]?.label || "温暖陪伴中";
}

export function YouningAvatar({ mood = "warm", size = "md", streaming = false }: Props) {
  const style = MOOD_META[mood || "warm"] || MOOD_META.warm;
  const dims =
    size === "sm"
      ? "h-8 w-8 text-xs"
      : size === "lg"
        ? "h-12 w-12 text-base"
        : "h-10 w-10 text-sm";

  return (
    <div className="relative inline-flex shrink-0 items-center justify-center">
      {/* Slot reserved for future multi-expression character sprite / Live2D */}
      <div
        className={`${dims} relative flex items-center justify-center rounded-full bg-gradient-to-br ${style.gradient} font-serif font-semibold text-white shadow-sm ring-4 ${style.ring} transition-all duration-500`}
      >
        <span>宁</span>
        {streaming && (
          <span className="animate-breathe absolute inset-0 rounded-full border-2 border-white/70" />
        )}
      </div>
      <span
        className={`absolute -bottom-0.5 -right-0.5 h-2.5 w-2.5 rounded-full border-2 border-[#FAF7F2] ${style.dot}`}
      />
    </div>
  );
}
