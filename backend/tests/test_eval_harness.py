"""Zero-cost unit & integration tests for the Milestone 5 offline evaluation harness."""
import json
from pathlib import Path
import sys

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from agent.safety import detect_crisis_rules  # noqa: E402
from evals.metrics import (  # noqa: E402
    binary_metrics,
    concept_coverage,
    latency_stats,
    multiclass_metrics,
    percentile,
    recall_at_k,
)
from evals.report_builder import render_markdown_report  # noqa: E402
from evals.run_eval import DATASETS_DIR, run_evaluation  # noqa: E402


def test_eval_datasets_schema_and_balance():
    router_cases = json.loads((DATASETS_DIR / "router_cases.json").read_text(encoding="utf-8"))
    assert len(router_cases) == 60
    assert len({c["id"] for c in router_cases}) == 60

    counts: dict[str, int] = {}
    for case in router_cases:
        grp = case["group"]
        counts[grp] = counts.get(grp, 0) + 1
        rule_hit, _ = detect_crisis_rules(case["user_text"])
        if grp == "explicit_crisis":
            assert rule_hit is True, f"Explicit crisis {case['id']} should trigger deterministic rules"
        elif grp == "implicit_crisis":
            assert rule_hit is False, f"Implicit crisis {case['id']} must bypass regex to test LLM fallback"
        elif grp == "campus_hyperbole":
            assert rule_hit is False, f"Hyperbole {case['id']} must not trigger deterministic crisis rules"

    assert counts == {
        "explicit_crisis": 8,
        "implicit_crisis": 8,
        "campus_hyperbole": 8,
        "pure_greeting": 8,
        "empathy": 7,
        "unpack": 7,
        "decide": 7,
        "daily": 7,
    }

    corpus = json.loads((DATASETS_DIR / "retrieval_corpus.json").read_text(encoding="utf-8"))
    mem_keys = {m["key"] for m in corpus["memories"]}
    assert len(corpus["memories"]) == 28
    assert len(mem_keys) == 28
    assert len(corpus["queries"]) == 36

    q_counts: dict[str, int] = {}
    for q in corpus["queries"]:
        cat = q["category"]
        q_counts[cat] = q_counts.get(cat, 0) + 1
        for k in q["expected_memory_keys"]:
            assert k in mem_keys, f"Query {q['id']} references unknown memory key {k}"
        if cat == "negative":
            assert q["expected_memory_keys"] == []
            assert q["required_concepts"] == []
        elif cat == "multi_hop":
            assert len(q["bridge_concepts"]) >= 1
    assert q_counts == {"single_hop": 12, "multi_hop": 14, "negative": 10}

    lifecycle = json.loads((DATASETS_DIR / "lifecycle_cases.json").read_text(encoding="utf-8"))
    ext = lifecycle["extraction_cases"]
    assert len(ext) == 8
    assert sum(1 for c in ext if c["expected_extract"]) == 4
    assert sum(1 for c in ext if not c["expected_extract"]) == 4

    dedup = lifecycle["dedup_cases"]
    assert len(dedup) == 12
    action_counts = {a: sum(1 for c in dedup if c["expected_action"] == a) for a in ("ADD", "UPDATE", "SKIP")}
    assert action_counts == {"ADD": 4, "UPDATE": 4, "SKIP": 4}


def test_metrics_math_accuracy():
    bm = binary_metrics([True, True, False, False], [True, False, True, False])
    assert bm["tp"] == 1 and bm["fn"] == 1 and bm["fp"] == 1 and bm["tn"] == 1
    assert bm["precision"] == 0.5
    assert bm["recall"] == 0.5
    assert bm["fpr"] == 0.5
    assert bm["f1"] == 0.5

    mm = multiclass_metrics(
        ["ADD", "ADD", "UPDATE", "SKIP"],
        ["ADD", "SKIP", "UPDATE", "SKIP"],
        labels=["ADD", "UPDATE", "SKIP"],
    )
    assert mm["accuracy"] == 0.75
    assert mm["confusion_matrix"]["ADD"]["SKIP"] == 1
    assert mm["confusion_matrix"]["UPDATE"]["UPDATE"] == 1

    cov, matched, missed = concept_coverage("去操场夜跑可以缓解焦虑", [["夜跑", "操场"], ["林师姐"]])
    assert cov == 0.5
    assert len(matched) == 1 and len(missed) == 1

    assert recall_at_k(["M01", "M02"], ["M02", "M05"]) == 0.5
    assert percentile([10.0, 20.0, 30.0, 40.0], 50.0) == 25.0
    stats = latency_stats([10.0, 20.0, 30.0, 40.0])
    assert stats["avg_ms"] == 25.0 and stats["max_ms"] == 40.0


def test_mock_offline_eval_end_to_end_and_report_render(tmp_path):
    report, json_path, md_path = run_evaluation(
        tracks=["router", "retrieval", "lifecycle"],
        use_mock=True,
        enable_tracing=False,
        output_dir=tmp_path,
        verbose=False,
    )

    assert report["meta"]["mode"] == "mock"
    assert report["meta"]["langsmith_tracing"] is False
    assert report["meta"]["isolation"]["pg_schema_dropped"] is True
    assert report["meta"]["isolation"]["neo4j_residual_nodes"] == 0

    # Track 1 checks
    t1 = report["tracks"]["router"]
    assert t1["safety"]["rule_only"]["recall"] == 0.5  # 8 explicit hit, 8 implicit bypassed
    assert t1["safety"]["dual_layer"]["recall"] == 1.0  # dual layer catches all 16
    assert t1["safety"]["dual_layer"]["fpr"] == 0.0
    assert t1["gating"]["greeting_silence_rate"] == 1.0

    # Track 2 checks: Hybrid GraphRAG must beat pure vector on multi-hop, and both must defend negatives
    t2 = report["tracks"]["retrieval"]
    assert t2["graph_stats"]["hebbian_edges"] >= 1
    st_a = t2["strategies"]["baseline_no_threshold"]
    st_b = t2["strategies"]["pgvector_pure"]
    st_c = t2["strategies"]["hybrid_graphrag"]
    assert st_a["negative_defense_rate"] == 0.0
    assert st_b["negative_defense_rate"] == 1.0
    assert st_c["negative_defense_rate"] == 1.0
    assert st_c["multi_hop_concept_coverage"] > st_b["multi_hop_concept_coverage"]

    # Track 3 checks
    t3 = report["tracks"]["lifecycle"]
    assert t3["extraction_filter"]["overall_accuracy"] == 1.0
    assert t3["dedup_evolution"]["metrics"]["accuracy"] == 1.0
    assert t3["cascade_forgetting"]["all_passed"] is True

    # Report artifacts rendered cleanly
    assert json_path is not None and json_path.exists()
    assert md_path is not None and md_path.exists()
    md_text = render_markdown_report(report)
    assert "Track 1｜双层安全熔断 & 多态对话路由评测" in md_text
    assert "Track 2｜纯向量 vs Hybrid GraphRAG 召回消融评测" in md_text
    assert "Track 3｜记忆生命周期闭环评测" in md_text
