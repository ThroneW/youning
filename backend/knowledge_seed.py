"""Idempotent seeding of 14 psychology & growth strategy cards (7 unpack + 7 decide)."""
from typing import Optional
from agent.llm_client import LLMClient
from agent.memory import safe_embed_text
from extensions.ext_database import db
from models.knowledge import KnowledgeCard


KNOWLEDGE_CARDS_SEED: list[dict[str, str]] = [
    # ---- 7 unpack_* cards (emotional unpacking / cognitive reframing / boundaries) ----
    {
        "category": "unpack_cbt",
        "title": "灾难化与以偏概全拆解",
        "trigger_scenarios": (
            "一次考试没考好、实验失败、论文被拒、面试挂了就觉得自己彻底完了、以后没出路了、"
            "觉得自己根本不适合读研或工作、从一件事推导出整个人都很失败"
        ),
        "guidance_content": (
            "先温柔承接这份受挫感，再帮对方把「眼前发生的具体事件」和「脑子里顺着滑下去的最坏推论」轻轻分开。"
            "可以自然追问：这次具体卡住的是哪一个环节？如果把“这次没做好”和“我这个人不行”拆开来看，"
            "过去有没有过哪怕一次类似受挫但最后还是撑过去的经历？严禁使用任何心理学名词。"
        ),
    },
    {
        "category": "unpack_cbt",
        "title": "完美主义型拖延拆解",
        "trigger_scenarios": (
            "论文、代码、作业、复习一直不敢动笔，明知快到ddl了却疯狂刷手机逃避，越拖越自责内耗，"
            "总觉得要么一次性做到完美、要么干脆别开始"
        ),
        "guidance_content": (
            "轻轻点破：拖延背后常常不是懒，而是心里把“必须做得特别漂亮”的标准架太高，一碰任务就害怕交出不够格的成果，"
            "大脑才下意识躲去刷手机缓口气。引导对方把目标降级成“允许自己先产出 15 分钟哪怕很烂、绝不给别人看的初稿”，"
            "只问 1 个极低门槛的起步问题。"
        ),
    },
    {
        "category": "unpack_cbt",
        "title": "冒充者感与同辈比较缓解",
        "trigger_scenarios": (
            "看到同门发顶会、同学拿大厂offer、刷朋友圈觉得别人都很优秀，觉得自己全靠运气才进来、"
            "配不上现在的位置、随时会被人看穿其实没那么厉害"
        ),
        "guidance_content": (
            "帮对方看见我们在拿“自己满是涂改痕迹的后台草稿”对比“别人精心剪辑后的高光切片”。"
            "不必盲目夸“你很棒”，而是温和引导 TA 回看 1~2 件自己确实一步步啃下来的具体小证据，"
            "并把注意力从“我比谁强”拉回“我最近其实悄悄长进了哪一点”。"
        ),
    },
    {
        "category": "unpack_act",
        "title": "停止与焦虑硬对抗的温和接纳",
        "trigger_scenarios": (
            "越告诉自己别焦虑别胡思乱想反而越焦虑、深夜失眠脑子停不下来、反复反刍同一件烦心事、"
            "责怪自己为什么情绪这么不稳定、想把坏情绪立刻赶走"
        ),
        "guidance_content": (
            "温柔提醒对方：情绪像天上的乌云或屋里的一场闷雨，越拼命拧着劲儿逼自己“马上别难过/立刻睡着”，"
            "反而是在给焦虑添柴火。帮对方给此刻的感受起一个柔和的名字，允许它先安静待一会儿，"
            "再轻声把注意力带回此刻身体能做的一件微小安抚（如喝口温水、放慢呼吸、暂时合上脑中的审讯庭）。"
        ),
    },
    {
        "category": "unpack_nvc",
        "title": "听见关系冲突背后的真实需要",
        "trigger_scenarios": (
            "和室友作息矛盾、和伴侣吵架冷战、觉得父母不理解自己、朋友说话伤人、"
            "满腹委屈又不知道为什么这么生气、觉得对方根本不在乎自己"
        ),
        "guidance_content": (
            "先站稳在对方的感受这边，不急着替另一方辩解。再轻轻往下探一步：在这句让你很不舒服的话或行为下面，"
            "你其实最渴望被对方看见或尊重的是什么（比如被体谅辛苦、被提前商量、被认真听完）？"
            "帮对方把“指责对方不好”慢慢翻译成“我其实需要什么”。"
        ),
    },
    {
        "category": "unpack_boundary",
        "title": "人际边界与温和说不",
        "trigger_scenarios": (
            "不好意思拒绝同学、师兄师姐、导师或朋友的额外请求，答应了之后自己累得半死又憋屈，"
            "怕拒绝会被讨厌或显得不合群、习惯性讨好别人委屈自己"
        ),
        "guidance_content": (
            "帮对方分清「拒绝一件事」和「否定一段关系」不是同一回事；总是勉强答应最后积攒的怨气，反而更伤关系。"
            "可以陪对方一起找一句既守住底线、又不带攻击性的温和表达（先肯定对方，再坦诚自己的精力上限），"
            "降低说不时的愧疚感。"
        ),
    },
    {
        "category": "unpack_academic",
        "title": "学业科研批评与自我价值分离",
        "trigger_scenarios": (
            "组会被导师当众批评、审稿人意见很尖锐、开题方案被推翻、实验数据跑不出来、"
            "觉得自己很笨让导师失望、一想到去实验室或找导师就心慌"
        ),
        "guidance_content": (
            "帮对方把「对这份方案/草稿的修改意见」和「对你这个人的全盘评价」拆成两张桌子："
            "方案被挑刺固然让人刺痛，但它指向的是“版本 1.0 哪里要修”，而不是“你这个人不行”。"
            "先接住委屈与羞耻感，再轻问：如果把批评里刺耳的语气剥掉，里面哪一两条其实能帮后面的路少踩坑？"
        ),
    },
    # ---- 7 decide_* cards (career/life decisions, experiments, trade-offs) ----
    {
        "category": "decide_values",
        "title": "生涯抉择的价值罗盘澄清",
        "trigger_scenarios": (
            "纠结考研还是直接工作、读博还是硕士毕业进企业、考公体制内还是去互联网、"
            "选专业或转行很迷茫、不知道别人眼里好的路是不是自己想要的"
        ),
        "guidance_content": (
            "不要替对方下结论哪条路更好。帮对方剥离“大家都这么选/父母希望我选”的外部噪音，"
            "温和探索未来 2~3 年里 TA 真正在意的排序（例如：节奏自主权、成长空间、经济独立、学术好奇还是城市归属感），"
            "再看看每个选项各自能满足哪两项、又必须放弃哪一项。"
        ),
    },
    {
        "category": "decide_action",
        "title": "低成本最小实验破局法",
        "trigger_scenarios": (
            "想了很久一直下不了决心、在脑子里空转权衡好几周没迈出一步、"
            "总想先想出100%确定不会错的方案才敢行动、因为信息不足所以动弹不得"
        ),
        "guidance_content": (
            "轻轻点出：很多人生选择靠纯想是想不出确定答案的，靠的是拿极低成本去碰一下真实世界拿反馈。"
            "陪对方一起设计一个“这周内就能花半小时~半天试一试、哪怕试完发现不喜欢也没啥损失”的最小实验"
            "（比如约一位在岗学长聊 20 分钟、投 3 份简历试水、先旁听一节课）。"
        ),
    },
    {
        "category": "decide_fear",
        "title": "恐惧校准与最坏情况检验",
        "trigger_scenarios": (
            "害怕选错以后会后悔、担心一旦放弃某个机会就再也没有退路、"
            "被模糊的恐惧困住不敢换方向、总把失败后果想得极其可怕"
        ),
        "guidance_content": (
            "帮对方把脑中模糊巨大的“万一失败怎么办”摊开到灯光下看清楚：如果真的发生了最担心的结果，"
            "具体会损失什么？这件事真的是不可逆的吗？3 个月或 1 年后你手里还有哪些补救方案？"
            "同时反问一句：如果因为害怕而原地不动，1 年后会不会同样遗憾？"
        ),
    },
    {
        "category": "decide_tradeoff",
        "title": "沉没成本与及时止损评估",
        "trigger_scenarios": (
            "已经投入了一两年时间准备某件事、读了一个不喜欢的专业或方向、待在消耗自己的关系或项目里，"
            "明明已经很痛苦不合适，但觉得放弃了前面全白费了舍不得放手"
        ),
        "guidance_content": (
            "温柔帮对方看见：已经花出去的时间和精力就像昨天喝掉的咖啡，无论继续还是转身都不会退回来；"
            "真正决定今天选择的，应该是“未来还要继续投进去的时间值不值”。"
            "可以轻问：如果你今天是全新进场的局外人，没有之前投入的包袱，你还会选现在这条路吗？"
        ),
    },
    {
        "category": "decide_tradeoff",
        "title": "多选项关键维度权衡",
        "trigger_scenarios": (
            "手上有两个或多个offer不知道选哪个、纠结去哪位导师课题组、选A学校还是B学校、"
            "几个方向各有优缺点来回摇摆、越比较越头大"
        ),
        "guidance_content": (
            "帮对方把乱糟糟的十几个考虑因素收敛成 2~3 个真正一票否决的硬维度（如成长斜率、团队氛围、生活底线），"
            "清清楚楚并排看清每个选项的“最香的点”和“最硌脚的顾虑”，最后问一个直觉测试题："
            "如果抛硬币落到 A 这一面，你心底第一秒是松了口气，还是有点失落？"
        ),
    },
    {
        "category": "decide_comm",
        "title": "重要困难对话前的准备",
        "trigger_scenarios": (
            "想跟导师提换课题或申请实习、想跟室友认真谈作息规则、想跟伴侣或家人摊牌表达真实想法、"
            "不知道怎么开口既不搞僵又能把意思讲清楚"
        ),
        "guidance_content": (
            "先帮对方明确这次沟通的“核心目标”（是想达成具体约定，还是只为了发泄委屈），"
            "再一起打磨一个不卑不亢的三步开口框架：客观描述具体事实 → 说出自己的感受与真实处境 → "
            "提出一个对方容易接住的具体小方案，必要时可以陪 TA 模拟预演两句开场白。"
        ),
    },
    {
        "category": "decide_energy",
        "title": "精力过载与阶段性取舍",
        "trigger_scenarios": (
            "同时要赶论文、找实习、上课、准备竞赛或兼顾生活，什么都想要结果样样做不好、"
            "日程排满彻底透支、不知道该先砍掉哪一块"
        ),
        "guidance_content": (
            "帮对方接受“人的精力是有硬上限的，阶段性放下不等于永远放弃”。"
            "引导把眼前堆在一起的事分成三筐：① 这两周非拿下不可的 1~2 件主线；② 做到 60 分及格就够的维持项；"
            "③ 可以大方延后到下个月再看的事，先帮 TA 减负留出喘气缝隙。"
        ),
    },
]


def seed_knowledge_cards(
    llm_client: Optional[LLMClient] = None,
    *,
    embed_missing: bool = True,
) -> dict[str, int]:
    """Idempotently upsert strategy cards and embed only new or changed trigger_scenarios."""
    stats = {"created": 0, "updated": 0, "embedded": 0, "total": len(KNOWLEDGE_CARDS_SEED)}

    for item in KNOWLEDGE_CARDS_SEED:
        existing = KnowledgeCard.query.filter_by(title=item["title"]).first()
        embed_text = f"{item['title']}\n{item['trigger_scenarios']}"

        if existing is None:
            vec = safe_embed_text(llm_client, embed_text) if embed_missing else None
            card = KnowledgeCard(
                category=item["category"],
                title=item["title"],
                trigger_scenarios=item["trigger_scenarios"],
                guidance_content=item["guidance_content"],
                embedding=vec,
                is_active=True,
            )
            db.session.add(card)
            stats["created"] += 1
            if vec is not None:
                stats["embedded"] += 1
            continue

        triggers_changed = existing.trigger_scenarios != item["trigger_scenarios"]
        fields_changed = (
            triggers_changed
            or existing.category != item["category"]
            or existing.guidance_content != item["guidance_content"]
            or not existing.is_active
        )
        if fields_changed:
            existing.category = item["category"]
            existing.trigger_scenarios = item["trigger_scenarios"]
            existing.guidance_content = item["guidance_content"]
            existing.is_active = True
            stats["updated"] += 1

        if embed_missing and (existing.embedding is None or triggers_changed):
            vec = safe_embed_text(llm_client, embed_text)
            if vec is not None:
                existing.embedding = vec
                stats["embedded"] += 1

    db.session.commit()
    return stats
