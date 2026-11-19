import { useState } from "react";
import { ArrowRight, Check } from "lucide-react";
import { apiProfile } from "../api/client";
import type { CommPreference, RelationStyle, UserProfile } from "../types";
import { YouningAvatar } from "./YouningAvatar";

interface Props {
  profile: UserProfile;
  onComplete: (updated: UserProfile) => void;
}

const LIFE_STAGES = ["大一", "大二", "大三", "大四", "研博在读", "刚踏入社会", "自由探索期"];

export function OnboardingModal({ profile, onComplete }: Props) {
  const [step, setStep] = useState(1);
  const [preferredName, setPreferredName] = useState(profile.preferred_name || "");
  const [lifeStage, setLifeStage] = useState(profile.life_stage || "大三");
  const [relationStyle, setRelationStyle] = useState<RelationStyle>(
    profile.relation_style || "senior_sister"
  );
  const [commPreference, setCommPreference] = useState<CommPreference>(
    profile.comm_preference || "balanced"
  );
  const [saving, setSaving] = useState(false);

  const handleFinish = async () => {
    setSaving(true);
    try {
      const { profile: updated } = await apiProfile.update({
        preferred_name: preferredName.trim() || profile.preferred_name || "朋友",
        life_stage: lifeStage.trim() || "大学生",
        relation_style: relationStyle,
        comm_preference: commPreference,
        onboarding_completed: true,
      });
      onComplete(updated);
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-[#2F2A25]/35 p-4 backdrop-blur-[2px]">
      <div className="w-full max-w-lg rounded-3xl border border-[#EAE1D4] bg-[#FFFDF9] p-7 shadow-lg">
        <div className="flex items-center gap-3">
          <YouningAvatar mood="lively" size="md" />
          <div>
            <p className="text-xs font-medium text-[#8A7F74]">初次见面 · 第 {step} / 3 步</p>
            <h2 className="font-serif text-lg font-semibold text-[#2F2A25]">
              你好呀，我是 Youning（悠宁）
            </h2>
          </div>
        </div>

        <div className="mt-6">
          {step === 1 && (
            <div className="space-y-4">
              <p className="text-sm leading-relaxed text-[#5E554D]">
                以后想聊心事、吐槽日常或者纠结选择的时候，随时都可以来找我。先告诉我，你希望我怎么称呼你？
              </p>
              <input
                type="text"
                value={preferredName}
                onChange={(e) => setPreferredName(e.target.value)}
                placeholder="输入一个你听着舒服的称呼"
                className="w-full rounded-2xl border border-[#DFD5C7] bg-[#FAF7F2] px-4 py-3 text-sm outline-none focus:border-[#5B7A69] focus:bg-white"
              />
            </div>
          )}

          {step === 2 && (
            <div className="space-y-4">
              <p className="text-sm leading-relaxed text-[#5E554D]">
                你现在大概处在哪个阶段？知道你的处境，我会更容易接住你日常的烦恼。
              </p>
              <div className="flex flex-wrap gap-2">
                {LIFE_STAGES.map((stage) => (
                  <button
                    key={stage}
                    type="button"
                    onClick={() => setLifeStage(stage)}
                    className={`rounded-full border px-3.5 py-1.5 text-xs font-medium transition ${
                      lifeStage === stage
                        ? "border-[#5B7A69] bg-[#5B7A69] text-white"
                        : "border-[#E0D6C8] bg-[#FAF7F2] text-[#4E463E] hover:border-[#5B7A69]"
                    }`}
                  >
                    {stage}
                  </button>
                ))}
              </div>
              <input
                type="text"
                value={lifeStage}
                onChange={(e) => setLifeStage(e.target.value)}
                placeholder="也可以自定义你的当前阶段"
                className="w-full rounded-2xl border border-[#DFD5C7] bg-[#FAF7F2] px-4 py-2.5 text-sm outline-none focus:border-[#5B7A69] focus:bg-white"
              />
            </div>
          )}

          {step === 3 && (
            <div className="space-y-5">
              <div>
                <p className="mb-2.5 text-sm font-medium text-[#3D362F]">
                  你更喜欢我和你是哪种相处氛围？
                </p>
                <div className="grid gap-2.5 sm:grid-cols-2">
                  <button
                    type="button"
                    onClick={() => setRelationStyle("senior_sister")}
                    className={`rounded-2xl border p-3.5 text-left transition ${
                      relationStyle === "senior_sister"
                        ? "border-[#5B7A69] bg-[#EEF4F0]"
                        : "border-[#E4DACD] bg-[#FAF7F2]/60 hover:border-[#C7BBAE]"
                    }`}
                  >
                    <div className="text-sm font-semibold text-[#2F2A25]">温暖通透的学姐</div>
                    <p className="mt-1 text-xs leading-relaxed text-[#6E645A]">
                      多走过几步弯路，松弛安定、温柔有分寸，陪你慢慢把心事拆开。
                    </p>
                  </button>
                  <button
                    type="button"
                    onClick={() => setRelationStyle("junior_sister")}
                    className={`rounded-2xl border p-3.5 text-left transition ${
                      relationStyle === "junior_sister"
                        ? "border-[#D88563] bg-[#FDF1EB]"
                        : "border-[#E4DACD] bg-[#FAF7F2]/60 hover:border-[#C7BBAE]"
                    }`}
                  >
                    <div className="text-sm font-semibold text-[#2F2A25]">灵动真诚的学妹</div>
                    <p className="mt-1 text-xs leading-relaxed text-[#6E645A]">
                      鲜活有朝气、细腻敏锐，能吹散低气压，也常冒出一针见血的通透视角。
                    </p>
                  </button>
                </div>
              </div>

              <div>
                <p className="mb-2 text-xs font-medium text-[#6B6158]">你更舒服的沟通节奏</p>
                <div className="grid grid-cols-3 gap-2">
                  {[
                    { id: "listen_first", label: "先安静听我说" },
                    { id: "balanced", label: "温柔兼顾启发" },
                    { id: "gentle_direct", label: "温和但更直接" },
                  ].map((item) => (
                    <button
                      key={item.id}
                      type="button"
                      onClick={() => setCommPreference(item.id as CommPreference)}
                      className={`rounded-xl border px-2.5 py-2 text-xs font-medium transition ${
                        commPreference === item.id
                          ? "border-[#5B7A69] bg-[#5B7A69] text-white"
                          : "border-[#E4DACD] bg-white text-[#574F46]"
                      }`}
                    >
                      {item.label}
                    </button>
                  ))}
                </div>
              </div>
            </div>
          )}
        </div>

        <div className="mt-7 flex items-center justify-between">
          {step > 1 ? (
            <button
              type="button"
              onClick={() => setStep((s) => s - 1)}
              className="rounded-xl px-3.5 py-2 text-xs font-medium text-[#7A7066] hover:bg-[#F3ECE1]"
            >
              上一步
            </button>
          ) : (
            <span className="text-[11px] text-[#A2978B]">之后随时都能在右上角修改</span>
          )}

          {step < 3 ? (
            <button
              type="button"
              onClick={() => setStep((s) => s + 1)}
              className="inline-flex items-center gap-1.5 rounded-2xl bg-[#5B7A69] px-5 py-2.5 text-sm font-medium text-white transition hover:bg-[#4C6959]"
            >
              <span>下一步</span>
              <ArrowRight className="h-4 w-4" />
            </button>
          ) : (
            <button
              type="button"
              disabled={saving}
              onClick={handleFinish}
              className="inline-flex items-center gap-1.5 rounded-2xl bg-[#5B7A69] px-5 py-2.5 text-sm font-medium text-white transition hover:bg-[#4C6959] disabled:opacity-60"
            >
              <Check className="h-4 w-4" />
              <span>{saving ? "保存中…" : "准备好了，开始聊吧"}</span>
            </button>
          )}
        </div>
      </div>
    </div>
  );
}
