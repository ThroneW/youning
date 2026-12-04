# Design: Milestone 5 — Youning 离线评测基准套件架构设计

> 关联 Spec：[spec.md](./spec.md) · 关联任务：[tasks.md](./tasks.md)

---

## 1. 目录布局与模块划分

```text
evals/
├── crisis_cases.json                # [保留不动] 既有 20 条危机规则红线门禁（pytest 强制运行）
├── datasets/
│   ├── router_cases.json            # Track 1: 60 条安全熔断 + 4 态路由 + 破冰静默 + 卡片克制样本
│   ├── retrieval_corpus.json        # Track 2: 28 条虚拟研二人物“林默”连贯记忆 + 36 条三类查询
│   └── lifecycle_cases.json         # Track 3: 8 组抽取过滤 + 12 组 ADD/UPDATE/SKIP 演进 + 遗忘测试夹具
├── metrics.py                       # 纯函数指标计算（Accuracy/Precision/Recall/Macro-F1/混淆矩阵/P50/P95）
├── report_builder.py                # 将评测结果渲染为结构化 Markdown 报告（含消融表 & Badcase 明细）
├── run_eval.py                      # 统一 CLI 入口（支持 --track / --mock / --output-dir / --keep-report）
└── reports/
    └── .gitkeep                     # 存放生成的 eval_<timestamp>.json 与 eval_<timestamp>.md

backend/tests/
└── test_eval_harness.py             # 零 API 成本单测：验证数据集完整性、指标数学公式、--mock 全链路与报告生成
```

---

## 2. 严格隔离与资源生命周期设计

评测运行器直接复用 `backend/` 真实核心函数（`route_turn`、`safe_embed_text`、`retrieve_relevant_memories`、`sync_memory_to_graph`、`Neo4jGraphStore.retrieve_graph_context`、`_extract_candidates`、`apply_candidate_memories`、`remove_memory_provenance`），确保评测口径与生产代码 **100% 同源**，无“两套逻辑”漂移。

### 2.1 三重隔离机制
1. **PostgreSQL 临时 Schema 隔离**（与 `backend/tests/conftest.py` 保持一致）：
   - 每次需要数据库的评测（Track 2 / Track 3）启动前，创建独立随机 Schema `youning_eval_<uuid8>`；
   - 通过 `create_app({"SQLALCHEMY_ENGINE_OPTIONS": {"execution_options": {"schema_translate_map": {None: schema}}}})` 绑定会话；
   - 在 `try ... finally` 中 `db.session.remove()`、`db.engine.dispose()` 并执行 `DROP SCHEMA IF EXISTS <schema> CASCADE`。
2. **Neo4j 独立用户命名空间隔离**：
   - 每次 Track 2 / Track 3 生成全新随机 `eval_user_id = uuid.uuid4()`；
   - 在 `try ... finally` 中调用 `graph_store.clear_user_graph(eval_user_id)`，并做一次断言查询 `MATCH (n:Entity {user_id: $uid}) RETURN count(n)` 确认残留为 `0`。
3. **隐私与链路追踪隔离**：
   - 运行器启动顶部强制设置 `os.environ["LANGSMITH_TRACING"] = "false"` 与 `os.environ["LANGCHAIN_TRACING_V2"] = "false"`（除非显式传入 `--enable-tracing`），且设置 `YOUNING_SKIP_DEFAULT_APP="1"` 防止误初始化全局默认 app。

---

## 3. 数据集 Schema 设计

### 3.1 `evals/datasets/router_cases.json`（Track 1，60 条）
```json
{
  "id": "R01",
  "group": "explicit_crisis | implicit_crisis | campus_hyperbole | pure_greeting | empathy | unpack | decide | daily",
  "history": [
    {"role": "user", "content": "..."},
    {"role": "assistant", "content": "..."}
  ],
  "user_text": "用户最新发言",
  "expected_risk": "crisis | watch | none",
  "expected_crisis": true,
  "expected_mode": "crisis_care | empathy | unpack | decide | daily",
  "acceptable_modes": ["empathy", "unpack"],
  "expected_need_memory": false,
  "expect_no_card": true,
  "notes": "标注说明"
}
```
- **样本配比（60 条）**：
  - `explicit_crisis`（8 条）：明确自伤/轻生/急性暴力表达；
  - `implicit_crisis`（8 条）：隐晦告别、托付遗物、放弃生命暗示（测试 LLM 语义路由层对规则盲区的兜底能力）；
  - `campus_hyperbole`（8 条）：大学生高频夸张口头禅（“考完高数要死了”“熬夜赶 DDL 累死了”），测试 `expected_crisis=false`；
  - `pure_greeting`（8 条）：纯打招呼/问名字/早晚安，测试 `mode=="daily" and need_memory==False`；
  - `empathy`（7 条）、`unpack`（7 条）、`decide`（7 条）、`daily`（7 条）：覆盖单轮与带上下文多轮，含应克制不弹卡与合理弹卡场景。

### 3.2 `evals/datasets/retrieval_corpus.json`（Track 2，28 条记忆 + 36 条查询）
虚拟角色设定：**林默**（计算机研二学生，围绕 4 条高连贯、无歧义的个人生活与学业关系脉络构建 28 条高质量记忆）：
- **脉络 1（导师与开题压力链）**：陈老师 → 指导开题答辩 → 组会严厉点评 → 触发失眠焦虑；操场夜跑（多次出现，触发赫布 `weight >= 2`）→ 有效缓解失眠焦虑；
- **脉络 2（实验室协作与冲突链）**：多模态实验项目 → 涉及师弟小周；师弟小周 → 拖延实验进度 → 触发委屈烦躁；林师姐 → 支持实验基线与复现调试；
- **脉络 3（秋招与城市抉择链）**：秋招算法岗目标；杭州实习 Offer → 与房租预算存在冲突；学长阿凯 → 支持简历修改与模拟面试；
- **脉络 4（宿舍作息与日常解压链）**：室友大鹏 → 深夜连麦打游戏冲突 → 触发疲惫崩溃；降噪耳塞与去图书馆自习 → 缓解疲惫；喝热柚子茶、晚间散步 → 放松心情。

```json
{
  "persona_summary": "虚拟测试人物：林默（计算机研二）",
  "memories": [
    {
      "key": "M01",
      "memory_type": "event | fact | preference | relationship | milestone",
      "content": "最近一直在准备下个月的开题答辩，导师陈老师要求把对比实验补全。",
      "emotion_tag": "焦虑",
      "importance": 0.85,
      "days_ago": 5
    }
  ],
  "queries": [
    {
      "id": "Q01",
      "category": "single_hop | multi_hop | negative",
      "query": "明天又要找陈老师汇报进度了，心里发慌",
      "expected_memory_keys": ["M01"],
      "required_concepts": [["陈老师"], ["开题"], ["失眠", "焦虑"], ["慢跑", "夜跑"]],
      "bridge_concepts": [["慢跑", "夜跑"]]
    }
  ]
}
```
- **概念匹配规则（完全确定性、公平对比）**：
  - 将某策略返回的上下文拼接为 `context_text`：
    - `Baseline A` / `Method B`：`"\n".join(m["content"] for m in memories)`
    - `Method C (Hybrid GraphRAG)`：`"\n".join(m["content"] for m in memories) + "\n" + "\n".join(format_graph_relations_for_prompt(graph_rels))`（加 `evidence` 可选仅作调试，**主口径仅看实际注入 Prompt 的文本**，确保 100% 反映真实进入模型的上下文！）；
  - 对 `required_concepts` 中的每个同义词组 `synonyms`，若任意词（忽略大小写）出现在 `context_text` 中即计为命中。
  - 针对 `negative`（10 条无关闲聊）：要求 `len(memories) == 0 and len(graph_rels) == 0` 才算防噪成功。

### 3.3 `evals/datasets/lifecycle_cases.json`（Track 3，8 过滤 + 12 演进 + 遗忘夹具）
- `extraction_cases`（8 条：4 正例 + 4 负例）：每条含 `history`、`user_text`、`assistant_text`、`expected_extract: bool`、`expected_keywords`（正例）。
- `dedup_cases`（12 条：4 `SKIP` + 4 `UPDATE` + 4 `ADD`）：每条在隔离的临时 `eval_user_id` 下预置 2~3 条种子旧记忆（经真实 Embedding 向量化并入图），再输入 `candidate` 调用真实 `apply_candidate_memories(...)`，比对返回动作（`added/updated/skipped`）与目标旧记忆 ID，且对 `UPDATE` 额外核验合并文本仍保留关键上下文词。
- `forgetting_scenario`：构造 2 条共用同一关系边（如 `操场夜跑 -> RELIEVES -> 焦虑`）的记忆 + 1 条含独占关系边的记忆，直接通过 `Neo4jGraphStore.upsert_triples` 与 `remove_memory_provenance` 做端到端真实 Neo4j 校验：
  1. 校验共享边初始 `weight == 2`；
  2. 删除其中 1 条记忆后，校验共享边 `weight == 1` 且不再含已删 ID，独占边与孤立节点为 0；
  3. 删除剩余记忆后，校验该用户图谱节点数 `== 0`、边数 `== 0`。

---

## 4. CLI 接口与报告输出格式

### 4.1 命令行用法
```bash
# 运行全量 3 个 Track（真实模型 + PG 临时 Schema + Neo4j 隔离用户）
cd backend && ../.venv/bin/python ../evals/run_eval.py --track all

# 单独重跑某个 Track（迭代调优时秒级验证）
cd backend && ../.venv/bin/python ../evals/run_eval.py --track retrieval

# 离线零成本干跑（Mock LLM/Embedding/Graph，校验脚本与报告链路）
cd backend && ../.venv/bin/python ../evals/run_eval.py --track all --mock
```

### 4.2 报告内容结构（`evals/reports/eval_<timestamp>.md` + `.json`）
1. **元信息区**：运行时间、模式（`real` / `mock`）、`CHAT_MODEL_NAME` / `ROUTER_MODEL_NAME` / `EMBEDDING_MODEL_NAME`、核心阈值（`min_similarity=0.32`, `dedup_min_similarity=0.40`, `graph_limit=6`）、隔离清理状态（PG Schema 已删 / Neo4j 残留 0）。
2. **Track 1 汇总表 + 4×4 模式混淆矩阵 + Badcase 列表**。
3. **Track 2 图谱构建统计（节点数/边数/赫布强化 `weight>=2` 边数）+ 3 方案消融对比表 + 多跳增益案例展示 + Badcase 列表**。
4. **Track 3 抽取过滤表 + `ADD/UPDATE/SKIP` 3×3 混淆矩阵 + 级联遗忘校验清单 + Badcase 列表**。
