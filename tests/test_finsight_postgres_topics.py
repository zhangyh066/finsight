from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

from app.finsight.models import TopicAssignment, TopicBuildRun
from app.finsight.rss import parse_feed
from app.finsight.sources import SOURCES
from app.finsight.store import SQLiteFinSightStore
from app.finsight.topic_definitions import TOPIC_DEFINITIONS
from app.finsight.topic_store import PostgresTopicRepository


NOW = datetime(2026, 12, 3, 2, 0, tzinfo=timezone.utc)


def make_news():
    payload = b"""<rss version="2.0"><channel><item><title>AI manufacturing</title>
    <link>https://www.stats.gov.cn/ai</link><pubDate>2026-12-03 09:30:00</pubDate>
    <description>AI and manufacturing.</description></item></channel></rss>"""
    records, errors, _ = parse_feed(payload, SOURCES[0], NOW)
    assert not errors
    return records[0]


def assignment(record):
    return TopicAssignment(
        news_id=record.news_id,
        topic_id="artificial_intelligence",
        input_hash=record.content_hash,
        match_version="topic-alias-v1",
        matched_alias="AI",
        match_field="title",
        start_offset=0,
        end_offset=2,
        evidence_text="AI manufacturing",
    )


class Result:
    def __init__(self, rows=(), rowcount=0):
        self.rows = list(rows)
        self.rowcount = rowcount

    def fetchone(self):
        return self.rows[0] if self.rows else None

    def fetchall(self):
        return self.rows


class Connection:
    def __init__(self, record):
        self.record = record
        self.calls = []
        self.insert_results = [1, 0]
        self.runs = {}
        self.transactions = 0
        self.entered = False
        self.existing_keys = set()

    def __enter__(self):
        self.entered = True
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    @contextmanager
    def transaction(self):
        self.transactions += 1
        yield self

    def execute(self, sql, parameters=None):
        self.calls.append((sql, parameters))
        if sql.startswith("SELECT news_id,topic_id,input_hash,match_version FROM news_topics WHERE"):
            return Result([tuple(row) for row in self.existing_keys])
        if sql.startswith("INSERT INTO news_topics"):
            if "jsonb_to_recordset" in sql:
                return Result(rowcount=sum(self.insert_results))
            return Result(rowcount=self.insert_results.pop(0))
        if sql.startswith("SELECT COUNT(DISTINCT nt.news_id)"):
            return Result([(3,)])
        if sql.startswith("SELECT n.record_json,nt.matched_alias"):
            return Result([(self.record.model_dump_json(), "AI", "title", 0, 2, "AI manufacturing")])
        if sql.startswith("SELECT DISTINCT m.event_id"):
            return Result([("event:05ce2954b10e45c1a6b51564",)])
        if sql.startswith("SELECT DISTINCT nt.news_id,n.published_at"):
            return Result([(self.record.news_id, self.record.published_at)])
        if sql.startswith("INSERT INTO topic_runs"):
            self.runs[parameters[0]] = (*parameters[:4], parameters[4].obj)
            return Result(rowcount=1)
        if sql.startswith("UPDATE topic_runs"):
            previous = self.runs[parameters[3]]
            self.runs[parameters[3]] = (
                previous[0], previous[1], parameters[0], parameters[1], parameters[2].obj,
            )
            return Result(rowcount=1)
        if sql.startswith("SELECT record_json FROM topic_runs"):
            rows = sorted(self.runs.values(), key=lambda row: (row[1], row[0]), reverse=True)
            return Result([(row[4],) for row in rows[:parameters[0]]])
        return Result()


def test_save_assignment_is_idempotent_and_definitions_do_not_delete_parents(tmp_path):
    record = make_news()
    connection = Connection(record)
    repository = PostgresTopicRepository(
        SQLiteFinSightStore(tmp_path / "finsight.db"),
        TOPIC_DEFINITIONS,
        "postgresql://unused",
        lambda: connection,
    )
    assert repository.save_assignment(assignment(record)) is True
    assert repository.save_assignment(assignment(record)) is False
    assert not any(sql.startswith("DELETE FROM topics") for sql, _ in connection.calls)
    assert any("ON CONFLICT(news_id,topic_id,input_hash,match_version) DO NOTHING" in sql for sql, _ in connection.calls)
    assert repository.backend == "postgres"


def test_topic_queries_return_models_ids_and_iso_time(tmp_path):
    record = make_news()
    repository = PostgresTopicRepository(
        SQLiteFinSightStore(tmp_path / "finsight.db"),
        TOPIC_DEFINITIONS,
        "postgresql://unused",
        lambda: Connection(record),
    )
    definition = TOPIC_DEFINITIONS[0]
    summary = repository.summary(definition, event_count=1)
    assert summary.news_count == 3
    assert summary.event_count == 1
    news = repository.news_for_topic(definition.topic_id)
    assert len(news) == 1
    assert news[0].news_id == record.news_id
    assert news[0].matched_alias == "AI"
    assert repository.event_ids_for_topic(definition.topic_id) == ["event:05ce2954b10e45c1a6b51564"]
    assert repository.publication_rows(definition.topic_id) == [
        (record.news_id, record.published_at.isoformat())
    ]


def test_topic_run_lifecycle(tmp_path):
    record = make_news()
    connection = Connection(record)
    repository = PostgresTopicRepository(
        SQLiteFinSightStore(tmp_path / "finsight.db"),
        TOPIC_DEFINITIONS,
        "postgresql://unused",
        lambda: connection,
    )
    run = TopicBuildRun(
        run_id="topic-run:test",
        started_at=NOW,
        status="running",
        match_version="topic-alias-v1",
        limitations=[],
    )
    repository.start_run(run)
    assert repository.list_runs()[0].status == "running"
    finished = run.model_copy(update={
        "finished_at": NOW + timedelta(seconds=1),
        "status": "available",
    })
    repository.finish_run(finished)
    assert repository.list_runs()[0].status == "available"
    assert repository.list_runs()[0].finished_at == finished.finished_at


def test_save_assignments_batches_duplicates_in_one_transaction(tmp_path):
    record = make_news()
    connection = Connection(record)
    connection.insert_results = [1, 1, 0]
    repository = PostgresTopicRepository(
        SQLiteFinSightStore(tmp_path / "finsight.db"),
        TOPIC_DEFINITIONS,
        "postgresql://unused",
        lambda: connection,
    )
    before = connection.transactions
    first = assignment(record)
    connection.existing_keys.add((
        first.news_id, first.topic_id, first.input_hash, first.match_version,
    ))
    second = first.model_copy(update={"topic_id": "semiconductor"})
    third = first.model_copy(update={"topic_id": "macro_economy"})
    new, existing = repository.save_assignments([first, second, third])
    assert (new, existing) == (2, 1)
    assert connection.transactions == before + 1


def test_session_reuses_one_connection_with_separate_transactions(tmp_path):
    record = make_news()
    connections = []

    def connection_factory():
        connection = Connection(record)
        connections.append(connection)
        return connection

    repository = PostgresTopicRepository(
        SQLiteFinSightStore(tmp_path / "finsight.db"),
        TOPIC_DEFINITIONS,
        "postgresql://unused",
        connection_factory,
    )
    run = TopicBuildRun(
        run_id="topic-run:session",
        started_at=NOW,
        status="running",
        match_version="topic-alias-v1",
        limitations=[],
    )
    before_connections = len(connections)
    with repository.session():
        before = connections[-1].transactions
        repository.start_run(run)
        assert repository.save_assignments([assignment(record)]) == (1, 0)
        repository.finish_run(run.model_copy(update={
            "finished_at": NOW + timedelta(seconds=1), "status": "available",
        }))
    assert len(connections) == before_connections + 1
    assert connections[-1].transactions == before + 3
    repository.summary(TOPIC_DEFINITIONS[0])
    assert len(connections) == before_connections + 2


def test_save_assignments_empty_batch_does_not_open_connection(tmp_path):
    record = make_news()
    connection = Connection(record)
    repository = PostgresTopicRepository(
        SQLiteFinSightStore(tmp_path / "finsight.db"),
        TOPIC_DEFINITIONS,
        "postgresql://unused",
        lambda: connection,
    )
    connection.entered = False
    assert repository.save_assignments([]) == (0, 0)
    assert connection.entered is False
