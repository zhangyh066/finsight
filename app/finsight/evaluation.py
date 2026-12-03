import math

from app.finsight.models import AnalysisResult, NewsItem


GUIDELINES_VERSION = "finsight-eval-v1"


def build_annotation_record(news: NewsItem, results: list[AnalysisResult]) -> dict:
    outputs = {}
    for result in results:
        outputs[result.task] = {
            "answer": result.answer,
            "confidence": result.confidence,
            "decision": result.decision,
            "request_id": result.request_id,
            "adapter_version": result.adapter_version,
            "prompt_version": result.prompt_version,
            "flags": result.flags,
        }
    return {
        "news_id": news.news_id,
        "source_id": news.source_id,
        "feed_id": news.feed_id,
        "title": news.title,
        "text": news.content,
        "content_scope": news.content_scope,
        "content_hash": news.content_hash,
        "published_at": news.published_at.isoformat() if news.published_at else None,
        "original_url": news.canonical_url,
        "model_outputs": outputs,
        "human_labels": {
            "emotion": {"label": None, "notes": None},
            "newscat": {"label": None, "product_category": None, "notes": None},
            "entity": {"text": None, "entity_type": None, "notes": None},
        },
        "review": {
            "status": "unlabeled",
            "reviewer": None,
            "reviewed_at": None,
            "guidelines_version": GUIDELINES_VERSION,
        },
    }


CLASS_LABELS = {
    "emotion": ["积极", "消极", "中性"],
    "newscat": ["公司", "新冠", "经济", "行业", "大盘", "政策", "其它"],
}
REVIEWED_STATUSES = {"reviewed", "adjudicated"}


def ratio(numerator, denominator):
    return numerator / denominator if denominator else None


def wilson_interval(successes: int, total: int, z: float = 1.96) -> list[float] | None:
    if total == 0:
        return None
    p = successes / total
    denominator = 1 + z * z / total
    center = (p + z * z / (2 * total)) / denominator
    margin = z * math.sqrt(p * (1 - p) / total + z * z / (4 * total * total)) / denominator
    return [max(0.0, center - margin), min(1.0, center + margin)]


def unlabeled_task(task: str, excluded_count: int) -> dict:
    result = {
        "task": task,
        "status": "unlabeled",
        "evaluated_count": 0,
        "excluded_count": excluded_count,
        "accuracy": None,
        "macro_f1": None,
        "limitations": ["没有已完成人工复核的有效标签，不计算准确率或 Macro-F1。"],
    }
    if task == "entity":
        result.pop("accuracy")
        result.pop("macro_f1")
        result.update({
            "strict_match_accuracy": None,
            "strict_match_wilson_95": None,
            "prediction_in_source_rate": None,
            "abstain_count": 0,
        })
    return result


def classification_report(records: list[dict], task: str) -> dict:
    eligible = []
    excluded = 0
    for record in records:
        review_status = record.get("review", {}).get("status")
        label = record.get("human_labels", {}).get(task, {}).get("label")
        if review_status in REVIEWED_STATUSES and label in CLASS_LABELS[task]:
            eligible.append(record)
        else:
            excluded += 1
    if not eligible:
        return unlabeled_task(task, excluded)
    labels = CLASS_LABELS[task]
    confusion = {gold: {pred: 0 for pred in labels} for gold in labels}
    per_class = {}
    correct = 0
    for gold in labels:
        tp = fp = fn = 0
        for record in eligible:
            pred = record["model_outputs"][task]["answer"]
            actual = record["human_labels"][task]["label"]
            if actual == gold and pred == gold:
                tp += 1
            elif actual != gold and pred == gold:
                fp += 1
            elif actual == gold and pred != gold:
                fn += 1
        precision = ratio(tp, tp + fp) or 0.0
        recall = ratio(tp, tp + fn) or 0.0
        f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
        support = sum(record["human_labels"][task]["label"] == gold for record in eligible)
        per_class[gold] = {
            "support": support,
            "precision": precision,
            "recall": recall,
            "f1": f1,
        }
    decisions = {}
    for record in eligible:
        actual = record["human_labels"][task]["label"]
        pred = record["model_outputs"][task]["answer"]
        confusion[actual][pred] = confusion[actual].get(pred, 0) + 1
        correct += int(actual == pred)
        decision = record["model_outputs"][task].get("decision") or "unknown"
        decisions.setdefault(decision, {"count": 0, "correct": 0})
        decisions[decision]["count"] += 1
        decisions[decision]["correct"] += int(actual == pred)
    for values in decisions.values():
        values["accuracy"] = ratio(values["correct"], values["count"])
        values["coverage"] = ratio(values["count"], len(eligible))
    evaluated_labels = [
        label for label in labels
        if per_class[label]["support"] or any(
            record["model_outputs"][task]["answer"] == label for record in eligible
        )
    ]
    limitations = ["指标只覆盖已完成人工复核且属于现有标签体系的样本。"]
    if len(eligible) < 30:
        limitations.append("有效样本少于 30，结果仅作探索，需同时报告样本量和置信区间。")
    return {
        "task": task,
        "status": "partial" if excluded else "available",
        "evaluated_count": len(eligible),
        "excluded_count": excluded,
        "accuracy": correct / len(eligible),
        "accuracy_wilson_95": wilson_interval(correct, len(eligible)),
        "macro_f1": sum(per_class[label]["f1"] for label in evaluated_labels) / len(evaluated_labels),
        "labels_evaluated": evaluated_labels,
        "per_class": per_class,
        "confusion_matrix": confusion,
        "decision_metrics": decisions,
        "limitations": limitations,
    }


def entity_report(records: list[dict]) -> dict:
    eligible = []
    excluded = 0
    for record in records:
        review_status = record.get("review", {}).get("status")
        entity = record.get("human_labels", {}).get("entity", {})
        has_label = entity.get("text") or entity.get("entity_type") == "none"
        if review_status in REVIEWED_STATUSES and has_label:
            eligible.append(record)
        else:
            excluded += 1
    if not eligible:
        return unlabeled_task("entity", excluded)
    strict = 0
    in_source = 0
    answer_count = 0
    abstain_count = 0
    for record in eligible:
        gold = record["human_labels"]["entity"].get("text")
        prediction = record["model_outputs"]["entity"].get("answer")
        abstain = prediction in {None, "", "我不确定"}
        abstain_count += int(abstain)
        if gold is None:
            strict += int(abstain)
        else:
            strict += int(prediction == gold)
        if not abstain:
            answer_count += 1
            in_source += int(prediction in record["text"])
    limitations = ["严格匹配只针对通用 event_type=无 的人工复核样本，不等同于 FinESE 特定事件测试。"]
    if len(eligible) < 30:
        limitations.append("有效样本少于 30，结果仅作探索。")
    return {
        "task": "entity",
        "status": "partial" if excluded else "available",
        "evaluated_count": len(eligible),
        "excluded_count": excluded,
        "strict_match_accuracy": strict / len(eligible),
        "strict_match_wilson_95": wilson_interval(strict, len(eligible)),
        "prediction_in_source_rate": ratio(in_source, answer_count),
        "abstain_count": abstain_count,
        "limitations": limitations,
    }


def task_reports(records: list[dict]) -> dict:
    return {
        "record_count": len(records),
        "emotion": classification_report(records, "emotion"),
        "newscat": classification_report(records, "newscat"),
        "entity": entity_report(records),
    }


def build_evaluation_report(records: list[dict]) -> dict:
    report = task_reports(records)
    by_feed = {}
    for feed_id in sorted({record.get("feed_id", "unknown") for record in records}):
        subset = [record for record in records if record.get("feed_id", "unknown") == feed_id]
        by_feed[feed_id] = task_reports(subset)
    length_groups = {
        "short_lt_200": lambda length: length < 200,
        "medium_200_799": lambda length: 200 <= length < 800,
        "long_gte_800": lambda length: length >= 800,
    }
    by_length = {}
    for name, matches in length_groups.items():
        subset = [record for record in records if matches(len(record.get("text", "")))]
        by_length[name] = task_reports(subset) if subset else {
            "record_count": 0,
            "emotion": unlabeled_task("emotion", 0),
            "newscat": unlabeled_task("newscat", 0),
            "entity": unlabeled_task("entity", 0),
        }
    report.update({
        "by_feed": by_feed,
        "by_content_length": by_length,
        "limitations": [
            "模型预测不充当人工真值；未复核、越界和无法判断样本分别排除并计数。",
            "输出分布不代表新闻总体，指标不能外推到未采集来源或市场风险偏好。",
            "分来源和长度切片只用于定位差异，小切片不单独宣称模型优劣。",
        ],
    })
    return report
