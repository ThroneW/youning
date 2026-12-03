import { FormEvent, KeyboardEvent, useCallback, useEffect, useRef, useState } from "react";
import {
  BookHeart,
  LogOut,
  Menu,
  MessageCirclePlus,
  Mic,
  Send,
  Settings,
  Sparkles,
  Trash2,
} from "lucide-react";
import {
  ApiError,
  apiAuth,
  apiConversations,
  apiMemories,
  apiProfile,
  streamConversationMessage,
  streamRegenerateMessage,
} from "./api/client";
import { AuthView } from "./components/AuthView";
import { ChatBubble } from "./components/ChatBubble";
import { MemoryPanel } from "./components/MemoryPanel";
import { OnboardingModal } from "./components/OnboardingModal";
import { ProfileModal } from "./components/ProfileModal";
import { YouningAvatar, getMoodLabel } from "./components/YouningAvatar";
import type { Conversation, Message, MoodTag, User, UserMemory, UserProfile } from "./types";

const STARTER_PROMPTS = [
  "最近有点内耗，说不清为什么一直觉得很累",
  "有个挺重要的决定一直纠结，想跟你一起理一理",
  "今天遇到一件还挺开心的小事，想分享给你",
  "没什么大事，就是心里有点闷，想随便聊两句",
];

function makeClientMsgId(): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return crypto.randomUUID();
  }
  return `msg-${Date.now()}-${Math.random().toString(16).slice(2, 10)}`;
}

export default function App() {
  const [booting, setBooting] = useState(true);
  const [user, setUser] = useState<User | null>(null);
  const [profile, setProfile] = useState<UserProfile | null>(null);

  const [conversations, setConversations] = useState<Conversation[]>([]);
  const [activeConvId, setActiveConvId] = useState<string | null>(null);
  const [messages, setMessages] = useState<Message[]>([]);
  const [memories, setMemories] = useState<UserMemory[]>([]);

  const [input, setInput] = useState("");
  const [sending, setSending] = useState(false);
  const [activeMood, setActiveMood] = useState<MoodTag>("warm");
  const [bannerError, setBannerError] = useState("");

  const [leftOpen, setLeftOpen] = useState(true);
  const [rightOpen, setRightOpen] = useState(true);
  const [profileModalOpen, setProfileModalOpen] = useState(false);

  const bottomRef = useRef<HTMLDivElement | null>(null);
  const textareaRef = useRef<HTMLTextAreaElement | null>(null);
  const syncTimersRef = useRef<number[]>([]);

  const clearSyncTimers = useCallback(() => {
    for (const id of syncTimersRef.current) {
      window.clearTimeout(id);
    }
    syncTimersRef.current = [];
  }, []);

  useEffect(() => clearSyncTimers, [clearSyncTimers]);

  const loadMemories = useCallback(async (q?: string) => {
    try {
      const [{ memories: list }, profRes] = await Promise.all([
        apiMemories.list(q),
        q ? Promise.resolve(null) : apiProfile.get().catch(() => null),
      ]);
      setMemories(list);
      if (profRes?.profile) {
        setProfile(profRes.profile);
      }
    } catch {
      // Ignore transient errors in secondary panel
    }
  }, []);

  const scheduleMemorySync = useCallback(() => {
    clearSyncTimers();
    const t1 = window.setTimeout(() => {
      void loadMemories();
    }, 3500);
    const t2 = window.setTimeout(() => {
      void loadMemories();
    }, 8000);
    syncTimersRef.current = [t1, t2];
  }, [clearSyncTimers, loadMemories]);

  const loadConversationMessages = useCallback(async (convId: string) => {
    const { messages: list } = await apiConversations.messages(convId);
    setMessages(list);
    const lastAssistant = [...list].reverse().find((m) => m.role === "assistant");
    if (lastAssistant?.mood_tag) {
      setActiveMood(lastAssistant.mood_tag);
    } else {
      setActiveMood("warm");
    }
  }, []);

  const loadWorkspace = useCallback(async () => {
    const [{ conversations: convList }] = await Promise.all([
      apiConversations.list(),
      loadMemories(),
    ]);
    setConversations(convList);
    if (convList.length > 0) {
      setActiveConvId(convList[0].id);
      await loadConversationMessages(convList[0].id);
    } else {
      setActiveConvId(null);
      setMessages([]);
    }
  }, [loadConversationMessages, loadMemories]);

  // Initial session check
  useEffect(() => {
    let active = true;
    (async () => {
      try {
        const data = await apiAuth.me();
        if (!active) return;
        setUser(data.user);
        setProfile(data.profile);
        await loadWorkspace();
      } catch {
        if (!active) return;
        setUser(null);
        setProfile(null);
      } finally {
        if (active) setBooting(false);
      }
    })();
    return () => {
      active = false;
    };
  }, [loadWorkspace]);

  // Lightweight reconnect sync: if user returns online / refocuses after disconnect, pull latest messages.
  useEffect(() => {
    const syncLatest = () => {
      if (activeConvId && !sending) {
        void loadConversationMessages(activeConvId);
      }
    };
    window.addEventListener("online", syncLatest);
    return () => window.removeEventListener("online", syncLatest);
  }, [activeConvId, sending, loadConversationMessages]);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages]);

  // Auto-grow composer textarea smoothly up to ~6 lines without half-clipping scrolled lines.
  useEffect(() => {
    const el = textareaRef.current;
    if (!el) return;
    const maxHeight = 160;
    el.style.height = "auto";
    const nextHeight = Math.min(el.scrollHeight, maxHeight);
    el.style.height = `${nextHeight}px`;
    el.style.overflowY = el.scrollHeight > maxHeight ? "auto" : "hidden";
  }, [input]);

  const handleAuthSuccess = async (authedUser: User, authedProfile: UserProfile) => {
    setUser(authedUser);
    setProfile(authedProfile);
    await loadWorkspace();
  };

  const handleLogout = async () => {
    clearSyncTimers();
    await apiAuth.logout().catch(() => undefined);
    setUser(null);
    setProfile(null);
    setConversations([]);
    setActiveConvId(null);
    setMessages([]);
    setMemories([]);
  };

  const handleNewConversation = async () => {
    if (sending) return;
    const { conversation } = await apiConversations.create();
    setConversations((prev) => [conversation, ...prev]);
    setActiveConvId(conversation.id);
    setMessages([]);
    setActiveMood("warm");
    setBannerError("");
  };

  const handleSelectConversation = async (convId: string) => {
    if (sending || convId === activeConvId) return;
    setActiveConvId(convId);
    setBannerError("");
    await loadConversationMessages(convId);
  };

  const handleDeleteConversation = async (convId: string) => {
    if (sending) return;
    await apiConversations.remove(convId);
    const nextList = conversations.filter((c) => c.id !== convId);
    setConversations(nextList);
    if (activeConvId === convId) {
      if (nextList.length > 0) {
        setActiveConvId(nextList[0].id);
        await loadConversationMessages(nextList[0].id);
      } else {
        setActiveConvId(null);
        setMessages([]);
      }
    }
  };

  const sendText = async (rawText: string) => {
    const content = rawText.trim();
    if (!content || sending) return;

    setBannerError("");
    setSending(true);
    setInput("");

    let targetConvId = activeConvId;
    if (!targetConvId) {
      const { conversation } = await apiConversations.create();
      setConversations((prev) => [conversation, ...prev]);
      setActiveConvId(conversation.id);
      targetConvId = conversation.id;
    }

    const clientMsgId = makeClientMsgId();
    const tempUserId = `temp-user-${clientMsgId}`;
    const tempAssistantId = `temp-assistant-${clientMsgId}`;

    const optimisticUser: Message = {
      id: tempUserId,
      conversation_id: targetConvId,
      client_msg_id: clientMsgId,
      role: "user",
      content,
      status: "completed",
    };
    const optimisticAssistant: Message = {
      id: tempAssistantId,
      conversation_id: targetConvId,
      role: "assistant",
      content: "",
      status: "streaming",
      mood_tag: activeMood,
    };

    setMessages((prev) => [...prev, optimisticUser, optimisticAssistant]);

    let currentAssistantId = tempAssistantId;

    try {
      await streamConversationMessage(targetConvId, content, clientMsgId, {
        onMeta: (meta) => {
          currentAssistantId = meta.message_id;
          if (meta.mood_tag) setActiveMood(meta.mood_tag);
          setMessages((prev) =>
            prev.map((m) =>
              m.id === tempAssistantId || m.id === meta.message_id
                ? {
                    ...m,
                    id: meta.message_id,
                    mode: meta.mode,
                    mood_tag: meta.mood_tag,
                    risk_level: meta.risk_level,
                    user_emotion: meta.user_emotion,
                  }
                : m
            )
          );
        },
        onStatus: (statusPayload) => {
          setMessages((prev) =>
            prev.map((m) =>
              m.id === currentAssistantId ? { ...m, status_text: statusPayload.text } : m
            )
          );
        },
        onDelta: (deltaText) => {
          setMessages((prev) =>
            prev.map((m) =>
              m.id === currentAssistantId
                ? { ...m, content: m.content + deltaText, status_text: undefined }
                : m
            )
          );
        },
        onUiCard: (card) => {
          setMessages((prev) =>
            prev.map((m) =>
              m.id === currentAssistantId ? { ...m, ui_payload: card } : m
            )
          );
        },
        onDone: (done) => {
          setMessages((prev) =>
            prev.map((m) =>
              m.id === currentAssistantId
                ? { ...m, id: done.message_id, status: done.status, status_text: undefined }
                : m
            )
          );
          if (done.conversation_id && done.conversation_title) {
            setConversations((prev) =>
              prev.map((c) =>
                c.id === done.conversation_id ? { ...c, title: done.conversation_title! } : c
              )
            );
          }
          if (!done.replayed && done.status === "completed" && done.risk_level !== "crisis") {
            scheduleMemorySync();
          }
        },
        onError: (err) => {
          setBannerError(err.message);
          setMessages((prev) =>
            prev.map((m) =>
              m.id === currentAssistantId || (err.message_id && m.id === err.message_id)
                ? { ...m, id: err.message_id || m.id, status: "interrupted" }
                : m
            )
          );
        },
      });
    } catch (err) {
      const msg =
        err instanceof ApiError
          ? err.message
          : "网络似乎断开了一下，正在帮你拉取最新对话状态…";
      setBannerError(msg);
      // Re-sync from server so completed short replies appear automatically!
      if (targetConvId) {
        await loadConversationMessages(targetConvId).catch(() => undefined);
      }
    } finally {
      setSending(false);
    }
  };

  const handleRegenerate = async (assistantMsgId: string) => {
    if (!activeConvId || sending) return;
    setBannerError("");
    setSending(true);

    setMessages((prev) =>
      prev.map((m) =>
        m.id === assistantMsgId
          ? { ...m, content: "", status: "streaming", ui_payload: null }
          : m
      )
    );

    try {
      await streamRegenerateMessage(activeConvId, assistantMsgId, {
        onMeta: (meta) => {
          if (meta.mood_tag) setActiveMood(meta.mood_tag);
          setMessages((prev) =>
            prev.map((m) =>
              m.id === assistantMsgId
                ? {
                    ...m,
                    mode: meta.mode,
                    mood_tag: meta.mood_tag,
                    risk_level: meta.risk_level,
                  }
                : m
            )
          );
        },
        onStatus: (statusPayload) => {
          setMessages((prev) =>
            prev.map((m) =>
              m.id === assistantMsgId ? { ...m, status_text: statusPayload.text } : m
            )
          );
        },
        onDelta: (deltaText) => {
          setMessages((prev) =>
            prev.map((m) =>
              m.id === assistantMsgId
                ? { ...m, content: m.content + deltaText, status_text: undefined }
                : m
            )
          );
        },
        onUiCard: (card) => {
          setMessages((prev) =>
            prev.map((m) => (m.id === assistantMsgId ? { ...m, ui_payload: card } : m))
          );
        },
        onDone: (done) => {
          setMessages((prev) =>
            prev.map((m) =>
              m.id === assistantMsgId ? { ...m, status: done.status, status_text: undefined } : m
            )
          );
          if (!done.replayed && done.status === "completed" && done.risk_level !== "crisis") {
            scheduleMemorySync();
          }
        },
        onError: (err) => {
          setBannerError(err.message);
          setMessages((prev) =>
            prev.map((m) =>
              m.id === assistantMsgId ? { ...m, status: "interrupted" } : m
            )
          );
        },
      });
    } catch {
      setBannerError("重新生成时连接波动，已尝试同步最新内容。");
      await loadConversationMessages(activeConvId).catch(() => undefined);
    } finally {
      setSending(false);
    }
  };

  const handleSubmitForm = (e: FormEvent) => {
    e.preventDefault();
    void sendText(input);
  };

  const handleKeyDown = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.nativeEvent.isComposing) return;
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      void sendText(input);
    }
  };

  if (booting) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-[#FAF7F2] text-sm text-[#7D7267]">
        正在打开你的温暖角落…
      </div>
    );
  }

  if (!user || !profile) {
    return <AuthView onSuccess={handleAuthSuccess} />;
  }

  const latestAssistantId = [...messages].reverse().find((m) => m.role === "assistant")?.id;

  return (
    <div className="flex h-screen overflow-hidden bg-[#FAF7F2] text-[#2F2A25]">
      {!profile.onboarding_completed && (
        <OnboardingModal profile={profile} onComplete={(updated) => setProfile(updated)} />
      )}

      {profileModalOpen && (
        <ProfileModal
          profile={profile}
          onClose={() => setProfileModalOpen(false)}
          onSaved={(updated) => setProfile(updated)}
        />
      )}

      {/* Left Sidebar: Conversations */}
      {leftOpen && (
        <aside className="flex h-full w-64 shrink-0 flex-col border-r border-[#EAE1D4] bg-[#F3ECE1]">
          <div className="flex items-center justify-between px-4 py-4">
            <div className="flex items-center gap-2.5">
              <YouningAvatar mood={activeMood} size="sm" />
              <div>
                <div className="font-serif text-sm font-semibold text-[#2F2A25]">Youning</div>
                <div className="text-[11px] text-[#7D7267]">成长陪伴空间</div>
              </div>
            </div>
            <button
              type="button"
              onClick={() => void handleNewConversation()}
              title="新建对话"
              className="rounded-xl bg-[#5B7A69] p-2 text-white shadow-2xs transition hover:bg-[#4B6858]"
            >
              <MessageCirclePlus className="h-4 w-4" />
            </button>
          </div>

          <div className="flex-1 space-y-1 overflow-y-auto px-2.5 py-1">
            {conversations.length === 0 ? (
              <p className="px-3 py-6 text-center text-xs text-[#918579]">
                还没有聊天记录，随时开始第一句吧
              </p>
            ) : (
              conversations.map((conv) => {
                const isActive = conv.id === activeConvId;
                return (
                  <div
                    key={conv.id}
                    className={`group flex items-center justify-between rounded-xl px-3 py-2.5 text-xs transition ${
                      isActive
                        ? "bg-[#FFFDF9] font-medium text-[#2F2A25] shadow-2xs"
                        : "text-[#63594F] hover:bg-[#EAE1D4]/70"
                    }`}
                  >
                    <button
                      type="button"
                      onClick={() => void handleSelectConversation(conv.id)}
                      className="min-w-0 flex-1 truncate text-left"
                    >
                      {conv.title}
                    </button>
                    <button
                      type="button"
                      onClick={() => void handleDeleteConversation(conv.id)}
                      title="删除对话"
                      className="ml-1 rounded p-1 text-[#9E9286] opacity-0 transition hover:bg-[#F5E6DF] hover:text-[#B35A32] group-hover:opacity-100"
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  </div>
                );
              })
            )}
          </div>

          <div className="border-t border-[#E6DDD0] p-3">
            <div className="flex items-center justify-between gap-2">
              <button
                type="button"
                onClick={() => setProfileModalOpen(true)}
                className="flex min-w-0 flex-1 items-center gap-2 rounded-xl px-2 py-1.5 text-left text-xs text-[#544B43] transition hover:bg-[#EAE1D4]"
              >
                <Settings className="h-3.5 w-3.5 shrink-0 text-[#5B7A69]" />
                <span className="truncate">{profile.preferred_name || user.nickname}</span>
              </button>
              <button
                type="button"
                onClick={() => void handleLogout()}
                title="退出登录"
                className="rounded-xl p-1.5 text-[#8A7F74] transition hover:bg-[#EAE1D4] hover:text-[#2F2A25]"
              >
                <LogOut className="h-3.5 w-3.5" />
              </button>
            </div>
          </div>
        </aside>
      )}

      {/* Center Main Chat Area */}
      <main className="flex min-w-0 flex-1 flex-col">
        <header className="flex items-center justify-between border-b border-[#EDE5D9] bg-[#FAF7F2]/90 px-4 py-3 backdrop-blur-xs">
          <div className="flex items-center gap-3">
            <button
              type="button"
              onClick={() => setLeftOpen((v) => !v)}
              className="rounded-xl p-2 text-[#6F655B] transition hover:bg-[#EFE7DB]"
              title="切换侧边栏"
            >
              <Menu className="h-4 w-4" />
            </button>
            <YouningAvatar mood={activeMood} size="sm" streaming={sending} />
            <div>
              <div className="flex items-center gap-2">
                <span className="text-sm font-semibold text-[#2F2A25]">Youning（柚宁）</span>
                <span className="rounded-full bg-[#EEF4F0] px-2 py-0.5 text-[10px] font-medium text-[#476856]">
                  {getMoodLabel(activeMood)}
                </span>
              </div>
              <p className="text-[11px] text-[#8B7F74]">
                {profile.relation_style === "junior_sister"
                  ? "灵动真诚的学妹 · 温暖治愈且有深度"
                  : "温暖通透的学姐 · 温暖治愈且有深度"}
              </p>
            </div>
          </div>

          <button
            type="button"
            onClick={() => setRightOpen((v) => !v)}
            className={`inline-flex items-center gap-1.5 rounded-full border px-3 py-1.5 text-xs font-medium transition ${
              rightOpen
                ? "border-[#5B7A69] bg-[#EEF4F0] text-[#3B5948]"
                : "border-[#E3D9CB] bg-[#FFFDF9] text-[#6B6055] hover:bg-[#F3ECE1]"
            }`}
          >
            <BookHeart className="h-3.5 w-3.5" />
            <span className="hidden sm:inline">她眼中的我</span>
          </button>
        </header>

        {/* Message stream */}
        <div className="flex-1 overflow-y-auto px-4 py-6 sm:px-8">
          <div className="mx-auto max-w-3xl space-y-5">
            {messages.length === 0 ? (
              <div className="mx-auto flex max-w-xl flex-col items-center py-12 text-center">
                <YouningAvatar mood="warm" size="lg" />
                <h2 className="mt-4 font-serif text-xl font-semibold text-[#2F2A25]">
                  嗨，{profile.preferred_name || user.nickname}，今天过得怎么样？
                </h2>
                <p className="mt-2 text-sm leading-relaxed text-[#7A7066]">
                  不管是想发发牢骚、把乱糟糟的情绪理一理，还是正对着一个抉择犯难，都可以慢慢跟我说。
                </p>

                <div className="mt-7 grid w-full gap-2.5 sm:grid-cols-2">
                  {STARTER_PROMPTS.map((prompt) => (
                    <button
                      key={prompt}
                      type="button"
                      onClick={() => void sendText(prompt)}
                      className="flex items-start gap-2 rounded-2xl border border-[#E8DFD2] bg-[#FFFDF9] p-3.5 text-left text-xs leading-relaxed text-[#4F463E] shadow-2xs transition hover:border-[#5B7A69] hover:bg-[#F4F8F5]"
                    >
                      <Sparkles className="mt-0.5 h-3.5 w-3.5 shrink-0 text-[#D88563]" />
                      <span>{prompt}</span>
                    </button>
                  ))}
                </div>
              </div>
            ) : (
              messages.map((msg) => (
                <ChatBubble
                  key={msg.id}
                  message={msg}
                  isLatestAssistant={msg.id === latestAssistantId}
                  busy={sending}
                  onSelectChoice={(label) => void sendText(label)}
                  onRegenerate={(id) => void handleRegenerate(id)}
                  onSavedToMemory={() => void loadMemories()}
                />
              ))
            )}
            <div ref={bottomRef} />
          </div>
        </div>

        {/* Composer */}
        <div className="border-t border-[#EDE5D9] bg-[#FAF7F2] px-4 py-3.5 sm:px-8">
          <div className="mx-auto max-w-3xl">
            {bannerError && (
              <div className="mb-2.5 rounded-2xl border border-[#F0C7B5] bg-[#FDF1EB] px-3.5 py-2 text-xs text-[#A84E28]">
                {bannerError}
              </div>
            )}

            <form
              onSubmit={handleSubmitForm}
              className="flex items-end gap-2 rounded-3xl border border-[#E2D8CA] bg-[#FFFDF9] px-3.5 py-2.5 shadow-xs focus-within:border-[#5B7A69]"
            >
              <button
                type="button"
                disabled
                title="语音倾诉（ASR 预留，即将开放）"
                className="mb-0.5 flex h-9 w-9 shrink-0 cursor-not-allowed items-center justify-center rounded-full text-[#C1B7AA]"
              >
                <Mic className="h-4 w-4" />
              </button>

              <textarea
                ref={textareaRef}
                rows={1}
                value={input}
                onChange={(e) => setInput(e.target.value)}
                onKeyDown={handleKeyDown}
                disabled={sending}
                placeholder="说说此刻的想法吧…（Enter 发送，Shift+Enter 换行）"
                className="my-1.5 min-h-[24px] flex-1 resize-none overflow-y-hidden bg-transparent text-sm leading-6 text-[#2F2A25] outline-none placeholder:text-[#A89E92]"
              />

              <button
                type="submit"
                disabled={sending || !input.trim()}
                className="mb-0.5 flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-[#5B7A69] text-white transition hover:bg-[#4B6858] disabled:cursor-not-allowed disabled:bg-[#C9C1B6]"
              >
                <Send className="h-4 w-4" />
              </button>
            </form>

            <p className="mt-2 text-center text-[11px] text-[#A2978B]">
              Youning 是 AI 成长伙伴，不替代专业心理咨询与医疗诊断
            </p>
          </div>
        </div>
      </main>

      {/* Right Panel: Profile & Memory Notebook */}
      {rightOpen && (
        <>
          <div className="hidden h-full w-80 shrink-0 lg:block">
            <MemoryPanel
              profile={profile}
              memories={memories}
              onRefreshMemories={loadMemories}
              onOpenProfileModal={() => setProfileModalOpen(true)}
            />
          </div>
          <div className="fixed inset-0 z-40 flex justify-end bg-[#2F2A25]/30 lg:hidden">
            <div className="h-full w-80 max-w-[85vw]">
              <MemoryPanel
                profile={profile}
                memories={memories}
                onRefreshMemories={loadMemories}
                onOpenProfileModal={() => setProfileModalOpen(true)}
                onCloseMobile={() => setRightOpen(false)}
              />
            </div>
          </div>
        </>
      )}
    </div>
  );
}
