"""Neo4j property-graph sidecar store with parameterized Cypher, Hebbian weighting & graceful fallback."""
from dataclasses import dataclass
from datetime import datetime, timezone
import logging
from typing import Any, Mapping, Optional
import uuid
from flask import current_app, has_app_context
from .tracing import trace_span

logger = logging.getLogger(__name__)

VALID_NODE_TYPES = ("User", "Person", "Goal", "Situation", "Emotion", "Coping")
VALID_RELATION_TYPES = (
    "INVOLVES",
    "TRIGGERS",
    "RELIEVES",
    "WORKS_ON",
    "CONFLICTS_WITH",
    "SUPPORTS",
)

_SAFE_NODE_LABELS = {t: t for t in VALID_NODE_TYPES}
_SAFE_REL_TYPES = {r: r for r in VALID_RELATION_TYPES}

RELATION_LABELS_ZH = {
    "INVOLVES": "关联",
    "TRIGGERS": "触发情绪",
    "RELIEVES": "有效缓解",
    "WORKS_ON": "正在推进",
    "CONFLICTS_WITH": "存在摩擦",
    "SUPPORTS": "支持",
}


def _iso_now() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass(frozen=True)
class GraphTripleRecord:
    source_name: str
    source_type: str
    source_norm: str
    relation: str
    target_name: str
    target_type: str
    target_norm: str
    evidence: str = ""


class Neo4jGraphStore:
    """Thin, transparent Neo4j driver wrapper for user-isolated personal growth knowledge graphs."""

    def __init__(
        self,
        *,
        enabled: bool,
        uri: str = "bolt://127.0.0.1:7688",
        username: str = "neo4j",
        password: str = "",
        timeout_seconds: float = 2.0,
        driver: Any = None,
    ) -> None:
        self.enabled = bool(enabled) and (driver is not None or bool(password))
        self.uri = uri
        self.username = username
        self.password = password
        self.timeout_seconds = max(0.5, float(timeout_seconds))
        self._driver = driver
        self._schema_ready = False

    @classmethod
    def from_app_config(cls, config: Mapping[str, Any]) -> "Neo4jGraphStore":
        return cls(
            enabled=bool(config.get("NEO4J_ENABLED", False)),
            uri=str(config.get("NEO4J_URI") or "bolt://127.0.0.1:7688"),
            username=str(config.get("NEO4J_USERNAME") or "neo4j"),
            password=str(config.get("NEO4J_PASSWORD") or ""),
            timeout_seconds=float(config.get("NEO4J_TIMEOUT_SECONDS", 2.0)),
        )

    def _get_driver(self) -> Any:
        if not self.enabled:
            return None
        if self._driver is not None:
            return self._driver
        try:
            from neo4j import GraphDatabase

            self._driver = GraphDatabase.driver(
                self.uri,
                auth=(self.username, self.password),
                connection_timeout=self.timeout_seconds,
                max_transaction_retry_time=self.timeout_seconds,
            )
            return self._driver
        except Exception as exc:
            logger.warning("Failed to initialize Neo4j driver: %s", exc)
            return None

    def close(self) -> None:
        if self._driver is not None:
            try:
                self._driver.close()
            except Exception:
                pass
            self._driver = None
            self._schema_ready = False

    def ping(self) -> Optional[bool]:
        """Return None when disabled, True when reachable, False when unreachable."""
        if not self.enabled:
            return None
        driver = self._get_driver()
        if driver is None:
            return False
        try:
            with driver.session() as session:
                res = session.run("RETURN 1 AS ok", timeout=self.timeout_seconds)
                rec = res.single()
                return bool(rec and rec["ok"] == 1)
        except Exception as exc:
            logger.warning("Neo4j ping failed: %s", exc)
            return False

    def ensure_schema(self) -> bool:
        """Idempotently create uniqueness constraint and composite lookup index on :Entity."""
        if not self.enabled:
            return False
        if self._schema_ready:
            return True
        driver = self._get_driver()
        if driver is None:
            return False
        try:
            with driver.session() as session:
                session.run(
                    "CREATE CONSTRAINT entity_user_key_unique IF NOT EXISTS "
                    "FOR (n:Entity) REQUIRE (n.user_id, n.entity_type, n.norm_name) IS UNIQUE",
                    timeout=self.timeout_seconds * 3,
                ).consume()
                session.run(
                    "CREATE INDEX entity_user_norm_idx IF NOT EXISTS "
                    "FOR (n:Entity) ON (n.user_id, n.norm_name)",
                    timeout=self.timeout_seconds * 3,
                ).consume()
            self._schema_ready = True
            return True
        except Exception as exc:
            logger.warning("Neo4j ensure_schema failed: %s", exc)
            return False

    def upsert_triples(
        self,
        *,
        user_id: uuid.UUID,
        memory_id: uuid.UUID,
        triples: list[GraphTripleRecord],
    ) -> int:
        """MERGE validated triples with source_memory_ids provenance & Hebbian weight = size(ids)."""
        if not self.enabled or not triples:
            return 0
        driver = self._get_driver()
        if driver is None:
            return 0

        self.ensure_schema()
        now_iso = _iso_now()
        uid_str = str(user_id)
        mid_str = str(memory_id)
        written = 0

        with trace_span(
            "youning.graph_sync",
            run_type="chain",
            inputs={"user_id": uid_str, "memory_id": mid_str, "triple_count": len(triples)},
        ) as run:
            try:
                with driver.session() as session:
                    for item in triples:
                        src_label = _SAFE_NODE_LABELS.get(item.source_type)
                        tgt_label = _SAFE_NODE_LABELS.get(item.target_type)
                        rel_type = _SAFE_REL_TYPES.get(item.relation)
                        if not src_label or not tgt_label or not rel_type:
                            logger.warning("Rejected non-whitelisted triple: %s", item)
                            continue

                        cypher = (
                            f"MERGE (s:Entity:{src_label} {{user_id: $user_id, entity_type: $src_type, norm_name: $src_norm}}) "
                            "  ON CREATE SET s.name = $src_name, s.created_at = $now, s.last_seen_at = $now "
                            "  ON MATCH  SET s.last_seen_at = $now "
                            f"MERGE (t:Entity:{tgt_label} {{user_id: $user_id, entity_type: $tgt_type, norm_name: $tgt_norm}}) "
                            "  ON CREATE SET t.name = $tgt_name, t.created_at = $now, t.last_seen_at = $now "
                            "  ON MATCH  SET t.last_seen_at = $now "
                            f"MERGE (s)-[r:{rel_type} {{user_id: $user_id}}]->(t) "
                            "  ON CREATE SET "
                            "    r.source_memory_ids = [$memory_id], "
                            "    r.weight = 1, "
                            "    r.evidence = $evidence, "
                            "    r.created_at = $now, "
                            "    r.last_seen_at = $now "
                            "  ON MATCH SET "
                            "    r.source_memory_ids = CASE "
                            "      WHEN $memory_id IN r.source_memory_ids THEN r.source_memory_ids "
                            "      ELSE r.source_memory_ids + $memory_id "
                            "    END, "
                            "    r.weight = size(CASE "
                            "      WHEN $memory_id IN r.source_memory_ids THEN r.source_memory_ids "
                            "      ELSE r.source_memory_ids + $memory_id "
                            "    END), "
                            "    r.evidence = $evidence, "
                            "    r.last_seen_at = $now"
                        )
                        session.run(
                            cypher,
                            user_id=uid_str,
                            memory_id=mid_str,
                            src_type=src_label,
                            src_norm=item.source_norm,
                            src_name=item.source_name,
                            tgt_type=tgt_label,
                            tgt_norm=item.target_norm,
                            tgt_name=item.target_name,
                            evidence=item.evidence[:160],
                            now=now_iso,
                            timeout=self.timeout_seconds * 2,
                        ).consume()
                        written += 1
                run.end(outputs={"written": written})
                return written
            except Exception as exc:
                logger.warning("Neo4j upsert_triples degraded gracefully: %s", exc)
                run.end(outputs={"written": written, "error": str(exc)})
                return written

    def remove_memory_provenance(self, *, user_id: uuid.UUID, memory_id: uuid.UUID) -> bool:
        """Remove memory_id from all edges' source_memory_ids, drop 0-weight edges & prune orphan nodes."""
        if not self.enabled:
            return False
        driver = self._get_driver()
        if driver is None:
            return False

        uid_str = str(user_id)
        mid_str = str(memory_id)
        try:
            with driver.session() as session:
                session.run(
                    "MATCH (:Entity {user_id: $user_id})-[r {user_id: $user_id}]->(:Entity {user_id: $user_id}) "
                    "WHERE $memory_id IN r.source_memory_ids "
                    "WITH r, [mid IN r.source_memory_ids WHERE mid <> $memory_id] AS remaining "
                    "SET r.source_memory_ids = remaining, r.weight = size(remaining) "
                    "WITH r "
                    "WHERE r.weight = 0 "
                    "DELETE r",
                    user_id=uid_str,
                    memory_id=mid_str,
                    timeout=self.timeout_seconds,
                ).consume()
                session.run(
                    "MATCH (n:Entity {user_id: $user_id}) "
                    "WHERE NOT (n)--() "
                    "DELETE n",
                    user_id=uid_str,
                    timeout=self.timeout_seconds,
                ).consume()
            return True
        except Exception as exc:
            logger.warning("Neo4j remove_memory_provenance failed gracefully: %s", exc)
            return False

    def clear_user_graph(self, user_id: uuid.UUID) -> bool:
        """Delete all graph nodes and relationships owned by a single user (used before full rebuild)."""
        if not self.enabled:
            return False
        driver = self._get_driver()
        if driver is None:
            return False
        try:
            with driver.session() as session:
                session.run(
                    "MATCH (n:Entity {user_id: $user_id}) DETACH DELETE n",
                    user_id=str(user_id),
                    timeout=self.timeout_seconds * 3,
                ).consume()
            return True
        except Exception as exc:
            logger.warning("Neo4j clear_user_graph failed: %s", exc)
            return False

    def retrieve_graph_context(
        self,
        *,
        user_id: uuid.UUID,
        query_text: str,
        seed_memory_ids: list[str],
        limit: int = 6,
    ) -> list[dict[str, Any]]:
        """Hybrid 1-2 hop spreading activation from text mentions + pgvector memory anchors.

        Explicitly prevents 2-hop fan-out through the central :User supernode.
        """
        if not self.enabled:
            return []
        driver = self._get_driver()
        if driver is None:
            return []

        uid_str = str(user_id)
        clean_query = (query_text or "").strip().lower()[:300]
        clean_mids = [str(m) for m in (seed_memory_ids or []) if m][:10]
        if not clean_query and not clean_mids:
            return []

        with trace_span(
            "youning.retrieve_graph",
            run_type="retriever",
            inputs={
                "user_id": uid_str,
                "seed_memory_count": len(clean_mids),
                "query_preview": clean_query[:80],
                "limit": limit,
            },
        ) as run:
            cypher = (
                "MATCH (seed:Entity {user_id: $user_id}) "
                "WHERE seed.entity_type <> 'User' AND ( "
                "  (size($query_text) > 0 AND size(seed.norm_name) >= 2 AND $query_text CONTAINS seed.norm_name) "
                "  OR (size($seed_memory_ids) > 0 AND EXISTS { "
                "    MATCH (seed)-[sr {user_id: $user_id}]-(:Entity {user_id: $user_id}) "
                "    WHERE any(mid IN sr.source_memory_ids WHERE mid IN $seed_memory_ids) "
                "  }) "
                ") "
                "WITH collect(DISTINCT seed)[0..6] AS seeds "
                "UNWIND seeds AS seed "
                "MATCH p = (seed)-[rels*1..2]-(neighbor:Entity {user_id: $user_id}) "
                "WHERE all(r IN rels WHERE r.user_id = $user_id) "
                "  AND all(n IN nodes(p) WHERE n.user_id = $user_id) "
                "  AND all(mid_node IN nodes(p)[1..-1] WHERE mid_node.entity_type <> 'User') "
                "UNWIND rels AS r "
                "WITH DISTINCT r, startNode(r) AS s, endNode(r) AS t "
                "RETURN "
                "  s.name AS source_name, "
                "  s.entity_type AS source_type, "
                "  type(r) AS relation, "
                "  t.name AS target_name, "
                "  t.entity_type AS target_type, "
                "  coalesce(r.weight, 1) AS weight, "
                "  coalesce(r.evidence, '') AS evidence, "
                "  coalesce(r.last_seen_at, '') AS last_seen_at "
                "ORDER BY weight DESC, last_seen_at DESC "
                "LIMIT $limit"
            )
            try:
                with driver.session() as session:
                    result = session.run(
                        cypher,
                        user_id=uid_str,
                        query_text=clean_query,
                        seed_memory_ids=clean_mids,
                        limit=max(1, min(12, int(limit))),
                        timeout=self.timeout_seconds,
                    )
                    rows = [
                        {
                            "source_name": rec["source_name"],
                            "source_type": rec["source_type"],
                            "relation": rec["relation"],
                            "relation_label": RELATION_LABELS_ZH.get(rec["relation"], rec["relation"]),
                            "target_name": rec["target_name"],
                            "target_type": rec["target_type"],
                            "weight": int(rec["weight"] or 1),
                            "evidence": rec["evidence"] or "",
                        }
                        for rec in result
                    ]
                run.end(outputs={"count": len(rows)})
                return rows
            except Exception as exc:
                logger.warning("Neo4j retrieve_graph_context degraded gracefully: %s", exc)
                run.end(outputs={"count": 0, "error": str(exc)})
                return []

    def get_user_graph(
        self,
        user_id: uuid.UUID,
        *,
        max_nodes: int = 40,
        max_edges: int = 60,
    ) -> dict[str, Any]:
        """Fetch a clean bounded subgraph for the current user's star-map UI."""
        if not self.enabled:
            return {"enabled": False, "nodes": [], "edges": []}
        driver = self._get_driver()
        if driver is None:
            return {"enabled": False, "nodes": [], "edges": []}

        uid_str = str(user_id)
        try:
            with driver.session() as session:
                node_res = session.run(
                    "MATCH (n:Entity {user_id: $user_id}) "
                    "OPTIONAL MATCH (n)-[r {user_id: $user_id}]-() "
                    "WITH n, count(r) AS degree "
                    "WHERE degree > 0 "
                    "RETURN "
                    "  n.entity_type + ':' + n.norm_name AS id, "
                    "  n.name AS name, "
                    "  n.entity_type AS entity_type, "
                    "  degree "
                    "ORDER BY CASE WHEN n.entity_type = 'User' THEN 0 ELSE 1 END, degree DESC, n.last_seen_at DESC "
                    "LIMIT $max_nodes",
                    user_id=uid_str,
                    max_nodes=max_nodes,
                    timeout=self.timeout_seconds,
                )
                nodes = [
                    {
                        "id": rec["id"],
                        "name": rec["name"],
                        "entity_type": rec["entity_type"],
                        "degree": int(rec["degree"] or 0),
                    }
                    for rec in node_res
                ]
                if not nodes:
                    return {"enabled": True, "nodes": [], "edges": []}

                node_ids = [n["id"] for n in nodes]
                edge_res = session.run(
                    "MATCH (s:Entity {user_id: $user_id})-[r {user_id: $user_id}]->(t:Entity {user_id: $user_id}) "
                    "WITH s.entity_type + ':' + s.norm_name AS src_id, "
                    "     t.entity_type + ':' + t.norm_name AS tgt_id, r "
                    "WHERE src_id IN $node_ids AND tgt_id IN $node_ids "
                    "RETURN "
                    "  src_id AS source, "
                    "  tgt_id AS target, "
                    "  type(r) AS relation, "
                    "  coalesce(r.weight, 1) AS weight, "
                    "  coalesce(r.evidence, '') AS evidence "
                    "ORDER BY weight DESC, r.last_seen_at DESC "
                    "LIMIT $max_edges",
                    user_id=uid_str,
                    node_ids=node_ids,
                    max_edges=max_edges,
                    timeout=self.timeout_seconds,
                )
                edges = [
                    {
                        "source": rec["source"],
                        "target": rec["target"],
                        "relation": rec["relation"],
                        "relation_label": RELATION_LABELS_ZH.get(rec["relation"], rec["relation"]),
                        "weight": int(rec["weight"] or 1),
                        "evidence": rec["evidence"] or "",
                    }
                    for rec in edge_res
                ]
                return {"enabled": True, "nodes": nodes, "edges": edges}
        except Exception as exc:
            logger.warning("Neo4j get_user_graph degraded gracefully: %s", exc)
            return {"enabled": False, "nodes": [], "edges": []}


def get_graph_store() -> Neo4jGraphStore:
    """Resolve app-scoped Neo4jGraphStore singleton (supports test injection via app.extensions)."""
    if has_app_context():
        existing = current_app.extensions.get("graph_store")
        if existing is not None:
            return existing
        store = Neo4jGraphStore.from_app_config(current_app.config)
        current_app.extensions["graph_store"] = store
        return store
    return Neo4jGraphStore(enabled=False)
