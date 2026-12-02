import ReactMarkdown from "react-markdown";
import { RotateCcw, Volume2 } from "lucide-react";
import type { Message } from "../types";
import { ChoicePillsCard } from "./ChoicePillsCard";
import { CrisisHelpCard } from "./CrisisHelpCard";
import { ThinkingCard } from "./ThinkingCard";
import { YouningAvatar } from "./YouningAvatar";

interface Props {
  message: Message;
  isLatestAssistant?: boolean;
  busy?: boolean;
  onSelectChoice: (label: string) => void;
  onRegenerate: (messageId: string) => void;
  onSavedToMemory?: () => void;
}

const MODE_BADGE: Record<string, string> = {
  empathy: "倾听承接",
  unpack: "情绪梳理",
  decide: "抉择引导",
  daily: "日常陪伴",
  crisis_care: "安全关切",
};

export function ChatBubble({
  message,
  isLatestAssistant = false,
  busy = false,
  onSelectChoice,
  onRegenerate,
  onSavedToMemory,
}: Props) {
  if (message.role === "user") {
    return (
      <div className="flex justify-end">
        <div className="max-w-[82%] rounded-3xl rounded-tr-md bg-[#5B7A69] px-4 py-3 text-[15px] leading-relaxed text-[#FFFDF9] shadow-xs sm:max-w-[72%]">
          <p className="whitespace-pre-wrap break-words">{message.content}</p>
        </div>
      </div>
    );
  }

  const isStreaming = message.status === "streaming";
  const isInterrupted = message.status === "interrupted";
  const modeLabel = message.mode ? MODE_BADGE[message.mode] : null;

  return (
    <div className="group flex items-start gap-3">
      <YouningAvatar mood={message.mood_tag} size="sm" streaming={isStreaming} />
      <div className="min-w-0 max-w-[85%] flex-1 sm:max-w-[78%]">
        <div className="mb-1 flex items-center gap-2">
          <span className="text-xs font-semibold text-[#5C5349]">Youning</span>
          {modeLabel && (
            <span className="rounded-full bg-[#EFE7DB] px-2 py-0.5 text-[10px] font-medium text-[#756A5F]">
              {modeLabel}
            </span>
          )}
          {isInterrupted && (
            <span className="rounded-full bg-[#FBE8DF] px-2 py-0.5 text-[10px] font-medium text-[#B35A32]">
              回复中断
            </span>
          )}
        </div>

        <div className="rounded-3xl rounded-tl-md border border-[#EDE5D9] bg-[#FFFDF9] px-4 py-3.5 text-[15px] leading-7 text-[#2F2A25] shadow-xs">
          {message.content ? (
            <div className="youning-prose break-words">
              <ReactMarkdown>{message.content}</ReactMarkdown>
            </div>
          ) : isStreaming ? (
            <div className="flex items-center gap-2 py-1 text-sm text-[#8B7F74]">
              <span className="animate-breathe inline-block h-2 w-2 rounded-full bg-[#D88563]" />
              <span>{message.status_text || "正在认真倾听并组织回复…"}</span>
            </div>
          ) : (
            <p className="text-sm text-[#9A8F83]">刚刚信号有点抖动，没有完整收到这句话。</p>
          )}

          {isStreaming && message.content && message.status_text && (
            <div className="mt-2 flex items-center gap-2 text-xs text-[#8B7F74]">
              <span className="animate-breathe inline-block h-1.5 w-1.5 rounded-full bg-[#5B7A69]" />
              <span>{message.status_text}</span>
            </div>
          )}

          {isStreaming && message.content && !message.status_text && (
            <span className="ml-1 inline-block h-4 w-1.5 animate-pulse rounded-full bg-[#D88563] align-middle" />
          )}

          {message.ui_payload?.type === "crisis_help" && (
            <CrisisHelpCard card={message.ui_payload} />
          )}

          {message.ui_payload?.type === "choice_pills" && (
            <ChoicePillsCard
              card={message.ui_payload}
              disabled={busy}
              onSelect={onSelectChoice}
            />
          )}

          {(message.ui_payload?.type === "reflection_card" ||
            message.ui_payload?.type === "decision_card") && (
            <ThinkingCard card={message.ui_payload} onSavedToMemory={onSavedToMemory} />
          )}
        </div>

        {!isStreaming && (
          <div className="mt-1.5 flex items-center gap-3 px-1">
            {(isInterrupted || isLatestAssistant) && (
              <button
                type="button"
                disabled={busy}
                onClick={() => onRegenerate(message.id)}
                className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] transition disabled:opacity-40 ${
                  isInterrupted
                    ? "bg-[#FAEAE2] font-medium text-[#B35A32] hover:bg-[#F5DDD1]"
                    : "text-[#9A8F83] opacity-0 hover:bg-[#EFE7DB] hover:text-[#4F473F] group-hover:opacity-100"
                }`}
              >
                <RotateCcw className="h-3 w-3" />
                <span>重说一遍</span>
              </button>
            )}
            <button
              type="button"
              disabled
              title="语音朗读（TTS 预留，即将开放）"
              className="inline-flex cursor-not-allowed items-center gap-1 text-[11px] text-[#BFB5A9] opacity-0 transition group-hover:opacity-80"
            >
              <Volume2 className="h-3 w-3" />
              <span>语音（即将开放）</span>
            </button>
          </div>
        )}
      </div>
    </div>
  );
}
