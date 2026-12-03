from app.finsight.evaluation import ratio, wilson_interval
from app.finsight.models import EventCandidate, EventEvaluationReport


MIN_REVIEWED_CANDIDATES = 30


def build_event_evaluation(candidates: list[EventCandidate]) -> EventEvaluationReport:
    total = len(candidates)
    confirmed = sum(candidate.status == "confirmed" for candidate in candidates)
    rejected = sum(candidate.status == "rejected" for candidate in candidates)
    reviewed = confirmed + rejected
    acceptance = ratio(confirmed, reviewed)
    sufficient = reviewed >= MIN_REVIEWED_CANDIDATES
    if reviewed == 0:
        status = "unlabeled"
    elif not sufficient:
        status = "insufficient"
    elif reviewed < total:
        status = "partial"
    else:
        status = "available"
    limitations = [
        "候选接受率只描述已人工评审的新闻对，不等于事件聚类 Precision 或事实准确率。",
        "事件聚类 Precision/Recall 需要覆盖错误合并、过度拆分及未进入候选的真实事件对，当前不计算。",
        "历史候选和检测截断会影响覆盖范围，不能将当前候选库当作完整事件真值集。",
    ]
    if not sufficient:
        limitations.append(f"有效评审少于 {MIN_REVIEWED_CANDIDATES} 条，候选 Precision 和 Wilson 区间不计算。")
    else:
        limitations.append("候选 Precision 只覆盖已评审候选，样本选择和未评审候选仍可能造成偏差。")
    return EventEvaluationReport(
        status=status,
        candidate_total=total,
        reviewed_candidate_count=reviewed,
        confirmed_candidate_count=confirmed,
        rejected_candidate_count=rejected,
        pending_candidate_count=total - reviewed,
        review_coverage=ratio(reviewed, total),
        observed_acceptance_rate=acceptance,
        candidate_precision=acceptance if sufficient else None,
        candidate_precision_wilson_95=wilson_interval(confirmed, reviewed) if sufficient else None,
        event_cluster_precision=None,
        event_cluster_recall=None,
        minimum_reviewed_candidates=MIN_REVIEWED_CANDIDATES,
        limitations=limitations,
    )
