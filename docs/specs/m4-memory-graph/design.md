# Design: Milestone 4 — Neo4j + Cypher 个人成长知识图谱记忆（Hybrid GraphRAG）

> 对应规格：[spec.md](./spec.md) · 任务拆解：[tasks.md](./tasks.md)  
> 新增依赖：仅 1 个官方轻量驱动 `neo4j>=5.25.0`（零第三方重型图谱黑盒框架）；**0 PostgreSQL 表结构迁移**

---

## 1. 总体双库协作架构（PG 真相源 + Neo4j 关系侧车）

```text
【写路径（异步，零聊天延迟）】
1) 聊天后 Celery 后台（memory_extractor.py）
   └─ 仅当某条记忆成功 ADD 或 UPDATE 到 PostgreSQL user_memories 后：
        ├─ 若为 UPDATE：先调 graph_store.remove_memory_provenance(user_id, memory_id) 清旧边归属
        └─ 调 graph_memory.sync_memory_to_graph(user_id, memory_id, content, emotion_tag, llm_client)
             ├─ Stage G1：Pydantic chat_structured -> GraphExtractionOutput（0~3 条规范三元组）
             ├─ Stage G2：实体名轻量归一化（"我/自己" -> User:self；空白与标点清洗）
             └─ Stage G3：Neo4j 参数化 Cypher MERGE（source_memory_ids 集合去重 + weight = size(...)）

2) 手动记忆本（api/memories.py）
   ├─ POST / PATCH（改 content）：保存 PG 后，通过 Celery 异步派发 sync_memory_graph_task（不拖慢按钮保存！）
   └─ DELETE /api/v1/memories/:id：PG 同事务软删+清向量后，同步执行 remove_memory_provenance（≤2s 超时），实现即刻彻底遗忘

【读路径（同步混合召回，2s 硬超时兜底）】
orchestrator._generate_and_persist_reply (仅 need_memory=True 且非 crisis)
  ├─ 1. pgvector 混合召回 -> memories (Top 5 原文记忆，拿到 seed_memory_ids)
  ├─ 2. graph_store.retrieve_graph_context(user_id, query_text, seed_memory_ids, limit=6)
  │       └─ 1 条参数化 Cypher：锚点(文本提及实体 ∪ pgvector 命中记忆关联实体) -> 1~2 跳扩散(禁经 :User 中转)
  │          -> 按 weight DESC, last_seen_at DESC 取 Top 6 精炼关系脉络
  └─ 3. prompt_builder.build_chat_messages(..., graph_relations=graph_relations)
          └─ 放入静默记忆上下文，附带反工程词约束
```

---

## 2. Neo4j 属性图建模与核心 Cypher 契约

### 2.1 双标签策略（Base `:Entity` + Subtype Label）
每个节点同时拥有通用基类标签 `:Entity` 和 6 个受控业务标签之一（`:User` / `:Person` / `:Goal` / `:Situation` / `:Emotion` / `:Coping`）：
- **优势 1**：仅需 **1 条复合唯一约束** 即可保护所有实体不重复、并自动创建复合索引：
  ```cypher
  CREATE CONSTRAINT entity_user_key_unique IF NOT EXISTS
  FOR (n:Entity) REQUIRE (n.user_id, n.entity_type, n.norm_name) IS UNIQUE
  ```
  外加 1 条按用户查询的普通索引：
  ```cypher
  CREATE INDEX entity_user_norm_idx IF NOT EXISTS
  FOR (n:Entity) ON (n.user_id, n.norm_name)
  ```
- **优势 2**：在 Neo4j Browser (`http://127.0.0.1:7475`) 中，6 种业务标签天然渲染为 6 种不同颜色节点；
- **优势 3**：Python 端使用冻结白名单映射校验标签和关系类型，所有业务值全部通过 `$param` 绑定，彻底杜绝 Cypher 注入。

### 2.2 幂等写入与赫布强化（`source_memory_ids` 精确计权）
每条关系边保存 `source_memory_ids: list[str]`，并令 `weight = size(source_memory_ids)`：
- **幂等**：同一条记忆重复同步（或跑 `rebuild-memory-graph` 多次）不会把 `weight` 虚增；
- **赫布强化**：不同记忆（M1、M2、M3）反复出现同一关系（如 `操场慢跑 -[:RELIEVES]-> 焦虑`），`weight` 自然长成 `1 → 2 → 3`：
```cypher
MERGE (s:Entity:<SrcLabel> {user_id: $user_id, entity_type: $src_type, norm_name: $src_norm})
  ON CREATE SET s.name = $src_name, s.created_at = $now, s.last_seen_at = $now
  ON MATCH  SET s.last_seen_at = $now
MERGE (t:Entity:<TgtLabel> {user_id: $user_id, entity_type: $tgt_type, norm_name: $tgt_norm})
  ON CREATE SET t.name = $tgt_name, t.created_at = $now, t.last_seen_at = $now
  ON MATCH  SET t.last_seen_at = $now
MERGE (s)-[r:<RelType> {user_id: $user_id}]->(t)
  ON CREATE SET
    r.source_memory_ids = [$memory_id],
    r.weight = 1,
    r.evidence = $evidence,
    r.created_at = $now,
    r.last_seen_at = $now
  ON MATCH SET
    r.source_memory_ids = CASE
      WHEN $memory_id IN r.source_memory_ids THEN r.source_memory_ids
      ELSE r.source_memory_ids + $memory_id
    END,
    r.weight = size(CASE
      WHEN $memory_id IN r.source_memory_ids THEN r.source_memory_ids
      ELSE r.source_memory_ids + $memory_id
    END),
    r.evidence = $evidence,
    r.last_seen_at = $now
```

### 2.3 精准级联遗忘（删除记忆 M1 不误伤 M2）
```cypher
// Step 1: 从关联边的 source_memory_ids 中剔除 M1 并重算 weight；归 0 则删边
MATCH (:Entity {user_id: $user_id})-[r {user_id: $user_id}]->(:Entity {user_id: $user_id})
WHERE $memory_id IN r.source_memory_ids
WITH r, [mid IN r.source_memory_ids WHERE mid <> $memory_id] AS remaining
SET r.source_memory_ids = remaining, r.weight = size(remaining)
WITH r
WHERE r.weight = 0
DELETE r
```
```cypher
// Step 2: 清理当前用户下失去全部连接边的孤立实体节点
MATCH (n:Entity {user_id: $user_id})
WHERE NOT (n)--()
DELETE n
```

### 2.4 Hybrid 1~2 跳扩散激活召回（防 `:User` 超级节点爆炸）
```cypher
MATCH (seed:Entity {user_id: $user_id})
WHERE seed.entity_type <> 'User' AND (
  (size($query_text) > 0 AND size(seed.norm_name) >= 2 AND toLower($query_text) CONTAINS seed.norm_name)
  OR EXISTS {
    MATCH (seed)-[sr {user_id: $user_id}]-(:Entity {user_id: $user_id})
    WHERE any(mid IN sr.source_memory_ids WHERE mid IN $seed_memory_ids)
  }
)
WITH collect(DISTINCT seed)[0..6] AS seeds
UNWIND seeds AS seed
MATCH p = (seed)-[rels*1..2]-(neighbor:Entity {user_id: $user_id})
WHERE all(r IN rels WHERE r.user_id = $user_id)
  AND all(n IN nodes(p) WHERE n.user_id = $user_id)
  AND all(mid_node IN nodes(p)[1..-1] WHERE mid_node.entity_type <> 'User')
UNWIND rels AS r
WITH DISTINCT r, startNode(r) AS s, endNode(r) AS t
RETURN
  s.name AS source_name,
  s.entity_type AS source_type,
  type(r) AS relation,
  t.name AS target_name,
  t.entity_type AS target_type,
  coalesce(r.weight, 1) AS weight,
  coalesce(r.evidence, '') AS evidence,
  coalesce(r.last_seen_at, '') AS last_seen_at
ORDER BY weight DESC, last_seen_at DESC
LIMIT $limit
```
> **关键防坑**：`all(mid_node IN nodes(p)[1..-1] WHERE mid_node.entity_type <> 'User')` 禁止 2 跳路径经由中心节点「我」扇出到毫不相干的话题，同时仍允许直接 1 跳关系（如 `我 -[:WORKS_ON]-> 开题答辩`）正常被召回！

---

## 3. 核心模块划分

1. **基础设施与配置**：
   - `docker-compose.yml`：新增 `neo4j:5-community` 容器（`youning-neo4j`，`7475:7474` / `7688:7687`，堆内存上限 `512m`，数据卷 `.local/volumes/neo4j`）；
   - `backend/config.py` / `.env.example` / `.env`：新增 `NEO4J_ENABLED`、`NEO4J_URI`（默认 `bolt://127.0.0.1:7688`）、`NEO4J_USERNAME`（`neo4j`）、`NEO4J_PASSWORD`、`NEO4J_TIMEOUT_SECONDS`（默认 `2.0`）；`TESTING=True` 强制 `NEO4J_ENABLED=False`；
   - `backend/requirements.txt`：新增 `neo4j>=5.25.0`；
   - `backend/api/health.py`：健康检查附带 `neo4j` 状态字段（关闭时返回 `"disabled"`，不影响整体 200 健康）；
   - `start-local.sh`：当 `NEO4J_ENABLED=true` 时等待 Neo4j 就绪并打印 Neo4j Browser 地址 `http://127.0.0.1:7475`。
2. **`backend/agent/graph_store.py`（Neo4j 驱动封装 & 参数化 Cypher 层）**：
   - 管理懒加载单实例 `neo4j.GraphDatabase.driver(...)`（配置 `connection_timeout=timeout`、`max_transaction_retry_time=timeout`）；
   - 提供 `ensure_schema()`、`upsert_triples()`、`remove_memory_provenance()`、`retrieve_graph_context()`、`get_user_graph(user_id, max_nodes=40, max_edges=60)`、`clear_user_graph()`、`ping()`；
   - 所有公开方法均包裹 `try / except Exception` + `trace_span`，Neo4j 关闭或异常时安全降级返回空，绝不抛给主业务。
3. **`backend/agent/graph_memory.py`（Pydantic 三元组抽取 + 实体归一化 + 编排联动）**：
   - `GraphTriple` & `GraphExtractionOutput`（Pydantic v2 校验，单条记忆抽 0~3 条三元组，禁止自环 `src == tgt`）；
   - 实体归一化函数 `normalize_entity(name, entity_type)`：把 `我 / 本人 / 自己 / 用户` 归一化为 `("User", "我", "self")`；去多余空白、井号、首尾标点，英文转小写作为 `norm_name`；
   - 关系中文展示映射 `RELATION_LABELS`（如 `TRIGGERS -> "触发"`, `RELIEVES -> "有效缓解"`, `WORKS_ON -> "正在推进"`, `INVOLVES -> "关联"`, `CONFLICTS_WITH -> "存在摩擦"`, `SUPPORTS -> "支持"`），用于 Prompt 自然表达与前端展示；
   - `sync_memory_to_graph(...)`：先清旧归属（`replace_existing=True` 时）再抽取并 `upsert_triples`。
4. **串联现有管线**：
   - `backend/agent/memory_extractor.py`：`apply_candidate_memories` 在每次 `ADD` / `UPDATE` 后调用 `sync_memory_to_graph(...)`；
   - `backend/tasks/memory_tasks.py`：新增轻量 Celery 任务 `youning.sync_memory_graph(user_id, memory_id, replace_existing=False)` 供手动新增/编辑记忆异步同步；
   - `backend/api/memories.py`：手动新建/编辑内容后非阻塞派发 `sync_memory_graph`；删除记忆后同步执行 `remove_memory_provenance`；新增 `GET /api/v1/memories/graph` 返回当前用户的节点和边；
   - `backend/agent/orchestrator.py` + `prompt_builder.py`：在 `need_memory=True` 且非 `crisis` 时调用 `retrieve_graph_context`，以自然语言脉络注入静默上下文；
   - `backend/app.py`：新增 `flask --app app rebuild-memory-graph [--user-email ...]` CLI 命令，从 PostgreSQL 全量幂等重建图谱（并自动 `ensure_schema()`）。
5. **前端右侧轻量「关系星图」Tab**：
   - `frontend/src/types.ts` + `frontend/src/api/client.ts`：新增 `MemoryGraphNode`、`MemoryGraphEdge`、`MemoryGraphData` 与 `apiMemories.graph()`；
   - 新增 `frontend/src/components/MemoryGraphView.tsx`：零重型依赖纯 SVG 径向星图（中心 `User` + 按度数分层排布节点 + 6 类暖色编码 + 按 `weight` 调节连线粗细 + 点击节点高亮关联路径并在下方显示清晰关系句）；
   - `frontend/src/components/MemoryPanel.tsx`：在记忆区顶部增加轻巧的 `记忆本 | 关系星图` 双 Tab 切换。

---

## 4. 验证与测试策略

1. **单元测试与模拟 Cypher 测试（`backend/tests/test_memory_graph.py`）**：
   - Pydantic `GraphExtractionOutput` 严格校验（非法节点/关系类型过滤、自环过滤、最多 3 条截断、`"我/自己"` 自动归一化到 `User:self`）；
   - `Neo4jGraphStore` 使用 FakeDriver/FakeSession 捕获生成的 Cypher 语句与参数，验证：
     - 所有查询强制参数化且含 `user_id`；
     - `upsert_triples` 拒绝白名单之外的非法标签/关系类型（防注入）；
     - 1~2 跳召回 Cypher 明确包含防 `:User` 超级节点中转过滤；
     - `NEO4J_ENABLED=False` 与连接异常时所有方法均优雅降级不抛错；
   - 端到端链路测试：`prompt_builder` 注入图谱脉络且含反工程词约束、`crisis` 与纯破冰轮次 0 图谱查询、`GET /api/v1/memories/graph` 严格多用户隔离、删除记忆触发 `remove_memory_provenance`。
2. **真实本地 Neo4j 5 容器联调验收**：
   - 启动 `youning-neo4j` 容器（端口 `7475` / `7688`），实测 `ensure_schema()`、真跑 `flask --app app rebuild-memory-graph` 把你库里现有记忆建成第一版图谱，并验证 Neo4j Browser + 网页星图 Tab + 35+ 全部 pytest + `npm run build` 全绿！
