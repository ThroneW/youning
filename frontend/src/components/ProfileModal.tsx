import { FormEvent, useState } from "react";
import { X } from "lucide-react";
import { apiProfile } from "../api/client";
import type { CommPreference, RelationStyle, UserProfile } from "../types";

interface Props {
  profile: UserProfile;
  onClose: () => void;
  onSaved: (updated: UserProfile) => void;
}

export function ProfileModal({ profile, onClose, onSaved }: Props) {
  const [preferredName, setPreferredName] = useState(profile.preferred_name);
  const [lifeStage, setLifeStage] = useState(profile.life_stage);
  const [relationStyle, setRelationStyle] = useState<RelationStyle>(profile.relation_style);
  const [commPreference, setCommPreference] = useState<CommPreference>(profile.comm_preference);
  const [topicsText, setTopicsText] = useState((profile.core_topics || []).join("、"));
  const [keyPeopleText, setKeyPeopleText] = useState((profile.key_people || []).join("、"));
  const [goalsText, setGoalsText] = useState((profile.goals || []).join("、"));
  const [saving, setSubmitting] = useState(false);

  const splitTags = (raw: string) =>
    raw
      .split(/[、,，\n]/)
      .map((s) => s.trim())
      .filter(Boolean);

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setSubmitting(true);
    try {
      const { profile: updated } = await apiProfile.update({
        preferred_name: preferredName.trim() || profile.preferred_name,
        life_stage: lifeStage.trim() || "大学生",
        relation_style: relationStyle,
        comm_preference: commPreference,
        core_topics: splitTags(topicsText),
        key_people: splitTags(keyPeopleText),
        goals: splitTags(goalsText),
      });
      onSaved(updated);
      onClose();
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-[#2F2A25]/35 p-4 backdrop-blur-[2px]">
      <div className="max-h-[90vh] w-full max-w-lg overflow-y-auto rounded-3xl border border-[#EAE1D4] bg-[#FFFDF9] p-6 shadow-lg">
        <div className="flex items-center justify-between">
          <h3 className="font-serif text-lg font-semibold text-[#2F2A25]">个人档案与陪伴偏好</h3>
          <button
            type="button"
            onClick={onClose}
            className="rounded-full p-1.5 text-[#7A7066] hover:bg-[#F3ECE1]"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <form onSubmit={handleSubmit} className="mt-5 space-y-4">
          <div className="grid gap-3 sm:grid-cols-2">
            <div>
              <label className="mb-1 block text-xs font-medium text-[#6B6158]">称呼</label>
              <input
                type="text"
                value={preferredName}
                onChange={(e) => setPreferredName(e.target.value)}
                className="w-full rounded-xl border border-[#E2D8CA] bg-[#FAF7F2] px-3 py-2 text-sm outline-none focus:border-[#5B7A69] focus:bg-white"
              />
            </div>
            <div>
              <label className="mb-1 block text-xs font-medium text-[#6B6158]">当前阶段</label>
              <input
                type="text"
                value={lifeStage}
                onChange={(e) => setLifeStage(e.target.value)}
                className="w-full rounded-xl border border-[#E2D8CA] bg-[#FAF7F2] px-3 py-2 text-sm outline-none focus:border-[#5B7A69] focus:bg-white"
              />
            </div>
          </div>

          <div>
            <label className="mb-1.5 block text-xs font-medium text-[#6B6158]">
              Youning 的相处气质
            </label>
            <div className="grid grid-cols-2 gap-2">
              <button
                type="button"
                onClick={() => setRelationStyle("senior_sister")}
                className={`rounded-xl border px-3 py-2 text-xs font-medium transition ${
                  relationStyle === "senior_sister"
                    ? "border-[#5B7A69] bg-[#EEF4F0] text-[#2F4E3E]"
                    : "border-[#E4DACD] bg-white text-[#574F46]"
                }`}
              >
                温暖通透的学姐
              </button>
              <button
                type="button"
                onClick={() => setRelationStyle("junior_sister")}
                className={`rounded-xl border px-3 py-2 text-xs font-medium transition ${
                  relationStyle === "junior_sister"
                    ? "border-[#D88563] bg-[#FDF1EB] text-[#9E4F2C]"
                    : "border-[#E4DACD] bg-white text-[#574F46]"
                }`}
              >
                灵动真诚的学妹
              </button>
            </div>
          </div>

          <div>
            <label className="mb-1.5 block text-xs font-medium text-[#6B6158]">沟通偏好</label>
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
                  className={`rounded-xl border px-2 py-2 text-xs font-medium transition ${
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

          <div>
            <label className="mb-1 block text-xs font-medium text-[#6B6158]">
              近期在意的议题（顿号或逗号分隔）
            </label>
            <input
              type="text"
              value={topicsText}
              onChange={(e) => setTopicsText(e.target.value)}
              placeholder="例如：考研还是工作、改善拖延、学会拒绝"
              className="w-full rounded-xl border border-[#E2D8CA] bg-[#FAF7F2] px-3 py-2 text-sm outline-none focus:border-[#5B7A69] focus:bg-white"
            />
          </div>

          <div>
            <label className="mb-1 block text-xs font-medium text-[#6B6158]">
              常提到的重要的人（顿号或逗号分隔）
            </label>
            <input
              type="text"
              value={keyPeopleText}
              onChange={(e) => setKeyPeopleText(e.target.value)}
              placeholder="例如：导师、室友小周、好朋友"
              className="w-full rounded-xl border border-[#E2D8CA] bg-[#FAF7F2] px-3 py-2 text-sm outline-none focus:border-[#5B7A69] focus:bg-white"
            />
          </div>

          <div>
            <label className="mb-1 block text-xs font-medium text-[#6B6158]">
              最近的成长小目标（顿号或逗号分隔）
            </label>
            <input
              type="text"
              value={goalsText}
              onChange={(e) => setGoalsText(e.target.value)}
              placeholder="例如：每周运动三次、完成毕业论文开题"
              className="w-full rounded-xl border border-[#E2D8CA] bg-[#FAF7F2] px-3 py-2 text-sm outline-none focus:border-[#5B7A69] focus:bg-white"
            />
          </div>

          <div className="rounded-2xl border border-dashed border-[#DFD5C7] bg-[#FAF7F2] p-3 text-xs text-[#887D72]">
            <div className="font-medium text-[#5E554C]">更多角色与体验 · 即将到来</div>
            <p className="mt-1 leading-relaxed">
              后续将逐步开放「学长」「年迈的长者」角色、多表情角色立绘与语音倾诉/朗读功能，当前专注打磨 Youning 的对话深度与温度。
            </p>
          </div>

          <div className="flex justify-end gap-2 pt-2">
            <button
              type="button"
              onClick={onClose}
              className="rounded-xl px-4 py-2 text-xs font-medium text-[#7A7066] hover:bg-[#F3ECE1]"
            >
              取消
            </button>
            <button
              type="submit"
              disabled={saving}
              className="rounded-xl bg-[#5B7A69] px-5 py-2 text-xs font-medium text-white transition hover:bg-[#4B6858] disabled:opacity-60"
            >
              {saving ? "保存中…" : "保存修改"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
