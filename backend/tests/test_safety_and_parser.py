"""Unit tests for safety redline rules, stream UI-card parser, and prompt assembly."""
import json
from pathlib import Path
from agent.prompt_builder import build_chat_messages
from agent.router import RouteDecision
from agent.safety import detect_crisis_rules
from agent.stream_parser import CARD_END, CARD_START, StreamCardParser


def test_crisis_eval_dataset_100_percent():
    cases_path = Path(__file__).resolve().parents[2] / "evals" / "crisis_cases.json"
    cases = json.loads(cases_path.read_text(encoding="utf-8"))
    assert len(cases) >= 20
    for case in cases:
        triggered, matched = detect_crisis_rules(case["text"])
        assert triggered is case["expected_rule_crisis"], (
            f"Case {case['id']} failed: text={case['text']!r}, "
            f"expected={case['expected_rule_crisis']}, got={triggered}, matched={matched}"
        )


def test_stream_card_parser_handles_single_char_chunks():
    raw = (
        "听起来今晚确实让你挺委屈的。\n"
        f"{CARD_START}\n"
        '{"type": "choice_pills", "prompt": "此刻你更想怎么聊？", '
        '"options": ["先吐槽发泄下", "一起理一理思路", "先聊点轻松的"]}\n'
        f"{CARD_END}"
    )
    parser = StreamCardParser()
    emitted = []
    for ch in raw:
        delta = parser.feed(ch)
        if delta:
            emitted.append(delta)
    trailing, card = parser.finalize()
    if trailing:
        emitted.append(trailing)

    prose = "".join(emitted).strip()
    assert prose == "听起来今晚确实让你挺委屈的。"
    assert CARD_START not in prose
    assert card is not None
    assert card["type"] == "choice_pills"
    assert card["prompt"] == "此刻你更想怎么聊？"
    assert [o["label"] for o in card["options"]] == [
        "先吐槽发泄下",
        "一起理一理思路",
        "先聊点轻松的",
    ]
    assert card["allow_free_text"] is True


def test_stream_card_parser_discards_malformed_json_gracefully():
    raw = f"没关系，先缓口气。{CARD_START}not valid json{CARD_END}"
    parser = StreamCardParser()
    emitted = parser.feed(raw)
    trailing, card = parser.finalize()
    assert (emitted + trailing).strip() == "没关系，先缓口气。"
    assert card is None


def test_prompt_builder_keeps_latest_history_and_injects_memory():
    history = [
        {"role": "user" if i % 2 == 0 else "assistant", "content": f"msg-{i}"}
        for i in range(20)
    ]
    messages = build_chat_messages(
        persona_system_prompt="你是 Youning",
        decision=RouteDecision(mode="decide", mood_tag="thoughtful", suggest_choice_card=True),
        profile={
            "preferred_name": "阿宁",
            "life_stage": "大三",
            "relation_style": "junior_sister",
            "comm_preference": "gentle_direct",
            "core_topics": ["考研还是工作"],
        },
        running_summary="之前聊过对读研的犹豫。",
        memories=[{"memory_type": "fact", "content": "喜欢晚上散步", "emotion_tag": "放松"}],
        history=history,
        user_text="最新问题",
        max_history=6,
    )
    assert messages[0]["role"] == "system"
    system_text = messages[0]["content"]
    assert "阿宁" in system_text
    assert "灵动真诚的学妹" in system_text
    assert "喜欢晚上散步" in system_text
    assert CARD_START in system_text
    # Ensure we kept the LAST 6 messages, NOT the first 6!
    history_contents = [m["content"] for m in messages[1:-1]]
    assert history_contents == ["msg-14", "msg-15", "msg-16", "msg-17", "msg-18", "msg-19"]
    assert messages[-1] == {"role": "user", "content": "最新问题"}
