# Tasks: Milestone 2 — 自动记忆沉淀、`pgvector` 语义召回与滚动摘要

> 对应规格：[spec.md](./spec.md) · 技术方案：[design.md](./design.md)

---

## 阶段 1：数据模型迁移与基础配置
- [x] **T1**：在 `backend/models/conversation.py` 新增 `summary_upto_message_id`（可空 FK → `messages.id ON DELETE SET NULL`），生成 Alembic 迁移并通过 `flask --app app db upgrade` 实测验证。
- [x] **T2**：在 `backend/config.py` 新增 `MEMORY_EXTRACTION_ENABLED` 与 `SUMMARY_BATCH_MESSAGES` 配置；更新 `backend/extensions/ext_celery.py` 增加 `include=["tasks.memory_tasks"]` 确保 Worker 自动注册任务。

## 阶段 2：Embedding 向量化与 `pgvector` 召回完善（覆盖 AC-1、AC-5）
- [x] **T3**：在 `backend/agent/memory.py` 实现 `safe_embed_text()`、`find_similar_memories()`，并升级 `retrieve_relevant_memories()`（当用户已有向量记忆且无相似度达标项时返回空，不再误塞无关旧记忆；无向量或 Embedding 异常时平滑降级）。
- [x] **T4**：更新 `backend/agent/orchestrator.py` 在 `need_memory=True` 且非 `crisis` 时构造上下文感知查询文本并传入 `query_embedding`；更新 `backend/api/memories.py` 在新建与编辑内容时同步调用 `safe_embed_text()` 写入向量。
- [x] **T5**：在 `backend/app.py` 新增 CLI 命令 `flask --app app backfill-memory-embeddings`，支持一键为历史手动记忆补全 1024 维向量。

## 阶段 3：后台异步抽取、去重演进、档案追加与滚动摘要（覆盖 AC-2、AC-3、AC-4、AC-6、AC-7）
- [x] **T6**：新增 `backend/agent/memory_extractor.py`，用 Pydantic v2 模型 + `chat_structured` + `trace_span` 实现：
  - `should_extract_turn()` 前置门控（跳过 `crisis`、纯破冰、`<6` 字短应答）；
  - Stage 1 候选记忆与档案标签抽取；
  - Stage 2 Top 3 相似查重与 `ADD / UPDATE / SKIP` 统一演进（含手写记忆融合演进、跨用户校验与向量刷新）；
  - Stage 3 `user_profiles` 温和追加去重（`core_topics / key_people / goals`，不删旧项、不碰核心设定）；
  - Stage 4 长对话滚动摘要（滑出 14 条窗口的未摘要消息 ≥ 4 条时增量合并至 ≤ 250 字并更新游标）。
- [x] **T7**：在 `backend/tasks/memory_tasks.py` 实现 `extract_turn_memories` Celery 任务（含 Redis 幂等防重）；在 `backend/agent/orchestrator.py` 正常回复落库后非阻塞派发任务（异常仅 warning 降级）。
- [x] **T8**：更新 `start-local.sh` 与 `stop-local.sh`，托管本地 Celery Worker（`--pool=threads --concurrency=2`，PID 落 `.run/celery.pid`，日志落 `.run/logs/celery.log`）。

## 阶段 4：前端透明联动（覆盖 AC-8）
- [x] **T9**：更新 `frontend/src/components/ProfileModal.tsx`（补齐 `key_people` 编辑框）、`frontend/src/components/MemoryPanel.tsx`（展示目标与重要的人、手动刷新按钮、更新空状态文案）及 `frontend/src/App.tsx`（对话结束后温和延迟刷新记忆本与档案）。

## 阶段 5：自动化测试、构建验收与文档同步
- [x] **T10**：新增 `backend/tests/test_memory_pipeline.py` 并扩展 `backend/tests/test_api_e2e.py` 与 `conftest.py`（补齐 `FakeLLMClient.embed()`），覆盖全部 AC-1 ~ AC-7；运行 `pytest -v` 与 `npm run build` 全部通过。
- [x] **T11**：重启后端、Celery Worker 与前端验证健康状态，同步更新 `docs/STATUS.md` 与 Spec 验收勾选。
