from datetime import datetime
from typing import Any, Literal

from pydantic import AnyHttpUrl, BaseModel, ConfigDict, Field, field_validator, model_validator

from app.schemas import AtomicClaim, EvidenceItem


class SourceConfig(BaseModel):
    source_id: str = Field(pattern=r"^[a-z][a-z0-9_]{2,40}$")
    feed_id: str = Field(pattern=r"^[a-z][a-z0-9_]{2,40}$")
    name: str
    publisher: str
    source_type: str
    feed_url: AnyHttpUrl
    allowed_item_hosts: frozenset[str]
    access_basis: Literal["official_public"] = "official_public"
    content_rights: Literal["excerpt_only"] = "excerpt_only"
    default_timezone: str = "Asia/Shanghai"
    excerpt_chars: int = Field(default=4000, ge=200, le=10000)
    max_items: int = Field(default=100, ge=1, le=200)
    enabled: bool = True
    provenance_notes: str


class NewsItem(BaseModel):
    news_id: str = Field(pattern=r"^news:[0-9a-f]{24}$")
    source_id: str
    feed_id: str
    source_name: str
    publisher: str
    source_type: str
    title: str = Field(min_length=1, max_length=500)
    content: str = ""
    content_scope: Literal["excerpt", "metadata_only"]
    content_rights: Literal["excerpt_only"] = "excerpt_only"
    original_url: AnyHttpUrl
    canonical_url: str
    source_item_id: str | None = None
    author: str | None = None
    published_at: datetime | None = None
    published_at_precision: Literal["date", "datetime", "missing"]
    collected_at: datetime
    content_hash: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    duplicate_of: str | None = None
    processing_status: Literal["collected", "partial"]
    parser_version: str
    document_type: str = "news_report"
    document_id: str | None = Field(default=None, max_length=100)
    document_url: AnyHttpUrl | None = None
    reporting_period: str | None = Field(default=None, max_length=40)
    limitations: list[str] = Field(default_factory=list)

    @field_validator("published_at", "collected_at")
    @classmethod
    def timezone_required(cls, value: datetime | None):
        if value is not None and value.utcoffset() is None:
            raise ValueError("时间字段必须包含时区")
        return value


class CollectionRun(BaseModel):
    run_id: str
    source_id: str
    feed_id: str
    started_at: datetime
    finished_at: datetime | None = None
    status: Literal["running", "available", "partial", "error"]
    http_status: int | None = None
    content_bytes: int = 0
    fetched_count: int = 0
    accepted_count: int = 0
    inserted_count: int = 0
    updated_count: int = 0
    unchanged_count: int = 0
    skipped_count: int = 0
    error_count: int = 0
    errors: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)


class SchedulerRunResult(BaseModel):
    run_id: str
    trigger: Literal["manual", "scheduled"]
    started_at: datetime
    finished_at: datetime | None = None
    status: Literal["running", "available", "partial", "error"]
    feed_count: int = 0
    collection_count: int = 0
    inserted_count: int = 0
    updated_count: int = 0
    unchanged_count: int = 0
    error_count: int = 0
    duration_ms: int = Field(default=0, ge=0)
    collections: list[CollectionRun] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)


class SchedulerToggleRequest(BaseModel):
    enabled: bool


class SchedulerStatus(BaseModel):
    enabled: bool
    storage_backend: Literal["sqlite", "postgres"]
    running: bool
    run_in_progress: bool
    interval_minutes: int = Field(ge=5, le=1440)
    timezone: str
    feed_ids: list[str]
    next_run_at: datetime | None = None
    last_run_id: str | None = None
    last_trigger: Literal["manual", "scheduled"] | None = None
    last_started_at: datetime | None = None
    last_finished_at: datetime | None = None
    last_status: Literal["running", "available", "partial", "error"] | None = None
    last_error: str | None = None
    run_count: int = Field(ge=0)
    duration_ms: int | None = Field(default=None, ge=0)
    limitations: list[str]


class NewsListResponse(BaseModel):
    status: Literal["available", "missing"]
    items: list[NewsItem]
    total: int
    limit: int
    offset: int
    limitations: list[str]


class FinSightStats(BaseModel):
    news_total: int
    with_content_count: int
    with_published_at_count: int
    duplicate_count: int
    by_source: dict[str, int]
    latest_published_at: datetime | None
    latest_collected_at: datetime | None
    limitations: list[str]


class AnalysisResult(BaseModel):
    analysis_id: str
    news_id: str = Field(pattern=r"^news:[0-9a-f]{24}$")
    task: Literal["emotion", "newscat", "entity"]
    status: Literal["completed", "error"]
    answer: str | None = None
    confidence: float | None = Field(default=None, ge=0, le=1)
    decision: Literal["auto", "hint", "abstain"] | None = None
    decision_reason: str | None = None
    schema_valid: bool | None = None
    request_id: str
    adapter_version: str | None = None
    prompt_version: str | None = None
    flags: list[str] = Field(default_factory=list)
    probs: dict[str, Any] | None = None
    wall_ms: int | None = None
    raw_response: dict[str, Any]
    input_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    input_scope: Literal["content", "title"] = "content"
    event_type: str = "无"
    retrieved_at: datetime


class AnalysisRun(BaseModel):
    run_id: str
    feed_id: str | None = None
    started_at: datetime
    finished_at: datetime | None = None
    status: Literal["running", "available", "partial", "error"]
    requested_count: int = 0
    processed_count: int = 0
    completed_news_count: int = 0
    partial_news_count: int = 0
    pending_news_count: int = 0
    task_success_count: int = 0
    task_error_count: int = 0
    skipped_existing_count: int = 0
    errors: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)


class AnalysisBatchRequest(BaseModel):
    feed_id: str | None = None
    limit: int = Field(default=10, ge=1, le=20)
    news_id: str | None = Field(default=None, pattern=r"^news:[0-9a-f]{24}$")


class StockNewsCollectionRequest(BaseModel):
    stock_code: str = Field(pattern=r"^\d{6}$")
    limit: int = Field(default=100, ge=1, le=100)


class AkShareCollectionRequest(BaseModel):
    limit: int = Field(default=100, ge=1, le=200)


class DisclosureCollectionRequest(BaseModel):
    stock_code: str = Field(pattern=r"^\d{6}$")
    limit: int = Field(default=10, ge=1, le=20)
    start_date: str | None = Field(default=None, pattern=r"^20\d{6}$")
    end_date: str | None = Field(default=None, pattern=r"^20\d{6}$")


class CompanyWatchRequest(BaseModel):
    display_name: str = Field(min_length=1, max_length=100)
    enabled: bool = True

    @field_validator("display_name")
    @classmethod
    def display_name_not_blank(cls, value):
        value = value.strip()
        if not value:
            raise ValueError("企业名称不能为空")
        return value


class CompanyWatchItem(BaseModel):
    company_id: str = Field(pattern=r"^cn_share:\d{6}$")
    stock_code: str = Field(pattern=r"^\d{6}$")
    display_name: str = Field(min_length=1, max_length=100)
    name_source: Literal["stock_code", "user_provided"] = "user_provided"
    enabled: bool = True
    created_at: datetime
    updated_at: datetime
    news_count: int = Field(default=0, ge=0)


class CompanyNewsItem(BaseModel):
    company_id: str = Field(pattern=r"^cn_share:\d{6}$")
    news_id: str = Field(pattern=r"^news:[0-9a-f]{24}$")
    query_stock_code: str = Field(pattern=r"^\d{6}$")
    matched_alias: str | None = None
    match_type: Literal["company_name", "stock_code", "upstream_only"]
    first_collected_at: datetime
    last_collected_at: datetime
    news: NewsItem


class CompanyNewsResponse(BaseModel):
    status: Literal["available", "missing"]
    company: CompanyWatchItem
    items: list[CompanyNewsItem]
    total: int
    limit: int
    offset: int
    limitations: list[str]


class CompanyCollectionRequest(BaseModel):
    stock_code: str | None = Field(default=None, pattern=r"^\d{6}$")
    limit: int = Field(default=100, ge=1, le=100)


class CompanyCollectionBatch(BaseModel):
    batch_id: str
    status: Literal["available", "partial", "error"]
    started_at: datetime
    finished_at: datetime
    company_count: int = Field(ge=0)
    succeeded_count: int = Field(ge=0)
    failed_count: int = Field(ge=0)
    inserted_count: int = Field(ge=0)
    updated_count: int = Field(ge=0)
    unchanged_count: int = Field(ge=0)
    runs: list[CollectionRun]
    errors: list[str]
    limitations: list[str]


class NewsAnalysisResponse(BaseModel):
    news_id: str
    current_input_hash: str | None
    items: list[AnalysisResult]
    history_count: int
    limitations: list[str]


class AnalysisStats(BaseModel):
    news_total: int
    fully_analyzed_news_count: int
    partially_analyzed_news_count: int
    unanalyzed_news_count: int
    fully_analyzed_by_feed: dict[str, int]
    task_success_count: int
    task_error_attempt_count: int
    decision_counts: dict[str, dict[str, int]]
    answer_counts: dict[str, dict[str, int]]
    input_truncated_count: int
    evaluation_status: Literal["unlabeled", "partial", "available"] = "unlabeled"
    macro_f1: float | None = None
    limitations: list[str]


class EmotionHumanLabel(BaseModel):
    label: Literal["积极", "消极", "中性"] | None = None
    notes: str | None = Field(default=None, max_length=2000)


class CategoryHumanLabel(BaseModel):
    label: Literal["公司", "新冠", "经济", "行业", "大盘", "政策", "其它"] | None = None
    product_category: str | None = Field(default=None, max_length=100)
    notes: str | None = Field(default=None, max_length=2000)


class EntityHumanLabel(BaseModel):
    text: str | None = Field(default=None, max_length=300)
    entity_type: Literal["organization", "person", "location", "concept", "other", "none"] | None = None
    notes: str | None = Field(default=None, max_length=2000)

    @field_validator("text")
    @classmethod
    def normalize_text(cls, value):
        return value.strip() or None if value is not None else None

    @model_validator(mode="after")
    def text_and_type_are_consistent(self):
        if self.entity_type == "none" and self.text is not None:
            raise ValueError("entity_type=none 时实体文本必须为空")
        if self.text is not None and self.entity_type in {None, "none"}:
            raise ValueError("填写实体文本时必须提供非 none 的 entity_type")
        if self.text is None and self.entity_type not in {None, "none"}:
            raise ValueError("没有实体文本时不能填写实体类型")
        return self


class HumanLabels(BaseModel):
    emotion: EmotionHumanLabel = Field(default_factory=EmotionHumanLabel)
    newscat: CategoryHumanLabel = Field(default_factory=CategoryHumanLabel)
    entity: EntityHumanLabel = Field(default_factory=EntityHumanLabel)


class EvaluationReviewMetadata(BaseModel):
    status: Literal["unlabeled", "needs_review", "reviewed", "adjudicated", "stale"]
    reviewer: str | None = None
    reviewed_at: datetime | None = None
    guidelines_version: str
    notes: str | None = None


class EvaluationReviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    news_id: str = Field(pattern=r"^news:[0-9a-f]{24}$")
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    status: Literal["needs_review", "reviewed", "adjudicated"] = "reviewed"
    reviewer: str = Field(min_length=1, max_length=100)
    review_notes: str | None = Field(default=None, max_length=3000)
    guidelines_version: Literal["finsight-eval-v1"] = "finsight-eval-v1"
    human_labels: HumanLabels = Field(default_factory=HumanLabels)

    @field_validator("reviewer")
    @classmethod
    def reviewer_must_be_human_identifier(cls, value):
        normalized = value.strip()
        if normalized.casefold() in {"model", "fincuge", "agent", "ai", "auto", "automated", "模型", "自动"}:
            raise ValueError("评审人必须是实际人工标识，不能使用模型或 Agent 名称")
        return normalized

    @model_validator(mode="after")
    def review_has_required_evidence(self):
        if self.status == "needs_review":
            if not self.review_notes or len(self.review_notes.strip()) < 5:
                raise ValueError("无法判断的样本必须填写至少 5 个字符的复核说明")
            return self
        labels = self.human_labels
        if not (
            labels.emotion.label or labels.newscat.label or labels.entity.text
            or labels.entity.entity_type == "none"
        ):
            raise ValueError("已复核记录至少需要一个人工标签或明确的无实体判断")
        return self


class EvaluationRecord(BaseModel):
    news_id: str
    source_id: str
    feed_id: str
    title: str
    text: str
    content_scope: str
    content_hash: str | None
    published_at: datetime | None
    original_url: AnyHttpUrl
    model_outputs: dict[str, dict[str, Any]]
    human_labels: HumanLabels
    review: EvaluationReviewMetadata
    history_count: int = Field(default=0, ge=0)


class EvaluationQueueResponse(BaseModel):
    status: Literal["available", "missing"]
    items: list[EvaluationRecord]
    total: int
    limit: int
    offset: int
    reviewed_count: int
    needs_review_count: int
    stale_review_count: int
    incomplete_count: int
    limitations: list[str]


class EvaluationReviewResponse(BaseModel):
    status: Literal["needs_review", "reviewed", "adjudicated"]
    record: EvaluationRecord
    history_count: int
    limitations: list[str]


class EvaluationHistoryResponse(BaseModel):
    items: list[EvaluationRecord]
    total: int
    limitations: list[str]


class SimulatedReviewRunRequest(BaseModel):
    news_id: str | None = Field(default=None, pattern=r"^news:[0-9a-f]{24}$")
    limit: int = Field(default=20, ge=1, le=100)
    strategy: Literal["latest", "stratified"] = "stratified"


class SimulatedReviewRecord(BaseModel):
    review_id: str
    news_id: str
    content_hash: str
    labels: HumanLabels
    generator: Literal["simulated_rules_v1"] = "simulated_rules_v1"
    prompt_version: str
    generated_at: datetime
    raw_output: dict[str, Any]
    limitations: list[str]


class SimulatedDisagreement(BaseModel):
    news_id: str
    task: Literal["emotion", "newscat", "entity"]
    model_answer: str | None
    simulated_answer: str | None


class SimulatedEvaluationReport(BaseModel):
    record_count: int = Field(ge=0)
    disagreement_count: int = Field(ge=0)
    disagreements: list[SimulatedDisagreement]
    generator: str
    selection_strategy: Literal["latest", "stratified"] = "stratified"
    human_metrics_affected: bool = False
    limitations: list[str]


class EvaluationReport(BaseModel):
    record_count: int
    emotion: dict[str, Any]
    newscat: dict[str, Any]
    entity: dict[str, Any]
    by_feed: dict[str, Any]
    by_content_length: dict[str, Any]
    review_coverage: dict[str, Any]
    evaluation_status: Literal["unlabeled", "partial", "available"]
    limitations: list[str]


class EvaluationSampleRequest(BaseModel):
    target_count: int = Field(default=30, ge=3, le=100)
    seed: str = Field(default="finsight-minimum-truth-v1", min_length=1, max_length=100)


class EvaluationSampleResponse(BaseModel):
    sample_id: str = Field(pattern=r"^eval:[0-9a-f]{24}$")
    created_at: datetime
    selection_version: Literal["stratified_blind_v1"] = "stratified_blind_v1"
    status: Literal["available", "partial", "completed"]
    target_count: int = Field(ge=3, le=100)
    reviewed_count: int = Field(ge=0)
    items: list[EvaluationRecord]
    limitations: list[str]


class RetrievalStatus(BaseModel):
    status: Literal["available", "stale", "missing", "error"]
    n_documents: int = 0
    manifest_hash: str | None = None
    model_name: str | None = None
    dimensions: int | None = None
    device: Literal["cpu"] = "cpu"
    current: bool = False
    snapshot_created_at: datetime | None = None
    snapshot_complete: bool = False
    limitations: list[str]


class RetrievalHit(BaseModel):
    news_id: str = Field(pattern=r"^news:[0-9a-f]{24}$")
    title: str
    original_url: AnyHttpUrl
    source_id: str
    feed_id: str
    published_at: datetime | None
    score: float
    semantic_score: float
    lexical_score: float
    recall_sources: str
    excerpt: str
    content_scope: str
    model_name: str
    snapshot_record: NewsItem | None = Field(default=None, exclude=True)


class RetrievalResponse(BaseModel):
    status: Literal["available", "missing"]
    query: str
    hits: list[RetrievalHit]
    manifest_hash: str
    model_name: str
    retrieval_method: Literal["hybrid_rrf"]
    lexical_hit_count: int = 0
    vector_candidate_count: int = 0
    snapshot_current: bool = True
    snapshot_created_at: datetime | None = None
    limitations: list[str]


class EventCandidate(BaseModel):
    candidate_id: str = Field(pattern=r"^candidate:[0-9a-f]{24}$")
    left_news_id: str
    right_news_id: str
    left_title: str
    right_title: str
    left_url: AnyHttpUrl
    right_url: AnyHttpUrl
    left_feed_id: str
    right_feed_id: str
    left_published_at: datetime | None
    right_published_at: datetime | None
    status: Literal["candidate", "needs_review", "confirmed", "rejected"]
    semantic_score: float
    title_similarity: float
    time_distance_days: float
    shared_terms: list[str]
    entity_signal: str
    conflict_reasons: list[str]
    evidence: list[str]
    match_version: str
    event_id: str | None = None
    detected_at: datetime
    reviewed_at: datetime | None = None
    reviewer: str | None = None
    verification_notes: str | None = None


class CandidateRun(BaseModel):
    run_id: str
    started_at: datetime
    finished_at: datetime | None = None
    status: Literal["running", "available", "partial", "error"]
    manifest_hash: str
    match_version: str
    considered_pair_count: int = 0
    new_candidate_count: int = 0
    existing_candidate_count: int = 0
    needs_review_count: int = 0
    document_difference_count: int = 0
    duplicate_pair_count: int = 0
    time_excluded_pair_count: int = 0
    truncated_candidate_count: int = 0
    errors: list[str] = Field(default_factory=list)
    limitations: list[str]


class EventReviewRequest(BaseModel):
    candidate_id: str = Field(pattern=r"^candidate:[0-9a-f]{24}$")
    action: Literal["confirm", "reject"]
    event_title: str | None = Field(default=None, max_length=200)
    event_type: str = Field(default="unknown", max_length=100)
    reviewer: str = Field(min_length=1, max_length=100)
    verification_notes: str = Field(min_length=10, max_length=3000)

    @field_validator("reviewer")
    @classmethod
    def reviewer_must_be_human_identifier(cls, value):
        normalized = value.strip()
        if normalized.casefold() in {"model", "fincuge", "agent", "ai", "auto", "automated", "模型", "自动"}:
            raise ValueError("评审人必须是实际人工标识，不能使用模型或 Agent 名称")
        return normalized


class EventTimelineItem(BaseModel):
    news_id: str
    title: str
    original_url: AnyHttpUrl
    feed_id: str
    source_id: str
    published_at: datetime | None
    verification_notes: str | None = None


class EventRecord(BaseModel):
    event_id: str = Field(pattern=r"^event:[0-9a-f]{24}$")
    event_title: str
    event_type: str
    summary: str | None = None
    status: Literal["confirmed"] = "confirmed"
    first_seen_at: datetime | None
    last_seen_at: datetime | None
    created_at: datetime
    updated_at: datetime
    reviewer: str
    verification_notes: str


class EventDetail(BaseModel):
    event: EventRecord
    members: list[EventTimelineItem]
    revision_count: int
    limitations: list[str]


class EventReviewResponse(BaseModel):
    status: Literal["confirmed", "rejected"]
    candidate_id: str
    event_id: str | None = None
    detail: EventDetail | None = None
    limitations: list[str]


class EventEvaluationReport(BaseModel):
    status: Literal["unlabeled", "insufficient", "partial", "available"]
    candidate_total: int = Field(ge=0)
    reviewed_candidate_count: int = Field(ge=0)
    confirmed_candidate_count: int = Field(ge=0)
    rejected_candidate_count: int = Field(ge=0)
    pending_candidate_count: int = Field(ge=0)
    review_coverage: float | None = Field(default=None, ge=0, le=1)
    observed_acceptance_rate: float | None = Field(default=None, ge=0, le=1)
    candidate_precision: float | None = Field(default=None, ge=0, le=1)
    candidate_precision_wilson_95: list[float] | None = None
    event_cluster_precision: float | None = Field(default=None, ge=0, le=1)
    event_cluster_recall: float | None = Field(default=None, ge=0, le=1)
    minimum_reviewed_candidates: int = Field(gt=0)
    limitations: list[str]


class NumericAssertion(BaseModel):
    subject: str
    metric: str
    value: str
    unit: str
    period: str | None
    evidence_id: str
    quote_start: int = Field(ge=0)
    quote_end: int = Field(gt=0)
    published_at: datetime | None = None
    revision_hint: bool = False


class EvidenceComparison(BaseModel):
    comparison_id: str = Field(pattern=r"^comparison:[0-9a-f]{24}$")
    kind: Literal[
        "same", "rounded_match", "period_mismatch", "subject_mismatch",
        "unit_mismatch", "revision", "numeric_conflict", "incomparable",
    ]
    left: NumericAssertion
    right: NumericAssertion
    left_normalized: str | None = None
    right_normalized: str | None = None
    limitations: list[str] = Field(default_factory=list)


class AgentToolTrace(BaseModel):
    tool: str
    arguments: dict[str, Any]
    status: Literal["available", "missing", "error"]
    latency_ms: int
    result_ids: list[str] = Field(default_factory=list)
    error: str | None = None


class AgentEvidence(BaseModel):
    evidence_id: str
    kind: Literal["news_article", "event_archive"]
    title: str
    source: str
    source_locator: str
    url: AnyHttpUrl | None = None
    published_at: datetime | None = None
    text: str
    limitations: list[str] = Field(default_factory=list)


class AgentClaim(BaseModel):
    claim_id: str = Field(pattern=r"^claim:[0-9a-f]{24}$")
    claim_type: Literal["fact", "source_statement", "unknown"]
    text: str
    evidence_ids: list[str] = Field(default_factory=list)
    support_status: Literal["supported", "unknown"] = "unknown"
    quote: str | None = None
    rule_id: str | None = None


class AgentCoverage(BaseModel):
    start_at: datetime | None = None
    end_at: datetime | None = None
    scope: str
    index_manifest_hash: str | None = None
    index_current: bool | None = None
    index_created_at: datetime | None = None
    lexical_hit_count: int | None = None
    max_semantic_score: float | None = None
    result_count: int = 0


class AgentConversationContext(BaseModel):
    research_run_id: str | None = Field(default=None, pattern=r"^research_run:[0-9a-f]{32}$")
    active_company_name: str | None = None
    active_stock_code: str | None = Field(default=None, pattern=r"^\d{6}$")
    active_event_id: str | None = None
    time_scope: str = "当前索引全部时间范围"
    start_at: datetime | None = None
    end_at: datetime | None = None
    focused_evidence_ids: list[str] = Field(default_factory=list)
    last_resolved_question: str | None = None


class AgentQueryRewrite(BaseModel):
    status: Literal["not_needed", "applied", "fallback", "needs_clarification"]
    method: Literal["none", "rules", "qwen3_base", "rules_fallback"]
    query: str
    reason: str | None = None
    model: str | None = None
    inherit_time: bool = False


class AgentAskRequest(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    top_k: int = Field(default=5, ge=1, le=10)
    conversation_id: str | None = Field(default=None, pattern=r"^conv:[0-9a-f]{32}$")
    research_run_id: str | None = Field(default=None, pattern=r"^research_run:[0-9a-f]{32}$")


class AgentResponse(BaseModel):
    session_id: str
    question: str
    status: Literal["available", "partial", "missing", "needs_input", "error"]
    direct_answer: str
    claims: list[AgentClaim]
    evidence: list[AgentEvidence]
    unknowns: list[str]
    tool_trace: list[AgentToolTrace]
    coverage: AgentCoverage
    limitations: list[str]
    errors: list[str]
    created_at: datetime
    conversation_id: str | None = Field(default=None, pattern=r"^conv:[0-9a-f]{32}$")
    research_run_id: str | None = Field(default=None, pattern=r"^research_run:[0-9a-f]{32}$")
    parent_session_id: str | None = None
    resolved_question: str | None = None
    query_rewrite: AgentQueryRewrite | None = None
    conversation_context: AgentConversationContext | None = None


class ResearchBoardRequest(BaseModel):
    stock_code: str = Field(pattern=r"^\d{6}$")
    question: str = Field(min_length=1, max_length=2000)
    published_after: datetime | None = None
    published_before: datetime | None = None
    limit: int = Field(default=100, ge=1, le=100)
    comparison_limit: int = Field(default=0, ge=0, le=30)
    include_low_relevance: bool = False

    @model_validator(mode="after")
    def time_range_is_ordered(self):
        if (
            self.published_after and self.published_before
            and self.published_after > self.published_before
        ):
            raise ValueError("开始时间不能晚于截止时间")
        return self


class ResearchBoardSummary(BaseModel):
    board_id: str = Field(pattern=r"^board:[0-9a-f]{32}$")
    company_id: str
    stock_code: str
    company_name: str
    question: str
    status: Literal["available", "partial", "missing"]
    created_at: datetime
    published_after: datetime | None = None
    published_before: datetime | None = None
    material_count: int = Field(ge=0)
    input_manifest_hash: str


class ResearchSnapshotCompareRequest(BaseModel):
    before_board_id: str = Field(pattern=r"^board:[0-9a-f]{32}$")
    after_board_id: str = Field(pattern=r"^board:[0-9a-f]{32}$")


class ResearchMaterialRevision(BaseModel):
    evidence_id: str
    before: EvidenceItem
    after: EvidenceItem


class ResearchSnapshotDiffResponse(BaseModel):
    status: Literal["available"] = "available"
    before: ResearchBoardSummary
    after: ResearchBoardSummary
    added_materials: list[EvidenceItem]
    removed_materials: list[EvidenceItem]
    changed_materials: list[ResearchMaterialRevision]
    added_claims: list[AtomicClaim]
    removed_claims: list[AtomicClaim]
    new_unknowns: list[AtomicClaim]
    absent_unknowns: list[AtomicClaim]
    unchanged_material_count: int = Field(ge=0)
    unchanged_claim_count: int = Field(ge=0)
    unchanged_unknown_count: int = Field(ge=0)
    changes_detected: bool
    limitations: list[str]


class ResearchCompareRequest(BaseModel):
    left_news_id: str = Field(pattern=r"^news:[0-9a-f]{24}$")
    right_news_id: str = Field(pattern=r"^news:[0-9a-f]{24}$")


class ResearchCompareResponse(BaseModel):
    status: Literal["available", "partial", "missing"]
    left: NewsItem
    right: NewsItem
    comparisons: list[EvidenceComparison]
    limitations: list[str]


class ResearchBoardResponse(BaseModel):
    board_id: str = Field(pattern=r"^board:[0-9a-f]{32}$")
    status: Literal["available", "partial", "missing"]
    company: CompanyWatchItem
    question: str
    created_at: datetime
    input_manifest_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    claims: list[AtomicClaim]
    perspectives: dict[str, str]
    decisions: dict[str, str | None]
    evidence: list[EvidenceItem]
    comparisons: list[EvidenceComparison]
    unknowns: list[AtomicClaim]
    coverage: dict[str, Any]
    limitations: list[str]
    trace_id: str


class ResearchRunRequest(ResearchBoardRequest):
    stock_code: str = Field(default="", pattern=r"^(?:\d{6})?$")
    company_name: str | None = Field(default=None, max_length=100)
    collect_limit: int = Field(default=100, ge=1, le=100)
    include_low_relevance: bool = True
    playbook: Literal["auto", "company_event_review", "period_comparison", "policy_tracking"] = "auto"
    policy_topic: str | None = Field(default=None, max_length=100)
    period_before: datetime | None = None
    period_after: datetime | None = None

    @field_validator("company_name")
    @classmethod
    def normalize_company_name(cls, value):
        if value is None:
            return None
        return value.strip() or None

    @field_validator("policy_topic")
    @classmethod
    def normalize_policy_topic(cls, value):
        if value is None:
            return None
        return " ".join(value.split()) or None


class ResearchRunStep(BaseModel):
    name: Literal["collection", "analysis", "index", "research"]
    status: Literal["available", "partial", "error"]
    started_at: datetime
    finished_at: datetime
    summary: str
    error: str | None = None


class PolicyResearchResponse(BaseModel):
    topic: str
    status: Literal["available", "partial", "missing"]
    published_after: datetime | None = None
    published_before: datetime | None = None
    evidence: list[EvidenceItem]
    unknowns: list[AtomicClaim]
    coverage: dict[str, Any]
    manifest_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    limitations: list[str]


class ResearchRunResponse(BaseModel):
    run_id: str = Field(pattern=r"^research_run:[0-9a-f]{32}$")
    request: ResearchRunRequest
    status: Literal["queued", "running", "available", "partial", "error", "interrupted"]
    current_stage: Literal["queued", "collection", "analysis", "index", "research", "finished"]
    steps: list[ResearchRunStep] = Field(default_factory=list)
    board_id: str | None = Field(default=None, pattern=r"^board:[0-9a-f]{32}$")
    board: ResearchBoardResponse | None = None
    playbook: Literal["company_event_review", "period_comparison", "policy_tracking"] = "company_event_review"
    planning_method: Literal["explicit", "rules", "qwen3_base"] = "explicit"
    planning_reason: str | None = None
    comparison: ResearchSnapshotDiffResponse | None = None
    comparison_board: ResearchBoardResponse | None = None
    policy_result: PolicyResearchResponse | None = None
    errors: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    created_at: datetime
    started_at: datetime | None = None
    finished_at: datetime | None = None


class ResearchArtifactSummary(BaseModel):
    artifact_id: str = Field(pattern=r"^artifact:[0-9a-f]{24}$")
    run_id: str = Field(pattern=r"^research_run:[0-9a-f]{32}$")
    title: str
    created_at: datetime
    manifest_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    annotation_count: int = Field(default=0, ge=0)


class ResearchAnnotation(BaseModel):
    annotation_id: str = Field(pattern=r"^note:[0-9a-f]{24}$")
    artifact_id: str = Field(pattern=r"^artifact:[0-9a-f]{24}$")
    author: str = Field(min_length=1, max_length=100)
    text: str = Field(min_length=1, max_length=3000)
    created_at: datetime


class ResearchAnnotationRequest(BaseModel):
    author: str = Field(min_length=1, max_length=100)
    text: str = Field(min_length=1, max_length=3000)

    @field_validator("author", "text")
    @classmethod
    def annotation_text_not_blank(cls, value):
        normalized = value.strip()
        if not normalized:
            raise ValueError("批注作者和内容不能为空")
        return normalized


class ResearchArtifactRequest(BaseModel):
    title: str | None = Field(default=None, max_length=200)


class ResearchArtifactResponse(BaseModel):
    artifact: ResearchArtifactSummary
    run: ResearchRunResponse
    annotations: list[ResearchAnnotation]
    limitations: list[str]


class ResearchProjectSummary(BaseModel):
    project_id: str = Field(pattern=r"^research_run:[0-9a-f]{32}$")
    stock_code: str
    company_name: str
    question: str
    status: Literal["queued", "running", "available", "partial", "error", "interrupted"]
    board_id: str | None = None
    material_count: int = Field(default=0, ge=0)
    created_at: datetime
    updated_at: datetime
    artifact_count: int = Field(default=0, ge=0)


class ResearchProjectResponse(BaseModel):
    project: ResearchRunResponse
    boards: list[ResearchBoardSummary]
    artifacts: list[ResearchArtifactSummary]
    conversation_ids: list[str]
    limitations: list[str]


class TopicDefinition(BaseModel):
    topic_id: str = Field(pattern=r"^[a-z][a-z0-9_]{2,50}$")
    canonical_name: str
    aliases: list[str]
    topic_type: str
    match_version: str = "topic-alias-v1"


class TopicAssignment(BaseModel):
    news_id: str
    topic_id: str
    input_hash: str
    match_version: str
    matched_alias: str
    match_field: Literal["title", "content"]
    start_offset: int = Field(ge=0)
    end_offset: int = Field(gt=0)
    evidence_text: str
    method: Literal["literal_alias_v1"] = "literal_alias_v1"


class TopicSummary(BaseModel):
    topic_id: str
    canonical_name: str
    aliases: list[str]
    topic_type: str
    match_version: str
    news_count: int
    event_count: int


class TopicNewsItem(BaseModel):
    news_id: str
    title: str
    original_url: AnyHttpUrl
    published_at: datetime | None
    matched_alias: str
    match_field: Literal["title", "content"]
    start_offset: int
    end_offset: int
    evidence_text: str


class TopicTrendPoint(BaseModel):
    date: str
    news_count: int


class TopicBuildRun(BaseModel):
    run_id: str
    started_at: datetime
    finished_at: datetime | None = None
    status: Literal["running", "available", "partial", "error"]
    match_version: str
    processed_news_count: int = 0
    assignment_count: int = 0
    new_assignment_count: int = 0
    existing_assignment_count: int = 0
    errors: list[str] = Field(default_factory=list)
    limitations: list[str]


class TopicDetail(BaseModel):
    topic: TopicSummary
    news: list[TopicNewsItem]
    related_events: list[EventRecord]
    trend: list[TopicTrendPoint]
    limitations: list[str]


class BriefingItem(BaseModel):
    text: str
    evidence_ids: list[str]
    status: Literal["available", "partial", "missing", "needs_review"]


class BriefingSection(BaseModel):
    section_id: Literal["events", "domain_overview", "policy_updates", "industry_news", "watch_items"]
    title: str
    status: Literal["available", "partial", "missing", "needs_review"]
    items: list[BriefingItem]


class BriefingCoverage(BaseModel):
    news_count: int
    feed_counts: dict[str, int]
    with_content_count: int
    excerpt_count: int
    confirmed_event_count: int
    needs_review_candidate_count: int
    earliest_published_at: datetime | None
    latest_published_at: datetime | None


class Briefing(BaseModel):
    briefing_id: str = Field(pattern=r"^briefing:[0-9a-f]{24}$")
    briefing_date: str
    generated_at: datetime
    status: Literal["available", "partial", "missing"]
    sections: list[BriefingSection]
    evidence: list[AgentEvidence]
    coverage: BriefingCoverage
    limitations: list[str]


class BriefingRequest(BaseModel):
    date: str | None = Field(default=None, pattern=r"^20\d{2}-\d{2}-\d{2}$")
    top_k: int = Field(default=5, ge=1, le=10)
