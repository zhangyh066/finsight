from datetime import datetime, timezone
from enum import Enum
from typing import Any, Generic, Literal, TypeVar

from pydantic import AnyHttpUrl, BaseModel, Field, field_validator, model_validator


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class DataStatus(str, Enum):
    available = "available"
    partial = "partial"
    missing = "missing"
    error = "error"
    needs_input = "needs_input"


class QuestionType(str, Enum):
    financial_trend = "financial_trend"
    company_event = "company_event"
    industry_analysis = "industry_analysis"
    source_comparison = "source_comparison"
    methodology = "methodology"
    comprehensive = "comprehensive"
    unknown = "unknown"


class ClaimType(str, Enum):
    fact = "fact"
    source_statement = "source_statement"
    inference = "inference"
    unknown = "unknown"


class SupportStatus(str, Enum):
    supported = "supported"
    partially_supported = "partially_supported"
    unsupported = "unsupported"
    conflicting = "conflicting"


class SourceType(str, Enum):
    company_official = "company_official"
    exchange_disclosure = "exchange_disclosure"
    regulator = "regulator"
    financial_media = "financial_media"
    industry_source = "industry_source"
    judicial = "judicial"
    user_provided = "user_provided"


class AccessBasis(str, Enum):
    official_public = "official_public"
    user_supplied = "user_supplied"
    authorized_api = "authorized_api"
    authorized_subscription = "authorized_subscription"
    other_documented = "other_documented"


class ContentRights(str, Enum):
    full_text = "full_text"
    excerpt_only = "excerpt_only"
    metadata_only = "metadata_only"
    unknown = "unknown"


class SourceIndependence(str, Enum):
    self_disclosure = "self_disclosure"
    primary = "primary"
    independent_reporting = "independent_reporting"
    reprint = "reprint"
    unknown = "unknown"


class VerificationStatus(str, Enum):
    unverified = "unverified"
    metadata_verified = "metadata_verified"
    original_checked = "original_checked"
    cross_checked = "cross_checked"


class ContentScope(str, Enum):
    full_text = "full_text"
    excerpt = "excerpt"
    metadata_only = "metadata_only"


class CollectionMethod(str, Enum):
    manual_paste = "manual_paste"
    file_import = "file_import"
    official_api = "official_api"
    approved_feed = "approved_feed"


class EventStatus(str, Enum):
    confirmed = "confirmed"
    candidate = "candidate"
    needs_review = "needs_review"
    unassigned = "unassigned"


class SourceGroupAssignment(BaseModel):
    source_group_id: str = Field(min_length=3, max_length=200)
    origin_publisher: str = Field(min_length=1, max_length=200)
    source_independence: SourceIndependence
    syndication_of: str | None = Field(default=None, max_length=200)
    verification_notes: str = Field(min_length=10, max_length=2000)

    @model_validator(mode="after")
    def validate_independence(self):
        if self.source_independence == SourceIndependence.unknown:
            raise ValueError("人工核查时必须提供明确的 source_independence")
        return self


class EventAssignment(BaseModel):
    news_ids: list[str] = Field(min_length=1, max_length=100)
    verification_notes: str = Field(min_length=10, max_length=2000)


class EventCandidate(BaseModel):
    left_news_id: str
    right_news_id: str
    title_similarity: float = Field(ge=0, le=1)
    status: Literal["candidate", "needs_review"]
    reasons: list[str] = Field(default_factory=list)


class EventCluster(BaseModel):
    event_id: str
    company_id: str
    status: EventStatus
    material_ids: list[str]
    first_published_at: datetime | None = None
    last_updated_at: datetime | None = None
    verification_notes: str | None = None


class InvalidMaterial(BaseModel):
    news_id: str
    missing_fields: list[str]


class SourceTypeCoverage(BaseModel):
    source_type: SourceType
    material_count: int = 0
    event_count: int = 0


class SourceGroupCoverage(BaseModel):
    source_group_id: str
    material_count: int


class ConcentrationMetrics(BaseModel):
    status: Literal["insufficient", "diagnostic_only"]
    reason: str
    hhi: float | None = Field(default=None, ge=0, le=1)
    max_source_group_share: float | None = Field(default=None, ge=0, le=1)
    independent_source_group_count: int
    unknown_source_group_material_count: int
    single_source_event_count: int
    multi_source_event_count: int
    unknown_independence_event_count: int


class TimeCoverage(BaseModel):
    earliest_published_at: datetime | None = None
    latest_published_at: datetime | None = None
    publication_day_count: int = 0
    time_span_days: int | None = None


class SentimentCount(BaseModel):
    label: str
    count: int


class SentimentCoverage(BaseModel):
    status: Literal["insufficient", "diagnostic_only"]
    sample_count: int
    distribution: list[SentimentCount]


class EvidenceCoverageMetrics(BaseModel):
    core_metadata_text_completeness_rate: float | None = Field(default=None, ge=0, le=1)
    original_checked_rate: float | None = Field(default=None, ge=0, le=1)
    live_url_access_rate: float | None = Field(default=None, ge=0, le=1)
    live_url_access_status: Literal["not_measured", "measured"] = "not_measured"
    text_or_excerpt_coverage_rate: float | None = Field(default=None, ge=0, le=1)
    full_text_scope_rate: float | None = Field(default=None, ge=0, le=1)
    excerpt_scope_rate: float | None = Field(default=None, ge=0, le=1)
    analysis_rights_coverage: float | None = Field(default=None, ge=0, le=1)
    source_group_coverage: float | None = Field(default=None, ge=0, le=1)
    source_independence_known_coverage: float | None = Field(default=None, ge=0, le=1)
    verification_notes_coverage: float | None = Field(default=None, ge=0, le=1)
    fact_independence_status: Literal["not_assessed"] = "not_assessed"


class SourceCoverage(BaseModel):
    company_id: str
    status: DataStatus
    sample_status: Literal["insufficient", "diagnostic_only"]
    total_material_count: int
    valid_material_count: int
    invalid_material_count: int
    invalid_materials: list[InvalidMaterial]
    distinct_event_count: int
    event_duplicate_rate: float | None = Field(default=None, ge=0, le=1)
    candidate_event_count: int
    needs_review_event_count: int
    unverified_event_link_count: int
    source_types: list[SourceTypeCoverage]
    source_groups: list[SourceGroupCoverage]
    concentration: ConcentrationMetrics
    time_coverage: TimeCoverage
    sentiment: SentimentCoverage
    evidence_coverage: EvidenceCoverageMetrics | None = None
    complete_material_count: int
    evidence_completeness_rate: float | None = Field(default=None, ge=0, le=1)
    limitations: list[str]


class SourceModel(BaseModel):
    source: str
    source_locator: str
    status: DataStatus = DataStatus.available
    retrieved_at: datetime = Field(default_factory=utc_now)


class CompanyResolution(BaseModel):
    matched_by: Literal["EFDW"] = "EFDW"
    match_type: str
    score: float = Field(ge=0, le=1)
    raw_name: str


class CompanyProfile(SourceModel):
    company_id: str = Field(pattern=r"^cn_share:\d{6}$")
    stock_code: str = Field(pattern=r"^\d{6}$")
    company_name: str
    industry_code: str | None = None
    industry_category: str | None = None
    list_date: str | None = None
    resolution: CompanyResolution
    source: str = "EFDW"


class FinancialMetrics(SourceModel):
    company_id: str
    stock_code: str = Field(pattern=r"^\d{6}$")
    year: int = Field(ge=1900, le=2100)
    values: dict[str, float | int | str | None]
    units: dict[str, str]
    source: str = "EFDW"


class CompanyFinancialProfile(BaseModel):
    profile: CompanyProfile
    panel: list[FinancialMetrics]


class NewsInput(BaseModel):
    stock_code: str = Field(pattern=r"^\d{6}$")
    title: str = Field(min_length=1, max_length=300)
    text: str = Field(min_length=1, max_length=50000)
    source: str = Field(min_length=1, max_length=200)
    published_at: datetime
    published_at_precision: Literal["date", "datetime"] = "datetime"
    url: AnyHttpUrl
    event_type: str = Field(default="无", max_length=50)
    source_name: str | None = Field(default=None, max_length=200)
    source_type: SourceType = SourceType.user_provided
    publisher: str | None = Field(default=None, max_length=200)
    original_url: AnyHttpUrl | None = None
    access_basis: AccessBasis = AccessBasis.user_supplied
    content_rights: ContentRights = ContentRights.full_text
    source_independence: SourceIndependence = SourceIndependence.unknown
    verification_status: VerificationStatus = VerificationStatus.unverified
    verification_notes: str | None = Field(default=None, max_length=2000)
    source_group_id: str | None = Field(default=None, max_length=200)
    event_id: str | None = Field(default=None, max_length=200)
    origin_publisher: str | None = Field(default=None, max_length=200)
    syndication_of: str | None = Field(default=None, max_length=200)
    content_scope: ContentScope = ContentScope.full_text
    collection_method: CollectionMethod = CollectionMethod.manual_paste
    document_type: str | None = Field(default=None, max_length=100)
    document_id: str | None = Field(default=None, max_length=200)
    case_number: str | None = Field(default=None, max_length=200)
    reporting_period: str | None = Field(default=None, max_length=50)

    @model_validator(mode="after")
    def validate_provenance_claims(self):
        if self.source_group_id and (
            self.source_independence == SourceIndependence.unknown
            or not self.verification_notes
        ):
            raise ValueError("来源组确认需要明确的独立性和核查说明")
        if self.verification_status in {VerificationStatus.original_checked, VerificationStatus.cross_checked} and not self.verification_notes:
            raise ValueError("原文或交叉核查状态需要 verification_notes")
        return self


class MaterialInput(NewsInput):
    content_rights: ContentRights = ContentRights.unknown


class NewsArticle(SourceModel):
    news_id: str
    company_id: str
    stock_code: str = Field(pattern=r"^\d{6}$")
    company_name: str
    title: str = Field(min_length=1, max_length=300)
    text: str = Field(min_length=1, max_length=50000)
    published_at: datetime
    published_at_precision: Literal["date", "datetime"] = "datetime"
    url: AnyHttpUrl
    event_type: str = Field(default="无", max_length=50)
    source: str = Field(min_length=1, max_length=200)
    source_name: str | None = Field(default=None, max_length=200)
    source_type: SourceType = SourceType.user_provided
    publisher: str | None = Field(default=None, max_length=200)
    collected_at: datetime | None = None
    original_url: AnyHttpUrl | None = None
    access_basis: AccessBasis = AccessBasis.user_supplied
    content_rights: ContentRights = ContentRights.full_text
    source_independence: SourceIndependence = SourceIndependence.unknown
    verification_status: VerificationStatus = VerificationStatus.unverified
    verification_notes: str | None = Field(default=None, max_length=2000)
    source_group_id: str | None = Field(default=None, max_length=200)
    duplicate_of: str | None = Field(default=None, max_length=200)
    event_id: str | None = Field(default=None, max_length=200)
    origin_publisher: str | None = Field(default=None, max_length=200)
    syndication_of: str | None = Field(default=None, max_length=200)
    content_scope: ContentScope = ContentScope.full_text
    collection_method: CollectionMethod = CollectionMethod.manual_paste
    content_hash: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    document_type: str | None = Field(default=None, max_length=100)
    document_id: str | None = Field(default=None, max_length=200)
    case_number: str | None = Field(default=None, max_length=200)
    reporting_period: str | None = Field(default=None, max_length=50)

    @model_validator(mode="after")
    def populate_compatibility_metadata(self):
        self.source_name = self.source_name or self.source
        self.publisher = self.publisher or self.source
        self.collected_at = self.collected_at or self.retrieved_at
        self.original_url = self.original_url or self.url
        return self


class FinCUGEResult(BaseModel):
    task: Literal["emotion", "newscat", "entity"]
    answer: str
    raw: str | None = None
    confidence: float | None = Field(default=None, ge=0, le=1)
    decision: Literal["auto", "hint", "abstain"]
    decision_reason: str
    schema_valid: bool | None = None
    request_id: str
    adapter_version: str | None = None
    prompt_version: str | None = None
    flags: list[str] = Field(default_factory=list)
    probs: dict[str, Any] | None = None
    wall_ms: int | None = None
    raw_response: dict[str, Any]


class NewsAnalysis(SourceModel):
    analysis_id: str
    news_id: str
    company_id: str
    emotion: FinCUGEResult
    news_category: FinCUGEResult
    entity: FinCUGEResult
    interpretation_boundary: str = "情绪和分类仅描述输入文本，不构成股票涨跌预测或投资建议。"
    source: str = "FinCUGE"


class NewsRecord(BaseModel):
    article: NewsArticle
    analysis: NewsAnalysis
    saved_at: datetime = Field(default_factory=utc_now)


class RetrievedDocument(SourceModel):
    document_id: str
    company_id: str | None = None
    doc_name: str
    heading: str = ""
    excerpt: str = Field(min_length=1)
    index: int = Field(ge=0)
    chunk_id: int = Field(ge=0)
    retrieval_score: float
    recall_sources: str
    quality: str | None = None
    knowledge_scope: Literal["research_reference", "company_document"] = "research_reference"
    source: str = "MinerU"


class EvidenceItem(SourceModel):
    evidence_id: str
    kind: Literal[
        "company_profile",
        "financial_metric",
        "news_article",
        "news_analysis",
        "source_coverage",
        "research_reference",
        "company_document",
    ]
    company_id: str | None = None
    title: str
    value: Any = None
    unit: str | None = None
    period: str | None = None
    text: str | None = None
    url: AnyHttpUrl | None = None
    published_at: datetime | None = None
    published_at_precision: Literal["date", "datetime"] | None = None
    confidence: float | None = None
    limitations: list[str] = Field(default_factory=list)


class AtomicClaim(BaseModel):
    claim_id: str = Field(pattern=r"^claim:[0-9a-f]{24}$")
    claim_type: ClaimType
    support_status: SupportStatus = SupportStatus.unsupported
    subject: str = Field(min_length=1)
    company_id: str | None = Field(default=None, pattern=r"^cn_share:\d{6}$")
    predicate: str = Field(min_length=1)
    value: Any = None
    unit: str | None = None
    period: str | None = None
    evidence_ids: list[str]
    source_group_ids: list[str] = Field(default_factory=list)
    event_id: str | None = None
    rule_id: str | None = None
    quote_start: int | None = Field(default=None, ge=0)
    quote_end: int | None = Field(default=None, ge=0)
    comparison_value: Any = None
    comparison_unit: str | None = None
    limitations: list[str] = Field(default_factory=list)

    @field_validator("evidence_ids", "source_group_ids")
    @classmethod
    def unique_ids(cls, value: list[str]) -> list[str]:
        return list(dict.fromkeys(value))

    @model_validator(mode="after")
    def validate_claim_shape(self):
        if self.claim_type == ClaimType.inference and not self.rule_id:
            raise ValueError("推断必须提供 rule_id")
        if self.claim_type != ClaimType.inference and self.rule_id is not None:
            raise ValueError("非推断结论不得使用 rule_id")
        if (self.quote_start is None) != (self.quote_end is None):
            raise ValueError("quote_start 和 quote_end 必须同时提供")
        if self.quote_start is not None and self.quote_end <= self.quote_start:
            raise ValueError("quote_end 必须大于 quote_start")
        return self


class AdapterIssue(BaseModel):
    source: str
    code: str
    message: str


class ToolTrace(BaseModel):
    tool: str
    status: DataStatus
    latency_ms: int | None = None
    detail: str | None = None


class ReportSection(BaseModel):
    section_id: str
    title: str
    content: str
    status: DataStatus
    evidence_ids: list[str] = Field(default_factory=list)


class EvidenceAudit(BaseModel):
    total_evidence_count: int
    unique_evidence_id_count: int
    duplicate_evidence_id_count: int
    original_evidence_item_count: int
    underlying_source_record_or_chunk_count: int
    primary_citation_occurrences: int
    primary_unique_cited_id_count: int
    primary_repeat_citation_count: int
    legacy_citation_occurrences: int
    legacy_unique_cited_id_count: int
    legacy_repeat_citation_count: int
    combined_citation_occurrences: int
    combined_unique_cited_id_count: int
    repeated_citation_count: int
    uncited_evidence_count: int
    by_kind: dict[str, int]
    fact_independence_status: Literal["not_assessed"] = "not_assessed"


class ResearchReport(BaseModel):
    report_id: str
    trace_id: str
    company: CompanyProfile
    generated_at: datetime = Field(default_factory=utc_now)
    mode: Literal["evidence_template"] = "evidence_template"
    status: DataStatus
    sections: list[ReportSection]
    analysis_sections: list[ReportSection] = Field(default_factory=list)
    source_coverage: SourceCoverage | None = None
    evidence_audit: EvidenceAudit | None = None
    evidence: list[EvidenceItem]
    tool_trace: list[ToolTrace]
    errors: list[AdapterIssue]
    limitations: list[str]


class DocumentSearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=1000)
    top_k: int = Field(default=5, ge=1, le=20)


class ResearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=100)
    top_k: int = Field(default=3, ge=1, le=10)
    document_query: str | None = Field(default=None, max_length=1000)


class ResearchQuestion(BaseModel):
    question: str
    company_query: str | None = None
    question_type: QuestionType
    metrics: list[str] = Field(default_factory=list)
    period_start: int | None = None
    period_end: int | None = None
    source_types: list[SourceType] = Field(default_factory=list)
    causal_claim_requested: bool = False
    missing_inputs: list[str] = Field(default_factory=list)
    parser_rules: list[str] = Field(default_factory=list)


class EvidenceRequirement(BaseModel):
    requirement_id: str
    source: Literal["EFDW", "SQLite", "MinerU"]
    evidence_kind: Literal[
        "company_profile",
        "financial_metric",
        "news_article",
        "news_analysis",
        "research_reference",
        "source_coverage",
    ]
    required: bool
    purpose: str
    min_items: int = Field(default=1, ge=1)
    metrics: list[str] = Field(default_factory=list)
    period_start: int | None = None
    period_end: int | None = None
    source_types: list[SourceType] = Field(default_factory=list)
    document_types: list[str] = Field(default_factory=list)


class EvidencePlan(BaseModel):
    question: ResearchQuestion
    requirements: list[EvidenceRequirement]
    required_tools: list[Literal["EFDW", "SQLite", "MinerU"]]
    max_supplemental_rounds: int = 1


class ResearchAskRequest(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    company_query: str | None = Field(default=None, max_length=100)
    period_start: int | None = Field(default=None, ge=1900, le=2100)
    period_end: int | None = Field(default=None, ge=1900, le=2100)
    source_types: list[SourceType] | None = None
    top_k: int = Field(default=5, ge=1, le=10)


class ResearchAnswer(BaseModel):
    direct_answer: str
    facts: list[AtomicClaim] = Field(default_factory=list)
    source_statements: list[AtomicClaim] = Field(default_factory=list)
    inferences: list[AtomicClaim] = Field(default_factory=list)
    conflicts: list[AtomicClaim] = Field(default_factory=list)
    unknowns: list[AtomicClaim] = Field(default_factory=list)


class ServiceHealth(BaseModel):
    status: DataStatus
    detail: str
    latency_ms: int | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class HealthResponse(BaseModel):
    status: DataStatus
    platform: ServiceHealth
    dependencies: dict[str, ServiceHealth]


T = TypeVar("T")


class ResponseEnvelope(BaseModel, Generic[T]):
    status: DataStatus
    data: T | None = None
    company: CompanyProfile | None = None
    evidence: list[EvidenceItem] = Field(default_factory=list)
    errors: list[AdapterIssue] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    trace_id: str


class ResearchResponse(ResponseEnvelope[ResearchAnswer]):
    claims: list[AtomicClaim] = Field(default_factory=list)
    tool_trace: list[ToolTrace] = Field(default_factory=list)
    source_coverage: SourceCoverage | None = None
