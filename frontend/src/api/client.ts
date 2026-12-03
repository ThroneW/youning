import type {
  Conversation,
  DialogueMode,
  MemoryGraphData,
  MemoryType,
  Message,
  MoodTag,
  Persona,
  RiskLevel,
  UiCard,
  User,
  UserMemory,
  UserProfile,
} from "../types";

export class ApiError extends Error {
  code: string;
  status: number;

  constructor(code: string, message: string, status: number) {
    super(message);
    this.code = code;
    this.status = status;
  }
}

async function requestJson<T>(path: string, init: RequestInit = {}): Promise<T> {
  const response = await fetch(path, {
    credentials: "include",
    headers: {
      "Content-Type": "application/json",
      ...(init.headers || {}),
    },
    ...init,
  });

  const payload = await response.json().catch(() => ({}));
  if (!response.ok || payload.ok === false) {
    const code = payload?.error?.code || "REQUEST_FAILED";
    const message = payload?.error?.message || `请求失败 (${response.status})`;
    throw new ApiError(code, message, response.status);
  }
  return payload.data as T;
}

export const apiAuth = {
  me: () => requestJson<{ user: User; profile: UserProfile }>("/api/v1/auth/me"),
  login: (email: string, password: string) =>
    requestJson<{ user: User; profile: UserProfile }>("/api/v1/auth/login", {
      method: "POST",
      body: JSON.stringify({ email, password }),
    }),
  register: (email: string, password: string, nickname: string) =>
    requestJson<{ user: User; profile: UserProfile }>("/api/v1/auth/register", {
      method: "POST",
      body: JSON.stringify({ email, password, nickname }),
    }),
  logout: () =>
    requestJson<{ logged_out: boolean }>("/api/v1/auth/logout", {
      method: "POST",
    }),
};

export const apiProfile = {
  get: () => requestJson<{ profile: UserProfile }>("/api/v1/profile"),
  update: (patch: Partial<UserProfile>) =>
    requestJson<{ profile: UserProfile }>("/api/v1/profile", {
      method: "PATCH",
      body: JSON.stringify(patch),
    }),
  personas: () => requestJson<{ personas: Persona[] }>("/api/v1/personas"),
};

export const apiConversations = {
  list: () => requestJson<{ conversations: Conversation[] }>("/api/v1/conversations"),
  create: (title?: string) =>
    requestJson<{ conversation: Conversation }>("/api/v1/conversations", {
      method: "POST",
      body: JSON.stringify({ title }),
    }),
  rename: (convId: string, title: string) =>
    requestJson<{ conversation: Conversation }>(`/api/v1/conversations/${convId}`, {
      method: "PATCH",
      body: JSON.stringify({ title }),
    }),
  remove: (convId: string) =>
    requestJson<{ deleted: boolean }>(`/api/v1/conversations/${convId}`, {
      method: "DELETE",
    }),
  messages: (convId: string) =>
    requestJson<{ conversation: Conversation; messages: Message[] }>(
      `/api/v1/conversations/${convId}/messages`
    ),
};

export const apiMemories = {
  list: (q?: string) => {
    const params = new URLSearchParams();
    if (q && q.trim()) params.set("q", q.trim());
    const qs = params.toString();
    return requestJson<{ memories: UserMemory[] }>(`/api/v1/memories${qs ? `?${qs}` : ""}`);
  },
  create: (input: {
    content: string;
    memory_type: MemoryType;
    emotion_tag?: string;
    importance?: number;
  }) =>
    requestJson<{ memory: UserMemory }>("/api/v1/memories", {
      method: "POST",
      body: JSON.stringify(input),
    }),
  update: (
    id: string,
    patch: Partial<Pick<UserMemory, "content" | "memory_type" | "emotion_tag" | "importance">>
  ) =>
    requestJson<{ memory: UserMemory }>(`/api/v1/memories/${id}`, {
      method: "PATCH",
      body: JSON.stringify(patch),
    }),
  remove: (id: string) =>
    requestJson<{ deleted: boolean }>(`/api/v1/memories/${id}`, {
      method: "DELETE",
    }),
  graph: () => requestJson<{ graph: MemoryGraphData }>("/api/v1/memories/graph"),
};

export interface StreamCallbacks {
  onMeta?: (meta: {
    message_id: string;
    mode: DialogueMode;
    mood_tag: MoodTag;
    risk_level: RiskLevel;
    user_emotion?: string;
    replayed?: boolean;
  }) => void;
  onStatus?: (payload: { text: string }) => void;
  onDelta?: (text: string) => void;
  onUiCard?: (card: UiCard) => void;
  onDone?: (payload: {
    message_id: string;
    conversation_id?: string;
    conversation_title?: string;
    status: "completed" | "interrupted";
    mode?: DialogueMode;
    mood_tag?: MoodTag;
    risk_level?: RiskLevel;
    replayed?: boolean;
  }) => void;
  onError?: (err: { message_id?: string; code?: string; message: string }) => void;
}

async function consumeSseResponse(response: Response, callbacks: StreamCallbacks): Promise<void> {
  if (!response.ok) {
    const errBody = await response.json().catch(() => ({}));
    throw new ApiError(
      errBody?.error?.code || "STREAM_ERROR",
      errBody?.error?.message || `发送失败 (${response.status})`,
      response.status
    );
  }
  if (!response.body) {
    throw new ApiError("NO_STREAM_BODY", "流式连接不可用", 500);
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder("utf-8");
  let buffer = "";

  const dispatchBlock = (block: string) => {
    const lines = block.split("\n");
    let eventName = "message";
    const dataLines: string[] = [];
    for (const rawLine of lines) {
      const line = rawLine.replace(/\r$/, "");
      if (line.startsWith("event:")) {
        eventName = line.slice(6).trim();
      } else if (line.startsWith("data:")) {
        dataLines.push(line.slice(5).trim());
      }
    }
    if (dataLines.length === 0) return;
    const rawData = dataLines.join("\n");
    let parsed: Record<string, unknown>;
    try {
      parsed = JSON.parse(rawData);
    } catch {
      return;
    }

    if (eventName === "meta") {
      callbacks.onMeta?.(parsed as Parameters<NonNullable<StreamCallbacks["onMeta"]>>[0]);
    } else if (eventName === "status") {
      const text = typeof parsed.text === "string" ? parsed.text : "";
      if (text) callbacks.onStatus?.({ text });
    } else if (eventName === "delta") {
      const text = typeof parsed.text === "string" ? parsed.text : "";
      if (text) callbacks.onDelta?.(text);
    } else if (eventName === "ui_card") {
      callbacks.onUiCard?.(parsed as unknown as UiCard);
    } else if (eventName === "done") {
      callbacks.onDone?.(parsed as Parameters<NonNullable<StreamCallbacks["onDone"]>>[0]);
    } else if (eventName === "error") {
      callbacks.onError?.({
        message_id: typeof parsed.message_id === "string" ? parsed.message_id : undefined,
        code: typeof parsed.code === "string" ? parsed.code : "STREAM_ERROR",
        message: typeof parsed.message === "string" ? parsed.message : "连接中断，请重试。",
      });
    }
  };

  while (true) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    let splitIdx = buffer.indexOf("\n\n");
    while (splitIdx !== -1) {
      const block = buffer.slice(0, splitIdx);
      buffer = buffer.slice(splitIdx + 2);
      if (block.trim()) dispatchBlock(block);
      splitIdx = buffer.indexOf("\n\n");
    }
  }
  if (buffer.trim()) {
    dispatchBlock(buffer);
  }
}

export async function streamConversationMessage(
  convId: string,
  content: string,
  clientMsgId: string,
  callbacks: StreamCallbacks,
  signal?: AbortSignal
): Promise<void> {
  const response = await fetch(`/api/v1/conversations/${convId}/messages`, {
    method: "POST",
    credentials: "include",
    headers: {
      "Content-Type": "application/json",
      Accept: "text/event-stream",
    },
    body: JSON.stringify({ content, client_msg_id: clientMsgId }),
    signal,
  });
  await consumeSseResponse(response, callbacks);
}

export async function streamRegenerateMessage(
  convId: string,
  msgId: string,
  callbacks: StreamCallbacks,
  signal?: AbortSignal
): Promise<void> {
  const response = await fetch(`/api/v1/conversations/${convId}/messages/${msgId}/regenerate`, {
    method: "POST",
    credentials: "include",
    headers: {
      "Content-Type": "application/json",
      Accept: "text/event-stream",
    },
    signal,
  });
  await consumeSseResponse(response, callbacks);
}
