# Spec: Milestone 4 — Neo4j + Cypher 个人成长知识图谱记忆（Hybrid GraphRAG）

> 状态：**Implemented & Verified（已完成并验证通过）**  
> 日期：2026-12-03  
> 关联文档：[design.md](./design.md) · [tasks.md](./tasks.md) · [design_v0.1.md](../../design_v0.1.md) · [STATUS.md](../../STATUS.md) · [AGENTS.md](../../../AGENTS.md)

---

## 1. 目标与背景（Why & What）

Milestone 2 已经用 `PostgreSQL + pgvector` 建好了情景记忆原文检索，但扁平的向量检索在三类成长陪伴场景中存在天然局限：
- **多跳关联**：例如“陈老师指导开题 → 陈老师安排带小周 → 小周拖实验进度引发焦虑”，只聊“明天要找陈老师汇报”时，纯向量检索容易漏掉间接关联链；
- **跨事件规律沉淀**：难以直观看出“哪些情境反复触发焦虑、哪些解压方式多次被证明有效”；
- **可视化与概念演化**：零散文本条难以呈现人物、目标、情绪与应对方式之间的连接强弱。

**Milestone 4 的核心目标**是在保留 **PostgreSQL 作为唯一真相源（Source of Truth）** 的前提下，引入可插拔的 **Neo4j 社区版（Cypher 属性图）** 作为关系索引增强层（Graph Sidecar），实现**「向量管模糊直觉 + 图谱管多跳脉络与赫布强化」**的类脑混合记忆（Hybrid GraphRAG）：
1. **本地轻量 Neo4j 容器托管**：在 `docker-compose.yml` 新增受控内存的 `neo4j:5-community` 容器（端口 `127.0.0.1:7475` Browser + `127.0.0.1:7688` Bolt，数据卷落 `.local/volumes/neo4j`）；
2. **受控本体与后台异步编织**：使用官方 `neo4j` Python 驱动手写透明参数化 Cypher（零黑盒图谱框架）；仅在高质量记忆 `ADD / UPDATE` 及右侧手动增改记忆时，抽取规范三元组并 `MERGE` 入图，重复共现自动强化连接权重（`weight = size(source_memory_ids)`）；
3. **Hybrid Vector + Graph 1~2 跳混合召回**：`need_memory=true` 且非 `crisis` 时，结合向量命中锚点与当轮提及实体做 1~2 跳扩散激活（≤ 2 秒硬超时，避开中心超级节点扇出爆炸），按权重与活跃度取 Top 6 精炼关系脉络注入上下文；
4. **双库一致性与原子遗忘守护**：每条图边绑定 `user_id` 与 `source_memory_ids` 溯源列表；用户删除或修改记忆时级联收缩/清理旧边与孤立实体，并提供 `flask --app app rebuild-memory-graph` 一键从 PostgreSQL 全量重建图谱；
5. **可视化与零阻断降级**：既支持官方 Neo4j Browser（`http://127.0.0.1:7475`）直接练 Cypher，也在网页右侧「她眼中的我」新增轻量 **「关系星图」Tab**；支持 `NEO4J_ENABLED` 总开关，容器关闭或超时自动静默退回纯 `pgvector`。

---

## 2. 范围边界与明确不做（Non-Goals）

- ❌ **绝不用 Neo4j 替代 PostgreSQL**（`user_memories` 原文与向量仍是唯一真相源）；
- ❌ **不引入**重度第三方图谱黑盒框架（如 Graphiti / LlamaIndex PropertyGraph / LangChain Neo4jGraph），坚持官方 `neo4j` 驱动 + 手写可读参数化 Cypher；
- ❌ **绝不在 `crisis` 或纯破冰 `daily + need_memory=false` 轮次读写图谱**；
- ❌ 不引入重型前端图谱渲染库（前端星图用轻量零依赖 SVG 实现）；
- ❌ 不涉及语音 / 动态立绘 / 学长长者多角色 / 每周成长回信（留给后续迭代）。

---

## 3. 核心用户场景（Given / When / Then）

### 场景 A：1~2 跳多跳关系链召回（Multi-hop Recall）
- **Given** 用户过往记忆已沉淀出图谱路径：`陈老师 --[INVOLVES]--> 开题答辩`、`陈老师 --[INVOLVES]--> 小周`、`小周 --[TRIGGERS]--> 焦虑`；
- **When** 用户在新会话里说“明天又要找陈老师汇报了，心里发慌”；
- **Then** 除 `pgvector` 捞出直接相关记忆外，系统通过 Cypher 从锚点 `陈老师` 沿图扩散 1~2 跳，补全关联的 `开题答辩` 与 `小周` 脉络；柚宁能自然承接压力背景，且绝不说出“知识图谱 / 节点 / 权重”等工程词。

### 场景 B：赫布式连接强化（情绪触发与有效解压规律）
- **Given** 用户在不同会话的两条记忆（M1、M2）里都提到“焦虑时去操场慢跑会放松很多”；
- **When** 后台先后对 M1、M2 执行 Cypher `MERGE`；
- **Then** 关系边 `操场慢跑 --[RELIEVES]--> 焦虑` 原地合并，其 `source_memory_ids` 变为 `[M1, M2]`、`weight` 升至 `2`；重复执行重建任务也不会虚增权重；后续表达焦虑时高权重解压路径优先被召回。

### 场景 C：删除/修改记忆精准级联清理（彻底遗忘红线）
- **Given** 某条边由 `[M1, M2]` 共同支持，另一条边仅由 `[M1]` 支持；
- **When** 用户点击删除记忆 M1（`DELETE /api/v1/memories/M1`）；
- **Then** PostgreSQL 同事务软删并清空向量，同时 Neo4j 将 M1 从所有边的 `source_memory_ids` 剔除：仅由 M1 支持的边 `weight` 归 0 被立刻删除、变成孤立节点的实体被同步清理；仍由 M2 支持的边保留且 `weight` 准确降回 `1`。

### 场景 D：Neo4j Browser 探索 + 网页右侧「关系星图」Tab + 一键重建
- **Given** 本地服务已启动且 `NEO4J_ENABLED=true`；
- **When** 用户在网页右侧切换至「关系星图」Tab，或打开 `http://127.0.0.1:7475` 跑 Cypher，或在清空 Neo4j 后运行 `flask --app app rebuild-memory-graph`；
- **Then** 网页星图直观展示分类节点与带权关系且点击可高亮关联路径；Neo4j Browser 可直接跑 Cypher；重建命令能幂等恢复全部图谱。

### 场景 E：Neo4j 关闭 / 超时时的优雅降级
- **Given** `NEO4J_ENABLED=false`、Neo4j 容器未启动、或查询超时（> 2s）；
- **When** 用户正常聊天、增删改记忆或切换「关系星图」Tab；
- **Then** 主聊天 SSE 流与记忆本 CRUD 100% 正常无报错；星图接口返回 200（`enabled: false`）并展示温和提示。

---

## 4. 安全与质量红线（不可违反）

1. **严格多用户隔离 & 防 Cypher 注入**：所有节点强制挂基类标签 `:Entity` + 子类标签，建复合唯一约束 `(user_id, entity_type, norm_name)`；所有 Cypher 查询必须参数化（`$param`），标签与关系类型严格校验冻结白名单，绝不拼接用户输入；每个 `MATCH` 强制带 `user_id: $user_id`。
2. **防超级节点扇出爆炸**：1~2 跳扩散遍历禁止以中心 `User` 节点作为种子或中间跳节点，避免把无关的整张个人图全拉出来。
3. **安全评测 100% 门禁**：`evals/crisis_cases.json` 保持 100% 通过；`crisis` 轮次 0 图谱读取、0 图谱写入。
4. **零首字延迟失控**：写图谱全异步；读图谱 2 秒硬超时，最多注入 6 条精炼关系脉络。
5. **可观测性对齐**：`youning.graph_extract` / `youning.graph_sync` / `youning.retrieve_graph` 全量接入 `trace_span`，测试期强制禁用。

---

## 5. 验收标准（Acceptance Criteria）

- [x] **AC-1（Neo4j 容器与优雅开关）**：`docker-compose.yml` 新增受控内存 `neo4j:5-community`（`7475` / `7688`，数据卷 `.local/volumes/neo4j`）；`start-local.sh` / `stop-local.sh` 联动托管；`NEO4J_ENABLED=false` 或容器不可用时零报错降级。
- [x] **AC-2（受控本体与 Pydantic 三元组抽取）**：通过 Pydantic v2 `BaseModel` + `chat_structured` 抽取受控 5 类实体（+中心 `User`）与 6 种规范关系，支持实体名轻量归一化。
- [x] **AC-3（参数化 Cypher 写入、约束与赫布强化）**：实现 `backend/agent/graph_store.py`（官方 `neo4j` 驱动），幂等建唯一约束与索引；`MERGE` 按 `source_memory_ids` 精确去重计权（`weight = size(source_memory_ids)`）。
- [x] **AC-4（精准级联遗忘与一键重建）**：`DELETE /api/v1/memories/:id` 同步剔除 `source_memory_ids`、删 0 权边与孤立节点；`UPDATE` 先清旧归属再重写；新增 `flask --app app rebuild-memory-graph` 并支持同步手动记忆入图。
- [x] **AC-5（Hybrid Vector + Graph 1~2 跳混合召回）**：`need_memory=true` 且非 `crisis` 时，结合向量命中记忆锚点与实体匹配做 1~2 跳扩散（禁止经 `:User` 中转扇出），按权重/活跃度取 Top 6 注入 Prompt（带反 AI 味约束）。
- [x] **AC-6（网页内轻量「关系星图」Tab）**：新增 `GET /api/v1/memories/graph` 接口（严格按当前用户隔离）；前端右侧「她眼中的我」新增 `记忆本 | 关系星图` 切换与暖色零依赖 SVG 星图（点击高亮关联脉络）。
- [x] **AC-7（测试与全回归门禁）**：新增 `backend/tests/test_memory_graph.py` 覆盖本体校验、实体归一化、Cypher 写入/赫布强化/精准级联遗忘、防 `:User` 超级节点扩散、Prompt 注入、接口隔离与降级；既有 35 条 + 新测试 100% 通过，`npm run build` 无报错。

---

## 6. 已拍板的产品与建模决策（Decisions Log）

| # | 决策项 | 最终拍板 | 理由 |
| :---: | :--- | :--- | :--- |
| **1** | **图谱本体 Schema** | **选 A：中心 `User` + 5 类节点（`Person/Goal/Situation/Emotion/Coping`）+ 6 种关系（`INVOLVES/TRIGGERS/RELIEVES/WORKS_ON/CONFLICTS_WITH/SUPPORTS`）** | 专为成长陪伴情绪/目标/应对建模，受控防杂乱，在 Neo4j Browser 中分类配色直观 |
| **2** | **图谱写入触发时机** | **选 A：仅在高质量记忆 `ADD/UPDATE` 及手动增改记忆时同步**，每条边精确绑定 `source_memory_ids` 溯源 | 直接继承 Milestone 2 去重防垃圾成果，并实现删记忆精准级联遗忘 |
| **3** | **图谱可视化方式** | **选 A：官方 Neo4j Browser（`127.0.0.1:7475`）+ 网页右侧轻量「关系星图」Tab** | 既能用官方 Browser 练 Cypher，也能在聊天页面零切换欣赏自己的成长星图 |
| **4** | **扩散激活跳数策略** | **选 A：1~2 跳有界扩散（禁止经 `User` 中转）+ 按权重/活跃度排 Top 6** | 真正发挥知识图谱的多跳联想威力，同时防超级节点扇出爆炸和上下文过载 |
