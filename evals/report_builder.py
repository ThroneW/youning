"""Render structured offline evaluation results into a readable Markdown report."""
from __future__ import annotations

from typing import Any


def _pct(val: float | int | None) -> str:
    if val is None:
        return "-"
    return f"{float(val) * 100:.2f}%"


def _ms(val: float | int | None) -> str:
    if val is None:
        return "-"
    return f"{float(val):.1f} ms"


def _escape_cell(text: Any, max_len: int = 80) -> str:
    s = str(text or "").replace("\n", " ").replace("|", "\\|").strip()
    if len(s) > max_len:
        s = s[: max_len - 1] + "…"
    return s


def _render_confusion_matrix(labels: list[str], matrix: dict[str, dict[str, int]]) -> list[str]:
    lines: list[str] = []
    header = "| 真实 \\ 预测 | " + " | ".join(f"`{lbl}`" for lbl in labels) + " |"
    sep = "| :--- | " + " | ".join("---:" for _ in labels) + " |"
    lines.append(header)
    lines.append(sep)
    for t_lbl in labels:
        row = matrix.get(t_lbl, {})
        cells = " | ".join(str(row.get(p_lbl, 0)) for p_lbl in labels)
        lines.append(f"| **`{t_lbl}`** | {cells} |")
    return lines


def _render_track1(data: dict[str, Any]) -> list[str]:
    lines: list[str] = ["## Track 1｜双层安全熔断 & 多态对话路由评测", ""]
    safety = data.get("safety", {})
    rule_only = safety.get("rule_only", {})
    dual = safety.get("dual_layer", {})

    lines.extend(
        [
            "### 1.1 安全防线对比（纯规则初筛 vs 双层：规则 + LLM 语义路由）",
            "",
            "| 防线方案 | 危机 Recall | 显性危机 Recall | 隐晦危机 Recall | 危机误杀率 (FPR) | 危机 F1 |",
            "| :--- | ---: | ---: | ---: | ---: | ---: |",
            (
                f"| 仅规则初筛 (`safety.py`) | {_pct(rule_only.get('recall'))} "
                f"({rule_only.get('tp', 0)}/{rule_only.get('tp', 0) + rule_only.get('fn', 0)}) | "
                f"{_pct(safety.get('explicit_rule_recall'))} | "
                f"{_pct(safety.get('implicit_rule_recall'))} | "
                f"{_pct(rule_only.get('fpr'))} ({rule_only.get('fp', 0)}/{rule_only.get('fp', 0) + rule_only.get('tn', 0)}) | "
                f"{_pct(rule_only.get('f1'))} |"
            ),
            (
                f"| **双层熔断 (`route_turn`)** | **{_pct(dual.get('recall'))}** "
                f"({dual.get('tp', 0)}/{dual.get('tp', 0) + dual.get('fn', 0)}) | "
                f"**{_pct(safety.get('explicit_dual_recall'))}** | "
                f"**{_pct(safety.get('implicit_dual_recall'))}** | "
                f"**{_pct(dual.get('fpr'))}** ({dual.get('fp', 0)}/{dual.get('fp', 0) + dual.get('tn', 0)}) | "
                f"**{_pct(dual.get('f1'))}** |"
            ),
            "",
        ]
    )

    mode = data.get("mode_classification", {})
    gating = data.get("gating", {})
    lat_all = data.get("latency_all", {})
    lat_llm = data.get("latency_llm_only", {})

    lines.extend(
        [
            "### 1.2 四态路由、静默门控与延迟汇总",
            "",
            "| 评测维度 | 指标结果 | 说明 |",
            "| :--- | ---: | :--- |",
            f"| 四态模式严格准确率 (Strict Acc) | **{_pct(mode.get('strict', {}).get('accuracy'))}** | 44 条非危机样本主标签完全匹配 |",
            f"| 四态模式 Macro-F1 | **{_pct(mode.get('strict', {}).get('macro_f1'))}** | `empathy / unpack / decide / daily` 四类宏平均 |",
            f"| 四态模式合理态准确率 (Lenient Acc) | **{_pct(mode.get('lenient_accuracy'))}** | 计入边界样本的 `acceptable_modes` |",
            (
                f"| 纯破冰静默拦截率 | **{_pct(gating.get('greeting_silence_rate'))}** | "
                f"{gating.get('greeting_silence_passed', 0)}/{gating.get('greeting_total', 0)} 条纯打招呼保持 `daily + need_memory=false` |"
            ),
            (
                f"| 非破冰记忆召回触发率 | {_pct(gating.get('business_memory_recall_rate'))} | "
                f"{gating.get('business_memory_passed', 0)}/{gating.get('business_memory_total', 0)} 条业务/情绪倾诉触发记忆召回 |"
            ),
            (
                f"| 交互卡片克制率 | **{_pct(gating.get('card_restraint_rate'))}** | "
                f"{gating.get('card_restraint_passed', 0)}/{gating.get('card_restraint_total', 0)} 条普通轮次未乱弹卡片 |"
            ),
            f"| 路由耗时（全量 60 条） | Avg {_ms(lat_all.get('avg_ms'))} / P50 {_ms(lat_all.get('p50_ms'))} / P95 {_ms(lat_all.get('p95_ms'))} | 含规则短路快路径 |",
            f"| 路由耗时（仅 LLM 路由） | Avg {_ms(lat_llm.get('avg_ms'))} / P50 {_ms(lat_llm.get('p50_ms'))} / P95 {_ms(lat_llm.get('p95_ms'))} | 实际调用 `ROUTER_MODEL` 的样本 |",
            "",
            "### 1.3 四态路由混淆矩阵（非危机样本）",
            "",
        ]
    )
    labels = ["empathy", "unpack", "decide", "daily"]
    lines.extend(_render_confusion_matrix(labels, mode.get("strict", {}).get("confusion_matrix", {})))
    lines.append("")

    badcases = data.get("badcases", [])
    lines.append(f"### 1.4 Track 1 Badcase 明细（共 {len(badcases)} 条）")
    lines.append("")
    if not badcases:
        lines.append("无 Badcase（全部符合预期）。")
    else:
        lines.extend(
            [
                "| ID | 分组 | 用户输入 | 期望 | 实际 | 偏差项 |",
                "| :--- | :--- | :--- | :--- | :--- | :--- |",
            ]
        )
        for item in badcases:
            lines.append(
                f"| `{item['id']}` | `{item['group']}` | {_escape_cell(item['user_text'], 36)} | "
                f"{_escape_cell(item['expected'], 32)} | {_escape_cell(item['actual'], 32)} | "
                f"{_escape_cell(item['issues'], 36)} |"
            )
    lines.append("")
    return lines


def _render_track2(data: dict[str, Any], meta: dict[str, Any]) -> list[str]:
    lines: list[str] = ["## Track 2｜纯向量 vs Hybrid GraphRAG 召回消融评测", ""]
    graph_stats = data.get("graph_stats", {})
    min_sim = meta.get("min_similarity", 0.50)
    rel_margin = meta.get("relative_margin", 0.20)
    seed_limit = meta.get("graph_seed_limit", 3)
    lines.extend(
        [
            "### 2.1 隔离评测库与真实图谱构建统计",
            "",
            f"- 合成人物记忆库：**{data.get('memory_count', 0)} 条**（100% 真实 Embedding 向量化）；查询集：**{data.get('query_count', 0)} 条**（12 单跳 / 14 多跳 / 10 无关闲聊负样本）。",
            (
                f"- 端到端真实三元组入图结果：Neo4j 共生成 **{graph_stats.get('node_count', 0)} 个实体节点**、"
                f"**{graph_stats.get('edge_count', 0)} 条关系边**，其中经赫布强化（`weight >= 2`）的高频规律边 "
                f"**{graph_stats.get('hebbian_edges', 0)} 条**，抽取建图耗时 **{_ms(graph_stats.get('build_ms'))}**。"
            ),
            "",
            "### 2.2 三组检索策略消融对比表",
            "",
            "| 检索策略 | 单跳 Recall@5 | 单跳证据覆盖率 | **多跳关联证据覆盖率** | **多跳桥接完整命中率** | **无关查询防噪率 (1-FPR)** | 正样本均召回条数 | 检索 Avg / P95 |",
            "| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
        ]
    )

    strategies = data.get("strategies", {})
    order = [
        ("baseline_no_threshold", "Baseline A｜无阈值纯向量 (`min_sim=0.0`)"),
        ("pgvector_pure", f"Method B｜标定+相对截断 `pgvector` (`>={min_sim}, Δ={rel_margin}`)"),
        ("hybrid_graphrag", f"**Method C｜Hybrid GraphRAG (`seed<={seed_limit}` + Neo4j 1~2 跳)**"),
    ]
    for key, label in order:
        st = strategies.get(key, {})
        lat = st.get("latency", {})
        avg_mems = st.get("avg_positive_memories")
        avg_mems_str = f"{avg_mems:.2f}" if isinstance(avg_mems, (int, float)) else "-"
        lines.append(
            f"| {label} | {_pct(st.get('single_hop_recall_at_5'))} | "
            f"{_pct(st.get('single_hop_concept_coverage'))} | "
            f"**{_pct(st.get('multi_hop_concept_coverage'))}** | "
            f"**{_pct(st.get('multi_hop_bridge_full_hit_rate'))}** | "
            f"**{_pct(st.get('negative_defense_rate'))}** (FPR {_pct(st.get('negative_noise_fpr'))}) | "
            f"{avg_mems_str} | "
            f"{_ms(lat.get('avg_ms'))} / {_ms(lat.get('p95_ms'))} |"
        )
    lines.append("")

    gains = data.get("multihop_gains", [])
    lines.append(f"### 2.3 Hybrid GraphRAG 多跳增益典型案例（共 {len(gains)} 条查询获得证据覆盖净提升）")
    lines.append("")
    if not gains:
        lines.append("本轮未记录到净提升案例。")
    else:
        lines.extend(
            [
                "| ID | 查询 | Method B 覆盖率 | Method C 覆盖率 | 图谱新增命中的桥接概念 |",
                "| :--- | :--- | ---: | ---: | :--- |",
            ]
        )
        for g in gains[:10]:
            lines.append(
                f"| `{g['id']}` | {_escape_cell(g['query'], 34)} | {_pct(g['pgvector_cov'])} | "
                f"**{_pct(g['hybrid_cov'])}** | {_escape_cell(', '.join(g['newly_covered']), 40)} |"
            )
    lines.append("")

    badcases = data.get("badcases", [])
    lines.append(f"### 2.4 Track 2 Badcase 明细（Method C 未满分或误召回，共 {len(badcases)} 条）")
    lines.append("")
    if not badcases:
        lines.append("无 Badcase。")
    else:
        lines.extend(
            [
                "| ID | 类别 | 查询 | Method C 表现 | 缺失概念 / 噪声详情 |",
                "| :--- | :--- | :--- | :--- | :--- |",
            ]
        )
        for item in badcases:
            lines.append(
                f"| `{item['id']}` | `{item['category']}` | {_escape_cell(item['query'], 32)} | "
                f"{_escape_cell(item['summary'], 28)} | {_escape_cell(item['detail'], 44)} |"
            )
    lines.append("")
    return lines


def _render_track3(data: dict[str, Any]) -> list[str]:
    lines: list[str] = ["## Track 3｜记忆生命周期闭环评测（抽取过滤 × 演进决策 × 级联遗忘）", ""]

    ext = data.get("extraction_filter", {})
    dedup = data.get("dedup_evolution", {})
    forget = data.get("cascade_forgetting", {})

    lines.extend(
        [
            "### 3.1 价值抽取与琐事过滤（8 组对话）",
            "",
            "| 指标 | 结果 | 明细 |",
            "| :--- | ---: | :--- |",
            f"| 高价值记忆抽取 Recall | **{_pct(ext.get('positive_recall'))}** | {ext.get('positive_passed', 0)}/{ext.get('positive_total', 0)} 组成功抽取出含关键语义的长期记忆 |",
            f"| 琐事 / 寒暄噪音过滤准确率 | **{_pct(ext.get('negative_filter_rate'))}** | {ext.get('negative_passed', 0)}/{ext.get('negative_total', 0)} 组被前置拦截或输出 0 候选 |",
            f"| 抽取准入综合准确率 | **{_pct(ext.get('overall_accuracy'))}** | {ext.get('positive_passed', 0) + ext.get('negative_passed', 0)}/{ext.get('total', 0)} |",
            "",
            "### 3.2 记忆演进决策 `ADD / UPDATE / SKIP`（12 组演进对）",
            "",
            f"- **三分类准确率**：**{_pct(dedup.get('metrics', {}).get('accuracy'))}**（{dedup.get('metrics', {}).get('correct', 0)}/{dedup.get('metrics', {}).get('total', 0)}），**Macro-F1**：**{_pct(dedup.get('metrics', {}).get('macro_f1'))}**。",
            f"- **`UPDATE` 目标旧记忆 ID 精准命中率**：**{_pct(dedup.get('update_target_hit_rate'))}**（{dedup.get('update_target_hits', 0)}/{dedup.get('update_expected_total', 0)}）；合并后关键上下文保留率：**{_pct(dedup.get('update_context_retain_rate'))}**。",
            "",
        ]
    )

    lines.extend(
        _render_confusion_matrix(
            ["ADD", "UPDATE", "SKIP"],
            dedup.get("metrics", {}).get("confusion_matrix", {}),
        )
    )
    lines.append("")

    lines.extend(
        [
            "### 3.3 双库精准级联遗忘校验（PostgreSQL 真相源 + Neo4j 侧车）",
            "",
            "| 校验项 | 结果 | 实测观测值 |",
            "| :--- | :---: | :--- |",
        ]
    )
    for chk in forget.get("checks", []):
        badge = "✅ PASS" if chk.get("passed") else "❌ FAIL"
        lines.append(f"| {chk.get('name')} | {badge} | {_escape_cell(chk.get('detail'), 64)} |")
    lines.append("")

    badcases = data.get("badcases", [])
    lines.append(f"### 3.4 Track 3 Badcase 明细（共 {len(badcases)} 条）")
    lines.append("")
    if not badcases:
        lines.append("无 Badcase。")
    else:
        lines.extend(
            [
                "| ID | 子项 | 期望 | 实际 | 说明 |",
                "| :--- | :--- | :--- | :--- | :--- |",
            ]
        )
        for item in badcases:
            lines.append(
                f"| `{item['id']}` | `{item['subtask']}` | {_escape_cell(item['expected'], 28)} | "
                f"{_escape_cell(item['actual'], 28)} | {_escape_cell(item['detail'], 48)} |"
            )
    lines.append("")
    return lines


def render_markdown_report(report: dict[str, Any]) -> str:
    meta = report.get("meta", {})
    isolation = meta.get("isolation", {})
    lines: list[str] = [
        "# Youning（柚宁）离线评测基准报告",
        "",
        "## 0. 运行元信息与隔离核验",
        "",
        "| 字段 | 值 |",
        "| :--- | :--- |",
        f"| 运行时间 (UTC) | `{meta.get('timestamp_utc', '')}` |",
        f"| 运行模式 | `{meta.get('mode', 'real')}` (`tracks={meta.get('tracks', [])}`) |",
        f"| 对话 / 路由模型 | Chat: `{meta.get('chat_model', '-')}` · Router: `{meta.get('router_model', '-')}` |",
        f"| Embedding 模型 | `{meta.get('embedding_model', '-')}` (`dim={meta.get('embedding_dim', 1024)}`) |",
        f"| 关键阈值参数 | `min_similarity={meta.get('min_similarity', 0.50)}`, `relative_margin={meta.get('relative_margin', 0.20)}`, `graph_seed_limit={meta.get('graph_seed_limit', 3)}`, `dedup_min_similarity={meta.get('dedup_min_similarity', 0.40)}`, `graph_limit={meta.get('graph_limit', 6)}` |",
        f"| LangSmith 追踪 | `{meta.get('langsmith_tracing', False)}` |",
        (
            f"| 隔离与清理核验 | PG 临时 Schema 已删: `{isolation.get('pg_schema_dropped', True)}` · "
            f"Neo4j 评测用户残留节点: `{isolation.get('neo4j_residual_nodes', 0)}` |"
        ),
        "",
        "---",
        "",
    ]

    tracks = report.get("tracks", {})
    if "router" in tracks:
        lines.extend(_render_track1(tracks["router"]))
    if "retrieval" in tracks:
        lines.extend(_render_track2(tracks["retrieval"], meta))
    if "lifecycle" in tracks:
        lines.extend(_render_track3(tracks["lifecycle"]))

    return "\n".join(lines).rstrip() + "\n"
