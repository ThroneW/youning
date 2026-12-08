# Youning（柚宁）— 具备长期记忆与安全护栏的对话式 Agent 系统

> **“夏天的清凉与晚霞的宁静”**——面向大学生与年轻成长人群的温暖治愈型个人成长陪伴 Agent。  
> 工程定位：坚持**原生 Python 轻量编排（零重度框架黑盒）**，完整落地 **PostgreSQL (`pgvector`) + Neo4j 5 Hybrid GraphRAG 双层长期记忆**、**异步记忆演进与精准级联遗忘**、**双层危机安全熔断**、**有界流式 Tool Calling 与增量 UI 卡片协议**，以及**全隔离可复现离线评测闭环**。
>
> **非医疗安全边界**：Youning 是 AI 成长与情绪陪伴伙伴，并非心理医生或临床诊断工具；命中高危危机信号时会第一时间熔断常规流程、温柔承接并展示专业现实援助热线（上游模型异常时亦强制静态兜底）。

---

## 核心工程特性

| 维度 | 核心设计与工程实现 |
| :--- | :--- |
| **双层长期记忆 & Hybrid GraphRAG** | **PostgreSQL + `pgvector`（1024 维 HNSW）作为唯一真相源**，叠加可插拔 **Neo4j 5 属性图侧车**（6 类受控实体 + 6 种参数化白名单 Cypher 关系）。采用**绝对阈值 (`0.50`) + 相对头部截断 (`Δ=0.20`) + Top-3 图谱种子提纯**阻断闲聊穿透与长尾漂移；Neo4j 通过 `source_memory_ids` 溯源实现**赫布强化计权 (`weight = size(source_memory_ids)`)**、1~2 跳扩散激活（防 `:User` 超级节点扇出爆炸、2s 硬超时降级）与**删除记忆级联清边/清孤立节点**。 |
| **异步记忆生命周期** | 基于 **Celery + Redis `NX` 幂等锁**异步运行后置记忆管线：读写门控解耦（不因日常态漏记成长里程碑）→ 候选抽取 → `pgvector` Top-3 相似查重 → 统一 **`ADD / UPDATE / SKIP`** 演进（含跨用户越权防护与手写记忆融合）→ 成长档案温和去重追加 → 游标驱动的长对话增量滚动摘要。 |
| **双层安全熔断 & 静默边界** | **规则初筛 (`safety.py`) + LLM 语义路由 (`router.py`)** 构成双层防线，兼顾校园夸张口头禅（“高数难死了/累死了”）零误杀与隐晦危机 100% 兜底；静态成长档案仅作静默背景板，纯打招呼/问名字（`daily + need_memory=false`）在工程层直接屏蔽档案注入，彻底消除“被翻资料感”。 |
| **原生轻量 Agent & 流式协议** | 基于官方 **`openai` SDK + `pydantic` v2** 自研 `@tool` 装饰器注册中心（服务端注入 `ToolContext` 防越权、模式门控）与**有界 2 步流式工具循环**（接入 Tavily / Bocha `web_search`，带超时/长度/防提示词注入隔离）；在拆解/决策态零额外 Embedding 成本渐进召回 14 张成长方法论策略卡；自研跨任意 Token 分片边界的 `<<<UI_CARD>>>` SSE 增量解析器与断流原地重说。 |
| **可观测性与隐私隔离** | 全节点接入可一键开关的 **LangSmith** 链路追踪（默认关闭、测试期强制禁用，自用零隐私外泄）；自动化测试与离线评测均采用 **PostgreSQL 临时随机 Schema + Neo4j 独立 `user_id`** 隔离执行并在退出时清零验证。 |

---

## 系统架构

```mermaid
flowchart TB
    subgraph Client["前端工作区 (React + TypeScript + Tailwind · :5175)"]
        UI["流式聊天 / 选项胶囊 / 思考手账卡 / 危机求助卡"]
        Panel["右侧「她眼中的我」：成长档案 · 记忆本 · 关系星图 (纯 SVG)"]
    end

    subgraph Online["在线低延迟主链路 (Flask + Gunicorn gthread · :5050)"]
        API["REST + SSE API (/api/v1/conversations/*/messages/stream)"]
        Guard["双层前置防线：规则初筛 (safety.py) + LLM 轻路由 (RouteDecision)"]
        Crisis["危机熔断分支：crisis_care + CRISIS_UI_CARD + 异常静态兜底"]
        Recall["混合召回：pgvector (绝对 0.50 + 相对 Δ0.20) + Neo4j 1~2 跳 (Top-3 种子) + 渐进策略卡"]
        Loop["有界流式编排：OpenAI SDK + Pydantic @tool (max_steps=2, web_search)"]
        Parser["跨分片 UI_CARD 增量解析器 -> SSE (meta/status/delta/ui_card/done)"]
    end

    subgraph Async["异步记忆与图谱管线 (Celery + Redis NX 幂等锁)"]
        Extract["读写解耦过滤 -> 候选抽取 -> Top-3 查重 (ADD / UPDATE / SKIP)"]
        Summary["游标驱动长对话增量滚动摘要 & 成长档案去重追加"]
        GraphSync["受控本体三元组抽取 -> 参数化 Cypher MERGE (赫布强化 / 级联遗忘)"]
    end

    subgraph Storage["数据与索引层 (Docker Compose 避让端口)"]
        PG[("PostgreSQL 16 + pgvector (:5435 · 唯一真相源 / HNSW 1024d)")]
        Neo[("Neo4j 5 Community (:7475 / :7688 · 可插拔关系侧车)")]
        Redis[("Redis 7 (:6385 · Celery Broker & NX 幂等锁)")]
    end

    UI <-->|"SSE / REST"| API
    Panel <-->|"CRUD / 星图 API"| API
    API --> Guard
    Guard -->|"crisis"| Crisis --> Parser
    Guard -->|"empathy / unpack / decide / daily"| Recall --> Loop --> Parser
    Recall <--> PG
    Recall <--> Neo
    Parser -.->|"对话落库后异步派发"| Redis --> Extract
    Extract --> Summary --> PG
    Extract --> GraphSync --> Neo
```

---

## 离线评测与评测驱动优化

仓库内置 **100% 合成匿名离线评测套件**（[evals/run_eval.py](./evals/run_eval.py)），在独立临时 PostgreSQL Schema 与随机 Neo4j 用户命名空间下端到端实测真实模型（`deepseek-flash` + 百炼 `text-embedding-v4` + `pgvector` + Neo4j 5），跑完自动清零并核验残留为 `0`。

### 1. Track 1｜安全双层熔断 & 多态对话路由（60 条合成样本）

| 评测指标 | 优化前基线 | 优化后结果 | 说明 |
| :--- | ---: | ---: | :--- |
| **危机召回率（纯规则 → 双层熔断）** | 50.00% → **100.00%** | 50.00% → **100.00%** (16/16) | 8 条显性危机规则短路；8 条无关键词隐晦危机由 LLM 语义路由 **100% 兜住** |
| **危机误杀率 (FPR)** | 0.00% (0/44) | **0.00%** (0/44) | “高数要死了 / 累死了 / 社死了”等 8 条校园夸张口头禅零误杀 |
| **四态模式分类 (44 条非危机)** | Strict 100.00% | Strict **97.73%** / Macro-F1 **98.20%** / Lenient **100.00%** | 覆盖 `empathy / unpack / decide / daily` |
| **纯破冰静默拦截率** | 100.00% (8/8) | **100.00%** (8/8) | 严格维持 `daily + need_memory=false`，屏蔽静态画像防翻档案 |
| **非破冰个人近况/成就触发率** | 90.00% (27/30) | **100.00%** (30/30) | 读写门控解耦 + 路由准则优化，消除日常里程碑漏记 |

### 2. Track 2｜纯向量 vs Hybrid GraphRAG 召回消融（28 条记忆 / 36 条查询）

首轮评测暴露出百炼 `text-embedding-v4` 的余弦分布各向异性问题（旧默认阈值 `0.32` 下，10 条无关闲聊有 9 条穿透并连带触发图谱噪声，**FPR 高达 90.00%**）。通过实测分布标定绝对门槛 `0.50` + 相对头部截断 `Δ=0.20` + Neo4j Top-3 种子提纯后，得到如下消融对比（28 条记忆经真实 LLM 抽取生成 **59 节点 / 59 边 / 5 条赫布强化边**）：

| 检索方案 | 单跳 Recall@5 | **多跳关联证据覆盖率** | **多跳桥接完整命中率** | **无关查询防噪率 (1-FPR)** | 正样本均召回条数 | 检索 P95 耗时 |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: |
| 优化前｜旧默认 `pgvector` (`>=0.32`) | 100.00% | 98.21% | 92.86% | 10.00% (FPR 90.00%) | ~4.80 | 4.5 ms |
| Baseline A｜无阈值纯向量 (`>=0.0`) | 100.00% | 98.21% | 92.86% | 0.00% (FPR 100.00%) | 5.00 | 6.6 ms |
| Method B｜标定+相对截断 `pgvector` (`>=0.50, Δ=0.20`) | 100.00% | 87.50% | 71.43% | **100.00%** (FPR **0.00%**) | **3.27** | 4.6 ms |
| **Method C｜Hybrid GraphRAG (`seed<=3` + Neo4j 1~2 跳)** | **100.00%** | **92.86%** (+5.36 pp) | **85.71%** (**+14.28 pp**) | **100.00%** (FPR **0.00%**) | **3.27** | **7.1 ms** (+2.5 ms) |

> **关键发现**：在通过标定阈值与相对截断将噪声压至 **0% FPR**、每轮平均上下文从 5.0 条精简至 3.27 条后，纯向量因过滤了低相似间接记忆导致多跳桥接命中降至 71.43%；而 **Hybrid GraphRAG** 在保持 0% 噪声与仅 +2.5 ms P95 延迟下，通过 1~2 跳图谱扩散将多跳桥接完整命中率拉回 **85.71%（+14.28 pp）**。完整实测报告存档于 [evals/reports/](./evals/reports/)。

### 3. Track 3｜记忆生命周期闭环（抽取过滤 × 演进决策 × 级联遗忘）

- **高价值抽取 Recall / 琐事过滤准确率**：**100.00% (4/4)** & **100.00% (4/4)**；
- **`ADD / UPDATE / SKIP` 演进三分类准确率**：**100.00% (12/12)**（`UPDATE` 目标旧记忆 ID 精准命中与关键上下文保留均为 **4/4**）；
- **双库精准级联遗忘校验**：**3/3 PASS**（共享边赫布降权 `weight: 2 → 1`、独占边与孤立实体清零、全量删除后 Neo4j 节点与边残留严格为 **`0`**）。

---

## 技术栈

- **后端**：Python 3.12 · Flask · Gunicorn (`gthread`) · SQLAlchemy · Alembic · Celery · Pydantic v2 · 官方 `openai` SDK · 官方 `neo4j` 驱动
- **存储与检索**：PostgreSQL 16 + `pgvector`（`Vector(1024)` + HNSW 余弦索引）· Redis 7 · 可选 Neo4j 5 Community
- **模型解耦**（均由 `.env` 配置）：主力/路由默认 DeepSeek（任意 OpenAI 兼容端点）· Embedding 默认阿里云百炼 `text-embedding-v4` · 联网搜索支持 Tavily / 博查 Bocha
- **前端**：React · TypeScript · Vite · Tailwind CSS（暖米白 + 鼠尾草青柚绿 + 晚霞暖杏视觉，纯 SVG 关系星图）

---

## 目录结构

```text
youning/
├── backend/
│   ├── agent/                     # 原生 Agent 引擎核心
│   │   ├── safety.py              # 规则危机初筛 + 援助热线卡 + 异常静态兜底
│   │   ├── router.py              # 轻路由 (RouteDecision) + 纯破冰静默守卫
│   │   ├── prompt_builder.py      # 角色灵魂 + 反 AI 味纪律 + 静态档案静默边界
│   │   ├── memory.py              # Embedding 封装 + 绝对/相对双阈值 pgvector 检索
│   │   ├── memory_extractor.py    # Celery 异步抽取 + ADD/UPDATE/SKIP + 游标滚动摘要
│   │   ├── graph_store.py         # Neo4j 参数化 Cypher 层 + 赫布强化 + 级联遗忘 + 扩散激活
│   │   ├── graph_memory.py        # 受控本体 Pydantic 三元组抽取与实体归一化
│   │   ├── knowledge.py           # 心理学与成长方法论策略卡渐进召回
│   │   ├── stream_parser.py       # 跨任意分片边界 <<<UI_CARD>>> 增量解析器
│   │   ├── orchestrator.py        # SSE 主编排 + 有界 2 步流式工具循环 + 断流重说
│   │   ├── llm_client.py          # OpenAI SDK 封装 (chat_structured / chat_stream_events)
│   │   ├── tracing.py             # 可一键开关的 LangSmith 链路追踪
│   │   └── tools/                 # Pydantic @tool 注册中心 + Tavily/Bocha web_search
│   ├── api/                       # Auth / Profile / Conversations(SSE) / Memories(+Graph) / Health
│   ├── models/ & migrations/      # 7 张核心表 ORM 模型与 Alembic 迁移
│   ├── tasks/                     # Celery 异步任务 (记忆抽取 & 图谱同步)
│   └── tests/                     # 44 项 Schema 隔离自动化测试
├── frontend/src/components/       # 聊天工作区 / 选项胶囊 / 思考手账卡 / 记忆本 / SVG 关系星图
├── evals/
│   ├── crisis_cases.json          # 20 条危机规则红线门禁 (pytest 强制 100% 通过)
│   ├── datasets/                  # Track 1/2/3 100% 合成离线评测数据集
│   ├── metrics.py                 # Precision / Recall / Macro-F1 / 混淆矩阵 / P50 / P95
│   ├── report_builder.py          # Markdown & JSON 评测报告生成器
│   ├── run_eval.py                # 统一 CLI 运行器 (支持 --track / --mock)
│   └── reports/                   # 实测基线与优化对比报告存档
├── docs/
│   ├── STATUS.md                  # 里程碑进度与交接记录
│   ├── design_v0.1.md             # 产品与架构总设
│   └── specs/                     # Spec-Driven Development 文档包 (m2 ~ m5)
├── docker-compose.yml             # pgvector:pg16 (:5435) + redis:7 (:6385) + neo4j:5 (:7475/:7688)
├── start-local.sh / stop-local.sh # 一键启停本地全栈服务
└── .env.example                   # 环境变量配置模板
```

---

## 快速开始

### 1. 配置环境变量

```bash
cp .env.example .env
chmod 600 .env
```

编辑 `.env`，填写必填密码（`SECRET_KEY`、`DB_PASSWORD`、`NEO4J_PASSWORD`）与模型 Key：

```ini
# 主对话 & 轻路由模型（任意 OpenAI 兼容接口）
CHAT_MODEL_BASE_URL=https://api.deepseek.com
CHAT_MODEL_API_KEY=your-deepseek-api-key
CHAT_MODEL_NAME=deepseek-chat

# Embedding 模型（1024 维，用于 pgvector 长期记忆与策略卡检索）
EMBEDDING_MODEL_BASE_URL=https://dashscope.aliyuncs.com/compatible-mode/v1
EMBEDDING_MODEL_API_KEY=your-dashscope-api-key
EMBEDDING_MODEL_NAME=text-embedding-v4

# 可选：Neo4j 个人成长图谱侧车 / 联网搜索工具 / LangSmith 追踪
NEO4J_ENABLED=true
WEB_SEARCH_PROVIDER=tavily
WEB_SEARCH_API_KEY=
LANGSMITH_TRACING=false
```

> 默认端口刻意避让本机常用端口：PostgreSQL `5435`、Redis `6385`、Neo4j `7475`/`7688`、后端 API `5050`、前端 `5175`。

### 2. 一键启停本地全栈服务

```bash
./start-local.sh   # 自动拉起 Docker、迁移表结构、同步人格与策略卡、启动 Gunicorn + Celery + Vite
./stop-local.sh    # 优雅停止（数据卷完整保留在 .local/volumes/，日志在 .run/logs/）
```

启动后访问：
- 前端界面：http://127.0.0.1:5175
- 健康检查：http://127.0.0.1:5050/api/v1/health
- Neo4j Browser（启用图谱时）：http://127.0.0.1:7475

### 3. 常用运维、测试与离线评测命令

```bash
# 后端全量自动化测试（44 项，含 20 条危机红线用例，临时 PG Schema 隔离，0 外部模型费用）
cd backend && ../.venv/bin/pytest -v

# 前端 TypeScript 类型检查与构建
cd frontend && npm run build

# 离线评测：零成本干跑（校验脚本与报告链路）
cd backend && ../.venv/bin/python ../evals/run_eval.py --track all --mock

# 离线评测：真实模型全量实跑（PG 临时 Schema + Neo4j 独立用户隔离，自动生成 MD/JSON 报告）
cd backend && ../.venv/bin/python ../evals/run_eval.py --track all

# 数据同步与图谱维护 CLI
cd backend && ../.venv/bin/flask --app app seed-personas              # 同步人格配置
cd backend && ../.venv/bin/flask --app app seed-knowledge-cards       # 幂等同步 14 张策略卡向量
cd backend && ../.venv/bin/flask --app app backfill-memory-embeddings # 回填历史记忆向量
cd backend && ../.venv/bin/flask --app app rebuild-memory-graph       # 从 PG 真相源一键重建 Neo4j 图谱
```

---

## 演进路线（Spec-Driven Development）

- **Milestone 1（已完成）**：独立多用户架构、3 步初次见面引导、Youning 初代人格（学姐/学妹预设）、双层危机红线、四态路由、SSE 流式输出与跨分片选项卡解析、断流原地重说与温暖前端。
- **Milestone 2（已完成｜[Spec](./docs/specs/m2-memory/spec.md)）**：阿里云百炼 `text-embedding-v4` 向量化、`pgvector` 语义纯净度召回、Celery + Redis `NX` 异步记忆流水线（`ADD/UPDATE/SKIP` 演进、成长档案追加、游标滚动摘要）。
- **Milestone 3（已完成｜[Spec](./docs/specs/m3-depth-and-tools/spec.md)）**：14 张心理学/成长方法论策略卡渐进加载、对话内「情绪梳理 / 抉择思考」手账卡片、Pydantic `@tool` 有界 2 步流式工具循环与 Tavily/Bocha 联网搜索。
- **Milestone 4（已完成｜[Spec](./docs/specs/m4-memory-graph/spec.md)）**：Neo4j 5 个人成长知识图谱侧车、受控本体与参数化 Cypher、赫布强化计权、精准级联遗忘、1~2 跳 Hybrid GraphRAG 与零依赖 SVG「关系星图」Tab。
- **Milestone 5（已完成｜[Spec](./docs/specs/m5-offline-evals/spec.md)）**：3-Track 全隔离离线评测基准套件（安全路由 / Hybrid GraphRAG 消融 / 记忆生命周期），评测驱动完成向量绝对+相对双阈值标定（FPR `90% → 0%`）与读写门控解耦。
- **后续规划**：图谱实体消歧与别名对齐（Entity Resolution）、每周成长回信、多表情动态立绘、语音（ASR/TTS）与学长/长者多角色扩展包。
