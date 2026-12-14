const API_BASE = process.env.FINSIGHT_API_BASE_URL ?? "http://127.0.0.1:8100";

export async function apiFetch<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${API_BASE}${path}`, {
    ...init,
    cache: "no-store",
  });
  if (!response.ok) {
    const detail = (await response.text()).slice(0, 240);
    throw new Error(`API ${response.status}: ${detail}`);
  }
  return response.json() as Promise<T>;
}

export type DataStatus = "available" | "partial" | "missing" | "error" | "needs_input";

export interface NewsItem {
  news_id: string;
  title: string;
  content: string;
  source_name: string;
  publisher: string;
  source_type: string;
  source_id: string;
  feed_id: string;
  original_url: string;
  published_at: string | null;
  collected_at: string;
  content_scope: string;
  content_rights: string;
  processing_status: string;
  content_hash: string | null;
  duplicate_of: string | null;
  document_type?: string;
  document_id?: string | null;
  document_url?: string | null;
  reporting_period?: string | null;
  limitations: string[];
}

export interface NewsListResponse {
  status: DataStatus;
  items: NewsItem[];
  total: number;
  limit: number;
  offset: number;
  limitations: string[];
}

export interface AnalysisResult {
  analysis_id: string;
  task: "emotion" | "newscat" | "entity";
  status: "completed" | "error";
  answer: string | null;
  confidence: number | null;
  decision: "auto" | "hint" | "abstain" | null;
  decision_reason: string | null;
  request_id: string;
  adapter_version: string | null;
  prompt_version: string | null;
  flags: string[];
  wall_ms: number | null;
  input_scope?: "content" | "title";
}

export interface NewsAnalysisResponse {
  news_id: string;
  current_input_hash: string | null;
  items: AnalysisResult[];
  history_count: number;
  limitations: string[];
}

export interface EventMember {
  news_id: string;
  title: string;
  original_url: string;
  feed_id: string;
  source_id: string;
  published_at: string | null;
  verification_notes: string | null;
}

export interface EventRecord {
  event_id: string;
  event_title: string;
  event_type: string;
  summary: string | null;
  status: string;
  first_seen_at: string | null;
  last_seen_at: string | null;
  created_at: string;
  updated_at: string;
  reviewer: string;
  verification_notes: string;
}

export interface EventDetail {
  event: EventRecord;
  members: EventMember[];
  revision_count: number;
  limitations: string[];
}

export interface EventCandidate {
  candidate_id: string;
  left_news_id: string;
  right_news_id: string;
  left_title: string;
  right_title: string;
  left_url: string;
  right_url: string;
  left_feed_id: string;
  right_feed_id: string;
  left_published_at: string | null;
  right_published_at: string | null;
  match_version: string;
  status: "candidate" | "needs_review" | "confirmed" | "rejected";
  semantic_score: number;
  title_similarity: number;
  time_distance_days: number;
  conflict_reasons: string[];
  shared_terms: string[];
  evidence: string[];
  event_id: string | null;
  detected_at: string;
  reviewed_at: string | null;
  reviewer: string | null;
  verification_notes: string | null;
}

export interface EventReviewResponse {
  status: "confirmed" | "rejected";
  candidate_id: string;
  event_id: string | null;
  detail: EventDetail | null;
  limitations: string[];
}

export interface EventEvaluationReport {
  status: "unlabeled" | "insufficient" | "partial" | "available";
  candidate_total: number;
  reviewed_candidate_count: number;
  confirmed_candidate_count: number;
  rejected_candidate_count: number;
  pending_candidate_count: number;
  review_coverage: number | null;
  observed_acceptance_rate: number | null;
  candidate_precision: number | null;
  candidate_precision_wilson_95: [number, number] | null;
  event_cluster_precision: number | null;
  event_cluster_recall: number | null;
  minimum_reviewed_candidates: number;
  limitations: string[];
}

export interface TopicSummary {
  topic_id: string;
  canonical_name: string;
  aliases: string[];
  topic_type: string;
  match_version: string;
  news_count: number;
  event_count: number;
}

export interface TopicNewsItem {
  news_id: string;
  title: string;
  original_url: string;
  published_at: string | null;
  matched_alias: string;
  match_field: "title" | "content";
  start_offset: number;
  end_offset: number;
  evidence_text: string;
}

export interface TopicTrendPoint {
  date: string;
  news_count: number;
}

export interface TopicDetail {
  topic: TopicSummary;
  news: TopicNewsItem[];
  related_events: EventRecord[];
  trend: TopicTrendPoint[];
  limitations: string[];
}

export interface AgentClaim {
  claim_id: string;
  claim_type: "fact" | "source_statement" | "unknown";
  text: string;
  evidence_ids: string[];
  support_status: string;
  quote: string | null;
  rule_id: string | null;
}

export interface AgentEvidence {
  evidence_id: string;
  kind: "news_article" | "event_archive";
  title: string;
  source: string;
  source_locator: string;
  url: string | null;
  published_at: string | null;
  text: string;
  limitations: string[];
}

export interface AgentToolTrace {
  tool: string;
  arguments: Record<string, unknown>;
  status: "available" | "missing" | "error";
  latency_ms: number;
  result_ids: string[];
  error: string | null;
}

export interface AgentConversationContext {
  research_run_id?: string | null;
  active_company_name: string | null;
  active_stock_code: string | null;
  active_event_id: string | null;
  time_scope: string;
  start_at: string | null;
  end_at: string | null;
  focused_evidence_ids: string[];
  last_resolved_question: string | null;
}

export interface AgentQueryRewrite {
  status: "not_needed" | "applied" | "fallback" | "needs_clarification";
  method: "none" | "rules" | "qwen3_base" | "rules_fallback";
  query: string;
  reason: string | null;
  model: string | null;
  inherit_time: boolean;
}

export interface AgentResponse {
  session_id: string;
  question: string;
  status: DataStatus;
  direct_answer: string;
  claims: AgentClaim[];
  evidence: AgentEvidence[];
  unknowns: string[];
  tool_trace: AgentToolTrace[];
  coverage: {
    start_at: string | null;
    end_at: string | null;
    scope: string;
    index_manifest_hash: string | null;
    index_current?: boolean | null;
    index_created_at?: string | null;
    lexical_hit_count: number | null;
    max_semantic_score: number | null;
    result_count: number;
  };
  limitations: string[];
  errors: string[];
  created_at: string;
  conversation_id: string | null;
  research_run_id?: string | null;
  parent_session_id: string | null;
  resolved_question: string | null;
  query_rewrite: AgentQueryRewrite | null;
  conversation_context: AgentConversationContext | null;
}

export interface FinSightStats {
  news_total: number;
  with_content_count: number;
  with_published_at_count: number;
  duplicate_count: number;
  by_source: Record<string, number>;
  latest_published_at: string | null;
  latest_collected_at: string | null;
  limitations: string[];
}

export interface AnalysisStats {
  news_total: number;
  fully_analyzed_news_count: number;
  partially_analyzed_news_count: number;
  unanalyzed_news_count: number;
  fully_analyzed_by_feed: Record<string, number>;
  task_success_count: number;
  task_error_attempt_count: number;
  evaluation_status: string;
  macro_f1: number | null;
}

export interface RetrievalStatus {
  status: "available" | "stale" | "missing" | "error";
  n_documents: number;
  manifest_hash: string | null;
  model_name: string | null;
  dimensions: number | null;
  device: string;
  current: boolean;
  snapshot_created_at?: string | null;
  snapshot_complete?: boolean;
  limitations: string[];
}

export interface CollectionRun {
  run_id: string;
  status: "available" | "partial" | "error";
  fetched_count: number;
  accepted_count: number;
  inserted_count: number;
  updated_count: number;
  unchanged_count: number;
  skipped_count: number;
  errors: string[];
  limitations: string[];
}

export interface MaintenanceStep {
  name: string;
  status: "available" | "partial" | "error";
  duration_ms: number;
  error?: string;
}

export interface MaintenanceReport {
  status: "available" | "partial" | "error";
  completed: boolean;
  steps: MaintenanceStep[];
  limitations: string[];
}

export interface CompanyWatchItem {
  company_id: string;
  stock_code: string;
  display_name: string;
  name_source: "stock_code" | "user_provided";
  enabled: boolean;
  created_at: string;
  updated_at: string;
  news_count: number;
}

export interface CompanyNewsItem {
  company_id: string;
  news_id: string;
  query_stock_code: string;
  matched_alias: string | null;
  match_type: "company_name" | "stock_code" | "upstream_only";
  first_collected_at: string;
  last_collected_at: string;
  news: NewsItem;
}

export interface CompanyNewsResponse {
  status: DataStatus;
  company: CompanyWatchItem;
  items: CompanyNewsItem[];
  total: number;
  limitations: string[];
}

export interface CompanyCollectionBatch {
  batch_id: string;
  status: "available" | "partial" | "error";
  company_count: number;
  succeeded_count: number;
  failed_count: number;
  inserted_count: number;
  updated_count: number;
  unchanged_count: number;
  runs: CollectionRun[];
  errors: string[];
  limitations: string[];
}

export interface NumericAssertion {
  subject: string;
  metric: string;
  value: string;
  unit: string;
  period: string | null;
  evidence_id: string;
  quote_start: number;
  quote_end: number;
  published_at: string | null;
  revision_hint: boolean;
}

export interface EvidenceComparison {
  comparison_id: string;
  kind: "same" | "rounded_match" | "period_mismatch" | "subject_mismatch" | "unit_mismatch" | "revision" | "numeric_conflict" | "incomparable";
  left: NumericAssertion;
  right: NumericAssertion;
  left_normalized: string | null;
  right_normalized: string | null;
  limitations: string[];
}

export interface ResearchEvidence {
  evidence_id: string;
  kind: string;
  title: string;
  source: string;
  source_locator: string;
  url: string | null;
  published_at: string | null;
  text: string | null;
  value: unknown;
  limitations: string[];
}

export interface AtomicClaim {
  claim_id: string;
  claim_type: "fact" | "source_statement" | "inference" | "unknown";
  support_status: string;
  subject: string;
  predicate: string;
  value: unknown;
  period: string | null;
  evidence_ids: string[];
  quote_start: number | null;
  quote_end: number | null;
  limitations: string[];
}

export interface ResearchBoard {
  board_id: string;
  status: DataStatus;
  company: CompanyWatchItem;
  question: string;
  created_at: string;
  input_manifest_hash: string;
  claims: AtomicClaim[];
  perspectives: Record<string, "positive" | "pressure" | "background">;
  decisions: Record<string, string | null>;
  evidence: ResearchEvidence[];
  comparisons: EvidenceComparison[];
  unknowns: AtomicClaim[];
  coverage: {
    direct_material_count: number;
    direct_candidate_count: number;
    direct_before_time_filter_count?: number;
    excluded_by_time_filter_count?: number;
    published_after?: string | null;
    published_before?: string | null;
    time_filter_basis?: "source_published_at";
    included_low_relevance_count?: number;
    excluded_low_relevance_count?: number;
    duplicate_title_count?: number;
    excluded_mention_count?: number;
    excluded_market_roundup_count?: number;
    include_low_relevance?: boolean;
    upstream_only_count: number;
    publisher_counts: Record<string, number>;
    model_decision_counts: Record<string, number>;
    comparison_count: number;
    earliest_published_at: string | null;
    latest_published_at: string | null;
  };
  limitations: string[];
  trace_id: string;
}

export interface ResearchRunStep {
  name: "collection" | "analysis" | "index" | "research";
  status: "available" | "partial" | "error";
  started_at: string;
  finished_at: string;
  summary: string;
  error: string | null;
}

export interface ResearchRun {
  run_id: string;
  request: {
    stock_code: string;
    company_name?: string | null;
    question: string;
    playbook?: "auto" | "company_event_review" | "period_comparison" | "policy_tracking";
    policy_topic?: string | null;
    period_before?: string | null;
    period_after?: string | null;
  };
  status: "queued" | "running" | "available" | "partial" | "error" | "interrupted";
  current_stage: "queued" | "collection" | "analysis" | "index" | "research" | "finished";
  steps: ResearchRunStep[];
  board_id: string | null;
  board: ResearchBoard | null;
  playbook?: "company_event_review" | "period_comparison" | "policy_tracking";
  planning_method?: "explicit" | "rules" | "qwen3_base";
  planning_reason?: string | null;
  comparison?: ResearchSnapshotDiff | null;
  comparison_board?: ResearchBoard | null;
  policy_result?: PolicyResearchResult | null;
  errors: string[];
  limitations: string[];
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
}

export interface ResearchArtifactSummary {
  artifact_id: string;
  run_id: string;
  title: string;
  created_at: string;
  manifest_hash: string;
  annotation_count: number;
}

export interface ResearchAnnotation {
  annotation_id: string;
  artifact_id: string;
  author: string;
  text: string;
  created_at: string;
}

export interface ResearchArtifact {
  artifact: ResearchArtifactSummary;
  run: ResearchRun;
  annotations: ResearchAnnotation[];
  limitations: string[];
}

export interface ResearchProjectSummary {
  project_id: string;
  stock_code: string;
  company_name: string;
  question: string;
  status: "queued" | "running" | "available" | "partial" | "error" | "interrupted";
  board_id: string | null;
  material_count: number;
  created_at: string;
  updated_at: string;
  artifact_count: number;
}

export interface ResearchProject {
  project: ResearchRun;
  boards: ResearchBoardSummary[];
  artifacts: ResearchArtifactSummary[];
  conversation_ids: string[];
  limitations: string[];
}

export interface ResearchBoardSummary {
  board_id: string;
  company_id: string;
  stock_code: string;
  company_name: string;
  question: string;
  status: DataStatus;
  created_at: string;
  published_after: string | null;
  published_before: string | null;
  material_count: number;
  input_manifest_hash: string;
}

export interface ResearchMaterialRevision {
  evidence_id: string;
  before: ResearchEvidence;
  after: ResearchEvidence;
}

export interface ResearchSnapshotDiff {
  status: "available";
  before: ResearchBoardSummary;
  after: ResearchBoardSummary;
  added_materials: ResearchEvidence[];
  removed_materials: ResearchEvidence[];
  changed_materials: ResearchMaterialRevision[];
  added_claims: AtomicClaim[];
  removed_claims: AtomicClaim[];
  new_unknowns: AtomicClaim[];
  absent_unknowns: AtomicClaim[];
  unchanged_material_count: number;
  unchanged_claim_count: number;
  unchanged_unknown_count: number;
  changes_detected: boolean;
  limitations: string[];
}

export interface PolicyResearchResult {
  topic: string;
  status: DataStatus;
  published_after: string | null;
  published_before: string | null;
  evidence: ResearchEvidence[];
  unknowns: AtomicClaim[];
  coverage: {
    material_count: number;
    metadata_only_count: number;
    excluded_media_count: number;
    publisher_counts: Record<string, number>;
    source_type_counts: Record<string, number>;
    earliest_published_at: string | null;
    latest_published_at: string | null;
    official_candidate_count: number;
  };
  manifest_hash: string;
  limitations: string[];
}

export interface ResearchCompareResult {
  status: DataStatus;
  left: NewsItem;
  right: NewsItem;
  comparisons: EvidenceComparison[];
  limitations: string[];
}

export interface SimulatedEvaluationReport {
  record_count: number;
  disagreement_count: number;
  disagreements: Array<{
    news_id: string;
    task: "emotion" | "newscat" | "entity";
    model_answer: string | null;
    simulated_answer: string | null;
  }>;
  generator: string;
  selection_strategy: "latest" | "stratified";
  human_metrics_affected: false;
  limitations: string[];
}

export interface AkShareSourceView {
  feed_id: string;
  name: string;
  publisher: string;
  method: string;
  supported: boolean;
  enabled: boolean;
  max_items: number;
  content_rights: string;
  limitations: string[];
}

export interface SchedulerStatus {
  enabled: boolean;
  storage_backend: "sqlite" | "postgres";
  running: boolean;
  run_in_progress: boolean;
  interval_minutes: number;
  timezone: string;
  feed_ids: string[];
  next_run_at: string | null;
  last_status: string | null;
  last_error: string | null;
  run_count: number;
  limitations: string[];
}

export interface BriefingItem {
  text: string;
  evidence_ids: string[];
  status: "available" | "partial" | "missing" | "needs_review";
}

export interface BriefingSection {
  section_id: "events" | "domain_overview" | "policy_updates" | "industry_news" | "watch_items";
  title: string;
  status: "available" | "partial" | "missing" | "needs_review";
  items: BriefingItem[];
}

export interface BriefingCoverage {
  news_count: number;
  feed_counts: Record<string, number>;
  with_content_count: number;
  excerpt_count: number;
  confirmed_event_count: number;
  needs_review_candidate_count: number;
  earliest_published_at: string | null;
  latest_published_at: string | null;
}

export interface Briefing {
  briefing_id: string;
  briefing_date: string;
  generated_at: string;
  status: DataStatus;
  sections: BriefingSection[];
  evidence: AgentEvidence[];
  coverage: BriefingCoverage;
  limitations: string[];
}


export interface EvaluationModelOutput {
  answer: string | null;
  confidence: number | null;
  decision: "auto" | "hint" | "abstain" | null;
  request_id: string;
  adapter_version: string | null;
  prompt_version: string | null;
  flags: string[];
}

export interface EvaluationHumanLabels {
  emotion: { label: "积极" | "消极" | "中性" | null; notes: string | null };
  newscat: {
    label: "公司" | "新冠" | "经济" | "行业" | "大盘" | "政策" | "其它" | null;
    product_category: string | null;
    notes: string | null;
  };
  entity: {
    text: string | null;
    entity_type: "organization" | "person" | "location" | "concept" | "other" | "none" | null;
    notes: string | null;
  };
}

export interface EvaluationRecord {
  news_id: string;
  source_id: string;
  feed_id: string;
  title: string;
  text: string;
  content_scope: string;
  content_hash: string;
  published_at: string | null;
  original_url: string;
  model_outputs: Partial<Record<"emotion" | "newscat" | "entity", EvaluationModelOutput>>;
  human_labels: EvaluationHumanLabels;
  review: {
    status: "unlabeled" | "needs_review" | "reviewed" | "adjudicated" | "stale";
    reviewer: string | null;
    reviewed_at: string | null;
    guidelines_version: string;
    notes: string | null;
  };
  history_count: number;
}

export interface EvaluationQueueResponse {
  status: "available" | "missing";
  items: EvaluationRecord[];
  total: number;
  limit: number;
  offset: number;
  reviewed_count: number;
  needs_review_count: number;
  stale_review_count: number;
  incomplete_count: number;
  limitations: string[];
}

export interface EvaluationTaskReport {
  status: "unlabeled" | "partial" | "available";
  evaluated_count: number;
  excluded_count: number;
  accuracy?: number | null;
  macro_f1?: number | null;
  strict_match_accuracy?: number | null;
  strict_match_wilson_95?: [number, number] | null;
  accuracy_wilson_95?: [number, number] | null;
  prediction_in_source_rate?: number | null;
  limitations: string[];
}

export interface EvaluationReport {
  record_count: number;
  emotion: EvaluationTaskReport;
  newscat: EvaluationTaskReport;
  entity: EvaluationTaskReport;
  review_coverage: {
    total_news: number;
    reviewed_record_count: number;
    needs_review_count: number;
    stale_review_count: number;
    incomplete_count: number;
    eligible_record_count: number;
    evaluated_by_task: { emotion: number; newscat: number; entity: number };
  };
  evaluation_status: "unlabeled" | "partial" | "available";
  limitations: string[];
}

export interface EvaluationSample {
  sample_id: string;
  created_at: string;
  selection_version: "stratified_blind_v1";
  status: "available" | "partial" | "completed";
  target_count: number;
  reviewed_count: number;
  items: EvaluationRecord[];
  limitations: string[];
}

export interface EvaluationReviewResponse {
  status: "needs_review" | "reviewed" | "adjudicated";
  record: EvaluationRecord;
  history_count: number;
  limitations: string[];
}
