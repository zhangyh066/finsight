from app.finsight.models import SimulatedEvaluationReport, SimulatedReviewRecord


SCHEMA = """
CREATE TABLE IF NOT EXISTS simulated_reviews (
    review_id TEXT PRIMARY KEY,
    news_id TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    generator TEXT NOT NULL,
    generated_at TEXT NOT NULL,
    record_json TEXT NOT NULL,
    UNIQUE(news_id,content_hash,generator)
);
CREATE INDEX IF NOT EXISTS idx_simulated_reviews_news ON simulated_reviews(news_id,generated_at);
"""


class SimulatedEvaluationRepository:
    def __init__(self, connection):
        self.connection = connection
        with self.connection() as connection:
            connection.executescript(SCHEMA)

    def save(self, record: SimulatedReviewRecord) -> None:
        with self.connection() as connection:
            connection.execute(
                "INSERT INTO simulated_reviews "
                "(review_id,news_id,content_hash,generator,generated_at,record_json) "
                "VALUES (?,?,?,?,?,?) ON CONFLICT(news_id,content_hash,generator) DO UPDATE SET "
                "review_id=excluded.review_id,generated_at=excluded.generated_at,record_json=excluded.record_json",
                (
                    record.review_id, record.news_id, record.content_hash, record.generator,
                    record.generated_at.isoformat(), record.model_dump_json(),
                ),
            )

    def list(self) -> list[SimulatedReviewRecord]:
        with self.connection() as connection:
            rows = connection.execute(
                "SELECT record_json FROM simulated_reviews ORDER BY generated_at DESC,news_id"
            ).fetchall()
        return [SimulatedReviewRecord.model_validate_json(row["record_json"]) for row in rows]
