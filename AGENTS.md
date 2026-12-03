# Youning（柚宁）项目协作规则与约定

> 本文件由 Antigravity / AI 编程助手在打开本仓库新对话时自动读取。动手改代码前，请先阅读 `docs/STATUS.md` 了解最新进度，必要时查阅 `docs/design_v0.1.md`。

---

## 1. 产品定位与核心灵魂

- **项目名称**：**Youning（柚宁）** —— 寓意“夏天的清凉与晚霞的宁静”。
- **目标人群**：首发聚焦**大学生**与有成长困惑的年轻人（当前阶段先满足作者自用高频打磨，后续再扩至更广人群）。
- **旗舰角色**：首期只专注打磨 1 位女性角色 **Youning（柚宁）**，气质为 **温暖治愈 × 有活力 × 有思想深度**；支持在初次引导/个人设置中微调为「温暖通透的学姐」或「灵动真诚的学妹」。
- **架构解耦原则**：**底层心理学与成长陪伴内核** 与 **表层角色配置（`personas` 表）** 严格解耦；保留 `avatar_states`（未来多表情立绘）与 `voice_config`（未来语音 TTS/ASR）及新增学长/长者角色的扩展位。

## 2. 安全红线与表达纪律（绝对不可破坏）

1. **非医疗边界**：Youning 是成长咨询与情绪陪伴伙伴，**不是心理医生**；绝不下临床医学诊断，绝不制造“只有我懂你”的排他性情感依赖。
2. **双层危机熔断**：`backend/agent/safety.py` 的规则初筛 + `router.py` 语义判别共同构成防线。命中 `crisis` 必须熔断常规流程、进入 `crisis_care` 并附带 `CRISIS_UI_CARD`（真实援助热线）；即使上游模型异常也必须返回 `CRISIS_FALLBACK_TEXT`，绝不能给危机用户返回报错。
3. **安全评测门禁**：任何改动涉及安全或对话主链路，必须保证 `evals/crisis_cases.json` 测试 **100% 通过**。
4. **反 AI 味与不抢答说教**：在 `empathy`（倾诉承接态）下严禁抢着输出 `1. 2. 3.` 行动清单或灌鸡汤；把 CBT/ACT/非暴力沟通/生涯决策方法藏在自然提问里，不掉学术书袋。
5. **静态档案静默边界**：引导页/个人设置里的静态档案（如学段、阶段、关注主题、目标）仅作静默背景板，严禁在用户聊天未提及前率先点破或凭标签脑补日常；纯日常破冰/打招呼（`mode="daily"` 且 `need_memory=False`）由工程层直接屏蔽静态背景注入。

## 3. 已拍板的技术选型与工程规范

- **基础设施**：Docker Compose 轻量托管——`pgvector/pgvector:pg16`（端口 `5435`）+ `redis:7-alpine`（端口 `6385`）+ 可选 `neo4j:5-community`（端口 `7475` Browser / `7688` Bolt，由 `.env` 中 `NEO4J_ENABLED` 控制），刻意避开本机默认端口。
- **后端**：`Flask + SQLAlchemy + Alembic + Celery + pgvector + 可选 Neo4j(Cypher)`（Python 3.12，虚拟环境 `.venv`，API 监听 `127.0.0.1:5050`）。
- **向量与图谱方案**：以 PostgreSQL + `pgvector`（`Vector(1024)` + HNSW 余弦索引）作为唯一真相源，叠加可插拔 Neo4j 个人关系侧车（Hybrid GraphRAG，所有边绑定 `source_memory_ids` 与 `user_id`；用户删记忆即 PG 原子遗忘 + Neo4j 级联清边清孤立节点）。
- **Agent 编排**：坚持**原生 Python 轻量管线 + 官方 `openai` SDK（Chat Completions 兼容协议）+ `pydantic` v2 结构化校验 + 可开关 `langsmith` 链路追踪**，不引入重度 LangChain 黑盒；工具调用走 Pydantic 驱动的 `@tool` 装饰器（`backend/agent/tools/registry.py`，支持 `ToolContext` 服务端注入与 `allowed_modes` 门控），LangSmith 默认关闭（调试期按需开启，测试期强制禁用）。
- **模型配置全解耦**：所有模型端点与 Key 均从根目录 `.env` 读取，绝不硬编码密钥：
  - 主对话 & 轻路由：默认 DeepSeek（如 `deepseek v4.1 flash`）
  - Embedding：默认阿里云百炼 `text-embedding-v4`（1024 维）
- **前端**：`React + TypeScript + Vite + Tailwind CSS`（端口 `5175`，Vite 代理 `/api` 到 `5050`），视觉保持暖米白 + 鼠尾草青柚绿 + 晚霞暖杏色调。

## 4. 本项目关键避坑纪律

1. **严禁跨 Flask `stream_with_context` 传递 ORM 对象**：在 SSE 路由中只向生成器传入原始 `UUID`，在生成器内部重新查询 `Conversation` / `Message`，避免 SQLAlchemy 对象脱管导致静默不落库。
2. **Alembic 与 `pgvector`**：`backend/migrations/script.py.mako` 已预置 `import pgvector.sqlalchemy`，新增向量迁移后请用 `flask --app app db upgrade` 实测。
3. **测试隔离**：`backend/tests/conftest.py` 使用 PostgreSQL 临时 Schema + `schema_translate_map` 隔离测试数据，测试绝不能污染 `public` 业务表或调用真实计费模型。
4. **运行目录分离**：Docker 数据卷位于 `.local/volumes/`（可能为 root 属主），本地进程 PID 与日志统一放在 `.run/`，不要混入 `.local/`。
5. **进度同步习惯**：每次完成一个里程碑或重要结构变更后，顺手更新 `docs/STATUS.md`，方便后续新对话无缝衔接。

## 5. 常用命令速查

```bash
# 一键启停本地服务（前端 http://127.0.0.1:5175，后端 http://127.0.0.1:5050）
./start-local.sh
./stop-local.sh

# 同步 Youning 人格配置到数据库
cd backend && ../.venv/bin/flask --app app seed-personas

# 运行后端自动化测试（含 20 条安全红线用例 + pgvector 检索）
cd backend && ../.venv/bin/pytest -v

# 前端类型检查与构建
cd frontend && npm run build
```
