# Tasks: Milestone 4 — Neo4j + Cypher 个人成长知识图谱记忆（Hybrid GraphRAG）

> 对应规格：[spec.md](./spec.md) · 技术方案：[design.md](./design.md)

---

## 阶段 1：Neo4j 基础设施与驱动层（覆盖 AC-1、AC-3）
- [x] **T1**：更新 `docker-compose.yml`（新增受控内存 `neo4j:5-community`，映射 `127.0.0.1:7475` 与 `127.0.0.1:7688`，数据卷 `.local/volumes/neo4j`）、`backend/requirements.txt`（安装 `neo4j>=5.25.0`）、`backend/config.py`、`.env.example`、本地 `.env`（生成随机 `NEO4J_PASSWORD`）与 `start-local.sh`。
- [x] **T2**：新增 `backend/agent/graph_store.py`，基于官方 `neo4j` 驱动实现懒加载连接、幂等约束/索引创建（`ensure_schema`）、白名单安全参数化 Cypher `MERGE`（`source_memory_ids` 去重计权）、精准级联删除（`remove_memory_provenance`）、1~2 跳防超级节点扩散召回（`retrieve_graph_context`）与 `get_user_graph()`；在 `backend/api/health.py` 附带 `neo4j` 状态。

## 阶段 2：三元组抽取、管道联动与一键重建（覆盖 AC-2、AC-4、AC-5）
- [x] **T3**：新增 `backend/agent/graph_memory.py`（Pydantic v2 `GraphTriple` / `GraphExtractionOutput`、实体归一化、关系中文展示映射、`sync_memory_to_graph` 与 `format_graph_relations_for_prompt`）。
- [x] **T4**：接入写路径——在 `backend/agent/memory_extractor.py`（`ADD/UPDATE` 后同步入图）、`backend/tasks/memory_tasks.py`（新增 `youning.sync_memory_graph` 异步任务）、`backend/api/memories.py`（手动新建/修改异步入图、删除记忆即时级联清理、新增 `GET /api/v1/memories/graph` 接口）及 `backend/app.py`（新增 `flask --app app rebuild-memory-graph` CLI）。
- [x] **T5**：接入读路径——更新 `backend/agent/orchestrator.py` 与 `backend/agent/prompt_builder.py`，在 `need_memory=True` 且非 `crisis` 时调用 `retrieve_graph_context` 并以静默脉络注入 Prompt（带反工程词约束）。

## 阶段 3：前端轻量「关系星图」Tab（覆盖 AC-6）
- [x] **T6**：更新 `frontend/src/types.ts`、`frontend/src/api/client.ts`；新增零依赖暖色 SVG 星图组件 `frontend/src/components/MemoryGraphView.tsx`；更新 `frontend/src/components/MemoryPanel.tsx` 增加 `记忆本 | 关系星图` 切换 Tab。

## 阶段 4：测试验证、本地 Neo4j 实测与文档同步（覆盖 AC-7）
- [x] **T7**：新增 `backend/tests/test_memory_graph.py` 覆盖本体校验、Cypher 参数化安全、赫布计权、级联遗忘、防超级节点、多用户隔离与优雅降级；运行 `pytest -v`（40/40 通过）与 `npm run build` 全绿。
- [x] **T8**：拉起本地 `youning-neo4j` 容器，实测 `ensure_schema()` + `flask --app app rebuild-memory-graph` + 重启后端与 Celery Worker（不中断 PostgreSQL），更新 `docs/STATUS.md` 与 Spec 勾选。
