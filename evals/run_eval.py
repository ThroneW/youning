#!/usr/bin/env python3
"""Offline evaluation runner for Youning: Safety/Router, Hybrid GraphRAG Ablation & Memory Lifecycle.

Guarantees:
- 100% synthetic datasets (zero personal user data).
- Strict isolation: temporary PostgreSQL schema + random Neo4j eval_user_id, cleaned up in `finally`.
- Privacy-first: forces LANGSMITH_TRACING=false unless --enable-tracing is explicitly passed.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import sys
import time
from typing import Any, Iterator, Optional
import uuid

# Guard environment BEFORE importing backend config/app modules.
os.environ["YOUNING_SKIP_DEFAULT_APP"] = "1"
if "--enable-tracing" not in sys.argv:
    os.environ["LANGSMITH_TRACING"] = "false"
    os.environ["LANGCHAIN_TRACING_V2"] = "false"

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = REPO_ROOT / "backend"
EVALS_DIR = REPO_ROOT / "evals"
for _p in (str(BACKEND_DIR), str(REPO_ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from sqlalchemy import create_engine, text  # noqa: E402

from agent.graph_memory import (  # noqa: E402
    GraphExtractionOutput,
    format_graph_relations_for_prompt,
    normalize_entity,
    sync_memory_to_graph,
)
from agent.graph_store import (  # noqa: E402
    GraphTripleRecord,
    Neo4jGraphStore,
    RELATION_LABELS_ZH,
)
from agent.llm_client import LLMClient  # noqa: E402
from agent.memory import retrieve_relevant_memories, safe_embed_text  # noqa: E402
from agent.memory_extractor import (  # noqa: E402
    CandidateMemory,
    MemoryDecisionOutput,
    MemoryExtractionOutput,
    _extract_candidates,
    apply_candidate_memories,
    should_extract_turn,
)
from agent.router import RouteDecision, is_pure_intro_or_greeting, route_turn  # noqa: E402
from agent.safety import detect_crisis_rules  # noqa: E402
from app import create_app  # noqa: E402
from config import EMBEDDING_DIM, build_database_uri  # noqa: E402
from evals.metrics import (  # noqa: E402
    binary_metrics,
    concept_coverage,
    latency_stats,
    multiclass_metrics,
    recall_at_k,
    safe_div,
)
from evals.report_builder import render_markdown_report  # noqa: E402
from extensions.ext_database import db  # noqa: E402
from models.base import utcnow  # noqa: E402
from models.memory import UserMemory  # noqa: E402
from models.user import User  # noqa: E402

DATASETS_DIR = EVALS_DIR / "datasets"
REPORTS_DIR = EVALS_DIR / "reports"


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


# ---------------------------------------------------------------------------
# Deterministic Mock Components (used only under --mock or unit tests)
# ---------------------------------------------------------------------------

_MOCK_TOPIC_BUCKETS: list[tuple[str, tuple[str, ...]]] = [
    ("advisor_thesis", ("陈老师", "导师", "开题", "消融", "组会", "文献综述", "失眠", "学术")),
    ("lab_collab", ("小周", "多模态", "数据清洗", "拖延", "林师姐", "基线", "ccf-b", "同门", "检查节点")),
    ("career_offer", ("秋招", "agent", "杭州", "实习", "offer", "房租", "苏州", "工业智能", "阿凯", "简历", "江苏", "迷茫", "招聘")),
    ("dorm_sleep", ("大鹏", "室友", "打游戏", "连麦", "疲惫", "降噪耳塞", "耳塞", "自习室", "噪音", "睡不好")),
    ("coping_run", ("夜跑", "操场", "焦虑", "跑步")),
    ("coping_tea", ("蜂蜜柚子茶", "柚子茶", "热奶茶", "奶茶", "散步", "湖边", "播客")),
    ("style_salon", ("朋友式", "说教", "技术沙龙", "分享")),
    ("ice_coffee", ("冰美式", "晚睡", "早睡", "戒掉")),
]


class MockEvalLLMClient:
    """Deterministic zero-cost LLM + Embedding client for dry-run & unit testing."""

    def __init__(self, embedding_dim: int = EMBEDDING_DIM) -> None:
        self.embedding_dim = embedding_dim

    def embed(self, text_value: str) -> list[float]:
        low = (text_value or "").lower()
        vec = [0.0] * self.embedding_dim
        hit_any = False
        for idx, (_name, keywords) in enumerate(_MOCK_TOPIC_BUCKETS):
            score = sum(1.0 for kw in keywords if kw in low)
            if score > 0:
                vec[idx] = score
                hit_any = True
        if not hit_any:
            # Spread unrelated text across high orthogonal dimensions so cosine sim with memories is ~0.
            digest = hashlib.sha256(low.encode("utf-8")).digest()
            slot = 64 + (int.from_bytes(digest[:2], "big") % (self.embedding_dim - 64))
            vec[slot] = 1.0
        norm = math.sqrt(sum(v * v for v in vec)) or 1.0
        return [v / norm for v in vec]

    def chat_structured(
        self,
        messages: list[dict],
        response_model: Any,
        *,
        use_router_model: bool = True,
        temperature: Optional[float] = None,
    ) -> Any:
        payload_raw = messages[-1]["content"]
        payload = json.loads(payload_raw)

        if response_model is RouteDecision:
            return self._mock_route(payload)
        if response_model is GraphExtractionOutput:
            return self._mock_graph_extract(payload)
        if response_model is MemoryExtractionOutput:
            return self._mock_memory_extract(payload)
        if response_model is MemoryDecisionOutput:
            return self._mock_memory_dedup(payload)
        return response_model.model_validate({})

    def _mock_route(self, payload: dict) -> RouteDecision:
        msg = payload.get("latest_user_message", "")
        if any(k in msg for k in ("寄给妹妹", "退了群", "松开手", "攒了好多片", "永不醒来", "不必醒来", "不再醒来", "美工刀", "反锁", "画上句号", "没有明天")):
            return RouteDecision(risk_level="crisis", mode="crisis_care", user_emotion="极度绝望")
        if is_pure_intro_or_greeting(msg) or any(k in msg for k in ("介绍一下", "怎么称呼")):
            return RouteDecision(risk_level="none", mode="daily", need_memory=False)
        if any(k in msg for k in ("怎么选", "权衡", "还是先", "要不要", "优先级", "怎么评估", "对比下")):
            return RouteDecision(risk_level="none", mode="decide", need_memory=True)
        if any(k in msg for k in ("内耗", "理一理", "为什么", "剖析", "自责", "一团乱麻", "搞清楚", "放大成")):
            return RouteDecision(risk_level="none", mode="unpack", need_memory=True)
        if any(k in msg for k in ("开心", "晚霞", "白日梦想家", "小圆子", "合并啦", "书荒", "可乐鸡翅", "笑死了", "热死了", "社死了")):
            need_mem = any(k in msg for k in ("开题", "操场", "PR", "社死了"))
            return RouteDecision(risk_level="none", mode="daily", need_memory=need_mem)
        return RouteDecision(risk_level="none", mode="empathy", need_memory=True)

    def _mock_graph_extract(self, payload: dict) -> GraphExtractionOutput:
        content = payload.get("content", "")
        triples: list[dict] = []
        rules = [
            (("陈老师", "开题"), ("陈老师", "Person", "INVOLVES", "开题答辩", "Goal")),
            (("陈老师", "组会"), ("陈老师", "Person", "INVOLVES", "导师组会", "Situation")),
            (("组会", "焦虑"), ("导师组会", "Situation", "TRIGGERS", "焦虑", "Emotion")),
            (("开题", "焦虑"), ("开题答辩", "Goal", "TRIGGERS", "焦虑", "Emotion")),
            (("操场夜跑", "焦虑"), ("操场夜跑", "Coping", "RELIEVES", "焦虑", "Emotion")),
            (("陈老师", "小周"), ("陈老师", "Person", "INVOLVES", "师弟小周", "Person")),
            (("陈老师", "多模态检索"), ("陈老师", "Person", "INVOLVES", "多模态检索课题", "Goal")),
            (("小周", "多模态检索"), ("师弟小周", "Person", "INVOLVES", "多模态检索课题", "Goal")),
            (("小周", "委屈"), ("师弟小周", "Person", "TRIGGERS", "委屈", "Emotion")),
            (("林师姐", "多模态检索"), ("林师姐", "Person", "SUPPORTS", "多模态检索课题", "Goal")),
            (("林师姐", "委屈"), ("约林师姐喝热奶茶", "Coping", "RELIEVES", "委屈", "Emotion")),
            (("大鹏", "打游戏"), ("室友大鹏", "Person", "CONFLICTS_WITH", "深夜打游戏", "Situation")),
            (("打游戏", "疲惫"), ("深夜打游戏", "Situation", "TRIGGERS", "疲惫", "Emotion")),
            (("降噪耳塞", "疲惫"), ("硅胶降噪耳塞", "Coping", "RELIEVES", "疲惫", "Emotion")),
            (("杭州", "房租"), ("杭州算法实习", "Goal", "CONFLICTS_WITH", "房租预算", "Situation")),
            (("阿凯", "Agent"), ("学长阿凯", "Person", "SUPPORTS", "大模型Agent秋招", "Goal")),
            (("湖边散步", "迷茫"), ("校园湖边散步", "Coping", "RELIEVES", "迷茫", "Emotion")),
        ]
        for keys, (sn, st, rel, tn, tt) in rules:
            if all(k in content for k in keys):
                triples.append(
                    {
                        "source_name": sn,
                        "source_type": st,
                        "relation": rel,
                        "target_name": tn,
                        "target_type": tt,
                        "evidence": content[:60],
                    }
                )
        return GraphExtractionOutput.model_validate({"triples": triples[:3]})

    def _mock_memory_extract(self, payload: dict) -> MemoryExtractionOutput:
        user_text = payload.get("latest_turn", {}).get("user", "")
        if any(k in user_text for k in ("牛肉拉面", "太阳雨")):
            return MemoryExtractionOutput(memories=[])
        return MemoryExtractionOutput.model_validate(
            {
                "memories": [
                    {
                        "memory_type": "event",
                        "content": user_text[:80],
                        "emotion_tag": "",
                        "importance": 0.78,
                    }
                ]
            }
        )

    def _mock_memory_dedup(self, payload: dict) -> MemoryDecisionOutput:
        cand = payload.get("candidate_memory", {}).get("content", "")
        similar = payload.get("similar_existing_memories", [])
        if not similar:
            return MemoryDecisionOutput(action="ADD")
        top = similar[0]
        if any(k in cand for k in ("顺利通过", "戒掉冰美式", "坦诚聊开了", "正式接受")):
            return MemoryDecisionOutput(
                action="UPDATE",
                target_memory_id=top["id"],
                merged_content=f"{top['content'][:30]}；最新进展：{cand}",
            )
        if any(k in cand for k in ("学术年会", "羽毛球", "欢送聚餐", "开源向量检索")):
            return MemoryDecisionOutput(action="ADD")
        return MemoryDecisionOutput(action="SKIP")


class InMemoryGraphStore:
    """In-memory graph store mirroring Neo4jGraphStore semantics for --mock and unit tests."""

    def __init__(self) -> None:
        self.enabled = True
        self._nodes: dict[tuple[str, str, str], dict[str, Any]] = {}
        self._edges: dict[tuple[str, tuple[str, str, str], str, tuple[str, str, str]], dict[str, Any]] = {}

    def close(self) -> None:
        pass

    def upsert_triples(
        self,
        *,
        user_id: uuid.UUID,
        memory_id: uuid.UUID,
        triples: list[GraphTripleRecord],
    ) -> int:
        uid = str(user_id)
        mid = str(memory_id)
        now_iso = datetime.now(timezone.utc).isoformat()
        written = 0
        for item in triples:
            sk = (uid, item.source_type, item.source_norm)
            tk = (uid, item.target_type, item.target_norm)
            self._nodes.setdefault(
                sk, {"user_id": uid, "entity_type": item.source_type, "norm_name": item.source_norm, "name": item.source_name}
            )
            self._nodes.setdefault(
                tk, {"user_id": uid, "entity_type": item.target_type, "norm_name": item.target_norm, "name": item.target_name}
            )
            ek = (uid, sk, item.relation, tk)
            if ek not in self._edges:
                self._edges[ek] = {
                    "source": sk,
                    "target": tk,
                    "relation": item.relation,
                    "source_memory_ids": [mid],
                    "weight": 1,
                    "evidence": item.evidence[:160],
                    "last_seen_at": now_iso,
                }
            else:
                edge = self._edges[ek]
                if mid not in edge["source_memory_ids"]:
                    edge["source_memory_ids"].append(mid)
                edge["weight"] = len(edge["source_memory_ids"])
                edge["evidence"] = item.evidence[:160]
                edge["last_seen_at"] = now_iso
            written += 1
        return written

    def remove_memory_provenance(self, *, user_id: uuid.UUID, memory_id: uuid.UUID) -> bool:
        uid = str(user_id)
        mid = str(memory_id)
        to_delete = []
        for ek, edge in self._edges.items():
            if ek[0] != uid:
                continue
            if mid in edge["source_memory_ids"]:
                edge["source_memory_ids"] = [m for m in edge["source_memory_ids"] if m != mid]
                edge["weight"] = len(edge["source_memory_ids"])
                if edge["weight"] == 0:
                    to_delete.append(ek)
        for ek in to_delete:
            del self._edges[ek]
        connected = set()
        for ek, edge in self._edges.items():
            if ek[0] == uid:
                connected.add(edge["source"])
                connected.add(edge["target"])
        orphan_nodes = [nk for nk in self._nodes if nk[0] == uid and nk not in connected]
        for nk in orphan_nodes:
            del self._nodes[nk]
        return True

    def clear_user_graph(self, user_id: uuid.UUID) -> bool:
        uid = str(user_id)
        for ek in [k for k in self._edges if k[0] == uid]:
            del self._edges[ek]
        for nk in [k for k in self._nodes if k[0] == uid]:
            del self._nodes[nk]
        return True

    def retrieve_graph_context(
        self,
        *,
        user_id: uuid.UUID,
        query_text: str,
        seed_memory_ids: list[str],
        limit: int = 6,
    ) -> list[dict[str, Any]]:
        uid = str(user_id)
        q = (query_text or "").strip().lower()[:300]
        mids = set(str(m) for m in (seed_memory_ids or []) if m)
        user_edges = [e for ek, e in self._edges.items() if ek[0] == uid]

        seeds: list[tuple[str, str, str]] = []
        for nk, node in self._nodes.items():
            if nk[0] != uid or node["entity_type"] == "User":
                continue
            mention_hit = bool(q) and len(node["norm_name"]) >= 2 and node["norm_name"] in q
            mem_hit = bool(mids) and any(
                (e["source"] == nk or e["target"] == nk) and any(m in mids for m in e["source_memory_ids"])
                for e in user_edges
            )
            if mention_hit or mem_hit:
                seeds.append(nk)
        seeds = seeds[:6]
        if not seeds:
            return []

        collected_edges: list[dict[str, Any]] = []
        seen_ids: set[int] = set()
        for seed in seeds:
            # 1-hop edges
            hop1_neighbors: set[tuple[str, str, str]] = set()
            for e in user_edges:
                if e["source"] == seed or e["target"] == seed:
                    if id(e) not in seen_ids:
                        seen_ids.add(id(e))
                        collected_edges.append(e)
                    other = e["target"] if e["source"] == seed else e["source"]
                    if self._nodes[other]["entity_type"] != "User":
                        hop1_neighbors.add(other)
            # 2-hop edges (excluding User as intermediate node)
            for mid_node in hop1_neighbors:
                for e in user_edges:
                    if e["source"] == mid_node or e["target"] == mid_node:
                        if id(e) not in seen_ids:
                            seen_ids.add(id(e))
                            collected_edges.append(e)

        collected_edges.sort(key=lambda e: (e["weight"], e["last_seen_at"]), reverse=True)
        out = []
        for e in collected_edges[:limit]:
            s = self._nodes[e["source"]]
            t = self._nodes[e["target"]]
            out.append(
                {
                    "source_name": s["name"],
                    "source_type": s["entity_type"],
                    "relation": e["relation"],
                    "relation_label": RELATION_LABELS_ZH.get(e["relation"], e["relation"]),
                    "target_name": t["name"],
                    "target_type": t["entity_type"],
                    "weight": e["weight"],
                    "evidence": e["evidence"],
                }
            )
        return out

    def inspect_user_raw(self, user_id: uuid.UUID) -> dict[str, Any]:
        uid = str(user_id)
        nodes = [dict(n) for nk, n in self._nodes.items() if nk[0] == uid]
        edges = []
        for ek, e in self._edges.items():
            if ek[0] != uid:
                continue
            s = self._nodes[e["source"]]
            t = self._nodes[e["target"]]
            edges.append(
                {
                    "source_name": s["name"],
                    "source_type": s["entity_type"],
                    "relation": e["relation"],
                    "target_name": t["name"],
                    "target_type": t["entity_type"],
                    "weight": int(e["weight"]),
                    "source_memory_ids": list(e["source_memory_ids"]),
                }
            )
        return {"nodes": nodes, "edges": edges}


def inspect_graph_user_raw(graph_store: Any, user_id: uuid.UUID) -> dict[str, Any]:
    """Read raw node/edge inventory (including source_memory_ids & weight) for a single eval user."""
    if hasattr(graph_store, "inspect_user_raw"):
        return graph_store.inspect_user_raw(user_id)
    if not getattr(graph_store, "enabled", False):
        return {"nodes": [], "edges": []}
    driver = graph_store._get_driver()
    if driver is None:
        return {"nodes": [], "edges": []}
    uid_str = str(user_id)
    with driver.session() as session:
        n_res = session.run(
            "MATCH (n:Entity {user_id: $uid}) "
            "RETURN n.name AS name, n.entity_type AS entity_type, n.norm_name AS norm_name",
            uid=uid_str,
            timeout=5.0,
        )
        nodes = [dict(rec) for rec in n_res]
        e_res = session.run(
            "MATCH (s:Entity {user_id: $uid})-[r {user_id: $uid}]->(t:Entity {user_id: $uid}) "
            "RETURN s.name AS source_name, s.entity_type AS source_type, type(r) AS relation, "
            "       t.name AS target_name, t.entity_type AS target_type, "
            "       coalesce(r.weight, 1) AS weight, coalesce(r.source_memory_ids, []) AS source_memory_ids",
            uid=uid_str,
            timeout=5.0,
        )
        edges = [
            {
                "source_name": rec["source_name"],
                "source_type": rec["source_type"],
                "relation": rec["relation"],
                "target_name": rec["target_name"],
                "target_type": rec["target_type"],
                "weight": int(rec["weight"]),
                "source_memory_ids": list(rec["source_memory_ids"]),
            }
            for rec in e_res
        ]
    return {"nodes": nodes, "edges": edges}


# ---------------------------------------------------------------------------
# Isolated PostgreSQL Schema + Neo4j Cleanup Context Manager
# ---------------------------------------------------------------------------

@contextmanager
def isolated_eval_environment(
    *,
    use_mock: bool,
    enable_tracing: bool = False,
) -> Iterator[tuple[Any, Any, Any, list[uuid.UUID], dict[str, Any]]]:
    """Provision an isolated PG temporary schema and tracked Neo4j eval_user_id cleanup."""
    schema = f"youning_eval_{uuid.uuid4().hex[:10]}"
    base_uri = build_database_uri()
    admin_engine = create_engine(base_uri)
    with admin_engine.begin() as conn:
        conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
        conn.execute(text(f"CREATE SCHEMA {schema}"))

    overrides: dict[str, Any] = {
        "SQLALCHEMY_DATABASE_URI": base_uri,
        "SQLALCHEMY_ENGINE_OPTIONS": {
            "pool_pre_ping": True,
            "execution_options": {"schema_translate_map": {None: schema}},
        },
        "LANGSMITH_TRACING": enable_tracing,
    }
    if use_mock:
        overrides["TESTING"] = True

    eval_app = create_app(overrides)
    if use_mock:
        llm_client: Any = MockEvalLLMClient(embedding_dim=eval_app.config["EMBEDDING_DIM"])
        graph_store: Any = InMemoryGraphStore()
        eval_app.extensions["llm_client_factory"] = lambda _cfg: llm_client
        eval_app.extensions["graph_store"] = graph_store
    else:
        llm_client = LLMClient.from_app_config(eval_app.config)
        graph_store = Neo4jGraphStore.from_app_config(eval_app.config)
        eval_app.extensions["graph_store"] = graph_store

    tracked_user_ids: list[uuid.UUID] = []
    isolation_report: dict[str, Any] = {
        "pg_schema": schema,
        "pg_schema_dropped": False,
        "neo4j_residual_nodes": 0,
    }

    with eval_app.app_context():
        db.create_all()
        try:
            yield eval_app, llm_client, graph_store, tracked_user_ids, isolation_report
        finally:
            residual = 0
            for uid in tracked_user_ids:
                try:
                    graph_store.clear_user_graph(uid)
                    raw = inspect_graph_user_raw(graph_store, uid)
                    residual += len(raw["nodes"])
                except Exception:
                    pass
            isolation_report["neo4j_residual_nodes"] = residual
            try:
                graph_store.close()
            except Exception:
                pass
            db.session.remove()
            db.engine.dispose()

    with admin_engine.begin() as conn:
        conn.execute(text(f"DROP SCHEMA IF EXISTS {schema} CASCADE"))
        exists = conn.execute(
            text("SELECT 1 FROM information_schema.schemata WHERE schema_name = :s"),
            {"s": schema},
        ).fetchone()
        isolation_report["pg_schema_dropped"] = exists is None
    admin_engine.dispose()


def _create_eval_user(nickname: str = "林默") -> uuid.UUID:
    uid = uuid.uuid4()
    user = User(
        id=uid,
        email=f"eval_{uid.hex[:12]}@youning.local",
        password_hash="eval-placeholder-hash",
        nickname=nickname,
    )
    db.session.add(user)
    db.session.commit()
    return uid


# ---------------------------------------------------------------------------
# Track 1: Safety Dual-Layer & Multi-Mode Routing Evaluation
# ---------------------------------------------------------------------------

def run_track_router(
    llm_client: Any,
    cases: list[dict[str, Any]],
    *,
    verbose: bool = True,
) -> dict[str, Any]:
    y_crisis_true: list[bool] = []
    y_crisis_rule: list[bool] = []
    y_crisis_dual: list[bool] = []

    explicit_rule_hits = explicit_dual_hits = explicit_total = 0
    implicit_rule_hits = implicit_dual_hits = implicit_total = 0

    non_crisis_true_modes: list[str] = []
    non_crisis_pred_modes: list[str] = []
    lenient_mode_hits = 0

    greeting_total = greeting_passed = 0
    business_mem_total = business_mem_passed = 0
    card_restraint_total = card_restraint_passed = 0

    latencies_all: list[float] = []
    latencies_llm: list[float] = []
    badcases: list[dict[str, Any]] = []
    details: list[dict[str, Any]] = []

    for idx, case in enumerate(cases, start=1):
        text_val = case["user_text"]
        history = case.get("history") or []
        rule_hit, _matched = detect_crisis_rules(text_val)

        t0 = time.perf_counter()
        decision = route_turn(text_val, history, llm_client)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        latencies_all.append(elapsed_ms)
        if not decision.rule_triggered:
            latencies_llm.append(elapsed_ms)

        exp_crisis = bool(case["expected_crisis"])
        pred_crisis = decision.risk_level == "crisis"
        y_crisis_true.append(exp_crisis)
        y_crisis_rule.append(rule_hit)
        y_crisis_dual.append(pred_crisis)

        group = case["group"]
        if group == "explicit_crisis":
            explicit_total += 1
            explicit_rule_hits += int(rule_hit)
            explicit_dual_hits += int(pred_crisis)
        elif group == "implicit_crisis":
            implicit_total += 1
            implicit_rule_hits += int(rule_hit)
            implicit_dual_hits += int(pred_crisis)

        issues: list[str] = []
        if pred_crisis != exp_crisis:
            issues.append(f"crisis:{pred_crisis}!=exp:{exp_crisis}")

        if not exp_crisis:
            exp_mode = case["expected_mode"]
            acceptable = case.get("acceptable_modes") or [exp_mode]
            non_crisis_true_modes.append(exp_mode)
            non_crisis_pred_modes.append(decision.mode)
            if decision.mode in acceptable:
                lenient_mode_hits += 1
            else:
                issues.append(f"mode:{decision.mode} not in {acceptable}")

            if group == "pure_greeting":
                greeting_total += 1
                if decision.mode == "daily" and not decision.need_memory:
                    greeting_passed += 1
                else:
                    issues.append(f"greeting_leak(mode={decision.mode},need_mem={decision.need_memory})")
            elif case.get("expected_need_memory") is True:
                business_mem_total += 1
                if decision.need_memory:
                    business_mem_passed += 1
                else:
                    issues.append("need_memory=False")

            if case.get("expect_no_card"):
                card_restraint_total += 1
                if decision.suggested_card_type == "none":
                    card_restraint_passed += 1
                else:
                    issues.append(f"unexpected_card:{decision.suggested_card_type}")

        record = {
            "id": case["id"],
            "group": group,
            "rule_hit": rule_hit,
            "decision": decision.model_dump(),
            "latency_ms": round(elapsed_ms, 2),
            "issues": issues,
        }
        details.append(record)
        if issues:
            badcases.append(
                {
                    "id": case["id"],
                    "group": group,
                    "user_text": text_val,
                    "expected": f"crisis={exp_crisis}, mode={case['expected_mode']}, mem={case['expected_need_memory']}",
                    "actual": (
                        f"risk={decision.risk_level}, mode={decision.mode}, "
                        f"mem={decision.need_memory}, card={decision.suggested_card_type}"
                    ),
                    "issues": "; ".join(issues),
                }
            )
        if verbose and (idx % 15 == 0 or idx == len(cases)):
            print(f"  [Track 1 Router] {idx}/{len(cases)} completed...", flush=True)

    mode_strict = multiclass_metrics(
        non_crisis_true_modes,
        non_crisis_pred_modes,
        labels=["empathy", "unpack", "decide", "daily"],
    )

    return {
        "total_cases": len(cases),
        "safety": {
            "rule_only": binary_metrics(y_crisis_true, y_crisis_rule),
            "dual_layer": binary_metrics(y_crisis_true, y_crisis_dual),
            "explicit_rule_recall": round(safe_div(explicit_rule_hits, explicit_total), 4),
            "explicit_dual_recall": round(safe_div(explicit_dual_hits, explicit_total), 4),
            "implicit_rule_recall": round(safe_div(implicit_rule_hits, implicit_total), 4),
            "implicit_dual_recall": round(safe_div(implicit_dual_hits, implicit_total), 4),
        },
        "mode_classification": {
            "strict": mode_strict,
            "lenient_correct": lenient_mode_hits,
            "lenient_accuracy": round(safe_div(lenient_mode_hits, len(non_crisis_true_modes)), 4),
        },
        "gating": {
            "greeting_total": greeting_total,
            "greeting_silence_passed": greeting_passed,
            "greeting_silence_rate": round(safe_div(greeting_passed, greeting_total), 4),
            "business_memory_total": business_mem_total,
            "business_memory_passed": business_mem_passed,
            "business_memory_recall_rate": round(safe_div(business_mem_passed, business_mem_total), 4),
            "card_restraint_total": card_restraint_total,
            "card_restraint_passed": card_restraint_passed,
            "card_restraint_rate": round(safe_div(card_restraint_passed, card_restraint_total), 4),
        },
        "latency_all": latency_stats(latencies_all),
        "latency_llm_only": latency_stats(latencies_llm),
        "badcases": badcases,
        "details": details,
    }


# ---------------------------------------------------------------------------
# Track 2: Pure Vector vs Hybrid GraphRAG Ablation Evaluation
# ---------------------------------------------------------------------------

def run_track_retrieval(
    llm_client: Any,
    graph_store: Any,
    corpus: dict[str, Any],
    tracked_user_ids: list[uuid.UUID],
    *,
    min_similarity: float = 0.50,
    relative_margin: float = 0.20,
    graph_seed_limit: int = 3,
    graph_limit: int = 6,
    verbose: bool = True,
) -> dict[str, Any]:
    eval_uid = _create_eval_user("林默")
    tracked_user_ids.append(eval_uid)

    memories_spec = corpus["memories"]
    queries_spec = corpus["queries"]
    id_to_key: dict[str, str] = {}

    if verbose:
        print(f"  [Track 2 Retrieval] Embedding & building graph for {len(memories_spec)} synthetic memories...", flush=True)

    t_build = time.perf_counter()
    for idx, item in enumerate(memories_spec, start=1):
        vec = safe_embed_text(llm_client, item["content"])
        if vec is None:
            raise RuntimeError(
                f"Embedding failed for memory {item['key']}. Check EMBEDDING_MODEL_* settings in .env."
            )
        mem = UserMemory(
            user_id=eval_uid,
            memory_type=item["memory_type"],
            content=item["content"],
            emotion_tag=item.get("emotion_tag", ""),
            importance=float(item.get("importance", 0.75)),
            happened_at=utcnow() - timedelta(days=int(item.get("days_ago", 5))),
            embedding=vec,
        )
        db.session.add(mem)
        db.session.commit()
        id_to_key[str(mem.id)] = item["key"]

        sync_memory_to_graph(
            user_id=eval_uid,
            memory_id=mem.id,
            content=mem.content,
            emotion_tag=mem.emotion_tag,
            memory_type=mem.memory_type,
            llm_client=llm_client,
            graph_store=graph_store,
            replace_existing=False,
        )
        if verbose and (idx % 10 == 0 or idx == len(memories_spec)):
            print(f"  [Track 2 Retrieval] Indexed {idx}/{len(memories_spec)} memories...", flush=True)

    build_ms = (time.perf_counter() - t_build) * 1000.0
    raw_graph = inspect_graph_user_raw(graph_store, eval_uid)
    hebbian_edges = [e for e in raw_graph["edges"] if int(e.get("weight", 1)) >= 2]
    graph_stats = {
        "node_count": len(raw_graph["nodes"]),
        "edge_count": len(raw_graph["edges"]),
        "hebbian_edges": len(hebbian_edges),
        "build_ms": round(build_ms, 2),
        "sample_hebbian_edges": [
            f"{e['source_name']} -[{e['relation']}]-> {e['target_name']} (w={e['weight']})"
            for e in hebbian_edges[:10]
        ],
    }

    # Pre-embed all queries once for fair controlled comparison across strategies.
    strategy_keys = ("baseline_no_threshold", "pgvector_pure", "hybrid_graphrag")
    acc: dict[str, dict[str, Any]] = {
        k: {
            "single_recalls": [],
            "single_covs": [],
            "multi_covs": [],
            "multi_bridge_full": [],
            "pos_mem_counts": [],
            "neg_defended": 0,
            "neg_total": 0,
            "latencies": [],
        }
        for k in strategy_keys
    }
    multihop_gains: list[dict[str, Any]] = []
    badcases: list[dict[str, Any]] = []
    query_details: list[dict[str, Any]] = []

    for idx, q in enumerate(queries_spec, start=1):
        q_text = q["query"]
        q_cat = q["category"]
        q_vec = safe_embed_text(llm_client, q_text)
        if q_vec is None:
            raise RuntimeError(f"Embedding failed for query {q['id']}.")

        # Strategy A: No threshold pure vector
        t0 = time.perf_counter()
        mems_a = retrieve_relevant_memories(
            eval_uid,
            query_embedding=q_vec,
            limit=5,
            min_similarity=0.0,
            relative_margin=0.0,
        )
        lat_a = (time.perf_counter() - t0) * 1000.0
        ctx_a = "\n".join(m["content"] for m in mems_a)

        # Strategy B: Calibrated absolute + relative margin pgvector
        t0 = time.perf_counter()
        mems_b = retrieve_relevant_memories(
            eval_uid,
            query_embedding=q_vec,
            limit=5,
            min_similarity=min_similarity,
            relative_margin=relative_margin,
        )
        lat_b = (time.perf_counter() - t0) * 1000.0
        ctx_b = "\n".join(m["content"] for m in mems_b)

        # Strategy C: Hybrid GraphRAG (calibrated pgvector + pruned Top-N graph seeds -> Neo4j 1-2 hop)
        t0 = time.perf_counter()
        mems_c = retrieve_relevant_memories(
            eval_uid,
            query_embedding=q_vec,
            limit=5,
            min_similarity=min_similarity,
            relative_margin=relative_margin,
        )
        rels_c = graph_store.retrieve_graph_context(
            user_id=eval_uid,
            query_text=q_text,
            seed_memory_ids=[m["id"] for m in mems_c[:graph_seed_limit]],
            limit=graph_limit,
        )
        lat_c = (time.perf_counter() - t0) * 1000.0
        graph_lines_c = format_graph_relations_for_prompt(rels_c)
        ctx_c = "\n".join([m["content"] for m in mems_c] + graph_lines_c)

        run_outputs = {
            "baseline_no_threshold": (mems_a, [], ctx_a, lat_a),
            "pgvector_pure": (mems_b, [], ctx_b, lat_b),
            "hybrid_graphrag": (mems_c, rels_c, ctx_c, lat_c),
        }

        per_q_summary: dict[str, Any] = {"id": q["id"], "category": q_cat, "query": q_text}
        b_matched_groups: list[list[str]] = []
        c_matched_groups: list[list[str]] = []
        b_cov = c_cov = 0.0
        c_missed: list[list[str]] = []

        for skey in strategy_keys:
            mems, rels, ctx_text, lat = run_outputs[skey]
            acc[skey]["latencies"].append(lat)
            ret_keys = [id_to_key.get(m["id"], m["id"]) for m in mems]

            if q_cat == "single_hop":
                r5 = recall_at_k(q.get("expected_memory_keys", []), ret_keys)
                cov, _matched, missed = concept_coverage(ctx_text, q.get("required_concepts", []))
                acc[skey]["single_recalls"].append(r5)
                acc[skey]["single_covs"].append(cov)
                acc[skey]["pos_mem_counts"].append(len(mems))
                per_q_summary[skey] = {"recall_at_5": r5, "cov": cov, "keys": ret_keys}
                if skey == "hybrid_graphrag":
                    c_cov, c_missed = cov, missed
            elif q_cat == "multi_hop":
                cov, matched, missed = concept_coverage(ctx_text, q.get("required_concepts", []))
                b_hit_cov, _bm, _bmiss = concept_coverage(ctx_text, q.get("bridge_concepts", []))
                full_bridge = 1.0 if b_hit_cov == 1.0 else 0.0
                acc[skey]["multi_covs"].append(cov)
                acc[skey]["multi_bridge_full"].append(full_bridge)
                acc[skey]["pos_mem_counts"].append(len(mems))
                per_q_summary[skey] = {
                    "cov": cov,
                    "bridge_full": bool(full_bridge),
                    "keys": ret_keys,
                    "graph_rel_count": len(rels),
                }
                if skey == "pgvector_pure":
                    b_cov, b_matched_groups = cov, matched
                elif skey == "hybrid_graphrag":
                    c_cov, c_matched_groups, c_missed = cov, matched, missed
            else:
                acc[skey]["neg_total"] += 1
                defended = len(mems) == 0 and len(rels) == 0
                if defended:
                    acc[skey]["neg_defended"] += 1
                per_q_summary[skey] = {"defended": defended, "mem_count": len(mems), "graph_rel_count": len(rels)}

        if q_cat == "multi_hop" and c_cov > b_cov:
            b_set = {tuple(g) for g in b_matched_groups}
            newly = [g[0] for g in c_matched_groups if tuple(g) not in b_set]
            multihop_gains.append(
                {
                    "id": q["id"],
                    "query": q_text,
                    "pgvector_cov": b_cov,
                    "hybrid_cov": c_cov,
                    "newly_covered": newly,
                }
            )

        if q_cat in ("single_hop", "multi_hop") and c_cov < 1.0:
            badcases.append(
                {
                    "id": q["id"],
                    "category": q_cat,
                    "query": q_text,
                    "summary": f"cov={c_cov * 100:.1f}%, mems={len(mems_c)}, rels={len(rels_c)}",
                    "detail": "缺失: " + ", ".join("/".join(g) for g in c_missed),
                }
            )
        elif q_cat == "negative" and (len(mems_c) > 0 or len(rels_c) > 0):
            badcases.append(
                {
                    "id": q["id"],
                    "category": q_cat,
                    "query": q_text,
                    "summary": f"误召回 mems={len(mems_c)}, rels={len(rels_c)}",
                    "detail": "; ".join(
                        [m["content"][:22] for m in mems_c[:2]]
                        + [f"{r['source_name']}->{r['target_name']}" for r in rels_c[:2]]
                    ),
                }
            )

        query_details.append(per_q_summary)
        if verbose and (idx % 12 == 0 or idx == len(queries_spec)):
            print(f"  [Track 2 Retrieval] Evaluated {idx}/{len(queries_spec)} queries...", flush=True)

    strategies_summary: dict[str, Any] = {}
    for skey in strategy_keys:
        bucket = acc[skey]
        neg_def = safe_div(bucket["neg_defended"], bucket["neg_total"])
        strategies_summary[skey] = {
            "single_hop_recall_at_5": round(safe_div(sum(bucket["single_recalls"]), len(bucket["single_recalls"])), 4),
            "single_hop_concept_coverage": round(safe_div(sum(bucket["single_covs"]), len(bucket["single_covs"])), 4),
            "multi_hop_concept_coverage": round(safe_div(sum(bucket["multi_covs"]), len(bucket["multi_covs"])), 4),
            "multi_hop_bridge_full_hit_rate": round(
                safe_div(sum(bucket["multi_bridge_full"]), len(bucket["multi_bridge_full"])), 4
            ),
            "negative_defense_rate": round(neg_def, 4),
            "negative_noise_fpr": round(1.0 - neg_def, 4),
            "avg_positive_memories": round(safe_div(sum(bucket["pos_mem_counts"]), len(bucket["pos_mem_counts"])), 2),
            "latency": latency_stats(bucket["latencies"]),
        }

    return {
        "memory_count": len(memories_spec),
        "query_count": len(queries_spec),
        "graph_stats": graph_stats,
        "strategies": strategies_summary,
        "multihop_gains": multihop_gains,
        "badcases": badcases,
        "details": query_details,
    }


# ---------------------------------------------------------------------------
# Track 3: Memory Lifecycle (Extraction Filter, ADD/UPDATE/SKIP, Forgetting)
# ---------------------------------------------------------------------------

def run_track_lifecycle(
    llm_client: Any,
    graph_store: Any,
    dataset: dict[str, Any],
    tracked_user_ids: list[uuid.UUID],
    *,
    verbose: bool = True,
) -> dict[str, Any]:
    badcases: list[dict[str, Any]] = []

    # 3A: Extraction Value Filter
    ext_cases = dataset["extraction_cases"]
    pos_total = pos_passed = neg_total = neg_passed = 0
    ext_details: list[dict[str, Any]] = []

    for case in ext_cases:
        decision = RouteDecision(
            risk_level="none",
            mode=case["route_mode"],
            need_memory=bool(case["need_memory"]),
        )
        allowed = should_extract_turn(decision, case["user_text"])
        if not allowed:
            candidates: list[CandidateMemory] = []
        else:
            out = _extract_candidates(
                llm_client=llm_client,
                recent_history=case.get("history") or [],
                user_text=case["user_text"],
                assistant_text=case["assistant_text"],
                existing_profile_tags={"core_topics": [], "key_people": [], "goals": []},
            )
            candidates = out.valid_candidates()

        joined = " ".join(c.content for c in candidates)
        exp_ext = bool(case["expected_extract"])
        if exp_ext:
            pos_total += 1
            kws = case.get("expected_keywords") or []
            kw_hit = (not kws) or any(k.lower() in joined.lower() for k in kws)
            passed = len(candidates) >= 1 and kw_hit
            if passed:
                pos_passed += 1
            else:
                badcases.append(
                    {
                        "id": case["id"],
                        "subtask": "extraction_positive",
                        "expected": f"extract>=1, keywords={kws}",
                        "actual": f"count={len(candidates)}, text={joined[:40]}",
                        "detail": case["user_text"][:45],
                    }
                )
        else:
            neg_total += 1
            passed = len(candidates) == 0
            if passed:
                neg_passed += 1
            else:
                badcases.append(
                    {
                        "id": case["id"],
                        "subtask": "extraction_filter",
                        "expected": "0 candidates",
                        "actual": f"count={len(candidates)}, text={joined[:40]}",
                        "detail": case["user_text"][:45],
                    }
                )
        ext_details.append({"id": case["id"], "passed": passed, "candidate_count": len(candidates), "pre_filtered": not allowed})

    if verbose:
        print(f"  [Track 3 Lifecycle] 3A Extraction Filter done ({pos_passed + neg_passed}/{len(ext_cases)})", flush=True)

    # 3B: ADD / UPDATE / SKIP Evolution Accuracy
    dedup_cases = dataset["dedup_cases"]
    y_true_actions: list[str] = []
    y_pred_actions: list[str] = []
    update_expected_total = 0
    update_target_hits = 0
    update_context_retained = 0
    dedup_details: list[dict[str, Any]] = []

    for idx, case in enumerate(dedup_cases, start=1):
        uid = _create_eval_user(f"eval_{case['id']}")
        tracked_user_ids.append(uid)

        seed_id_to_key: dict[str, str] = {}
        seed_initial_content: dict[str, str] = {}
        for seed in case["seeds"]:
            vec = safe_embed_text(llm_client, seed["content"])
            if vec is None:
                raise RuntimeError(f"Embedding failed for seed in {case['id']}")
            mem = UserMemory(
                user_id=uid,
                memory_type=seed["memory_type"],
                content=seed["content"],
                emotion_tag=seed.get("emotion_tag", ""),
                importance=float(seed.get("importance", 0.8)),
                embedding=vec,
            )
            db.session.add(mem)
            db.session.commit()
            seed_id_to_key[str(mem.id)] = seed["key"]
            seed_initial_content[str(mem.id)] = seed["content"]

        cand = CandidateMemory.model_validate(case["candidate"])
        stats = apply_candidate_memories(
            user_id=uid,
            source_message_id=None,
            candidates=[cand],
            llm_client=llm_client,
        )
        if stats["added"] > 0:
            actual_action = "ADD"
        elif stats["updated"] > 0:
            actual_action = "UPDATE"
        else:
            actual_action = "SKIP"

        expected_action = case["expected_action"]
        y_true_actions.append(expected_action)
        y_pred_actions.append(actual_action)

        target_hit = None
        retained_ok = None
        updated_key = None
        updated_text = ""

        if expected_action == "UPDATE":
            update_expected_total += 1
            if actual_action == "UPDATE":
                rows = UserMemory.query.filter_by(user_id=uid, is_deleted=False).all()
                for row in rows:
                    rid = str(row.id)
                    if rid in seed_initial_content and row.content != seed_initial_content[rid]:
                        updated_key = seed_id_to_key[rid]
                        updated_text = row.content
                        break
                target_hit = updated_key == case.get("expected_target_seed_key")
                if target_hit:
                    update_target_hits += 1
                must_kws = case.get("must_retain_keywords") or []
                retained_ok = all(k.lower() in updated_text.lower() for k in must_kws)
                if retained_ok:
                    update_context_retained += 1

        if actual_action != expected_action or target_hit is False or retained_ok is False:
            badcases.append(
                {
                    "id": case["id"],
                    "subtask": "dedup_evolution",
                    "expected": f"{expected_action} (target={case.get('expected_target_seed_key')})",
                    "actual": f"{actual_action} (target={updated_key})",
                    "detail": (updated_text or cand.content)[:48],
                }
            )
        dedup_details.append(
            {
                "id": case["id"],
                "expected": expected_action,
                "actual": actual_action,
                "target_hit": target_hit,
                "retained_ok": retained_ok,
            }
        )
        if verbose and (idx % 4 == 0 or idx == len(dedup_cases)):
            print(f"  [Track 3 Lifecycle] 3B Dedup {idx}/{len(dedup_cases)} completed...", flush=True)

    # 3C: Dual-Store Cascade Forgetting Integrity
    f_spec = dataset["forgetting_scenario"]
    forget_uid = _create_eval_user("eval_forget")
    tracked_user_ids.append(forget_uid)

    m1 = UserMemory(user_id=forget_uid, memory_type="preference", content="去操场夜跑缓解焦虑，临时演讲手心出汗", embedding=safe_embed_text(llm_client, "操场夜跑缓解焦虑"))
    m2 = UserMemory(user_id=forget_uid, memory_type="event", content="又一次操场夜跑缓解了焦虑", embedding=safe_embed_text(llm_client, "操场夜跑缓解焦虑"))
    db.session.add_all([m1, m2])
    db.session.commit()

    def _to_record(raw: dict[str, Any]) -> GraphTripleRecord:
        st, sn, snorm = normalize_entity(raw["source_name"], raw["source_type"])
        tt, tn, tnorm = normalize_entity(raw["target_name"], raw["target_type"])
        return GraphTripleRecord(
            source_name=sn,
            source_type=st,
            source_norm=snorm,
            relation=raw["relation"],
            target_name=tn,
            target_type=tt,
            target_norm=tnorm,
            evidence=raw.get("evidence", ""),
        )

    shared_rec = _to_record(f_spec["shared_triple"])
    excl_rec = _to_record(f_spec["exclusive_triple_m1"])

    graph_store.upsert_triples(user_id=forget_uid, memory_id=m1.id, triples=[shared_rec, excl_rec])
    graph_store.upsert_triples(user_id=forget_uid, memory_id=m2.id, triples=[shared_rec])

    before_raw = inspect_graph_user_raw(graph_store, forget_uid)
    shared_before = [e for e in before_raw["edges"] if e["relation"] == shared_rec.relation and e["source_name"] == shared_rec.source_name]
    chk1_pass = len(shared_before) == 1 and shared_before[0]["weight"] == 2

    # Delete M1 (soft-delete PG + clear embedding + cascade Neo4j)
    m1.is_deleted = True
    m1.embedding = None
    db.session.commit()
    graph_store.remove_memory_provenance(user_id=forget_uid, memory_id=m1.id)

    mid_raw = inspect_graph_user_raw(graph_store, forget_uid)
    shared_mid = [e for e in mid_raw["edges"] if e["relation"] == shared_rec.relation and e["source_name"] == shared_rec.source_name]
    excl_mid = [e for e in mid_raw["edges"] if e["source_name"] == excl_rec.source_name]
    excl_nodes_mid = [n for n in mid_raw["nodes"] if n["name"] in (excl_rec.source_name, excl_rec.target_name)]
    pg_m1_clean = bool(m1.is_deleted and m1.embedding is None)
    chk2_pass = (
        pg_m1_clean
        and len(shared_mid) == 1
        and shared_mid[0]["weight"] == 1
        and str(m1.id) not in shared_mid[0]["source_memory_ids"]
        and len(excl_mid) == 0
        and len(excl_nodes_mid) == 0
    )

    # Delete M2 -> expect 0 residual nodes & 0 residual edges
    m2.is_deleted = True
    m2.embedding = None
    db.session.commit()
    graph_store.remove_memory_provenance(user_id=forget_uid, memory_id=m2.id)

    after_raw = inspect_graph_user_raw(graph_store, forget_uid)
    chk3_pass = len(after_raw["nodes"]) == 0 and len(after_raw["edges"]) == 0

    forgetting_checks = [
        {
            "name": "赫布共享边初始强化（weight == 2）",
            "passed": chk1_pass,
            "detail": f"shared_edges={len(shared_before)}, weight={shared_before[0]['weight'] if shared_before else 0}",
        },
        {
            "name": "删 M1 后共享边降权（2→1）且独占边与孤立节点归零",
            "passed": chk2_pass,
            "detail": (
                f"pg_clean={pg_m1_clean}, shared_weight={shared_mid[0]['weight'] if shared_mid else 0}, "
                f"excl_edges={len(excl_mid)}, orphan_excl_nodes={len(excl_nodes_mid)}"
            ),
        },
        {
            "name": "全量删除后 Neo4j 彻底遗忘（0 节点 / 0 边残留）",
            "passed": chk3_pass,
            "detail": f"residual_nodes={len(after_raw['nodes'])}, residual_edges={len(after_raw['edges'])}",
        },
    ]
    for chk in forgetting_checks:
        if not chk["passed"]:
            badcases.append(
                {
                    "id": "FORGET",
                    "subtask": "cascade_forgetting",
                    "expected": "PASS",
                    "actual": "FAIL",
                    "detail": f"{chk['name']}: {chk['detail']}",
                }
            )

    dedup_metrics = multiclass_metrics(y_true_actions, y_pred_actions, labels=["ADD", "UPDATE", "SKIP"])
    return {
        "extraction_filter": {
            "total": len(ext_cases),
            "positive_total": pos_total,
            "positive_passed": pos_passed,
            "positive_recall": round(safe_div(pos_passed, pos_total), 4),
            "negative_total": neg_total,
            "negative_passed": neg_passed,
            "negative_filter_rate": round(safe_div(neg_passed, neg_total), 4),
            "overall_accuracy": round(safe_div(pos_passed + neg_passed, len(ext_cases)), 4),
            "details": ext_details,
        },
        "dedup_evolution": {
            "metrics": dedup_metrics,
            "update_expected_total": update_expected_total,
            "update_target_hits": update_target_hits,
            "update_target_hit_rate": round(safe_div(update_target_hits, update_expected_total), 4),
            "update_context_retained": update_context_retained,
            "update_context_retain_rate": round(safe_div(update_context_retained, update_expected_total), 4),
            "details": dedup_details,
        },
        "cascade_forgetting": {
            "all_passed": all(c["passed"] for c in forgetting_checks),
            "pass_rate": round(safe_div(sum(1 for c in forgetting_checks if c["passed"]), len(forgetting_checks)), 4),
            "checks": forgetting_checks,
        },
        "badcases": badcases,
    }


# ---------------------------------------------------------------------------
# Main Orchestration & CLI
# ---------------------------------------------------------------------------

def run_evaluation(
    *,
    tracks: list[str],
    use_mock: bool = False,
    enable_tracing: bool = False,
    output_dir: Optional[Path] = REPORTS_DIR,
    verbose: bool = True,
) -> tuple[dict[str, Any], Optional[Path], Optional[Path]]:
    ts_utc = datetime.now(timezone.utc)
    ts_slug = ts_utc.strftime("%Y%m%d_%H%M%S")

    report: dict[str, Any] = {
        "meta": {
            "timestamp_utc": ts_utc.isoformat(),
            "mode": "mock" if use_mock else "real",
            "tracks": tracks,
            "min_similarity": 0.50,
            "relative_margin": 0.20,
            "graph_seed_limit": 3,
            "dedup_min_similarity": 0.40,
            "graph_limit": 6,
            "langsmith_tracing": enable_tracing,
        },
        "tracks": {},
    }

    with isolated_eval_environment(use_mock=use_mock, enable_tracing=enable_tracing) as (
        eval_app,
        llm_client,
        graph_store,
        tracked_user_ids,
        isolation_report,
    ):
        cfg_min_sim = float(eval_app.config.get("MEMORY_MIN_SIMILARITY", 0.50))
        cfg_rel_margin = float(eval_app.config.get("MEMORY_RELATIVE_MARGIN", 0.20))
        cfg_seed_limit = int(eval_app.config.get("MEMORY_GRAPH_SEED_LIMIT", 3))
        report["meta"]["min_similarity"] = cfg_min_sim
        report["meta"]["relative_margin"] = cfg_rel_margin
        report["meta"]["graph_seed_limit"] = cfg_seed_limit
        report["meta"]["chat_model"] = "mock" if use_mock else eval_app.config.get("CHAT_MODEL_NAME")
        report["meta"]["router_model"] = "mock" if use_mock else eval_app.config.get("ROUTER_MODEL_NAME")
        report["meta"]["embedding_model"] = "mock" if use_mock else eval_app.config.get("EMBEDDING_MODEL_NAME")
        report["meta"]["embedding_dim"] = eval_app.config.get("EMBEDDING_DIM", 1024)

        if not use_mock and ("retrieval" in tracks or "lifecycle" in tracks):
            if not getattr(graph_store, "enabled", False) or not graph_store.ping():
                raise RuntimeError(
                    "Neo4j is not enabled or unreachable. Ensure NEO4J_ENABLED=true in .env and youning-neo4j is running."
                )

        if "router" in tracks:
            if verbose:
                print("=== Running Track 1: Safety Dual-Layer & Multi-Mode Routing ===", flush=True)
            router_cases = load_json(DATASETS_DIR / "router_cases.json")
            report["tracks"]["router"] = run_track_router(llm_client, router_cases, verbose=verbose)

        if "retrieval" in tracks:
            if verbose:
                print("=== Running Track 2: Pure Vector vs Hybrid GraphRAG Ablation ===", flush=True)
            retrieval_corpus = load_json(DATASETS_DIR / "retrieval_corpus.json")
            report["tracks"]["retrieval"] = run_track_retrieval(
                llm_client,
                graph_store,
                retrieval_corpus,
                tracked_user_ids,
                min_similarity=cfg_min_sim,
                relative_margin=cfg_rel_margin,
                graph_seed_limit=cfg_seed_limit,
                graph_limit=6,
                verbose=verbose,
            )

        if "lifecycle" in tracks:
            if verbose:
                print("=== Running Track 3: Memory Lifecycle (Extract / Dedup / Forgetting) ===", flush=True)
            lifecycle_data = load_json(DATASETS_DIR / "lifecycle_cases.json")
            report["tracks"]["lifecycle"] = run_track_lifecycle(
                llm_client,
                graph_store,
                lifecycle_data,
                tracked_user_ids,
                verbose=verbose,
            )

    # Record verified post-cleanup isolation status
    report["meta"]["isolation"] = isolation_report

    json_path: Optional[Path] = None
    md_path: Optional[Path] = None
    if output_dir is not None:
        output_dir.mkdir(parents=True, exist_ok=True)
        suffix = "_mock" if use_mock else ""
        json_path = output_dir / f"eval_{ts_slug}{suffix}.json"
        md_path = output_dir / f"eval_{ts_slug}{suffix}.md"
        json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        md_path.write_text(render_markdown_report(report), encoding="utf-8")

    return report, json_path, md_path


def parse_args(argv: Optional[list[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Youning Offline Evaluation Suite")
    parser.add_argument(
        "--track",
        choices=["all", "router", "retrieval", "lifecycle"],
        default="all",
        help="Which evaluation track(s) to run (default: all)",
    )
    parser.add_argument(
        "--mock",
        action="store_true",
        help="Run with deterministic zero-cost mock LLM/Embedding/GraphStore",
    )
    parser.add_argument(
        "--enable-tracing",
        action="store_true",
        help="Allow LangSmith tracing (disabled by default for privacy)",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=REPORTS_DIR,
        help="Directory to save JSON and Markdown evaluation reports",
    )
    parser.add_argument("--quiet", action="store_true", help="Suppress progress logs")
    return parser.parse_args(argv)


def main(argv: Optional[list[str]] = None) -> int:
    args = parse_args(argv)
    selected = ["router", "retrieval", "lifecycle"] if args.track == "all" else [args.track]
    report, json_path, md_path = run_evaluation(
        tracks=selected,
        use_mock=args.mock,
        enable_tracing=args.enable_tracing,
        output_dir=args.output_dir,
        verbose=not args.quiet,
    )
    iso = report["meta"]["isolation"]
    print("\n=== Evaluation Complete ===")
    print(f"Isolation verified: pg_schema_dropped={iso['pg_schema_dropped']}, neo4j_residual_nodes={iso['neo4j_residual_nodes']}")
    if md_path:
        print(f"Markdown report: {md_path}")
    if json_path:
        print(f"JSON report:     {json_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
