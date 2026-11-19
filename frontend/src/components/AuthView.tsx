import { FormEvent, useState } from "react";
import { Sparkles } from "lucide-react";
import { ApiError, apiAuth } from "../api/client";
import type { User, UserProfile } from "../types";
import { YouningAvatar } from "./YouningAvatar";

interface Props {
  onSuccess: (user: User, profile: UserProfile) => void;
}

export function AuthView({ onSuccess }: Props) {
  const [mode, setMode] = useState<"login" | "register">("login");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [nickname, setNickname] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setError("");
    setLoading(true);
    try {
      const data =
        mode === "login"
          ? await apiAuth.login(email.trim(), password)
          : await apiAuth.register(email.trim(), password, nickname.trim());
      onSuccess(data.user, data.profile);
    } catch (err) {
      if (err instanceof ApiError) {
        setError(err.message);
      } else {
        setError("连接服务失败，请确认后端服务已启动。");
      }
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="flex min-h-screen items-center justify-center bg-[#FAF7F2] px-4 py-10">
      <div className="w-full max-w-md rounded-3xl border border-[#EAE1D4] bg-[#FFFDF9] p-8 shadow-sm">
        <div className="flex flex-col items-center text-center">
          <YouningAvatar mood="warm" size="lg" />
          <h1 className="mt-4 font-serif text-2xl font-semibold tracking-tight text-[#2F2A25]">
            Youning · 柚宁
          </h1>
          <p className="mt-1.5 text-sm leading-relaxed text-[#786E64]">
            夏天的清凉，晚霞的宁静——留一个安放情绪、理清方向的小角落
          </p>
        </div>

        <div className="mt-6 grid grid-cols-2 rounded-2xl bg-[#F3ECE1] p-1 text-sm">
          <button
            type="button"
            onClick={() => {
              setMode("login");
              setError("");
            }}
            className={`rounded-xl py-2 font-medium transition ${
              mode === "login"
                ? "bg-[#FFFDF9] text-[#2F2A25] shadow-xs"
                : "text-[#7A7066] hover:text-[#2F2A25]"
            }`}
          >
            登录回来
          </button>
          <button
            type="button"
            onClick={() => {
              setMode("register");
              setError("");
            }}
            className={`rounded-xl py-2 font-medium transition ${
              mode === "register"
                ? "bg-[#FFFDF9] text-[#2F2A25] shadow-xs"
                : "text-[#7A7066] hover:text-[#2F2A25]"
            }`}
          >
            初次见面
          </button>
        </div>

        <form onSubmit={handleSubmit} className="mt-6 space-y-4">
          {mode === "register" && (
            <div>
              <label className="mb-1.5 block text-xs font-medium text-[#6B6158]">
                希望怎么称呼你
              </label>
              <input
                type="text"
                value={nickname}
                onChange={(e) => setNickname(e.target.value)}
                placeholder="例如：阿宁 / 小林（可留空后续再改）"
                className="w-full rounded-2xl border border-[#E2D8CA] bg-[#FAF7F2]/60 px-4 py-2.5 text-sm text-[#2F2A25] outline-none transition focus:border-[#5B7A69] focus:bg-white"
              />
            </div>
          )}

          <div>
            <label className="mb-1.5 block text-xs font-medium text-[#6B6158]">邮箱</label>
            <input
              type="email"
              required
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              placeholder="you@example.com"
              className="w-full rounded-2xl border border-[#E2D8CA] bg-[#FAF7F2]/60 px-4 py-2.5 text-sm text-[#2F2A25] outline-none transition focus:border-[#5B7A69] focus:bg-white"
            />
          </div>

          <div>
            <label className="mb-1.5 block text-xs font-medium text-[#6B6158]">密码</label>
            <input
              type="password"
              required
              minLength={6}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder="至少 6 位密码"
              className="w-full rounded-2xl border border-[#E2D8CA] bg-[#FAF7F2]/60 px-4 py-2.5 text-sm text-[#2F2A25] outline-none transition focus:border-[#5B7A69] focus:bg-white"
            />
          </div>

          {error && (
            <div className="rounded-2xl border border-[#F0C7B5] bg-[#FDF1EB] px-3.5 py-2.5 text-xs text-[#A84E28]">
              {error}
            </div>
          )}

          <button
            type="submit"
            disabled={loading}
            className="flex w-full items-center justify-center gap-2 rounded-2xl bg-[#5B7A69] py-3 text-sm font-medium text-white shadow-xs transition hover:bg-[#4D6A5A] disabled:opacity-60"
          >
            <Sparkles className="h-4 w-4" />
            <span>{loading ? "正在进入…" : mode === "login" ? "进入我的空间" : "开始和 Youning 聊聊"}</span>
          </button>
        </form>

        <p className="mt-6 text-center text-[11px] leading-relaxed text-[#9A8F83]">
          Youning 是成长陪伴与情绪梳理伙伴，并非医疗或心理医生。若遇紧急心理危机，请优先联系专业人士或援助热线。
        </p>
      </div>
    </div>
  );
}
