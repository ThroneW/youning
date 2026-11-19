import { Sparkles } from "lucide-react";
import type { ChoicePillsCard as ChoicePillsCardType } from "../types";

interface Props {
  card: ChoicePillsCardType;
  disabled?: boolean;
  onSelect: (label: string) => void;
}

export function ChoicePillsCard({ card, disabled = false, onSelect }: Props) {
  return (
    <div className="mt-3 rounded-2xl border border-[#E7DDD0] bg-[#FAF6EF]/90 px-4 py-3">
      {card.prompt && (
        <div className="mb-2.5 flex items-center gap-1.5 text-xs font-medium text-[#6F655B]">
          <Sparkles className="h-3.5 w-3.5 text-[#D88563]" />
          <span>{card.prompt}</span>
        </div>
      )}
      <div className="flex flex-wrap gap-2">
        {card.options.map((opt) => (
          <button
            key={opt.id}
            type="button"
            disabled={disabled}
            onClick={() => onSelect(opt.label)}
            className="rounded-full border border-[#DFD3C3] bg-white px-3.5 py-1.5 text-xs font-medium text-[#3C352E] shadow-xs transition hover:border-[#5B7A69] hover:bg-[#EEF4F0] hover:text-[#2F4E3E] disabled:cursor-not-allowed disabled:opacity-50"
          >
            {opt.label}
          </button>
        ))}
      </div>
      {card.allow_free_text !== false && (
        <p className="mt-2 text-[11px] text-[#9A8F83]">也可以不选，直接打字告诉我你此刻的想法</p>
      )}
    </div>
  );
}
