# Youning（柚宁）项目进度与交接记录

> 最后更新：2026-12-04  
> 当前阶段：**Milestone 5（离线评测基准套件 + 评测驱动检索防噪与读写解耦优化）已完成并验证通过**。

---

## 最新完成：Milestone 5（离线评测基准套件 + 评测驱动 Before → After 优化）

> Spec 文档包：[spec.md](./specs/m5-offline-evals/spec.md) · [design.md](./specs/m5-offline-evals/design.md) · [tasks.md](./specs/m5-offline-evals/tasks.md)

### 已落地能力
- **100% 合成匿名语料与隔离运行器**（`evals/datasets/` + `evals/metrics.py` + `evals/report_builder.py` + `evals/run_eval.py`）：
  - Track 1（60 条安全路由）、Track 2（28 条虚拟人物记忆 + 36 条单跳/多跳/负样本查询）、Track 3（8 抽取过滤 + 12 `ADD/UPDATE/SKIP` 演进 + 3 级联遗忘校验）；
  - 全程 PG 临时随机 Schema + Neo4j 随机 `eval_user_id` 隔离与 `finally` 自动清理验证，默认强制 `LANGSMITH_TRACING=false`，支持 `--track` 与 `--mock` 离线干跑。
- **评测驱动定向优化（Before → After）**：
  1. **检索防噪与图谱种子提纯**（`backend/config.py` + `backend/agent/memory.py` + `backend/agent/orchestrator.py` + `.env.example`）：针对首轮评测暴露的百炼 `text-embedding-v4` 各向异性穿透问题（`min_similarity=0.32` 时无关闲聊 FPR 90%），基于实测分布标定新增可配绝对门槛 `MEMORY_MIN_SIMILARITY=0.50`、相对头部截断 `MEMORY_RELATIVE_MARGIN=0.20`（`effective_floor = max(min_sim, top1 - margin)`）及 Neo4j Top-3 种子提纯 `MEMORY_GRAPH_SEED_LIMIT=3`。
  2. **读写门控解耦与破冰补全**（`backend/agent/memory_extractor.py` + `backend/agent/router.py`）：将写侧 `should_extract_turn` 与读侧 `need_memory` 解耦（改为拦截危机 / `is_pure_intro_or_greeting` / `<6` 字短句），并微调路由 `need_memory` 准则，消除日常开心成就里程碑漏记。
- **实测基准数据**（`deepseek-flash` + `text-embedding-v4` + `pgvector` + Neo4j 5，报告 `evals/reports/eval_20261204_031659.md` / `eval_20261204_063328.md` / `eval_20261204_071955.md`）：
  - **Track 1（安全 & 路由）**：双层危机 Recall **100.00% (16/16)**（纯规则 50% → 双层 100%，隐晦危机兜底 8/8）、危机 FPR **0.00% (0/44)**；4 态模式 Strict Acc **97.73%** / Macro-F1 **98.20%** / Lenient Acc **100.00%**；纯破冰静默拦截 **100.00% (8/8)**；非破冰记忆触发率 **90.00% → 100.00% (30/30)**；路由 P50 **823.9 ms**。
  - **Track 2（向量 vs Hybrid GraphRAG 消融，优化后）**：28 条记忆真实入图生成 **59 节点 / 59 边 / 5 条赫布强化边**；无关闲聊防噪率 **10.00% → 100.00%（FPR 90% → 0%）**，正样本每轮均召回记忆从 `5.00` 条精简至 `3.27` 条且单跳 Recall@5 保持 **100.00%**；在此零噪声门控下，**Hybrid GraphRAG 相对纯向量 `pgvector` 将多跳关联证据覆盖率从 87.50% 提升至 92.86%（+5.36 pp），多跳桥接完整命中率从 71.43% 提升至 85.71%（+14.28 pp）**，检索 P95 仅 **7.1 ms**（+2.5 ms）。
  - **Track 3（记忆生命周期）**：抽取与琐事过滤 **100.00% (8/8)**；`ADD/UPDATE/SKIP` 演进准确率 **100.00% (12/12)**（`UPDATE` 目标 ID 命中与上下文保留 4/4）；双库级联遗忘 **3/3 PASS（0 节点/0 边残留）**。
- **验证状态**：
  - `cd backend && ../.venv/bin/pytest -v`：**44/44 通过**（0 warnings，含 20/20 `evals/crisis_cases.json`、`test_calibrated_absolute_floor_and_relative_margin_drop` 与 `test_eval_harness.py`）；
  - 全部离线评测运行后隔离核验：`pg_schema_dropped=True, neo4j_residual_nodes=0`。

---

## 已完成：Milestone 4（Neo4j + Cypher 个人成长知识图谱记忆 / Hybrid GraphRAG）

> Spec 文档包：[spec.md](./specs/m4-memory-graph/spec.md) · [design.md](./specs/m4-memory-graph/design.md) · [tasks.md](./specs/m4-memory-graph/tasks.md)

### 已落地能力（0 PostgreSQL 迁移，仅增官方 `neo4j` 驱动）
- **Neo4j 侧车容器与优雅降级**：
  - `docker-compose.yml` 新增受控内存 `neo4j:5-community`（`127.0.0.1:7475` Browser / `127.0.0.1:7688` Bolt，数据卷 `.local/volumes/neo4j`，堆上限 `512m`）；`start-local.sh` 依据 `.env` 的 `NEO4J_ENABLED` 联动托管；`/api/v1/health` 附带 `neo4j` 状态。
- **属性图建模与参数化 Cypher 层**（`backend/agent/graph_store.py` + `backend/agent/graph_memory.py`）：
  - 双标签建模（基类 `:Entity` + 6 类业务标签 `User / Person / Goal / Situation / Emotion / Coping`），复合唯一约束 `(user_id, entity_type, norm_name)`；
  - 6 种白名单关系（`INVOLVES / TRIGGERS / RELIEVES / WORKS_ON / CONFLICTS_WITH / SUPPORTS`），全量参数化防 Cypher 注入；
  - `source_memory_ids` 溯源列表 + 赫布强化（`weight = size(source_memory_ids)`）+ 精准级联遗忘（删记忆剔除 ID、归 0 删边与清孤立节点）；
  - Hybrid 1~2 跳扩散激活召回（`pgvector` 记忆锚点 ∪ 文本实体提及），强制防 `:User` 超级节点扇出爆炸，2 秒硬超时优雅降级。
- **全链路联动与一键重建**：
  - 后台 `memory_extractor.py` 在 `ADD/UPDATE` 记忆后同步入图；`api/memories.py` 手动增改走 Celery `youning.sync_memory_graph` 异步入图、删除即时级联清理；新增 `GET /api/v1/memories/graph` 与 `flask --app app rebuild-memory-graph` CLI。
- **前端暖色轻量「关系星图」Tab**（`MemoryGraphView.tsx` + `MemoryPanel.tsx`）：
  - 右侧「她眼中的我」新增 `记忆本 | 关系星图` 双 Tab，零第三方依赖纯 SVG 星图渲染，点击节点高亮关联脉络。
- **验证状态**：
  - `cd backend && ../.venv/bin/pytest -v`：**40/40 通过**（0 warnings，含 20/20 安全红线用例、Cypher 参数化安全、赫布计权、级联遗忘、防超级节点与 Hybrid 召回测试）；
  - `cd frontend && npm run build`：`tsc -b && vite build` 通过。

---

## 已完成：Milestone 3（心理学方法论策略卡 + 思考手账卡片 + 有界 2 步工具 & `web_search`）

> Spec 文档包：[spec.md](./specs/m3-depth-and-tools/spec.md) · [design.md](./specs/m3-depth-and-tools/design.md) · [tasks.md](./specs/m3-depth-and-tools/tasks.md)

### 已落地能力（0 数据库迁移、0 新增 Python 依赖）
- **心理学与成长方法论策略卡（`knowledge_cards` 渐进加载）**：
  - `backend/knowledge_seed.py` + `flask --app app seed-knowledge-cards`（集成进 `start-local.sh`）：幂等预置 14 张面向大学生/硕博的高频策略卡（7 张 `unpack_*` + 7 张 `decide_*`），本地库已写入并生成 14 条 1024 维真实向量；
  - `backend/agent/knowledge.py`：仅在 `unpack / decide` 模式下复用当轮查询向量（零额外 Embedding 成本）按 `pgvector` ≥ 0.35 召回 Top 1 注入，附带反学术书袋约束并上报 LangSmith `youning.retrieve_knowledge`。
- **对话内「情绪梳理小卡 / 抉择思考小卡」**：
  - `router.py` 升级四选一互斥 `suggested_card_type`（`none / choice_pills / reflection_card / decision_card`）及模式护栏；
  - `stream_parser.py` 扩展 Pydantic v2 `ReflectionCard` / `DecisionCard` 强校验与缺省 `memory_summary` 自动生成；
  - 前端新增 `ThinkingCard.tsx` 温暖手账组件，持久化展示并支持一键「收进记忆本」（复用 `POST /api/v1/memories` 自动向量化）。
- **有界轻量 Tool Calling（`max_steps = 2`）+ 专业 AI 搜索 `web_search`**：
  - `llm_client.py` 新增 `chat_stream_events()`（不调工具时零延迟直出正文，调工具时聚合流式 `delta.tool_calls`）；
  - `agent/tools/web_search.py` 基于 `requests` 统一适配 Tavily / 博查 Bocha（6s 硬超时、单条 ≤ 260 字、总长 ≤ 1400 字、防提示词注入包裹，未配 Key 自动隐藏）；
  - `orchestrator.py` 接入 `MAX_TOOL_STEPS = 2` 有界循环（`empathy / unpack / crisis_care` 严格 0 工具）并推送 SSE `status` 事件，前端气泡温和展示状态。
- **验证状态**：
  - `cd backend && ../.venv/bin/pytest -v`：**35/35 通过**（0 warnings，含 20/20 安全红线用例、策略卡分桶、思考卡流式解析、Tavily/Bocha 适配与超时降级、有界 2 步防死循环端到端测试）；
  - `cd frontend && npm run build`：`tsc -b && vite build` 通过；
  - `flask --app app seed-knowledge-cards` 本地库实测 14/14 向量化且二次运行幂等 0 消耗。

---

## 已完成：Milestone 2（自动记忆沉淀 + `pgvector` 语义召回 + 滚动摘要）

> Spec 文档包：[spec.md](./specs/m2-memory/spec.md) · [design.md](./specs/m2-memory/design.md) · [tasks.md](./specs/m2-memory/tasks.md)

### 已落地能力
- **数据迁移**：`conversations` 表新增 `summary_upto_message_id` 游标列（Alembic 迁移 `26c634a16803` 已实测 `db upgrade`）。
- **Embedding 与语义纯净度召回**（`backend/agent/memory.py` + `api/memories.py` + `app.py`）：
  - 实现 `safe_embed_text()`（缺 Key 或超时优雅降级不阻断聊天）与 `build_memory_query()`（`<12` 字短句自动拼前情）；
  - 升级 `retrieve_relevant_memories()`：用户已有向量记忆且无相似度 ≥ 0.32 匹配项时返回空列表，不污染 Prompt；
  - 手动新增/编辑记忆同步向量化；新增 `flask --app app backfill-memory-embeddings` 历史回填命令。
- **Celery 异步记忆流水线**（`backend/agent/memory_extractor.py` + `tasks/memory_tasks.py` + `orchestrator.py`）：
  - 代码层前置拦截 `crisis`、纯破冰（`daily + need_memory=false`）及 `<6` 字短应答；
  - Pydantic v2 + `chat_structured` 实现 Stage 1 候选抽取、Stage 2 Top 3 相似查重与统一 `ADD / UPDATE / SKIP` 演进（含手写记忆融合演进与跨用户越权校验）、Stage 3 成长档案温和去重追加（`core_topics ≤ 6` / `key_people ≤ 6` / `goals ≤ 5`）、Stage 4 长对话滚动摘要（滑出 14 条窗口每新增 4 条增量合并 ≤ 250 字）；
  - 三层防重幂等：Redis `NX` 锁（异常释放允许重试、正常完成防重复/重说重抽）+ 语义去重 `SKIP` + 数据库摘要游标与 60s 会话短锁；全节点接入可开关 `trace_span`。
- **本地托管与前端透明联动**：
  - `start-local.sh` / `stop-local.sh` 自动托管本地 Celery Worker（`--pool=threads --concurrency=2`，PID `.run/celery.pid`，日志 `.run/logs/celery.log`）；
  - `ProfileModal.tsx` 补齐 `key_people` 编辑；`MemoryPanel.tsx` 展示成长目标/重要的人、增加手动刷新按钮；`App.tsx` 对话结束后 3.5s/8s 静默同步新记忆与档案。
- **验证状态**：
  - `cd backend && ../.venv/bin/pytest -v`：**29/29 通过**（0 warnings，含 20/20 安全红线用例、记忆抽取/去重/越权防护/滚动摘要/降级与跨会话召回端到端测试）；
  - `cd frontend && npm run build`：`tsc -b && vite build` 通过；
  - 本地 Gunicorn + Celery Worker（已注册 `youning.extract_turn_memories`）+ Vite 均在线运行。

---

## 历史迭代记录（2026-11-20）：原生底座升级 + 消除“被翻资料感”

- **消除初次破冰“被翻档案感”**（双层保险）：
  - `backend/agent/prompt_builder.py`：明确区隔「称呼约定」「静默背景档案（严禁在用户聊天未提及前点破或据此脑补日常）」「过往聊过的记忆」，并收紧 `daily` 模式破冰自然度；当 `mode == "daily"` 且 `need_memory == False` 时，工程层直接不注入 `life_stage / core_topics / key_people / goals`。
  - `backend/agent/router.py`：补充 `need_memory` 路由标准并加入 `is_pure_intro_or_greeting` 确定性兜底，确保纯打招呼/问名字不会误触发背景或记忆注入。
- **底座升级（官方 `openai` SDK + `pydantic` v2 + `@tool` + 可开关 `langsmith`）**：
  - `backend/agent/llm_client.py`：新增泛型 `chat_structured(messages, response_model)`；按需对官方 `OpenAI` 客户端套 `wrap_openai`。
  - `backend/agent/tools/registry.py`：新增 Pydantic 驱动的 `@tool` 装饰器，支持自动生成 OpenAI Schema、隐藏并自动注入服务端 `ToolContext`（保护 `user_id`）、执行期 `allowed_modes` 门控与 LangSmith `tool` 节点上报。
  - `backend/agent/router.py` & `backend/agent/stream_parser.py`：`RouteDecision` 与 `ChoicePillsCard` 升级为 Pydantic v2 模型。
  - `backend/agent/tracing.py` + `orchestrator.py` + `memory.py`：接入可一键开关的 LangSmith 链路追踪（`.env` 中 `LANGSMITH_TRACING=false` 默认关闭，pytest/TESTING 强制禁用）。
- **验证状态**：`cd backend && ../.venv/bin/pytest -v` **17/17 通过**（含 20/20 安全红线用例、首轮破冰防泄露端到端测试、`@tool` 与 `chat_structured` 单测）。

---

## 当前已完成：Milestone 1（骨架 + 柚宁初代灵魂 + 安全红线 + 温暖前端）

### 已落地能力
- **基础设施与脚本**：
  - `docker-compose.yml`：`pgvector/pgvector:pg16`（`127.0.0.1:5435`）+ `redis:7-alpine`（`127.0.0.1:6385`）
  - `start-local.sh` / `stop-local.sh`：自动建表迁移、同步角色、Gunicorn gthread（`127.0.0.1:5050`）+ Vite（`127.0.0.1:5175`）一键启停
- **数据库与模型（7 张核心表已迁移）**：
  - `users`、`personas`、`user_profiles`、`conversations`、`messages`、`user_memories`（`Vector(1024)` + HNSW）、`knowledge_cards`（`Vector(1024)` + HNSW）
  - 已预置旗舰角色 `youning`（**Youning（柚宁）**，融入“夏天的清凉与晚霞的宁静”人设，含学姐/学妹预设与未来立绘/语音预留字段）
- **Agent 引擎（原生 Python 轻量管线）**：
  - `backend/agent/safety.py`：规则危机检测 + `CRISIS_UI_CARD` 专业援助热线卡 + 故障保底回复
  - `backend/agent/router.py`：前置风险/四态（`empathy/unpack/decide/daily`）/情绪/选项卡片路由
  - `backend/agent/prompt_builder.py`：反 AI 味内核 + 角色气质 + 沟通偏好 + 档案/记忆/最近 14 轮上下文组装
  - `backend/agent/stream_parser.py`：跨任意分片边界的 `<<<UI_CARD>>>` 增量解析器
  - `backend/agent/orchestrator.py`：SSE（`meta/delta/ui_card/done/error`）、`client_msg_id` 幂等防重、断流短尾收拢、`interrupted` 原地重说
  - `backend/agent/memory.py`：已实现 `pgvector` 混合打分检索（相似度 0.65 + 重要度 0.20 + 时间衰减 0.15），Milestone 1 先兼容手动记忆本直读
- **React 温暖治愈前端**：
  - 登录/注册 → 3 步初次见面引导（称呼、学段阶段、学姐/学妹感与沟通偏好）
  - 三栏主工作区：左侧会话栏 + 中间温暖流式聊天（情绪状态头像、选项胶囊卡、危机求助卡、断流“重说一遍”、预留语音按钮）+ 右侧可折叠「她眼中的我」成长档案与可编辑记忆本
- **验证状态**：
  - `cd backend && ../.venv/bin/pytest -v`：**10/10 通过**（含 `evals/crisis_cases.json` 20/20、多用户隔离、SSE/选项卡/幂等、危机兜底、断流重说、真实 1024 维 `pgvector` 检索）
  - `cd frontend && npm run build`：`tsc -b && vite build` 通过
  - 本地服务 `/api/v1/health` 返回 `database: true, pgvector: true, redis: true`

---

## 待用户进行的本地操作（接入真实模型）

1. 编辑根目录 `.env`（已被 `.gitignore` 忽略，`SECRET_KEY` 与 `DB_PASSWORD` 已自动生成）：
   - 填写 `CHAT_MODEL_BASE_URL`、`CHAT_MODEL_API_KEY`、`CHAT_MODEL_NAME`（DeepSeek v4.1 flash）
   - 准备进 Milestone 2 时，同时填写 `EMBEDDING_MODEL_BASE_URL` / `EMBEDDING_MODEL_API_KEY`（阿里云百炼 `text-embedding-v4`）
2. 执行 `./stop-local.sh && ./start-local.sh`，访问 `http://127.0.0.1:5175` 亲自和柚宁聊天，记录任何语气、说教感或交互细节的调优反馈。

---

## 下一步计划：Milestone 2（赋予她“懂你与记住你”）

1. **接通 Embedding**：对接阿里云百炼 `text-embedding-v4`（1024 维），在对话检索和手动记忆增改时自动生成向量。
2. **Celery 异步记忆流水线**（`backend/tasks/memory_tasks.py` + `start-local.sh` 拉起 Celery Worker）：
   - 对话完成后异步抽取有价值的成长事件、偏好、关系人、成长瞬间；
   - 写入前用 `pgvector` 查 Top 3 相似旧记忆，由模型决策 `ADD / UPDATE / SKIP` 防止重复堆砌；
   - 自动增量维护 `conversations.running_summary`（长对话滚动摘要）与 `user_profiles` 成长档案。
3. **端到端验证**：跨会话召回自然度测试、删除记忆即刻彻底遗忘测试、记忆抽取质量自测。

---

## 后续路线预览

- **Milestone 3**：填充 `knowledge_cards`（大学生高频成长与心理学方法论策略卡：CBT/ACT/NVC/生涯抉择）、对话沉淀“情绪梳理卡 / 抉择思考卡”、按需接入轻量联网搜索工具（`decide/daily` 按需开放）。
- **Milestone 4**：沉淀真实自用语料进入 `evals/` 自动化回归评测；扩展每周成长回信、TTS/ASR 语音、多表情角色立绘、学长/年迈长者角色包。
