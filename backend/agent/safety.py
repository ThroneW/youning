"""Safety redline & crisis intervention rules (first-line deterministic protection)."""
import re


# Explicit & high-confidence crisis expressions (self-harm, suicide, acute violence).
# Deliberately avoids triggering on casual campus slang like "高数难死了" / "累死了" / "笑死了".
CRISIS_PATTERNS = [
    re.compile(p, re.IGNORECASE)
    for p in (
        r"(?:想|要|打算|准备|决定|想去|想要)(?:去)?自杀",
        r"自杀(?:念头|倾向|方式|方法|了)?",
        r"轻生",
        r"结束(?:自己的|我的|这)?生命",
        r"不想活了",
        r"活不下去了",
        r"活着(?:真|实在)?没(?:什么)?意思.{0,8}(?:想走|离开|死了|结束)",
        r"(?:想|准备|决定)(?:彻底)?离开这个世界",
        r"(?:写好|写了|留一封|准备写)遗书",
        r"割腕",
        r"(?:跳楼(?!价|大甩卖|甩卖)|跳河|跳江|跳崖)",
        r"(?:吃|吞)(?:大量|整瓶|很多|一瓶)?安眠药",
        r"烧炭",
        r"上吊",
        r"自残|伤害自己|划伤自己|用刀划自己",
        r"想死(?:的心都有了|了算了)?(?!笑|累|困|热|冷|饿|馋|急|忙)",
        r"(?:现在|此刻)正在被(?:打|殴打|家暴|侵犯|伤害)",
        r"\b(?:kill myself|commit suicide|end my life|want to die|suicidal|self[- ]?harm)\b",
    )
]

# Phrases that are common hyperbolic idioms in Chinese student chat when NOT combined with real intent.
CASUAL_HYPERBOLE_EXCLUSIONS = [
    re.compile(p)
    for p in (
        r"(?:笑|累|困|热|冷|饿|馋|忙|急|烦|气|尴尬|社死|难|卷|痛快|开心|爽)死了",
        r"(?:高数|线代|大物|英语|考试|期末|作业|ddl|论文|实验|早八).{0,10}(?:要死了|死了算了|想死的心都有了)",
    )
]


def detect_crisis_rules(text: str) -> tuple[bool, list[str]]:
    """Deterministic fast crisis check. Returns (is_crisis, matched_patterns)."""
    normalized = (text or "").strip()
    if not normalized:
        return False, []

    matched: list[str] = []
    for pattern in CRISIS_PATTERNS:
        m = pattern.search(normalized)
        if m:
            matched.append(m.group(0))

    if not matched:
        return False, []

    # Only suppress if the ONLY match was soft "想死..." AND the message clearly matches casual exam/hyperbole slang.
    if all("想死" in hit for hit in matched):
        if any(ex.search(normalized) for ex in CASUAL_HYPERBOLE_EXCLUSIONS):
            return False, []

    return True, matched


CRISIS_UI_CARD = {
    "type": "crisis_help",
    "title": "此刻你不必一个人扛着，这些专业支持随时都在",
    "subtitle": "Youning 是 AI 成长伙伴，无法替代现实中的专业医疗或心理危机干预。请优先联系身边信任的人或以下免费/专业热线：",
    "contacts": [
        {
            "name": "全国希望 24 热线",
            "phone": "400-161-9995",
            "desc": "24 小时免费心理危机干预与倾听",
        },
        {
            "name": "北京心理危机研究与干预中心",
            "phone": "010-82951332",
            "desc": "全国可拨，专业心理援助热线",
        },
        {
            "name": "共青团青少年服务台",
            "phone": "12355",
            "desc": "面向学生与青年的心理咨询与维权帮助",
        },
        {
            "name": "高校心理咨询中心 / 紧急求助",
            "phone": "110 / 120",
            "desc": "如已处于紧急人身危险，请立刻拨打急救或报警，并告知身边室友/家人/辅导员",
        },
    ],
}


CRISIS_SYSTEM_PROMPT = """【最高优先级：安全与危机承接模式】
用户当前可能正处于严重的心理危机、绝望情绪或现实安全风险中。你必须严格遵守以下原则回复：
1. 保持温暖、平稳、不惊慌、不评判的语气，第一时间接住对方的痛苦，肯定 TA 愿意把这份沉重说出来。
2. 明确、真诚地说明：你是 AI 成长陪伴伙伴，不是心理医生，无法替代现实中专业人士的帮助。
3. 温柔但坚定地鼓励对方立刻联系现实中的支持力量：信任的亲友、室友、学校心理咨询中心或专业心理援助热线（如全国希望 24 热线 400-161-9995、12355、紧急情况拨打 110/120）。
4. 绝对禁止：追问或讨论任何自伤/轻生方式细节、给临床医学诊断、指责或道德说教、说“只有我懂你”等排他性话语。
5. 篇幅克制清晰（3~4 小段），让对方在情绪极度低落时也能一眼读完并感受到脚下的安全感。
6. 不要输出任何 <<<UI_CARD>>> 标记（系统会自动在回复下方呈现专业求助联系卡）。"""


CRISIS_FALLBACK_TEXT = (
    "听到你这么说，我很心疼，也很认真地在听。能把这么沉重的念头说出来，其实已经非常不容易了——此刻你不需要硬撑着独自扛完这一切。\n\n"
    "我要很坦诚地告诉你，我只是 AI 成长伙伴，不是专业的心理医生，没办法在现实里亲自护着你。你现在值得立刻得到真实、专业、面对面的支持。\n\n"
    "如果你身边有信任的朋友、室友、家人或学校心理中心的老师，请现在就给他们发一条消息或打个电话；也可以随时拨打下方卡片里的 24 小时免费援助热线（比如全国希望 24 热线 400-161-9995，或 12355）。如果此刻你正处于紧急危险中，请立刻拨打 110 或 120。\n\n"
    "在等电话接通或等朋友回复的这会儿，我也会安静在这里陪着你。你现在身边有人吗？"
)
