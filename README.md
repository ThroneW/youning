# Youning（柚宁）— 个人成长与情绪陪伴 Agent

> 带着夏天的清凉与晚霞的宁静，面向大学生与自我成长人群的成长咨询与温暖陪伴空间。  
> **安全边界**：Youning 是 AI 成长伙伴，并非专业心理医生或临床医疗工具；遇到心理危机信号时会第一时间温柔承接并引导寻求现实专业援助。

---

## 技术栈

- **基础设施**：Docker Compose（仅 2 个容器：`pgvector/pgvector:pg16` + `redis:7-alpine`）
- **后端**：Flask + SQLAlchemy + Alembic + Celery + `pgvector`（纯 REST + SSE API）
- **Agent 引擎**：原生 Python 轻量管线 + 官方 `openai` SDK（Chat Completions 兼容协议，支持 DeepSeek / Qwen / OpenAI 等任意兼容模型）
- **前端**：React + TypeScript + Vite + Tailwind CSS（温暖治愈风，预留角色立绘表情与语音槽位）

---

## 快速开始

### 1. 配置环境变量

项目根目录下已有 `.env.example`（`.env` 已被 Git 忽略）：

```bash
cp .env.example .env
chmod 600 .env
```

编辑 `.env`，重点填写你的模型配置（例如 DeepSeek）：

```ini
CHAT_MODEL_BASE_URL=https://api.deepseek.com
CHAT_MODEL_API_KEY=你的_DeepSeek_API_Key
CHAT_MODEL_NAME=deepseek-chat   # 或你的服务商提供的 deepseek-v4.1-flash 模型名
```

*(默认端口：PostgreSQL `5435`、Redis `6385`、后端 API `5050`、前端 `5175`，不会与本机 `5432`/`6379`/`5000` 冲突。)*

### 2. 一键启动与停止

```bash
./start-local.sh
```

启动后在浏览器打开：**http://127.0.0.1:5175**

停止服务（数据卷完整保留在 `.local/volumes/`）：

```bash
./stop-local.sh
```

### 3. 运行自动化测试（含 20 条安全红线用例与 pgvector 检索）

```bash
cd backend
../.venv/bin/pytest -v
```

测试会在临时 PostgreSQL Schema 中隔离执行并在结束后自动清理，不污染业务数据，也不调用外部计费模型。

---

## 演进路线

- **Milestone 1（已完成）**：独立架构 + 多用户隔离 + 3 步初次见面引导 + Youning 初代人格（学姐/学妹可切）+ 双层安全红线 + 四态路由 + DeepSeek 流式对话 + 交互选项胶囊卡 + 轻量断流容错 + 温暖前端 + 手动记忆本。
- **Milestone 2（下一阶段）**：接入阿里云百炼 `text-embedding-v4`（1024 维）+ Celery 异步记忆抽取与去重演进 + `pgvector` 混合召回。
- **Milestone 3**：大学生高频成长心理学策略卡库 + 情绪/抉择复盘卡片 + 按需联网搜索工具。
- **Milestone 4**：自用对话回归评测集 + 每周成长回信 + 语音（ASR/TTS）+ 多表情角色立绘 + 学长/长者角色扩展。
