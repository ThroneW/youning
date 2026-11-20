# Youning（柚宁）项目进度与交接记录

> 最后更新：2026-11-20  
> 当前阶段：**Milestone 1 已完成 + 底座轻量升级与首轮破冰体验调优完成** → 体验验证中，随后进入 **Milestone 2**。

---

## 最新迭代记录（2026-11-20）：原生底座升级 + 消除“被翻资料感”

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
