import pytest

from app.finsight.evaluation import build_evaluation_report, classification_report, entity_report, wilson_interval


def annotation(label="积极", prediction="积极", status="reviewed"):
    return {
        "text": "公司利润增长，市场关注。",
        "model_outputs": {
            "emotion": {"answer": prediction, "decision": "hint"},
            "newscat": {"answer": "公司", "decision": "hint"},
            "entity": {"answer": "公司", "decision": "hint"},
        },
        "human_labels": {
            "emotion": {"label": label},
            "newscat": {"label": "公司"},
            "entity": {"text": "公司", "entity_type": "organization"},
        },
        "review": {"status": status},
    }


def test_unlabeled_records_return_null_metrics():
    report = build_evaluation_report([annotation(status="unlabeled")])
    assert report["emotion"]["status"] == "unlabeled"
    assert report["emotion"]["evaluated_count"] == 0
    assert report["emotion"]["macro_f1"] is None
    assert report["newscat"]["accuracy"] is None
    assert report["entity"]["strict_match_accuracy"] is None


def test_classification_computes_per_class_macro_confusion_and_decisions():
    records = [
        annotation("积极", "积极"),
        annotation("积极", "消极"),
        annotation("消极", "消极"),
        annotation("中性", "中性"),
    ]
    report = classification_report(records, "emotion")
    assert report["evaluated_count"] == 4
    assert report["accuracy"] == 0.75
    assert report["per_class"]["积极"]["precision"] == 1
    assert report["per_class"]["积极"]["recall"] == 0.5
    assert report["per_class"]["消极"]["precision"] == 0.5
    assert report["per_class"]["消极"]["recall"] == 1
    assert report["confusion_matrix"]["积极"]["消极"] == 1
    assert report["macro_f1"] == pytest.approx((2 / 3 + 2 / 3 + 1) / 3)
    assert report["decision_metrics"]["hint"]["accuracy"] == 0.75
    assert report["status"] == "available"


def test_only_reviewed_in_taxonomy_labels_are_counted():
    records = [
        annotation("积极", "积极"),
        annotation("消极", "消极", status="unlabeled"),
        annotation("无法判断", "消极", status="reviewed"),
    ]
    report = classification_report(records, "emotion")
    assert report["evaluated_count"] == 1
    assert report["excluded_count"] == 2
    assert report["accuracy"] == 1
    assert report["status"] == "partial"
    assert report["accuracy_wilson_95"] is not None


def test_entity_strict_match_abstain_and_source_boundary():
    records = [annotation(), annotation()]
    records[0]["model_outputs"]["entity"]["answer"] = "不存在公司"
    records[1]["human_labels"]["entity"] = {"text": None, "entity_type": "none"}
    records[1]["model_outputs"]["entity"]["answer"] = "我不确定"
    report = entity_report(records)
    assert report["strict_match_accuracy"] == 0.5
    assert report["prediction_in_source_rate"] == 0
    assert report["abstain_count"] == 1


def test_wilson_interval_handles_empty_and_small_samples():
    assert wilson_interval(0, 0) is None
    interval = wilson_interval(1, 2)
    assert 0 <= interval[0] <= 0.5 <= interval[1] <= 1


def test_evaluation_slices_keep_source_and_length_specific_metrics():
    first = annotation("积极", "积极")
    first["feed_id"] = "stats_zxfb"
    second = annotation("消极", "积极")
    second["feed_id"] = "chinanews_finance"
    second["text"] = "较长的文本" * 100
    report = build_evaluation_report([first, second])
    assert report["by_feed"]["stats_zxfb"]["emotion"]["accuracy"] == 1
    assert report["by_feed"]["chinanews_finance"]["emotion"]["accuracy"] == 0
    assert report["by_content_length"]["short_lt_200"]["emotion"]["evaluated_count"] == 1
    assert report["by_content_length"]["long_gte_800"]["emotion"]["evaluated_count"] == 0
    assert report["by_content_length"]["medium_200_799"]["emotion"]["evaluated_count"] == 1
