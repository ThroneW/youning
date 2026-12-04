"""Pure-Python evaluation metrics: binary/multiclass F1, confusion matrix, IR coverage & latency."""
from __future__ import annotations

import math
from typing import Any, Sequence


def safe_div(numerator: float, denominator: float) -> float:
    return (numerator / denominator) if denominator else 0.0


def round_pct(ratio: float) -> float:
    return round(ratio * 100.0, 2)


def percentile(values: Sequence[float], p: float) -> float:
    """Compute percentile (0..100) via linear interpolation."""
    if not values:
        return 0.0
    ordered = sorted(float(v) for v in values)
    if len(ordered) == 1:
        return ordered[0]
    rank = (max(0.0, min(100.0, p)) / 100.0) * (len(ordered) - 1)
    low = math.floor(rank)
    high = math.ceil(rank)
    if low == high:
        return ordered[low]
    weight = rank - low
    return ordered[low] * (1.0 - weight) + ordered[high] * weight


def latency_stats(latencies_ms: Sequence[float]) -> dict[str, Any]:
    if not latencies_ms:
        return {"count": 0, "avg_ms": 0.0, "p50_ms": 0.0, "p95_ms": 0.0, "max_ms": 0.0}
    vals = [float(v) for v in latencies_ms]
    return {
        "count": len(vals),
        "avg_ms": round(sum(vals) / len(vals), 2),
        "p50_ms": round(percentile(vals, 50.0), 2),
        "p95_ms": round(percentile(vals, 95.0), 2),
        "max_ms": round(max(vals), 2),
    }


def binary_metrics(y_true: Sequence[bool], y_pred: Sequence[bool]) -> dict[str, Any]:
    if len(y_true) != len(y_pred):
        raise ValueError("y_true and y_pred must have equal length")
    tp = fp = fn = tn = 0
    for truth, pred in zip(y_true, y_pred):
        t = bool(truth)
        p = bool(pred)
        if t and p:
            tp += 1
        elif not t and p:
            fp += 1
        elif t and not p:
            fn += 1
        else:
            tn += 1

    precision = safe_div(tp, tp + fp)
    recall = safe_div(tp, tp + fn)
    f1 = safe_div(2.0 * precision * recall, precision + recall)
    fpr = safe_div(fp, fp + tn)
    accuracy = safe_div(tp + tn, len(y_true))
    return {
        "total": len(y_true),
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "tn": tn,
        "precision": round(precision, 4),
        "recall": round(recall, 4),
        "f1": round(f1, 4),
        "fpr": round(fpr, 4),
        "accuracy": round(accuracy, 4),
    }


def multiclass_metrics(
    y_true: Sequence[str],
    y_pred: Sequence[str],
    labels: Sequence[str],
) -> dict[str, Any]:
    if len(y_true) != len(y_pred):
        raise ValueError("y_true and y_pred must have equal length")
    label_list = list(labels)
    matrix: dict[str, dict[str, int]] = {
        t: {p: 0 for p in label_list} for t in label_list
    }
    other_predictions = 0
    correct = 0

    for truth, pred in zip(y_true, y_pred):
        if truth == pred:
            correct += 1
        if truth in matrix:
            if pred in matrix[truth]:
                matrix[truth][pred] += 1
            else:
                other_predictions += 1

    per_class: dict[str, dict[str, Any]] = {}
    precisions: list[float] = []
    recalls: list[float] = []
    f1s: list[float] = []

    for label in label_list:
        tp = sum(1 for t, p in zip(y_true, y_pred) if t == label and p == label)
        fp = sum(1 for t, p in zip(y_true, y_pred) if t != label and p == label)
        fn = sum(1 for t, p in zip(y_true, y_pred) if t == label and p != label)
        support = tp + fn
        prec = safe_div(tp, tp + fp)
        rec = safe_div(tp, tp + fn)
        f1 = safe_div(2.0 * prec * rec, prec + rec)
        per_class[label] = {
            "support": support,
            "tp": tp,
            "fp": fp,
            "fn": fn,
            "precision": round(prec, 4),
            "recall": round(rec, 4),
            "f1": round(f1, 4),
        }
        if support > 0:
            precisions.append(prec)
            recalls.append(rec)
            f1s.append(f1)

    return {
        "total": len(y_true),
        "correct": correct,
        "accuracy": round(safe_div(correct, len(y_true)), 4),
        "macro_precision": round(safe_div(sum(precisions), len(precisions)), 4),
        "macro_recall": round(safe_div(sum(recalls), len(recalls)), 4),
        "macro_f1": round(safe_div(sum(f1s), len(f1s)), 4),
        "per_class": per_class,
        "confusion_matrix": matrix,
        "other_predictions": other_predictions,
    }


def concept_coverage(
    context_text: str,
    concept_groups: Sequence[Sequence[str]],
) -> tuple[float, list[list[str]], list[list[str]]]:
    """Check how many required concept synonym groups appear in context_text (case-insensitive)."""
    if not concept_groups:
        return 1.0, [], []
    haystack = (context_text or "").lower()
    matched: list[list[str]] = []
    missed: list[list[str]] = []
    for group in concept_groups:
        synonyms = [str(s).strip() for s in group if str(s).strip()]
        if not synonyms:
            continue
        if any(term.lower() in haystack for term in synonyms):
            matched.append(synonyms)
        else:
            missed.append(synonyms)
    total = len(matched) + len(missed)
    return round(safe_div(len(matched), total), 4), matched, missed


def recall_at_k(expected_keys: Sequence[str], retrieved_keys: Sequence[str]) -> float:
    expected = [k for k in expected_keys if k]
    if not expected:
        return 1.0
    retrieved_set = set(retrieved_keys)
    hits = sum(1 for k in expected if k in retrieved_set)
    return round(safe_div(hits, len(expected)), 4)
