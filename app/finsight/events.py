import hashlib
import json
from itertools import combinations
from uuid import uuid4

import numpy as np

from app.finsight.event_evaluation import build_event_evaluation
from app.finsight.event_store import EventError
from app.finsight.models import CandidateRun, EventCandidate, EventEvaluationReport
from app.finsight.retrieval import BgeNewsRetrieval
from app.schemas import utc_now
from app.services.deduplication import numeric_signature, title_similarity


MATCH_VERSION = "event-candidate-v1"
REVISION_MARKERS = {"修订", "更正", "补充", "进展", "更新", "后续"}
TOPIC_TERMS = {
    "人工智能", "制造", "货币政策", "回购增持", "工业", "价格", "投资", "消费", "就业",
    "房地产", "能源", "电池", "新能源汽车", "政策", "银行", " CPI", "GDP", "资本市场",
}


class FinSightEventService:
    def __init__(self, repository, index_root, max_candidates=200, time_window_days=14):
        self.repository = repository
        self.index_root = index_root
        self.max_candidates = max_candidates
        self.time_window_days = time_window_days

    @property
    def news(self):
        return self.repository.news

    def _index(self, records):
        pointer = self.index_root / "current.json"
        if not pointer.is_file():
            raise EventError("index_missing", "候选检测需要当前新闻向量索引")
        current = json.loads(pointer.read_text(encoding="utf-8"))
        manifest = current["version"]
        expected = BgeNewsRetrieval.manifest(records)
        if manifest != expected:
            raise EventError("index_stale", "新闻清单已变化，请重新构建索引")
        directory = self.index_root / manifest
        documents = [
            json.loads(line)
            for line in (directory / "documents.jsonl").read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        with np.load(directory / "vectors.npz", allow_pickle=False) as vectors:
            matrix = vectors["matrix"]
            news_ids = vectors["news_ids"].tolist()
        if [document["news_id"] for document in documents] != news_ids or matrix.shape[0] != len(documents):
            raise EventError("index_invalid", "新闻索引 ID 或数量不一致")
        return manifest, documents, matrix

    @staticmethod
    def _shared_terms(left, right):
        left_text = f"{left.title}\n{left.content}".casefold()
        right_text = f"{right.title}\n{right.content}".casefold()
        return sorted({
            term.strip() for term in TOPIC_TERMS
            if term.strip().casefold() in left_text and term.strip().casefold() in right_text
        })

    @staticmethod
    def _entity_signal(left_id, right_id, entities):
        left = entities.get(left_id)
        right = entities.get(right_id)
        if not left or not right or left.answer in {None, "", "我不确定"} or right.answer in {None, "", "我不确定"}:
            return "entity_missing"
        left_answer = "".join(left.answer.casefold().split())
        right_answer = "".join(right.answer.casefold().split())
        return "same_model_entity" if left_answer == right_answer else "different_model_entities"

    def detect(self, records) -> CandidateRun:
        manifest, documents, matrix = self._index(records)
        run = CandidateRun(
            run_id=uuid4().hex,
            started_at=utc_now(),
            status="running",
            manifest_hash=manifest,
            match_version=MATCH_VERSION,
            limitations=[
                "向量、标题和词法只形成候选，不自动创建或合并事件。",
                "FinCUGE 主体输出只作弱提示，不作为标准实体或事实证明。",
                "候选尚未经过人工标注，不输出聚类 Precision/Recall 或校准置信度。",
            ],
        )
        self.repository.start_run(run)
        try:
            news_by_id = {record.news_id: record for record in records}
            entities = {result.news_id: result for result in self.news.current_analysis("entity")}
            candidates = []
            considered = duplicates = time_excluded = document_differences = 0
            for left_index, right_index in combinations(range(len(documents)), 2):
                left = news_by_id[documents[left_index]["news_id"]]
                right = news_by_id[documents[right_index]["news_id"]]
                considered += 1
                if (
                    left.content_hash == right.content_hash
                    or left.duplicate_of
                    or right.duplicate_of
                ):
                    duplicates += 1
                    continue
                if left.published_at is None or right.published_at is None:
                    time_excluded += 1
                    continue
                days = abs((left.published_at - right.published_at).total_seconds()) / 86400
                if days > self.time_window_days:
                    time_excluded += 1
                    continue
                semantic = float(matrix[left_index] @ matrix[right_index])
                similarity = title_similarity(left.title, right.title)
                shared_terms = self._shared_terms(left, right)
                if semantic < 0.68 and not (similarity >= 0.82 and shared_terms and semantic >= 0.55):
                    continue
                left_doc = left.source_item_id
                right_doc = right.source_item_id
                if left_doc and right_doc and left_doc != right_doc:
                    document_differences += 1
                entity_signal = self._entity_signal(left.news_id, right.news_id, entities)
                reasons = []
                if left_doc and right_doc and left_doc != right_doc:
                    reasons.append("different_source_document_id")
                left_markers = {marker for marker in REVISION_MARKERS if marker in left.title}
                right_markers = {marker for marker in REVISION_MARKERS if marker in right.title}
                if left_markers != right_markers:
                    reasons.append("different_revision_markers")
                left_numbers = numeric_signature(left.content)
                right_numbers = numeric_signature(right.content)
                if left_numbers and right_numbers and left_numbers != right_numbers:
                    reasons.append("numeric_or_unit_difference")
                if entity_signal != "same_model_entity":
                    reasons.append(entity_signal)
                left_id, right_id = sorted((left.news_id, right.news_id))
                if left_id != left.news_id:
                    left, right = right, left
                candidate_id = "candidate:" + hashlib.sha256(
                    f"{left_id}|{right_id}|{MATCH_VERSION}".encode("utf-8")
                ).hexdigest()[:24]
                evidence = [
                    f"BGE cosine={semantic:.6f}",
                    f"title_similarity={similarity:.6f}",
                    f"time_distance_days={days:.3f}",
                    f"shared_terms={','.join(shared_terms) or 'none'}",
                    f"entity_signal={entity_signal}",
                ]
                if left_doc and right_doc:
                    evidence.append(f"source_document_ids={left_doc}/{right_doc}")
                candidates.append(EventCandidate(
                    candidate_id=candidate_id,
                    left_news_id=left_id,
                    right_news_id=right_id,
                    left_title=left.title,
                    right_title=right.title,
                    left_url=left.original_url,
                    right_url=right.original_url,
                    left_feed_id=left.feed_id,
                    right_feed_id=right.feed_id,
                    left_published_at=left.published_at,
                    right_published_at=right.published_at,
                    status="needs_review" if reasons else "candidate",
                    semantic_score=semantic,
                    title_similarity=similarity,
                    time_distance_days=days,
                    shared_terms=shared_terms,
                    entity_signal=entity_signal,
                    conflict_reasons=reasons,
                    evidence=evidence,
                    match_version=MATCH_VERSION,
                    detected_at=utc_now(),
                ))
            candidates.sort(key=lambda candidate: (-candidate.semantic_score, candidate.candidate_id))
            selected = candidates[:self.max_candidates]
            new = existing = 0
            for candidate in selected:
                if self.repository.save_candidate(candidate):
                    new += 1
                else:
                    existing += 1
            limitations = [*run.limitations]
            if len(candidates) > len(selected):
                limitations.append(f"候选按语义分排序后仅保留前 {len(selected)} 条，未写入其余候选。")
            return self.repository.finish_run(run.model_copy(update={
                "finished_at": utc_now(),
                "status": "partial" if len(candidates) > len(selected) else "available",
                "considered_pair_count": considered,
                "new_candidate_count": new,
                "existing_candidate_count": existing,
                "needs_review_count": sum(candidate.status == "needs_review" for candidate in selected),
                "document_difference_count": document_differences,
                "duplicate_pair_count": duplicates,
                "time_excluded_pair_count": time_excluded,
                "truncated_candidate_count": len(candidates) - len(selected),
                "limitations": limitations,
            }))
        except Exception as exc:
            if isinstance(exc, EventError):
                raise
            return self.repository.finish_run(run.model_copy(update={
                "finished_at": utc_now(),
                "status": "error",
                "errors": [f"{type(exc).__name__}: {exc}"],
            }))

    def review(self, *args, **kwargs):
        event_id = self.repository.review(*args, **kwargs)
        return self.repository.get_event(event_id) if event_id else None

    def evaluation(self) -> EventEvaluationReport:
        return build_event_evaluation(self.repository.list_candidates(limit=100000))
