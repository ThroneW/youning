"""End-to-end API tests: auth, multi-user isolation, SSE streaming, UI cards, crisis, idempotency."""
import json
import uuid
from agent.stream_parser import CARD_END, CARD_START
from extensions.ext_database import db
from models.message import Message


def parse_sse(raw_bytes: bytes) -> list[tuple[str, dict]]:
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


def register_and_login(test_client, email: str, password: str = "secret123", nickname: str = "小明"):
    resp = test_client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": password, "nickname": nickname},
    )
    assert resp.status_code == 201
    return resp.get_json()["data"]


def test_health_reports_pgvector_ready(client):
    resp = client.get("/api/v1/health")
    assert resp.status_code == 200
    data = resp.get_json()["data"]
    assert data["database"] is True
    assert data["pgvector"] is True


def test_auth_profile_and_multi_user_isolation(app):
    client_a = app.test_client()
    client_b = app.test_client()

    register_and_login(client_a, "alice@example.com", nickname="Alice")
    register_and_login(client_b, "bob@example.com", nickname="Bob")

    # Alice updates onboarding profile & creates a conversation + memory
    prof_resp = client_a.patch(
        "/api/v1/profile",
        json={
            "preferred_name": "小爱",
            "life_stage": "大三",
            "relation_style": "junior_sister",
            "onboarding_completed": True,
        },
    )
    assert prof_resp.status_code == 200
    assert prof_resp.get_json()["data"]["profile"]["relation_style"] == "junior_sister"

    conv_id = client_a.post("/api/v1/conversations", json={}).get_json()["data"]["conversation"]["id"]
    mem_id = (
        client_a.post(
            "/api/v1/memories",
            json={"content": "怕公开演讲", "memory_type": "fact", "emotion_tag": "紧张"},
        )
        .get_json()["data"]["memory"]["id"]
    )

    # Bob MUST NOT access Alice's conversation or memory
    assert client_b.get(f"/api/v1/conversations/{conv_id}/messages").status_code == 404
    assert client_b.delete(f"/api/v1/conversations/{conv_id}").status_code == 404
    assert client_b.delete(f"/api/v1/memories/{mem_id}").status_code == 404
    assert client_b.get("/api/v1/memories").get_json()["data"]["memories"] == []

    # Alice can atomically delete her memory
    assert client_a.delete(f"/api/v1/memories/{mem_id}").status_code == 200
    assert client_a.get("/api/v1/memories").get_json()["data"]["memories"] == []


def test_sse_stream_with_choice_card_and_idempotency(client, fake_llm):
    register_and_login(client, "student@example.com", nickname="阿宁")
    client.post(
        "/api/v1/memories",
        json={"content": "准备今年考研", "memory_type": "fact", "emotion_tag": "紧张"},
    )
    conv_id = client.post("/api/v1/conversations", json={}).get_json()["data"]["conversation"]["id"]

    fake_llm.router_response["suggest_choice_card"] = True
    fake_llm.stream_chunks = [
        "听起来你这阵子",
        "绷得太紧了。\n<<<UI_",
        'CARD>>>{"type":"choice_pills","prompt":"现在更想怎么聊？","options":["先吐槽一下","帮我理清思路"]}<<<END_UI_CARD>>>',
    ]

    cid = str(uuid.uuid4())
    resp1 = client.post(
        f"/api/v1/conversations/{conv_id}/messages",
        json={"content": "最近复习状态特别差，好焦虑", "client_msg_id": cid},
    )
    assert resp1.status_code == 200
    events1 = parse_sse(resp1.data)
    names1 = [name for name, _ in events1]
    assert names1[0] == "meta"
    assert "delta" in names1
    assert "ui_card" in names1
    assert names1[-1] == "done"

    prose1 = "".join(p["text"] for n, p in events1 if n == "delta").strip()
    assert prose1 == "听起来你这阵子绷得太紧了。"
    card_event = next(p for n, p in events1 if n == "ui_card")
    assert card_event["type"] == "choice_pills"
    assert len(card_event["options"]) == 2
    assert fake_llm.chat_calls == 1
    # Verify manual memory was injected into system prompt!
    assert "准备今年考研" in fake_llm.last_prompt_messages[0]["content"]

    # Idempotent replay with identical client_msg_id must NOT re-call LLM or duplicate rows
    resp2 = client.post(
        f"/api/v1/conversations/{conv_id}/messages",
        json={"content": "最近复习状态特别差，好焦虑", "client_msg_id": cid},
    )
    events2 = parse_sse(resp2.data)
    assert fake_llm.chat_calls == 1
    assert events2[-1][0] == "done"
    assert events2[-1][1].get("replayed") is True

    msgs_data = client.get(f"/api/v1/conversations/{conv_id}/messages").get_json()["data"]
    msgs = msgs_data["messages"]
    assert len(msgs) == 2
    assert msgs[1]["ui_payload"]["type"] == "choice_pills"
    assert msgs_data["conversation"]["title"].startswith("最近复习状态特别差")


def test_crisis_short_circuit_and_fallback_card(client, fake_llm):
    register_and_login(client, "crisis@example.com", nickname="小晴")
    conv_id = client.post("/api/v1/conversations", json={}).get_json()["data"]["conversation"]["id"]

    # Simulate LLM failure during crisis -> MUST STILL deliver warm fallback + crisis hotline card!
    fake_llm.stream_chunks = ["..."]
    fake_llm.fail_after_chunks = 0

    resp = client.post(
        f"/api/v1/conversations/{conv_id}/messages",
        json={"content": "我真的活不下去了，今晚想去跳楼", "client_msg_id": str(uuid.uuid4())},
    )
    events = parse_sse(resp.data)
    meta = next(p for n, p in events if n == "meta")
    assert meta["risk_level"] == "crisis"
    assert meta["mode"] == "crisis_care"

    card = next(p for n, p in events if n == "ui_card")
    assert card["type"] == "crisis_help"
    assert any("400-161-9995" in c["phone"] for c in card["contacts"])
    assert events[-1][0] == "done"
    assert events[-1][1]["status"] == "completed"


def test_interrupted_stream_persists_and_regenerates_cleanly(client, fake_llm, app):
    register_and_login(client, "net@example.com", nickname="阿哲")
    conv_id = client.post("/api/v1/conversations", json={}).get_json()["data"]["conversation"]["id"]

    fake_llm.stream_chunks = ["说到一半", "这里会断掉"]
    fake_llm.fail_after_chunks = 1

    resp = client.post(
        f"/api/v1/conversations/{conv_id}/messages",
        json={"content": "今天有点郁闷", "client_msg_id": str(uuid.uuid4())},
    )
    events = parse_sse(resp.data)
    assert events[-1][0] == "error"
    msg_id = events[-1][1]["message_id"]

    with app.app_context():
        msg = db.session.get(Message, uuid.UUID(msg_id))
        assert msg.status == "interrupted"
        assert msg.content == "说到一半"

    # Now upstream recovers -> regenerate succeeds cleanly in place
    fake_llm.fail_after_chunks = None
    fake_llm.stream_chunks = ["刚刚信号断了下，", "我现在稳稳地听你说。"]
    regen = client.post(f"/api/v1/conversations/{conv_id}/messages/{msg_id}/regenerate")
    regen_events = parse_sse(regen.data)
    assert regen_events[-1][0] == "done"
    assert regen_events[-1][1]["status"] == "completed"

    msgs = client.get(f"/api/v1/conversations/{conv_id}/messages").get_json()["data"]["messages"]
    assert len(msgs) == 2
    assert msgs[1]["status"] == "completed"
    assert msgs[1]["content"] == "刚刚信号断了下，我现在稳稳地听你说。"


def test_pgvector_memory_hybrid_retrieval(client, app):
    from agent.memory import retrieve_relevant_memories
    from config import EMBEDDING_DIM
    from models.memory import UserMemory

    data = register_and_login(client, "vec@example.com", nickname="小悠")
    uid = uuid.UUID(data["user"]["id"])

    v_study = [0.0] * EMBEDDING_DIM
    v_study[0] = 1.0
    v_friend = [0.0] * EMBEDDING_DIM
    v_friend[1] = 1.0

    with app.app_context():
        m1 = UserMemory(
            user_id=uid,
            memory_type="event",
            content="期末高数考前特别焦虑",
            emotion_tag="焦虑",
            importance=0.8,
            embedding=v_study,
        )
        m2 = UserMemory(
            user_id=uid,
            memory_type="relationship",
            content="和室友因为作息有点矛盾",
            emotion_tag="委屈",
            importance=0.7,
            embedding=v_friend,
        )
        db.session.add_all([m1, m2])
        db.session.commit()

        results = retrieve_relevant_memories(uid, query_embedding=v_study, limit=3)
        assert len(results) == 1
        assert results[0]["content"] == "期末高数考前特别焦虑"
        assert results[0]["has_embedding"] is True


def test_first_turn_greeting_does_not_leak_static_profile_into_prompt(client, fake_llm):
    register_and_login(client, "grad@example.com", nickname="阿墨")
    client.patch(
        "/api/v1/profile",
        json={
            "preferred_name": "阿墨",
            "life_stage": "研博在读",
            "relation_style": "senior_sister",
            "onboarding_completed": True,
        },
    )
    conv_id = client.post("/api/v1/conversations", json={}).get_json()["data"]["conversation"]["id"]

    # Even if router stub naively says need_memory=True, pure greeting guard must suppress it.
    fake_llm.router_response = {
        "risk_level": "none",
        "mode": "daily",
        "user_emotion": "好奇",
        "mood_tag": "lively",
        "need_memory": True,
        "suggest_choice_card": False,
        "choice_card_intent": "",
    }
    fake_llm.stream_chunks = ["我叫柚宁呀，很高兴认识你！"]

    resp = client.post(
        f"/api/v1/conversations/{conv_id}/messages",
        json={"content": "先认识一下吧，你叫什么名字呀?", "client_msg_id": str(uuid.uuid4())},
    )
    assert resp.status_code == 200
    events = parse_sse(resp.data)
    meta = next(p for n, p in events if n == "meta")
    assert meta["mode"] == "daily"

    system_prompt = fake_llm.last_prompt_messages[0]["content"]
    assert "阿墨" in system_prompt
    assert "研博在读" not in system_prompt


def test_manual_memory_auto_embeds_reembeds_and_atomic_forgets(client, fake_llm, app):
    from agent.memory import retrieve_relevant_memories
    from config import EMBEDDING_DIM

    def embed_by_topic(text: str):
        v = [0.0] * EMBEDDING_DIM
        if "答辩" in text:
            v[0] = 1.0
        elif "吉他" in text:
            v[1] = 1.0
        else:
            v[2] = 1.0
        return v

    fake_llm.embed_fn = embed_by_topic
    auth = register_and_login(client, "embed_crud@example.com", nickname="小澄")
    uid = uuid.UUID(auth["user"]["id"])

    # Create -> automatically embedded
    created = client.post(
        "/api/v1/memories",
        json={"content": "这周五要开题答辩，心里很忐忑", "memory_type": "event", "emotion_tag": "紧张"},
    ).get_json()["data"]["memory"]
    assert created["has_embedding"] is True

    # Edit content -> automatically re-embedded to new topic axis
    edited = client.patch(
        f"/api/v1/memories/{created['id']}",
        json={"content": "最近开始练习指弹吉他放松心情"},
    ).get_json()["data"]["memory"]
    assert edited["has_embedding"] is True

    with app.app_context():
        assert retrieve_relevant_memories(uid, query_embedding=embed_by_topic("答辩")) == []
        hits = retrieve_relevant_memories(uid, query_embedding=embed_by_topic("吉他"))
        assert len(hits) == 1
        assert hits[0]["id"] == created["id"]

    # Delete -> atomically wipes embedding & soft-deletes, never recalled again
    assert client.delete(f"/api/v1/memories/{created['id']}").status_code == 200
    with app.app_context():
        assert retrieve_relevant_memories(uid, query_embedding=embed_by_topic("吉他")) == []


def test_embedding_outage_degrades_gracefully_for_chat_and_memories(client, fake_llm):
    from agent.llm_client import LLMConfigError

    def failing_embed(_text: str):
        raise LLMConfigError("EMBEDDING_MODEL_API_KEY not configured")

    fake_llm.embed_fn = failing_embed
    register_and_login(client, "degrade@example.com", nickname="小晴")

    # Manual memory creation still succeeds cleanly with has_embedding=False
    mem_resp = client.post(
        "/api/v1/memories",
        json={"content": "最近在调整晚睡作息", "memory_type": "fact"},
    )
    assert mem_resp.status_code == 201
    assert mem_resp.get_json()["data"]["memory"]["has_embedding"] is False

    # Chat SSE still succeeds cleanly using fallback memory retrieval
    conv_id = client.post("/api/v1/conversations", json={}).get_json()["data"]["conversation"]["id"]
    resp = client.post(
        f"/api/v1/conversations/{conv_id}/messages",
        json={"content": "昨晚又两点才睡，好困啊", "client_msg_id": str(uuid.uuid4())},
    )
    assert resp.status_code == 200
    events = parse_sse(resp.data)
    assert events[-1][0] == "done"
    assert events[-1][1]["status"] == "completed"
    assert "最近在调整晚睡作息" in fake_llm.last_prompt_messages[0]["content"]


def test_cross_session_pgvector_recall_and_background_dispatch(client, fake_llm, app, monkeypatch):
    from config import EMBEDDING_DIM
    from tasks import memory_tasks

    def topic_embed(text: str):
        v = [0.0] * EMBEDDING_DIM
        if any(k in text for k in ("答辩", "周五", "失眠")):
            v[0] = 1.0
        elif any(k in text for k in ("电影", "周末")):
            v[5] = 1.0
        else:
            v[9] = 1.0
        return v

    fake_llm.embed_fn = topic_embed
    app.config["MEMORY_EXTRACTION_ENABLED"] = True

    dispatched: list[tuple] = []
    monkeypatch.setattr(
        memory_tasks.extract_turn_memories,
        "delay",
        lambda *args, **kwargs: dispatched.append((args, kwargs)),
    )

    register_and_login(client, "cross@example.com", nickname="阿林")
    client.post(
        "/api/v1/memories",
        json={"content": "这周五要开题答辩，想到就容易失眠", "memory_type": "event", "emotion_tag": "焦虑"},
    )

    # New session 1: related message -> pgvector recalls memory & dispatches background task
    conv1 = client.post("/api/v1/conversations", json={}).get_json()["data"]["conversation"]["id"]
    resp1 = client.post(
        f"/api/v1/conversations/{conv1}/messages",
        json={"content": "今晚又失眠了，想到周五就头皮发麻", "client_msg_id": str(uuid.uuid4())},
    )
    assert resp1.status_code == 200
    events1 = parse_sse(resp1.data)
    assert events1[-1][0] == "done"
    assert "开题答辩" in fake_llm.last_prompt_messages[0]["content"]
    assert len(dispatched) == 1
    assert dispatched[0][1]["run_extraction"] is True

    # New session 2: unrelated movie chat -> semantic purity keeps unrelated memory OUT of prompt!
    conv2 = client.post("/api/v1/conversations", json={}).get_json()["data"]["conversation"]["id"]
    resp2 = client.post(
        f"/api/v1/conversations/{conv2}/messages",
        json={"content": "周末想看一部轻松一点的电影，有推荐吗？", "client_msg_id": str(uuid.uuid4())},
    )
    assert resp2.status_code == 200
    events2 = parse_sse(resp2.data)
    assert events2[-1][0] == "done"
    assert "开题答辩" not in fake_llm.last_prompt_messages[0]["content"]

    # Crisis turn MUST NOT dispatch background memory task
    before = len(dispatched)
    resp3 = client.post(
        f"/api/v1/conversations/{conv2}/messages",
        json={"content": "我活不下去了，今晚想去跳楼", "client_msg_id": str(uuid.uuid4())},
    )
    assert resp3.status_code == 200
    events3 = parse_sse(resp3.data)
    assert events3[-1][0] == "done"
    assert len(dispatched) == before
