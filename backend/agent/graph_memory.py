"""Controlled-ontology triple extraction, entity normalization, and prompt formatting for Neo4j graph memory."""
import json
import logging
import re
from typing import Any, Literal, Optional
import uuid
from pydantic import BaseModel, ConfigDict, Field, field_validator
from .graph_store import (
    GraphTripleRecord,
    Neo4jGraphStore,
    RELATION_LABELS_ZH,
    VALID_NODE_TYPES,
    VALID_RELATION_TYPES,
    get_graph_store,
)
from .llm_client import LLMClient, LLMError
from .tracing import trace_span

logger = logging.getLogger(__name__)

NodeTypeLiteral = Literal["User", "Person", "Goal", "Situation", "Emotion", "Coping"]
RelationTypeLiteral = Literal[
    "INVOLVES",
    "TRIGGERS",
    "RELIEVES",
    "WORKS_ON",
    "CONFLICTS_WITH",
    "SUPPORTS",
]

_SELF_ALIASES = frozenset({"我", "本人", "自己", "用户", "me", "self", "user", "i"})
_TRIM_CHARS = " \t\n\r#\"'“”‘’()（）[]【】《》，,。.;；:：!！?？"


def normalize_entity(name: str, entity_type: str) -> tuple[str, str, str]:
    """Normalize an entity into (entity_type, display_name, norm_name).

    Maps self-references ("我/自己/用户") to the canonical ("User", "我", "self") hub.
    """
    cleaned = re.sub(r"\s+", " ", str(name or "")).strip(_TRIM_CHARS)[:32]
    lower = cleaned.lower()
    if entity_type == "User" or lower in _SELF_ALIASES:
        return "User", "我", "self"
    coerced_type = entity_type if entity_type in VALID_NODE_TYPES else "Goal"
    return coerced_type, cleaned, lower


class GraphTriple(BaseModel):
    model_config = ConfigDict(extra="ignore")

    source_name: str = ""
    source_type: NodeTypeLiteral = "User"
    relation: RelationTypeLiteral = "INVOLVES"
    target_name: str = ""
    target_type: NodeTypeLiteral = "Goal"
    evidence: str = ""

    @field_validator("source_type", "target_type", mode="before")
    @classmethod
    def _coerce_node_type(cls, value: Any) -> str:
        raw = str(value or "").strip()
        for valid in VALID_NODE_TYPES:
            if raw.lower() == valid.lower():
                return valid
        return "Goal"

    @field_validator("relation", mode="before")
    @classmethod
    def _coerce_relation(cls, value: Any) -> str:
        upper = str(value or "").strip().upper()
        return upper if upper in VALID_RELATION_TYPES else "INVOLVES"

    @field_validator("source_name", "target_name", mode="before")
    @classmethod
    def _clean_name(cls, value: Any) -> str:
        return str(value or "").strip()[:32]

    @field_validator("evidence", mode="before")
    @classmethod
    def _clean_evidence(cls, value: Any) -> str:
        return str(value or "").strip()[:160]


class GraphExtractionOutput(BaseModel):
    model_config = ConfigDict(extra="ignore")

    triples: list[GraphTriple] = Field(default_factory=list)

    @field_validator("triples", mode="before")
    @classmethod
    def _cap_triples(cls, raw: Any) -> list[Any]:
        if not isinstance(raw, list):
            return []
        return raw[:3]

    def to_records(self, fallback_evidence: str = "") -> list[GraphTripleRecord]:
        records: list[GraphTripleRecord] = []
        seen: set[tuple[str, str, str, str, str]] = set()
        for t in self.triples:
            s_type, s_name, s_norm = normalize_entity(t.source_name, t.source_type)
            t_type, t_name, t_norm = normalize_entity(t.target_name, t.target_type)
            if not s_name or not t_name:
                continue
            if s_type != "User" and len(s_norm) < 2:
                continue
            if t_type != "User" and len(t_norm) < 2:
                continue
            # Reject self-loops
            if s_type == t_type and s_norm == t_norm:
                continue
            dedup_key = (s_type, s_norm, t.relation, t_type, t_norm)
            if dedup_key in seen:
                continue
            seen.add(dedup_key)
            records.append(
                GraphTripleRecord(
                    source_name=s_name,
                    source_type=s_type,
                    source_norm=s_norm,
                    relation=t.relation,
                    target_name=t_name,
                    target_type=t_type,
                    target_norm=t_norm,
                    evidence=(t.evidence or fallback_evidence)[:160],
                )
            )
        return records


GRAPH_EXTRACTOR_SYSTEM_PROMPT = """你是成长陪伴 Agent「Youning（柚宁）」的个人成长知识图谱三元组抽取器。
请将一条关于用户的长期记忆，精准抽取为 0~3 条符合受控本体的关系三元组，只输出一个合法 JSON 对象：
{
  "triples": [
    {
      "source_name": "起点实体简短名称（2~12字；指代用户本人时写“我”）",
      "source_type": "User" | "Person" | "Goal" | "Situation" | "Emotion" | "Coping",
      "relation": "INVOLVES" | "TRIGGERS" | "RELIEVES" | "WORKS_ON" | "CONFLICTS_WITH" | "SUPPORTS",
      "target_name": "终点实体简短名称（2~12字）",
      "target_type": "User" | "Person" | "Goal" | "Situation" | "Emotion" | "Coping",
      "evidence": "简短中文依据（30字内）"
    }
  ]
}

受控本体定义（严格遵守，不得发明新类型）：
- 节点类型：
  * `User`：仅代表用户本人（source_name/target_name 统一写“我”）
  * `Person`：具体人物或关系称谓（如 陈老师、导师、室友小周、师兄）
  * `Goal`：目标、课题、学业/职业方向或重要事件（如 开题答辩、新加坡联培、考研、投论文）
  * `Situation`：压力源或具体情境（如 组会批评、深夜熬夜、DDL临近、公开汇报）
  * `Emotion`：简短标准情绪词（2~4字，如 焦虑、委屈、疲惫、释怀、开心、自责）
  * `Coping`：具体应对或解压方式（如 操场慢跑、晚间散步、找师兄聊、列最小实验）
- 关系类型：
  * `WORKS_ON`：用户在推进/在意某目标或事件（如 我 -> WORKS_ON -> 开题答辩）
  * `INVOLVES`：人物与目标/事件/人物之间的参与或关联（如 陈老师 -> INVOLVES -> 开题答辩）
  * `TRIGGERS`：事件/情境/人物触发了某种情绪（如 开题答辩 -> TRIGGERS -> 焦虑）
  * `RELIEVES`：某种应对方式有效缓解了某种情绪（如 操场慢跑 -> RELIEVES -> 焦虑）
  * `CONFLICTS_WITH`：人物或事项之间的矛盾摩擦（如 室友小周 -> CONFLICTS_WITH -> 作息习惯）
  * `SUPPORTS`：人物/做法对用户或某目标带来支持帮助（如 师兄 -> SUPPORTS -> 实验设计）

纪律：
1. 宁缺毋滥，只抽明确出现的关系，最多 3 条；如果记忆过短无法构成有意义关系，返回 `{"triples": []}`。
2. 实体名尽量精简复用标准称呼（如“焦虑”而不是“非常焦虑不安”），严禁生成自己指向自己的自环。"""


def extract_memory_triples(
    *,
    content: str,
    emotion_tag: str,
    memory_type: str,
    llm_client: LLMClient,
) -> list[GraphTripleRecord]:
    """Extract 0-3 ontology-validated triples from a single UserMemory."""
    clean_content = (content or "").strip()
    if len(clean_content) < 4:
        return []

    with trace_span(
        "youning.graph_extract",
        run_type="chain",
        inputs={"memory_type": memory_type, "content_preview": clean_content[:120]},
    ) as run:
        payload = {
            "memory_type": memory_type,
            "content": clean_content,
            "emotion_tag": (emotion_tag or "").strip(),
        }
        messages = [
            {"role": "system", "content": GRAPH_EXTRACTOR_SYSTEM_PROMPT},
            {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
        ]
        try:
            out = llm_client.chat_structured(
                messages,
                GraphExtractionOutput,
                use_router_model=True,
            )
            records = out.to_records(fallback_evidence=clean_content[:80])
            run.end(outputs={"triple_count": len(records)})
            return records
        except LLMError as exc:
            logger.warning("Graph triple extraction failed gracefully: %s", exc)
            run.end(outputs={"triple_count": 0, "error": str(exc)})
            return []


def sync_memory_to_graph(
    *,
    user_id: uuid.UUID,
    memory_id: uuid.UUID,
    content: str,
    emotion_tag: str = "",
    memory_type: str = "event",
    llm_client: LLMClient,
    graph_store: Optional[Neo4jGraphStore] = None,
    replace_existing: bool = False,
) -> int:
    """Extract triples from a memory and upsert them into Neo4j (graceful no-op when disabled)."""
    store = graph_store or get_graph_store()
    if not store.enabled:
        return 0
    if replace_existing:
        store.remove_memory_provenance(user_id=user_id, memory_id=memory_id)
    records = extract_memory_triples(
        content=content,
        emotion_tag=emotion_tag,
        memory_type=memory_type,
        llm_client=llm_client,
    )
    if not records:
        return 0
    return store.upsert_triples(user_id=user_id, memory_id=memory_id, triples=records)


def format_graph_relations_for_prompt(relations: list[dict[str, Any]]) -> list[str]:
    """Turn Neo4j 1-2 hop edges into concise natural Chinese context bullets without engineering jargon."""
    lines: list[str] = []
    for rel in (relations or [])[:6]:
        src = str(rel.get("source_name") or "").strip()
        tgt = str(rel.get("target_name") or "").strip()
        label = str(rel.get("relation_label") or RELATION_LABELS_ZH.get(rel.get("relation", ""), "关联"))
        weight = int(rel.get("weight") or 1)
        if not src or not tgt:
            continue
        strength_note = f"（多次提到，共 {weight} 次）" if weight >= 2 else ""
        lines.append(f"  * {src} → {label} → {tgt}{strength_note}")
    return lines
