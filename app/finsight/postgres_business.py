from dataclasses import dataclass, field


@dataclass(frozen=True)
class TableSpec:
    name: str
    columns: tuple[str, ...]
    primary_key: tuple[str, ...]
    json_columns: frozenset[str] = field(default_factory=frozenset)
    timestamp_columns: frozenset[str] = field(default_factory=frozenset)


def table(name, columns, primary_key, json_columns=(), timestamp_columns=()):
    return TableSpec(
        name=name,
        columns=tuple(columns),
        primary_key=tuple(primary_key),
        json_columns=frozenset(json_columns),
        timestamp_columns=frozenset(timestamp_columns),
    )


TABLE_SPECS = (
    table(
        "news",
        ("news_id", "canonical_url", "source_id", "feed_id", "title", "content", "published_at",
         "published_at_precision", "collected_at", "content_hash", "content_scope", "processing_status",
         "duplicate_of", "record_json"),
        ("news_id",), ("record_json",), ("published_at", "collected_at"),
    ),
    table(
        "news_revisions", ("id", "news_id", "content_hash", "record_json", "saved_at"),
        ("id",), ("record_json",), ("saved_at",),
    ),
    table(
        "collection_runs",
        ("run_id", "source_id", "feed_id", "started_at", "finished_at", "status", "record_json"),
        ("run_id",), ("record_json",), ("started_at", "finished_at"),
    ),
    table(
        "news_analysis",
        ("analysis_id", "news_id", "task", "status", "request_id", "input_hash", "decision",
         "result_json", "retrieved_at"),
        ("analysis_id",), ("result_json",), ("retrieved_at",),
    ),
    table(
        "analysis_runs", ("run_id", "feed_id", "started_at", "finished_at", "status", "record_json"),
        ("run_id",), ("record_json",), ("started_at", "finished_at"),
    ),
    table(
        "event_candidates",
        ("candidate_id", "left_news_id", "right_news_id", "status", "semantic_score", "title_similarity",
         "time_distance_days", "shared_terms_json", "entity_signal", "conflict_reasons_json", "evidence_json",
         "match_version", "event_id", "detected_at", "reviewed_at", "reviewer", "verification_notes"),
        ("candidate_id",), ("shared_terms_json", "conflict_reasons_json", "evidence_json"),
        ("detected_at", "reviewed_at"),
    ),
    table(
        "candidate_runs", ("run_id", "started_at", "finished_at", "status", "record_json"),
        ("run_id",), ("record_json",), ("started_at", "finished_at"),
    ),
    table(
        "finsight_events",
        ("event_id", "event_title", "event_type", "status", "first_seen_at", "last_seen_at",
         "created_at", "updated_at", "record_json"),
        ("event_id",), ("record_json",),
        ("first_seen_at", "last_seen_at", "created_at", "updated_at"),
    ),
    table(
        "finsight_event_members", ("event_id", "news_id", "verification_notes", "added_at"),
        ("event_id", "news_id"), timestamp_columns=("added_at",),
    ),
    table(
        "finsight_event_revisions", ("id", "event_id", "record_json", "saved_at"),
        ("id",), ("record_json",), ("saved_at",),
    ),
    table(
        "topics", ("topic_id", "canonical_name", "match_version", "definition_json"),
        ("topic_id",), ("definition_json",),
    ),
    table(
        "news_topics",
        ("news_id", "topic_id", "input_hash", "match_version", "matched_alias", "match_field",
         "start_offset", "end_offset", "evidence_text", "created_at"),
        ("news_id", "topic_id", "input_hash", "match_version"), timestamp_columns=("created_at",),
    ),
    table(
        "topic_runs", ("run_id", "started_at", "finished_at", "status", "record_json"),
        ("run_id",), ("record_json",), ("started_at", "finished_at"),
    ),
    table(
        "briefings", ("briefing_id", "briefing_date", "generated_at", "status", "record_json"),
        ("briefing_id",), ("record_json",), ("generated_at",),
    ),
    table(
        "agent_sessions",
        ("session_id", "question", "created_at", "status", "record_json", "conversation_id",
         "parent_session_id", "resolved_question", "turn_sequence"),
        ("session_id",), ("record_json",), ("created_at",),
    ),
    table(
        "agent_conversations", ("conversation_id", "created_at", "updated_at", "context_json"),
        ("conversation_id",), ("context_json",), ("created_at", "updated_at"),
    ),
    table(
        "agent_tool_logs",
        ("id", "session_id", "sequence", "tool", "arguments_json", "status", "latency_ms",
         "result_ids_json", "error"),
        ("id",), ("arguments_json", "result_ids_json"),
    ),
    table(
        "scheduler_state", ("singleton", "run_count", "last_run_json"),
        ("singleton",), ("last_run_json",),
    ),
    table(
        "company_watchlist",
        ("company_id", "stock_code", "display_name", "name_source", "enabled", "created_at", "updated_at"),
        ("company_id",), timestamp_columns=("created_at", "updated_at"),
    ),
    table(
        "company_news",
        ("company_id", "news_id", "query_stock_code", "matched_alias", "match_type",
         "first_collected_at", "last_collected_at"),
        ("company_id", "news_id"), timestamp_columns=("first_collected_at", "last_collected_at"),
    ),
    table(
        "research_boards", ("board_id", "company_id", "question", "created_at", "response_json"),
        ("board_id",), ("response_json",), ("created_at",),
    ),
    table(
        "research_runs",
        ("run_id", "company_id", "status", "current_stage", "board_id", "created_at", "finished_at", "run_json"),
        ("run_id",), ("run_json",), ("created_at", "finished_at"),
    ),
    table(
        "research_artifacts",
        ("artifact_id", "run_id", "title", "created_at", "manifest_hash", "html_content"),
        ("artifact_id",), timestamp_columns=("created_at",),
    ),
    table(
        "research_annotations",
        ("annotation_id", "artifact_id", "author", "text", "created_at"),
        ("annotation_id",), timestamp_columns=("created_at",),
    ),
)

IDENTITY_TABLES = frozenset({"news_revisions", "finsight_event_revisions", "agent_tool_logs"})

BUSINESS_SCHEMA = """
ALTER TABLE news ADD COLUMN IF NOT EXISTS published_at_precision TEXT;
ALTER TABLE news ADD COLUMN IF NOT EXISTS processing_status TEXT;
ALTER TABLE news ADD COLUMN IF NOT EXISTS duplicate_of TEXT;
CREATE INDEX IF NOT EXISTS idx_finsight_news_source ON news(source_id);
CREATE INDEX IF NOT EXISTS idx_finsight_news_published ON news(published_at);
CREATE INDEX IF NOT EXISTS idx_finsight_news_hash ON news(content_hash);
CREATE TABLE IF NOT EXISTS news_revisions (
    id BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
    news_id TEXT NOT NULL REFERENCES news(news_id) ON DELETE CASCADE,
    content_hash TEXT,
    record_json JSONB NOT NULL,
    saved_at TIMESTAMPTZ NOT NULL
);
CREATE TABLE IF NOT EXISTS collection_runs (
    run_id TEXT PRIMARY KEY,
    source_id TEXT NOT NULL,
    feed_id TEXT NOT NULL,
    started_at TIMESTAMPTZ NOT NULL,
    finished_at TIMESTAMPTZ,
    status TEXT NOT NULL,
    record_json JSONB NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_finsight_runs_started ON collection_runs(started_at);
CREATE TABLE IF NOT EXISTS news_analysis (
    analysis_id TEXT PRIMARY KEY,
    news_id TEXT NOT NULL REFERENCES news(news_id) ON DELETE CASCADE,
    task TEXT NOT NULL,
    status TEXT NOT NULL,
    request_id TEXT NOT NULL,
    input_hash TEXT NOT NULL,
    decision TEXT,
    result_json JSONB NOT NULL,
    retrieved_at TIMESTAMPTZ NOT NULL,
    UNIQUE(news_id,task,request_id)
);
CREATE INDEX IF NOT EXISTS idx_finsight_analysis_news ON news_analysis(news_id,input_hash,task);
CREATE TABLE IF NOT EXISTS analysis_runs (
    run_id TEXT PRIMARY KEY,
    feed_id TEXT,
    started_at TIMESTAMPTZ NOT NULL,
    finished_at TIMESTAMPTZ,
    status TEXT NOT NULL,
    record_json JSONB NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_finsight_analysis_runs_started ON analysis_runs(started_at);
CREATE TABLE IF NOT EXISTS event_candidates (
    candidate_id TEXT PRIMARY KEY,
    left_news_id TEXT NOT NULL REFERENCES news(news_id) ON DELETE CASCADE,
    right_news_id TEXT NOT NULL REFERENCES news(news_id) ON DELETE CASCADE,
    status TEXT NOT NULL,
    semantic_score DOUBLE PRECISION NOT NULL,
    title_similarity DOUBLE PRECISION NOT NULL,
    time_distance_days DOUBLE PRECISION NOT NULL,
    shared_terms_json JSONB NOT NULL,
    entity_signal TEXT NOT NULL,
    conflict_reasons_json JSONB NOT NULL,
    evidence_json JSONB NOT NULL,
    match_version TEXT NOT NULL,
    event_id TEXT,
    detected_at TIMESTAMPTZ NOT NULL,
    reviewed_at TIMESTAMPTZ,
    reviewer TEXT,
    verification_notes TEXT,
    UNIQUE(left_news_id,right_news_id,match_version)
);
CREATE INDEX IF NOT EXISTS idx_finsight_candidates_status ON event_candidates(status,semantic_score);
CREATE TABLE IF NOT EXISTS candidate_runs (
    run_id TEXT PRIMARY KEY,
    started_at TIMESTAMPTZ NOT NULL,
    finished_at TIMESTAMPTZ,
    status TEXT NOT NULL,
    record_json JSONB NOT NULL
);
CREATE TABLE IF NOT EXISTS finsight_events (
    event_id TEXT PRIMARY KEY,
    event_title TEXT NOT NULL,
    event_type TEXT NOT NULL,
    status TEXT NOT NULL,
    first_seen_at TIMESTAMPTZ,
    last_seen_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL,
    record_json JSONB NOT NULL
);
CREATE TABLE IF NOT EXISTS finsight_event_members (
    event_id TEXT NOT NULL REFERENCES finsight_events(event_id) ON DELETE CASCADE,
    news_id TEXT NOT NULL REFERENCES news(news_id) ON DELETE CASCADE,
    verification_notes TEXT,
    added_at TIMESTAMPTZ NOT NULL,
    PRIMARY KEY(event_id,news_id)
);
CREATE TABLE IF NOT EXISTS finsight_event_revisions (
    id BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
    event_id TEXT NOT NULL REFERENCES finsight_events(event_id) ON DELETE CASCADE,
    record_json JSONB NOT NULL,
    saved_at TIMESTAMPTZ NOT NULL
);
CREATE TABLE IF NOT EXISTS topics (
    topic_id TEXT PRIMARY KEY,
    canonical_name TEXT NOT NULL,
    match_version TEXT NOT NULL,
    definition_json JSONB NOT NULL
);
CREATE TABLE IF NOT EXISTS news_topics (
    news_id TEXT NOT NULL REFERENCES news(news_id) ON DELETE CASCADE,
    topic_id TEXT NOT NULL REFERENCES topics(topic_id) ON DELETE CASCADE,
    input_hash TEXT NOT NULL,
    match_version TEXT NOT NULL,
    matched_alias TEXT NOT NULL,
    match_field TEXT NOT NULL,
    start_offset INTEGER NOT NULL,
    end_offset INTEGER NOT NULL,
    evidence_text TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL,
    PRIMARY KEY(news_id,topic_id,input_hash,match_version)
);
CREATE INDEX IF NOT EXISTS idx_finsight_news_topics_current ON news_topics(topic_id,match_version,input_hash);
CREATE TABLE IF NOT EXISTS topic_runs (
    run_id TEXT PRIMARY KEY,
    started_at TIMESTAMPTZ NOT NULL,
    finished_at TIMESTAMPTZ,
    status TEXT NOT NULL,
    record_json JSONB NOT NULL
);
CREATE TABLE IF NOT EXISTS briefings (
    briefing_id TEXT PRIMARY KEY,
    briefing_date TEXT NOT NULL,
    generated_at TIMESTAMPTZ NOT NULL,
    status TEXT NOT NULL,
    record_json JSONB NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_finsight_briefings_date ON briefings(briefing_date,generated_at);
CREATE TABLE IF NOT EXISTS agent_sessions (
    session_id TEXT PRIMARY KEY,
    question TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL,
    status TEXT NOT NULL,
    record_json JSONB NOT NULL,
    conversation_id TEXT,
    parent_session_id TEXT,
    resolved_question TEXT,
    turn_sequence INTEGER
);
ALTER TABLE agent_sessions ADD COLUMN IF NOT EXISTS conversation_id TEXT;
ALTER TABLE agent_sessions ADD COLUMN IF NOT EXISTS parent_session_id TEXT;
ALTER TABLE agent_sessions ADD COLUMN IF NOT EXISTS resolved_question TEXT;
ALTER TABLE agent_sessions ADD COLUMN IF NOT EXISTS turn_sequence INTEGER;
CREATE TABLE IF NOT EXISTS agent_conversations (
    conversation_id TEXT PRIMARY KEY,
    created_at TIMESTAMPTZ NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL,
    context_json JSONB NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_finsight_agent_sessions_conversation
ON agent_sessions(conversation_id,created_at,session_id);
CREATE TABLE IF NOT EXISTS agent_tool_logs (
    id BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
    session_id TEXT NOT NULL REFERENCES agent_sessions(session_id) ON DELETE CASCADE,
    sequence INTEGER NOT NULL,
    tool TEXT NOT NULL,
    arguments_json JSONB NOT NULL,
    status TEXT NOT NULL,
    latency_ms INTEGER NOT NULL,
    result_ids_json JSONB NOT NULL,
    error TEXT
);
CREATE INDEX IF NOT EXISTS idx_finsight_agent_logs_session ON agent_tool_logs(session_id,sequence,id);
CREATE TABLE IF NOT EXISTS scheduler_state (
    singleton SMALLINT PRIMARY KEY CHECK(singleton=1),
    run_count INTEGER NOT NULL DEFAULT 0,
    last_run_json JSONB
);
CREATE TABLE IF NOT EXISTS company_watchlist (
    company_id TEXT PRIMARY KEY,
    stock_code TEXT NOT NULL UNIQUE,
    display_name TEXT NOT NULL,
    name_source TEXT NOT NULL,
    enabled INTEGER NOT NULL DEFAULT 1,
    created_at TIMESTAMPTZ NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL
);
CREATE TABLE IF NOT EXISTS company_news (
    company_id TEXT NOT NULL REFERENCES company_watchlist(company_id),
    news_id TEXT NOT NULL REFERENCES news(news_id) ON DELETE CASCADE,
    query_stock_code TEXT NOT NULL,
    matched_alias TEXT,
    match_type TEXT NOT NULL,
    first_collected_at TIMESTAMPTZ NOT NULL,
    last_collected_at TIMESTAMPTZ NOT NULL,
    PRIMARY KEY (company_id,news_id)
);
CREATE INDEX IF NOT EXISTS idx_company_news_company ON company_news(company_id,last_collected_at);
CREATE INDEX IF NOT EXISTS idx_company_news_news ON company_news(news_id);
CREATE TABLE IF NOT EXISTS research_boards (
    board_id TEXT PRIMARY KEY,
    company_id TEXT NOT NULL,
    question TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL,
    response_json JSONB NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_research_boards_company ON research_boards(company_id,created_at);
CREATE TABLE IF NOT EXISTS research_runs (
    run_id TEXT PRIMARY KEY,
    company_id TEXT NOT NULL,
    status TEXT NOT NULL,
    current_stage TEXT NOT NULL,
    board_id TEXT,
    created_at TIMESTAMPTZ NOT NULL,
    finished_at TIMESTAMPTZ,
    run_json JSONB NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_research_runs_company ON research_runs(company_id,created_at);
CREATE TABLE IF NOT EXISTS research_artifacts (
    artifact_id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL REFERENCES research_runs(run_id),
    title TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL,
    manifest_hash TEXT NOT NULL,
    html_content TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_research_artifacts_run ON research_artifacts(run_id,created_at);
CREATE TABLE IF NOT EXISTS research_annotations (
    annotation_id TEXT PRIMARY KEY,
    artifact_id TEXT NOT NULL REFERENCES research_artifacts(artifact_id) ON DELETE CASCADE,
    author TEXT NOT NULL,
    text TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_research_annotations_artifact ON research_annotations(artifact_id,created_at);
"""
