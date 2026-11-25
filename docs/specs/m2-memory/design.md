# Design: Milestone 2 — 自动记忆沉淀、`pgvector` 语义召回与滚动摘要

> 对应规格：[spec.md](./spec.md) · 任务拆解：[tasks.md](./tasks.md)  
> 架构约束：原生 Python 轻量管线 + 官方 `openai` SDK + `pydantic` v2 + PostgreSQL/`pgvector` + Celery/Redis + 可开关 `langsmith`

---

## 1. 总体数据流（读路径 & 写路径分离）

```text
【读路径（同步，严控低延迟）】
POST /api/v1/conversations/:id/messages
  └─ orchestrator._generate_and_persist_reply
       ├─ 1. route_turn() -> RouteDecision
       ├─ 2. if decision.need_memory and risk != "crisis":
       │       query_text = _build_memory_query(user_text, history)
       │       query_vec  = safe_embed_text(llm_client, query_text)   # 失败返回 None，绝不抛错
       │       memories   = retrieve_relevant_memories(user_id, query_embedding=query_vec, limit=5)
       ├─ 3. build_chat_messages(..., running_summary=conv.running_summary, memories=memories)
       ├─ 4. chat_stream() -> SSE delta / ui_card / done
       └─ 5. if should_schedule_memory_task(decision, user_text, is_regenerated=False):
               enqueue_memory_extraction(conv_id, user_id, user_msg_id, assistant_msg_id)  # 非阻塞

【写路径（Celery 后台异步，零延迟影响聊天）】
tasks.memory_tasks.extract_turn_memories(conversation_id, user_id, user_message_id, assistant_message_id)
  └─ agent.memory_extractor.run_post_turn_memory_pipeline(...)
       ├─ 0. 幂等防重（Redis NX 锁，避免同一 assistant_msg 重复处理）
       ├─ 1. Stage 1 — 候选抽取（1 次 ROUTER_MODEL chat_structured -> MemoryExtractionOutput）
       │       输出 memories(0~2 条) + profile_additions(严格阈值)
       ├─ 2. Stage 2 — 逐条去重演进（仅当 candidates 非空时才调 Embedding）
       │       ├─ safe_embed_text(candidate.content)
       │       ├─ find_similar_memories(user_id, candidate_vec, limit=3, min_similarity=0.40)
       │       ├─ 若无相似旧记忆 -> 直接 ADD（省 1 次 LLM 调用）
       │       └─ 若有相似旧记忆 -> 1 次 ROUTER_MODEL chat_structured -> MemoryDecisionOutput
       │            ├─ ADD    -> INSERT UserMemory (含 embedding)
       │            ├─ UPDATE -> 校验 user_id 归属后原地融合更新 + 重新生成 embedding
       │            └─ SKIP   -> 什么都不做
       ├─ 3. Stage 3 — 成长档案温和追加（仅去重追加 core_topics/key_people/goals）
       └─ 4. Stage 4 — 滚动摘要检查（overflow 未摘要消息 >= 4 条时增量合并 -> running_summary）
```

---

## 2. 数据库变更（极简 1 列迁移）

仅在 `conversations` 表新增 1 个可空游标字段，用于精确追踪 `running_summary` 已覆盖到哪条消息，避免重复摘要或漏掉消息：

- 表：`conversations`（[backend/models/conversation.py](../../../backend/models/conversation.py)）
- 新增列：
  ```python
  summary_upto_message_id = db.Column(
      UUID(as_uuid=True),
      db.ForeignKey("messages.id", ondelete="SET NULL"),
      nullable=True,
  )
  ```
- Alembic 迁移：生成 1 份独立迁移并用 `flask --app app db upgrade` 在真实 PostgreSQL 容器实测。
- `user_memories`、`user_profiles`、`messages` 均**无需改表结构**（现有 `Vector(1024)` + HNSW 索引、`source_message_id`、`is_deleted`、`core_topics / key_people / goals` JSONB 已全部就位）。

---

## 3. 核心模块详细设计

### 3.1 Embedding 与 `pgvector` 召回升级（`backend/agent/memory.py`）

1. **`safe_embed_text(llm_client, text) -> Optional[list[float]]`**
   - 包裹在 `trace_span("youning.embed", run_type="embedding", ...)` 中；
   - 对空文本直接返回 `None`；
   - 捕获 `(LLMConfigError, LLMError)`，仅打 warning 日志并返回 `None`，确保主聊天与记忆本接口 100% 不受 Embedding 异常影响。
2. **修复 `retrieve_relevant_memories` 的语义纯净度边界**：
   - 当 `query_embedding is not None` 时：
     - 先检查当前 `user_id` 是否存在任意未删除且 `embedding IS NOT NULL` 的记忆；
     - **若存在**：严格按 `pgvector` 余弦距离取 Top `max(15, limit * 3)`，过滤 `similarity >= min_similarity`（默认 `0.32`），按 `0.65 * similarity + 0.20 * importance + 0.15 * decay` 重排返回 Top `limit`。**若全部低于阈值，直接返回 `[]`**（绝不退回无关旧记忆污染上下文！）；
     - **若完全不存在**（历史 Milestone 1 手动记忆尚未补向量）：平滑回退到按 `importance DESC, updated_at DESC` 排序。
   - 当 `query_embedding is None` 时（未配置 Key 或超时降级）：回退到 `importance DESC, updated_at DESC`。
3. **新增 `find_similar_memories(user_id, query_embedding, limit=3, min_similarity=0.40) -> list[tuple[UserMemory, float]]`**
   - 供去重器查找 Top 3 相似旧记忆（含手动与自动记忆，严格过滤 `user_id` 且 `is_deleted=False`）；
   - 当 `query_embedding is None`（无 Embedding 降级运行）时，返回该用户最近 5 条未删除记忆（`sim=0.0`），仍可通过 LLM 做文本级去重。
4. **查询文本构造（`orchestrator.py`）**：
   - `_build_memory_query(user_text, history)`：若 `user_text` 长度 `< 12` 且存在上一轮用户消息，则拼接 `"前情：{prev_user[:80]}\n当前：{user_text}"`，避免“那我该怎么办？”这类指代句向量语义过空。
5. **手动记忆同步向量化（`backend/api/memories.py`）+ 回填命令（`backend/app.py`）**：
   - `POST /api/v1/memories` 创建时、以及 `PATCH /api/v1/memories/:id` 修改 `content` 时，调用 `safe_embed_text(llm_client, memory.content)` 写入 `memory.embedding`；
   - `flask --app app backfill-memory-embeddings`：扫描 `is_deleted=False AND embedding IS NULL` 的历史记忆逐条补全向量并输出统计。

### 3.2 后台抽取、去重演进、档案追加与滚动摘要（新增 `backend/agent/memory_extractor.py`）

全部结构化输出严格基于 `pydantic` v2 `BaseModel` + `llm_client.chat_structured(..., use_router_model=True)`：

```python
MemoryTypeLiteral = Literal["event", "fact", "preference", "relationship", "milestone"]

class CandidateMemory(BaseModel):
    model_config = ConfigDict(extra="ignore")
    memory_type: MemoryTypeLiteral = "event"
    content: str
    emotion_tag: str = ""
    importance: float = 0.65  # validator clamp to [0.1, 1.0]

class ProfileAdditions(BaseModel):
    model_config = ConfigDict(extra="ignore")
    core_topics: list[str] = Field(default_factory=list)
    key_people: list[str] = Field(default_factory=list)
    goals: list[str] = Field(default_factory=list)

class MemoryExtractionOutput(BaseModel):
    model_config = ConfigDict(extra="ignore")
    memories: list[CandidateMemory] = Field(default_factory=list)  # 截断最多 2 条
    profile_additions: ProfileAdditions = Field(default_factory=ProfileAdditions)

class MemoryDecisionOutput(BaseModel):
    model_config = ConfigDict(extra="ignore")
    action: Literal["ADD", "UPDATE", "SKIP"] = "SKIP"
    target_memory_id: Optional[str] = None
    merged_content: str = ""
    merged_type: Optional[MemoryTypeLiteral] = None
    merged_emotion_tag: Optional[str] = None
    merged_importance: Optional[float] = None

class ConversationSummaryOutput(BaseModel):
    model_config = ConfigDict(extra="ignore")
    running_summary: str = ""  # validator 截断至 <= 250 字
```

**关键规则与边界**：
1. **代码层前置过滤 `should_extract_turn(decision, user_text) -> bool`**：
   - 满足以下任一条件直接返回 `False`（零 LLM / Embedding / Celery 消耗）：
     - `decision.risk_level == "crisis"`
     - `decision.mode == "daily" and not decision.need_memory`
     - `len((user_text or "").strip()) < 6`
2. **Stage 1（抽取器 Prompt 纪律）**：
   - 输入：本轮前后最多 4 条历史上下文 + 本轮 `user_text` & `assistant_text` + 当前 `profile` 已有标签列表；
   - 明确声明：**宁缺毋滥**，绝大多数普通轮次应返回 `{"memories": [], "profile_additions": {}}`；绝不记录一次性琐事（吃饭、天气、礼貌寒暄）、绝不脑补用户未亲口说出的事实；`profile_additions` 只在用户明确表露出持续关注议题/重要人物/具体成长目标且不在已有标签中时填写。
3. **Stage 2（去重与融合演进纪律）**：
   - 统一覆盖所有未删除旧记忆（包含早期手写记忆）；
   - 无相似旧记忆（`similar == []`）→ 直接 `ADD`，零额外 LLM 调用；
   - 有相似旧记忆 → 调 `MemoryDecisionOutput`：
     - `UPDATE` 时 Prompt 硬要求：**保留旧记忆里仍然成立的关键上下文，只融合新进展或修正过时状态，消除新旧矛盾**；
     - 服务端校验 `target_memory_id` 必须属于传入的候选集合且 `user_id == current_user_id`；`merged_content` 非空后原地更新 `content / memory_type / emotion_tag / importance / happened_at`，并重新调用 `safe_embed_text` 刷新 `embedding`（若更新内容与候选一致则直接复用已生成的 `candidate_vec`，避免多调一次 Embedding！）。
4. **Stage 3（档案温和追加）**：
   - 对 `core_topics`（上限 6）、`key_people`（上限 6）、`goals`（上限 5）执行不区分大小写/去空白的追加去重；
   - **仅追加、绝不删除已有项**；由于 SQLAlchemy JSONB 变更检测需要重新赋值新 list，显式赋新 list 以确保正确落库；
   - 绝不修改 `preferred_name / life_stage / relation_style / comm_preference`。
5. **Stage 4（滚动摘要增量维护）**：
   - 查询当前会话全部 `status == "completed"` 消息（按 `created_at ASC, id ASC`）；
   - `overflow = all_msgs[:-max_history]`（默认 `max_history = 14`）；
   - 找到 `summary_upto_message_id` 在 `overflow` 中的位置，取其后的 `unsummarized`（若游标为空或已失效则取全部 `overflow`）；
   - 若 `len(unsummarized) >= summary_batch_size`（默认 `4`）：
     - 调 `chat_structured(..., ConversationSummaryOutput)` 合并 `old_summary + unsummarized`；
     - 更新 `conversation.running_summary` 与 `conversation.summary_upto_message_id = unsummarized[-1].id`。
   - **注意**：即便本轮抽取阶段返回空记忆，只要本轮非 `crisis`，若长对话已超过 14 条且新滑出 ≥ 4 条，仍应执行 Stage 4 摘要更新！因此极短应答（如第 18 条消息说“好的”）虽然跳过记忆抽取，但在长对话场景下依然可以顺带检查是否需要滚摘要（拆成 `extract_memories: bool` 与 `check_summary: bool` 两个开关，既省抽取调用又绝不漏摘要！）。

### 3.3 Celery 集成与本地托管（`ext_celery.py` / `tasks/memory_tasks.py` / `start-local.sh` / `stop-local.sh`）

- `backend/extensions/ext_celery.py`：创建 `Celery(app.name, task_cls=FlaskTask, include=["tasks.memory_tasks"])`，确保 Worker 启动即注册 `youning.extract_turn_memories`。
- `backend/tasks/memory_tasks.py`：
  - `@shared_task(name="youning.extract_turn_memories", ignore_result=True, max_retries=1)`
  - 参数只传原始字符串 UUID（`conversation_id`, `user_id`, `user_message_id`, `assistant_message_id`, `run_extraction=True`），在任务内重新查 ORM 对象；
  - **三层防重幂等**：
    1. 抽取入口通过 `redis.set("youning:mem_extract:{assistant_msg_id}", "1", nx=True, ex=3600)` 抢锁（异常中断时主动删除锁以允许重试；正常完成保留锁，从而自动屏蔽重复派发与正常「重说一遍」，同时保留“断流后点「重说一遍」救回时的补抽”能力）；
    2. 超过 1 小时或 Redis 不可用时，Stage 2 语义查重 `SKIP` 提供内容级最终幂等；
    3. 滚动摘要由数据库游标 `summary_upto_message_id` 天然幂等，外加 60 秒会话级短锁 `youning:conv_summary:{conversation_id}` 防并发覆盖。
  - 内部通过 `app.extensions.get("llm_client_factory")` 或 `LLMClient.from_app_config(current_app.config)` 获取 `LLMClient`，方便测试注入 `FakeLLMClient`；
  - 包裹在 `trace_span("youning.memory_pipeline", run_type="chain", ...)` 中。
- `backend/config.py` 新增可调参数（均有合理默认值）：
  - `MEMORY_EXTRACTION_ENABLED`: `_env_bool("MEMORY_EXTRACTION_ENABLED", not testing)`（生产/开发默认 `True`，测试默认 `False` 并在专项测试中显式打开或直接调纯函数/eager 模式，避免影响已有测试的 `chat_calls` 断言！）
  - `SUMMARY_BATCH_MESSAGES`: `_env_int("SUMMARY_BATCH_MESSAGES", 4)`
- `backend/agent/orchestrator.py`：
  - 在 `assistant_msg.status = "completed"` 落库且非 `crisis` 时：
    - 判断是否需要抽取（`run_extraction = should_extract_turn(decision, user_msg.content)`）或是否可能触发滚动摘要（`len(history) + 2 >= max_history + summary_batch`）；
    - 若任一为 True 且 `MEMORY_EXTRACTION_ENABLED` 为 True，在 `try / except Exception` 中调用 `extract_turn_memories.delay(...)`（任何 Redis 连接异常仅 warning 日志，绝不抛给用户；若为用户对已完成回复点「重说一遍」，Redis NX 锁会自动幂等跳过）。
- `start-local.sh` / `stop-local.sh`：
  - `start-local.sh` 新增 Step 4：检查 `.run/celery.pid`，未运行则后台拉起：
    ```bash
    setsid "$ROOT_DIR/.venv/bin/celery" -A app.celery worker \
      --loglevel=info --pool=threads --concurrency=2 \
      </dev/null >"$ROOT_DIR/.run/logs/celery.log" 2>&1 &
    echo $! > "$ROOT_DIR/.run/celery.pid"
    ```
    （使用 `--pool=threads --concurrency=2` 在 WSL 本地极其省内存且避免 `fork` 与 psycopg2/OpenAI 连接池冲突）
  - `stop-local.sh` 新增 `stop_pid_file "Celery 记忆工作进程" ".run/celery.pid"`。

### 3.4 前端最小改动联动

- [frontend/src/components/ProfileModal.tsx](../../../frontend/src/components/ProfileModal.tsx)：
  - 新增「常提到的重要的人（顿号或逗号分隔）」输入框，绑定 `profile.key_people` 并在提交时传给 `apiProfile.update`。
- [frontend/src/components/MemoryPanel.tsx](../../../frontend/src/components/MemoryPanel.tsx)：
  - 在顶部档案卡片中温和展示 `goals`（成长目标）和 `key_people`（重要的人）（仅当非空时展示，保持温暖手账简洁感）；
  - 在「记忆本（N）」旁增加一个轻巧的手动刷新图标按钮；
  - 更新空状态文案，去掉“Milestone 2 上线后”预告语，改为“聊过值得记住的经历、偏好或成长瞬间后，柚宁会悄悄帮你沉淀在这里，你也可以随时手动记一条。”
- [frontend/src/App.tsx](../../../frontend/src/App.tsx)：
  - 在 `done` 事件（非 `replayed`、非 `crisis`）后，安排 2 次温和延迟刷新（3.5s 与 8s）同步拉取 `loadMemories()` 与 `apiProfile.get()`（组件卸载时清理定时器），让后台 Celery 沉淀的新记忆与档案标签自然浮现在右侧面板中。

---

## 4. 测试与验证策略

1. **单元测试（`backend/tests/test_memory_pipeline.py`）**：
   - `should_extract_turn` 门控（`crisis` / 纯破冰 / `<6` 字 / 正常倾诉）；
   - `ADD`（无相似记忆快路径 + 有相似记忆但判新事件）；
   - `UPDATE`（融合更新包括手写记忆，验证旧记忆 `id` 不变、内容融合、向量刷新，以及跨用户 `target_memory_id` 越权防护）；
   - `SKIP`（已有相同记忆时不增不改）；
   - `profile_additions`（温和追加 + 去重 + 上限截断 + 绝不删除已有项 + 绝不改动 `life_stage / preferred_name / relation_style / comm_preference`）；
   - `running_summary`（≤14 条不触发；累计滑出 4 条触发首次摘要并推进游标；再新增 4 条增量合并新旧摘要，≤250 字）。
2. **端到端与回归测试（`backend/tests/test_api_e2e.py`）**：
   - 手动创建/编辑记忆自动生成 1024 维向量，删除后同事务彻底遗忘无法再召回；
   - 有向量记忆时，无关话题返回空不乱塞旧记忆；相关话题跨会话精准召回并注入 Prompt；
   - Embedding 抛出 `LLMConfigError` / `LLMError` 时，主聊天 SSE 和记忆本 CRUD 全部 200/201 优雅降级；
   - 现有 17 条测试（含 20/20 安全红线用例）100% 保持通过；
   - `cd frontend && npm run build` 类型检查与打包通过。
3. **本地实测（含 Alembic 迁移实测 & Celery 实测）**：
   - `flask --app app db upgrade` 实测新迁移；
   - 重启本地服务确认后端 + Celery Worker + 前端均健康；
   - 用户填入 `EMBEDDING_MODEL_API_KEY` 后，即可通过网页实聊 + DBeaver + LangSmith 端到端体验完整长期记忆！
