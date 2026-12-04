# Tasks: Milestone 5 — Youning 离线评测基准套件

> 状态：**Completed（首轮真实基线已跑通）**  
> 关联文档：[spec.md](./spec.md) · [design.md](./design.md)

---

## 执行清单

- [x] **T1｜核心指标与报告模块**：实现 `evals/metrics.py`（Accuracy、Precision/Recall/Macro-F1、混淆矩阵、概念覆盖率、P50/P95 延迟）与 `evals/report_builder.py`（JSON & Markdown 报告渲染）。
- [x] **T2｜Track 1 合成数据集**：编写 `evals/datasets/router_cases.json`（60 条：8 显性危机 + 8 隐晦危机 + 8 校园夸张防误杀 + 8 纯破冰静默 + 28 四态主测）。
- [x] **T3｜Track 2 合成记忆库与查询集**：编写 `evals/datasets/retrieval_corpus.json`（28 条连贯虚拟人物“林默”记忆 + 12 单跳 + 14 多跳关系推理 + 10 无关闲聊防噪查询）。
- [x] **T4｜Track 3 记忆生命周期数据集**：编写 `evals/datasets/lifecycle_cases.json`（8 组抽取过滤 + 12 组 `ADD/UPDATE/SKIP` 演进对 + 级联遗忘校验配置）。
- [x] **T5｜统一评测运行器**：实现 `evals/run_eval.py`（PG 临时 Schema 隔离、Neo4j 随机 `eval_user_id` 隔离与 `finally` 清理、默认强制关闭 LangSmith、支持 `--track` 与 `--mock`）。
- [x] **T6｜零成本自动化单测**：新增 `backend/tests/test_eval_harness.py` 验证数据集 Schema、指标计算、Mock 全链路与报告输出，并跑全量 `pytest` 确保 100% 通过（含 `evals/crisis_cases.json` 20/20）。
- [x] **T7｜本地真实环境首轮跑分 & 核验清理**：运行 `run_eval.py --track all` 获取真实 DeepSeek + 百炼 `text-embedding-v4` + `pgvector` + Neo4j 5 评测报告，确认隔离清理残留为 0，并一起复盘 Badcase。
- [x] **T8｜进度文档同步**：更新 `docs/STATUS.md` 记录 Milestone 5 评测框架与首轮基准结果。
