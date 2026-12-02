# Tasks: Milestone 3 — 心理学策略卡、思考手账卡片与有界轻量工具

> 对应规格：[spec.md](./spec.md) · 技术方案：[design.md](./design.md)

---

## 阶段 1：策略卡种子库与渐进式检索（覆盖 AC-1、AC-2）
- [x] **T1**：新增 `backend/knowledge_seed.py`（14 张精磨大学生/年轻人高频成长策略卡，涵盖 `unpack_*` 7 张与 `decide_*` 7 张，幂等 upsert + 按需 1024 维向量化）与 `backend/agent/knowledge.py`（`retrieve_strategy_card()`，严格仅在 `unpack/decide` 按 `pgvector` ≥ 0.35 检索 Top 1 + `trace_span`）。
- [x] **T2**：在 `backend/app.py` 注册 CLI `flask --app app seed-knowledge-cards`，并集成进 `start-local.sh`；实测写入本地 PostgreSQL 并用百炼生成 14 条真实向量。

## 阶段 2：思考手账卡片协议升级（覆盖 AC-3 后端部分）
- [x] **T3**：更新 `backend/agent/router.py`（`RouteDecision` 新增 `suggested_card_type` 互斥字段与模式安全不变量，更新 `ROUTER_SYSTEM_PROMPT` 克制判定规则）。
- [x] **T4**：更新 `backend/agent/stream_parser.py`（新增 Pydantic v2 `ReflectionCard` 与 `DecisionCard` 校验与自动 `memory_summary` 兜底）及 `backend/agent/prompt_builder.py`（注入 `strategy_card` 反书袋参考段，以及互斥的思考卡协议说明）。

## 阶段 3：有界 2 步 Tool Calling 与 `web_search`（覆盖 AC-4、AC-5）
- [x] **T5**：在 `backend/config.py` 与 `.env.example`（及本地 `.env` 模板末尾）新增 `WEB_SEARCH_PROVIDER` / `WEB_SEARCH_API_KEY` / `WEB_SEARCH_TIMEOUT_SECONDS` / `WEB_SEARCH_MAX_RESULTS` 配置项。
- [x] **T6**：新增 `backend/agent/tools/web_search.py`（基于环境自带 `requests` 统一支持 `tavily` 与 `bocha`，用 `@tool(allowed_modes=("decide", "daily"))` 注册，带超时/截断/防提示词注入包裹与优雅降级）并导出工具启用判定 `get_active_tool_schemas()`。
- [x] **T7**：在 `backend/agent/llm_client.py` 新增流式兼容的 `chat_stream_events()`（实时吐 `text` delta + 聚合 `delta.tool_calls`）；更新 `backend/agent/orchestrator.py` 复用当轮 `query_vec` 查策略卡、接入 `MAX_TOOL_STEPS = 2` 有界工具循环并推送 SSE `status` 事件。

## 阶段 4：前端温暖手账卡片与状态提示（覆盖 AC-3 前端部分 & AC-4 前端联动）
- [x] **T8**：更新 `frontend/src/types.ts`、`frontend/src/api/client.ts`（支持 `reflection_card` / `decision_card` 与 SSE `status` 事件）；新增 `frontend/src/components/ThinkingCard.tsx`（含「收进记忆本」一键收藏与防重态）；更新 `frontend/src/components/ChatBubble.tsx` 与 `frontend/src/App.tsx`。

## 阶段 5：自动化测试、构建与文档同步（覆盖 AC-6）
- [x] **T9**：新增 `backend/tests/test_milestone3_depth_and_tools.py` 覆盖全部 AC-1 ~ AC-5；运行 `pytest -v`（全量 35/35 通过）与 `npm run build`（通过）。
- [x] **T10**：重启后端与 Celery Worker（不中断 PostgreSQL）、验证 14 张策略卡向量入库，同步更新 `docs/STATUS.md` 与 Spec 勾选。
