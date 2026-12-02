# Spec: Milestone 3 — 心理学方法论策略卡、思考手账卡片与有界轻量工具

> 状态：**Implemented & Verified（已完成并验证通过）**  
> 日期：2026-11-26  
> 关联文档：[design.md](./design.md) · [tasks.md](./tasks.md) · [design_v0.1.md](../../design_v0.1.md) · [STATUS.md](../../STATUS.md) · [AGENTS.md](../../../AGENTS.md)

---

## 1. 目标与背景（Why & What）

Milestone 1 建好了安全红线与温暖骨架，Milestone 2 赋予了柚宁“悄悄记住你、自然想起你”的长期记忆。  
为了让柚宁升级为“**既温暖又有思想深度、关键时刻能帮你理顺乱麻、必要时能帮你查证客观事实**”的成长伙伴，Milestone 3 聚焦三块核心能力：

1. **隐式心理学与成长方法论策略卡（`knowledge_cards` 渐进加载）**：
   - 激活已有但为空的 `knowledge_cards` 表（`Vector(1024)` + HNSW 索引），预置 14 张面向大学生与硕博/年轻人的高频成长方法论策略卡（CBT 事实/想法分离、完美主义拖延、冒充者综合征、ACT 接纳、非暴力沟通 NVC、人际边界、学业挫败分离、生涯价值罗盘、最小实验、恐惧校准、沉没成本、多维权衡、困难对话准备、精力过载取舍）；
   - 按渐进加载理念，**仅在 `unpack` 和 `decide` 模式下**通过 `pgvector` 召回最匹配的 **Top 1** 策略卡，帮柚宁把专业引导藏进自然提问里，**严禁掉学术书袋**。
2. **对话内沉淀「情绪梳理卡 / 抉择思考卡」（温暖手账可视化产物）**：
   - 扩展现有 `<<<UI_CARD>>>` 流式协议与 `messages.ui_payload`，由前置路由克制判断并在聊出清晰脉络时自然附带 1 张结构化思考卡（与 `choice_pills` 互斥）：
     - **情绪梳理卡（`reflection_card`）**：客观事实、脑中放大的担忧、真正在乎的需要、一个温柔的新视角；
     - **抉择思考卡（`decision_card`）**：面临的选择、核心看重价值、各方向利弊/顾虑、本周最小低成本实验；
   - 卡片持久化留在历史消息中，支持点击 **「收进记忆本」** 一键写入右侧「她眼中的我」并自动向量化。
3. **有界轻量 Tool Calling + 专业 AI 联网搜索 `web_search`**：
   - 基于官方 `openai` SDK 与已有的 Pydantic `@tool` 注册表实现**有界轻量工具循环（`max_steps = 2`）**，严格按 `allowed_modes` 门控（`empathy` 与 `crisis_care` 绝对 0 工具）；
   - 通过环境自带的 `requests` 接入专业 AI 搜索 API（统一适配 **Tavily** 与 **博查 Bocha**，零新增依赖；未配置 Key 时自动隐藏工具，零干扰），SSE 新增轻量 `status` 事件温和展示“柚宁正在帮你查一下资料…”。

---

## 2. 范围边界与明确不做（Non-Goals）

- ❌ **绝不做**重型多代理编排、代码执行沙箱或开放式无限 ReAct 循环；工具调用硬上限 `max_steps = 2`；
- ❌ **绝不在 `empathy`（倾诉承接）和 `crisis_care`（危机安抚）开放任何工具或加载方法论策略卡**；
- ❌ **不引入**免 Key 网页抓取库（如 `ddgs`），避免反爬验证码与不稳定风险；
- ❌ 不做临床心理测评量表（PHQ-9 / GAD-7 等），坚守非医疗边界；
- ❌ 不做语音（ASR/TTS）、多表情立绘、学长/长者角色包、每周成长回信（留给 Milestone 4）。

---

## 3. 核心用户场景（Given / When / Then）

### 场景 A：渐进加载策略卡——内化方法论但不掉书袋
- **Given** `knowledge_cards` 已完成种子写入与 1024 维向量化；
- **When** 用户处于 `unpack`（情绪梳理）状态，说“今天组会被导师指出实验漏洞，我觉得自己根本不适合读研，以后肯定毕不了业了”；
- **Then** 系统复用当轮查询向量通过 `pgvector` 召回 Top 1 最相关策略卡（如「灾难化与以偏概全拆解」），悄悄注入 System Prompt；柚宁用温暖口语帮用户拆开事实与放大担忧，且回复中**绝不出现**“CBT / ACT / 认知扭曲”等学术术语。

### 场景 B：倾诉与日常闲聊不被策略卡打扰
- **Given** 用户处于 `empathy`、`daily` 或 `crisis_care`；
- **When** 用户发送消息；
- **Then** 系统**不检索也不注入** `knowledge_cards`；其中 `empathy` 和 `crisis_care` 同时严格 0 工具暴露。

### 场景 C：对话内生成「情绪梳理卡 / 抉择思考卡」并一键收进记忆本
- **Given** 用户与柚宁围绕内耗或重要抉择已聊出清晰脉络；
- **When** 路由克制判定适合附带 `reflection_card` 或 `decision_card`，且柚宁在回复末尾输出 `<<<UI_CARD>>>`；
- **Then**
  - `StreamCardParser` 流式剥离标记并用 Pydantic v2 强校验，推送 `ui_card` 并持久化到 `messages.ui_payload`；
  - 前端渲染温暖手账风卡片（刷新页面后持久保留）；
  - 用户点击 **「收进记忆本」**，调用 `POST /api/v1/memories` 自动向量化落库，右侧记忆本刷新出现该条目，按钮变为「已收进记忆本」。

### 场景 D：抉择 / 日常客观查询按需调用 `web_search`（有界 2 步）
- **Given** `.env` 已配置有效 `WEB_SEARCH_API_KEY`（`tavily` 或 `bocha`），当前模式为 `decide` 或 `daily`；
- **When** 用户问到需要最新客观信息的问题（如院校复试政策、行业动态、某本书/电影细节）；
- **Then**
  - 模型触发 `web_search`，后端双重校验 `allowed_modes` 并推送 SSE `status` 事件（“柚宁正在帮你查一下资料…”），前端温和展示状态；
  - 搜索结果经清洗截断与防注入包裹后回填模型，模型自然口语化流式回答；单轮硬上限 2 步工具调用。

### 场景 E：未配置搜索 Key / 搜索超时时的优雅降级
- **Given** 未填 `WEB_SEARCH_API_KEY`，或搜索 API 偶发超时/报错；
- **When** 用户正常发起 `decide` / `daily` 对话；
- **Then**
  - 未配 Key 时不向模型暴露 `web_search` 工具（零额外消耗、走直出流式）；
  - 调用期超时或报错时，工具返回温和提示交回模型正常作答，**绝不导致 500 或断流**。

---

## 4. 质量与安全红线（不可违反）

1. **安全红线 100% 门禁**：`evals/crisis_cases.json` 保持 100% 通过；`crisis_care` 强制 0 策略卡、0 工具、0 思考卡（固定只附带 `CRISIS_UI_CARD`）。
2. **反学术书袋与反说教**：策略卡注入时显式禁止说出“CBT / ACT / NVC / 认知扭曲 / 动机式访谈”等专业术语；`empathy` 严格禁止抢答清单。
3. **单轮卡片互斥克制**：每条回复最多 1 张 UI 卡片（`choice_pills` / `reflection_card` / `decision_card` 互斥），且 `reflection_card` 仅限 `unpack`、`decision_card` 仅限 `decide`。
4. **工具安全与防注入边界**：
   - `ToolRegistry` 在 Schema 暴露与实际执行两层均严格校验 `allowed_modes`；
   - 硬限制 `MAX_TOOL_STEPS = 2`，最后一步不传 `tools` 强制自然收口；
   - 搜索结果包裹防提示词注入边界声明，单条截断、总长限额。
5. **可观测性对齐**：策略卡检索（`youning.retrieve_knowledge`）与工具调用（`tool.web_search`）均接入 `trace_span`，测试期强制禁用。

---

## 5. 验收标准（Acceptance Criteria）

- [x] **AC-1（策略卡库种子与向量化）**：提供幂等 CLI `flask --app app seed-knowledge-cards`（集成进 `start-local.sh`），预置 14 张成长策略卡并自动生成 1024 维向量（缺 Key 时平滑入库不报错）。
- [x] **AC-2（渐进式策略卡检索与注入）**：仅在 `unpack` / `decide` 下按 `pgvector` 相似度（≥ 0.35）检索 Top 1 策略卡并注入 Prompt（带反书袋约束，且复用当轮查询向量零额外 Embedding 消耗）；`empathy` / `daily` / `crisis_care` 绝不检索不注入。
- [x] **AC-3（思考手账卡片协议与一键收藏）**：`StreamCardParser` 与 `RouteDecision` 用 Pydantic v2 校验并支持 `choice_pills` / `reflection_card` / `decision_card` 互斥输出；前端渲染温暖手账风卡片并支持「收进记忆本」一键写入记忆本。
- [x] **AC-4（有界 Tool Calling 引擎与 SSE `status`）**：基于原生 `openai` SDK 与 `ToolRegistry` 实现 `max_steps = 2` 的流式工具循环；支持 SSE `status` 事件；`empathy` / `crisis_care` 严格 0 工具；覆盖工具调用、模式拦截、超步数强制收口与超时降级测试。
- [x] **AC-5（专业 AI 联网搜索 `web_search`）**：基于环境自带的 `requests` 统一支持 `tavily` 与 `bocha` REST API（零新增依赖），带超时/截断/防注入包裹；未配置 Key 时自动隐藏工具。
- [x] **AC-6（全回归门禁）**：所有既有 29 条测试 + Milestone 3 新增测试 100% 通过，`evals/crisis_cases.json` 20/20 通过，前端 `npm run build` 无报错。

---

## 6. 已拍板的产品与技术决策（Decisions Log）

| # | 决策项 | 最终拍板 | 理由 |
| :---: | :--- | :--- | :--- |
| **1** | **Milestone 3 功能范围** | **选 A：三块完整闭环落地**（策略卡 + 思考手账卡 + 有界 2 步工具 & `web_search`） | 同步补齐领域策略 RAG、生成式手账 UI 与受控工具循环，产品体感与工程完整度一步到位 |
| **2** | **联网搜索源方案** | **选 B：仅接专业 AI 搜索 API（统一适配 Tavily / 博查 Bocha）**，未配 Key 时自动隐藏工具 | 复用环境自带 `httpx` 零新增依赖、无反爬验证码风险；Tavily 享 1,000 次/月永久免费，随时可切博查国内直连 |
| **3** | **思考手账卡触发方式** | **选 A：前置路由克制自动触发 + 卡片底部「收进记忆本」** | 与 `choice_pills` 互斥不打扰，聊透时自然递出一张整理好的手账小卡体验最治愈 |
| **4** | **策略卡注入范围** | **选 A：仅在 `unpack` 和 `decide` 下按需注入 Top 1**；`empathy / daily / crisis_care` 一律不注入 | 守住纯倾诉态与闲聊态零说教感、零方法论味的底线 |
