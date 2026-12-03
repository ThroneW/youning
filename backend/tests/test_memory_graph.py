"""Tests for Milestone 4: Neo4j + Cypher property graph store, triple extraction & Hybrid GraphRAG."""
import json
import uuid
from agent.graph_memory import (
    GraphExtractionOutput,
    extract_memory_triples,
    format_graph_relations_for_prompt,
    normalize_entity,
    sync_memory_to_graph,
)
from agent.graph_store import GraphTripleRecord, Neo4jGraphStore
from agent.prompt_builder import build_chat_messages
from agent.router import RouteDecision


class FakeResult:
    def __init__(self, records=None):
        self._records = list(records or [])

    def consume(self):
        return None

    def single(self):
        return self._records[0] if self._records else None

    def __iter__(self):
        return iter(self._records)


class FakeSession:
    def __init__(self, recorded_queries: list[tuple[str, dict]], scripted_results=None, fail=False):
        self.recorded_queries = recorded_queries
        self.scripted_results = scripted_results if scripted_results is not None else []
        self.fail = fail

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def run(self, cypher: str, **params):
        if self.fail:
            raise RuntimeError("Simulated Neo4j outage")
        self.recorded_queries.append((cypher, params))
        if self.scripted_results:
            return FakeResult(self.scripted_results.pop(0))
        return FakeResult([])


class FakeDriver:
    def __init__(self, scripted_results=None, fail=False):
        self.recorded_queries: list[tuple[str, dict]] = []
        self.scripted_results = list(scripted_results or [])
        self.fail = fail

    def session(self):
        return FakeSession(self.recorded_queries, self.scripted_results, fail=self.fail)

    def close(self):
        return None


def _parse_sse(raw_bytes: bytes) -> list[tuple[str, dict]]:
    text = raw_bytes.decode("utf-8")
    events: list[tuple[str, dict]] = []
    for block in text.split("\n\n"):
        if not block.strip():
            continue
        event_name = "message"
        data_lines = []
        for line in block.splitlines():
            if line.startswith("event:"):
                event_name = line[6:].strip()
            elif line.startswith("data:"):
                data_lines.append(line[5:].strip())
        if data_lines:
            events.append((event_name, json.loads("\n".join(data_lines))))
    return events


def test_entity_normalization_and_triple_extraction_pydantic():
    assert normalize_entity("我", "Person") == ("User", "我", "self")
    assert normalize_entity("自己", "Goal") == ("User", "我", "self")
    assert normalize_entity("  #Python 实习！ ", "Goal") == ("Goal", "Python 实习", "python 实习")

    out = GraphExtractionOutput.model_validate(
        {
            "triples": [
                {
                    "source_name": "我",
                    "source_type": "User",
                    "relation": "WORKS_ON",
                    "target_name": "开题答辩",
                    "target_type": "Goal",
                    "evidence": "正在准备周五的开题答辩",
                },
                {
                    "source_name": "操场慢跑",
                    "source_type": "Coping",
                    "relation": "RELIEVES",
                    "target_name": "焦虑",
                    "target_type": "Emotion",
                    "evidence": "慢跑能缓解紧张焦虑",
                },
                # Self-loop -> MUST be filtered out
                {
                    "source_name": "焦虑",
                    "source_type": "Emotion",
                    "relation": "TRIGGERS",
                    "target_name": "焦虑",
                    "target_type": "Emotion",
                },
                # 4th triple -> MUST be capped to max 3
                {
                    "source_name": "陈老师",
                    "source_type": "Person",
                    "relation": "INVOLVES",
                    "target_name": "开题答辩",
                    "target_type": "Goal",
                },
            ]
        }
    )
    records = out.to_records()
    assert len(records) == 2
    assert records[0].source_type == "User" and records[0].source_norm == "self"
    assert records[1].relation == "RELIEVES"

    class StubLLM:
        def chat_structured(self, messages, model_cls, **kw):
            return model_cls.model_validate(
                {
                    "triples": [
                        {
                            "source_name": "陈老师",
                            "source_type": "Person",
                            "relation": "INVOLVES",
                            "target_name": "开题答辩",
                            "target_type": "Goal",
                        }
                    ]
                }
            )

    extracted = extract_memory_triples(
        content="陈老师这周五要参加我的开题答辩",
        emotion_tag="紧张",
        memory_type="event",
        llm_client=StubLLM(),
    )
    assert len(extracted) == 1
    assert extracted[0].source_name == "陈老师"


def test_neo4j_store_cypher_parameterization_whitelist_and_supernode_guard():
    driver = FakeDriver(
        scripted_results=[
            [],  # constraint
            [],  # index
            [],  # valid upsert
            [],  # remove provenance edges
            [],  # remove orphan nodes
            [
                {
                    "source_name": "操场慢跑",
                    "source_type": "Coping",
                    "relation": "RELIEVES",
                    "target_name": "焦虑",
                    "target_type": "Emotion",
                    "weight": 3,
                    "evidence": "晚饭后慢跑很放松",
                    "last_seen_at": "2026-12-03T10:00:00Z",
                }
            ],
        ]
    )
    store = Neo4jGraphStore(enabled=True, driver=driver)
    uid = uuid.uuid4()
    mid = uuid.uuid4()

    # Valid + non-whitelisted (injection attempt) triple
    written = store.upsert_triples(
        user_id=uid,
        memory_id=mid,
        triples=[
            GraphTripleRecord(
                source_name="操场慢跑",
                source_type="Coping",
                source_norm="操场慢跑",
                relation="RELIEVES",
                target_name="焦虑",
                target_type="Emotion",
                target_norm="焦虑",
                evidence="晚饭后慢跑很放松",
            ),
            GraphTripleRecord(
                source_name="bad",
                source_type="Person) DETACH DELETE n //",
                source_norm="bad",
                relation="DROP_ALL",
                target_name="x",
                target_type="Goal",
                target_norm="x",
            ),
        ],
    )
    assert written == 1
    merge_cypher, merge_params = driver.recorded_queries[2]
    assert "MERGE (s:Entity:Coping" in merge_cypher
    assert "MERGE (s)-[r:RELIEVES {user_id: $user_id}]->(t)" in merge_cypher
    assert "r.source_memory_ids" in merge_cypher
    assert "r.weight = size(" in merge_cypher
    assert merge_params["user_id"] == str(uid)
    assert merge_params["memory_id"] == str(mid)
    assert merge_params["src_name"] == "操场慢跑"

    # Cascade forgetting must remove memory_id from source_memory_ids & prune orphans scoped to user_id
    assert store.remove_memory_provenance(user_id=uid, memory_id=mid) is True
    del_edge_cypher, del_edge_params = driver.recorded_queries[3]
    del_orphan_cypher, del_orphan_params = driver.recorded_queries[4]
    assert "WHERE $memory_id IN r.source_memory_ids" in del_edge_cypher
    assert "WHERE r.weight = 0" in del_edge_cypher
    assert del_edge_params["user_id"] == str(uid)
    assert "WHERE NOT (n)--()" in del_orphan_cypher
    assert del_orphan_params["user_id"] == str(uid)

    # 1-2 hop retrieval MUST prevent supernode fan-out through :User
    rels = store.retrieve_graph_context(
        user_id=uid,
        query_text="今晚有点焦虑",
        seed_memory_ids=[str(mid)],
        limit=6,
    )
    assert len(rels) == 1
    assert rels[0]["relation_label"] == "有效缓解"
    assert rels[0]["weight"] == 3

    recall_cypher, recall_params = driver.recorded_queries[5]
    assert "seed.entity_type <> 'User'" in recall_cypher
    assert "mid_node.entity_type <> 'User'" in recall_cypher
    assert "rels*1..2" in recall_cypher
    assert recall_params["user_id"] == str(uid)
    assert recall_params["seed_memory_ids"] == [str(mid)]


def test_neo4j_store_graceful_degradation_when_disabled_or_unreachable():
    disabled = Neo4jGraphStore(enabled=False)
    uid, mid = uuid.uuid4(), uuid.uuid4()
    assert disabled.ping() is None
    assert disabled.upsert_triples(user_id=uid, memory_id=mid, triples=[]) == 0
    assert disabled.retrieve_graph_context(user_id=uid, query_text="焦虑", seed_memory_ids=[]) == []
    assert disabled.get_user_graph(uid) == {"enabled": False, "nodes": [], "edges": []}

    broken = Neo4jGraphStore(enabled=True, driver=FakeDriver(fail=True))
    assert broken.ping() is False
    assert broken.ensure_schema() is False
    assert broken.remove_memory_provenance(user_id=uid, memory_id=mid) is False
    assert broken.retrieve_graph_context(user_id=uid, query_text="焦虑", seed_memory_ids=[str(mid)]) == []
    assert broken.get_user_graph(uid)["enabled"] is False


def test_prompt_builder_injects_graph_relations_with_anti_jargon_guard():
    relations = [
        {
            "source_name": "操场慢跑",
            "relation": "RELIEVES",
            "relation_label": "有效缓解",
            "target_name": "焦虑",
            "weight": 3,
        },
        {
            "source_name": "陈老师",
            "relation": "INVOLVES",
            "relation_label": "关联",
            "target_name": "开题答辩",
            "weight": 1,
        },
    ]
    formatted = format_graph_relations_for_prompt(relations)
    assert "操场慢跑 → 有效缓解 → 焦虑（多次提到，共 3 次）" in formatted[0]

    msgs = build_chat_messages(
        persona_system_prompt="你是柚宁",
        decision=RouteDecision(mode="unpack", need_memory=True),
        profile=None,
        running_summary="",
        memories=[],
        graph_relations=relations,
        history=[],
        user_text="今晚有点焦虑",
    )
    sys_text = msgs[0]["content"]
    assert "严禁说出“知识图谱/节点/关系边/权重”" in sys_text
    assert "操场慢跑 → 有效缓解 → 焦虑" in sys_text

    # Crisis turn MUST NEVER inject graph relations
    crisis_msgs = build_chat_messages(
        persona_system_prompt="你是柚宁",
        decision=RouteDecision(risk_level="crisis", mode="crisis_care"),
        profile=None,
        running_summary="",
        memories=[],
        graph_relations=relations,
        history=[],
        user_text="我不想活了",
    )
    assert "操场慢跑" not in crisis_msgs[0]["content"]


def test_api_graph_endpoint_isolation_delete_cascade_and_orchestrator_hybrid_recall(app, fake_llm):
    class InMemoryGraphStore:
        enabled = True

        def __init__(self):
            self.removed: list[tuple[uuid.UUID, uuid.UUID]] = []
            self.recall_calls: list[dict] = []
            self.user_graphs: dict[uuid.UUID, dict] = {}

        def ping(self):
            return True

        def remove_memory_provenance(self, *, user_id, memory_id):
            self.removed.append((user_id, memory_id))
            return True

        def retrieve_graph_context(self, *, user_id, query_text, seed_memory_ids, limit=6):
            self.recall_calls.append(
                {
                    "user_id": user_id,
                    "query_text": query_text,
                    "seed_memory_ids": list(seed_memory_ids),
                }
            )
            return [
                {
                    "source_name": "陈老师",
                    "relation": "INVOLVES",
                    "relation_label": "关联",
                    "target_name": "小周",
                    "weight": 2,
                }
            ]

        def get_user_graph(self, user_id, **kw):
            return self.user_graphs.get(user_id, {"enabled": True, "nodes": [], "edges": []})

    store = InMemoryGraphStore()
    app.extensions["graph_store"] = store

    client_a = app.test_client()
    client_b = app.test_client()

    reg_a = client_a.post(
        "/api/v1/auth/register",
        json={"email": "ga@example.com", "password": "secret123", "nickname": "小A"},
    ).get_json()["data"]
    uid_a = uuid.UUID(reg_a["user"]["id"])

    client_b.post(
        "/api/v1/auth/register",
        json={"email": "gb@example.com", "password": "secret123", "nickname": "小B"},
    )

    store.user_graphs[uid_a] = {
        "enabled": True,
        "nodes": [{"id": "Person:陈老师", "name": "陈老师", "entity_type": "Person", "degree": 2}],
        "edges": [],
    }

    # Health reports neo4j=True
    health = client_a.get("/api/v1/health").get_json()["data"]
    assert health["neo4j"] is True

    # User A sees her graph; User B sees empty graph (strict isolation)
    graph_a = client_a.get("/api/v1/memories/graph").get_json()["data"]["graph"]
    graph_b = client_b.get("/api/v1/memories/graph").get_json()["data"]["graph"]
    assert len(graph_a["nodes"]) == 1
    assert graph_b["nodes"] == []

    # Create memory & test Hybrid GraphRAG in normal chat turn
    mem_id = client_a.post(
        "/api/v1/memories",
        json={"content": "陈老师最近让我带小周做实验", "memory_type": "relationship"},
    ).get_json()["data"]["memory"]["id"]

    conv_id = client_a.post("/api/v1/conversations", json={}).get_json()["data"]["conversation"]["id"]
    fake_llm.router_response = {
        "risk_level": "none",
        "mode": "unpack",
        "user_emotion": "焦虑",
        "mood_tag": "thoughtful",
        "need_memory": True,
        "suggested_card_type": "none",
        "choice_card_intent": "",
    }
    resp = client_a.post(
        f"/api/v1/conversations/{conv_id}/messages",
        json={"content": "明天又要去找陈老师汇报，头好大", "client_msg_id": str(uuid.uuid4())},
    )
    events = _parse_sse(resp.data)
    assert events[-1][0] == "done"
    assert len(store.recall_calls) == 1
    assert mem_id in store.recall_calls[0]["seed_memory_ids"]
    assert "陈老师 → 关联 → 小周" in fake_llm.last_prompt_messages[0]["content"]

    # Crisis turn MUST NOT query graph
    resp_crisis = client_a.post(
        f"/api/v1/conversations/{conv_id}/messages",
        json={"content": "我活不下去了，今晚想去跳楼", "client_msg_id": str(uuid.uuid4())},
    )
    _parse_sse(resp_crisis.data)
    assert len(store.recall_calls) == 1

    # Deleting memory cascades provenance cleanup in Neo4j immediately
    assert client_a.delete(f"/api/v1/memories/{mem_id}").status_code == 200
    assert (uid_a, uuid.UUID(mem_id)) in store.removed
