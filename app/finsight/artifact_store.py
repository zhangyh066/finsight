from __future__ import annotations

from app.finsight.models import ResearchAnnotation, ResearchArtifactSummary


SCHEMA = """
CREATE TABLE IF NOT EXISTS research_artifacts (
    artifact_id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL REFERENCES research_runs(run_id),
    title TEXT NOT NULL,
    created_at TEXT NOT NULL,
    manifest_hash TEXT NOT NULL,
    html_content TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_research_artifacts_run ON research_artifacts(run_id,created_at);
CREATE TABLE IF NOT EXISTS research_annotations (
    annotation_id TEXT PRIMARY KEY,
    artifact_id TEXT NOT NULL REFERENCES research_artifacts(artifact_id) ON DELETE CASCADE,
    author TEXT NOT NULL,
    text TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_research_annotations_artifact ON research_annotations(artifact_id,created_at);
"""


class ResearchArtifactRepository:
    def __init__(self, store):
        self.store = store
        with self.store._connection() as connection:
            connection.executescript(SCHEMA)

    def save(self, artifact: ResearchArtifactSummary, html_content: str) -> ResearchArtifactSummary:
        with self.store._lock, self.store._connection() as connection:
            connection.execute(
                "INSERT OR IGNORE INTO research_artifacts "
                "(artifact_id,run_id,title,created_at,manifest_hash,html_content) VALUES (?,?,?,?,?,?)",
                (
                    artifact.artifact_id, artifact.run_id, artifact.title,
                    artifact.created_at.isoformat(), artifact.manifest_hash, html_content,
                ),
            )
        return artifact

    def get(self, artifact_id: str) -> tuple[ResearchArtifactSummary, str] | None:
        with self.store._connection() as connection:
            row = connection.execute(
                "SELECT a.*, (SELECT COUNT(*) FROM research_annotations n WHERE n.artifact_id=a.artifact_id) "
                "AS annotation_count FROM research_artifacts a WHERE artifact_id=?",
                (artifact_id,),
            ).fetchone()
        if row is None:
            return None
        summary = ResearchArtifactSummary(
            artifact_id=row["artifact_id"],
            run_id=row["run_id"],
            title=row["title"],
            created_at=row["created_at"],
            manifest_hash=row["manifest_hash"],
            annotation_count=row["annotation_count"],
        )
        return summary, row["html_content"]

    def list(self, run_id: str) -> list[ResearchArtifactSummary]:
        with self.store._connection() as connection:
            rows = connection.execute(
                "SELECT a.*, (SELECT COUNT(*) FROM research_annotations n WHERE n.artifact_id=a.artifact_id) "
                "AS annotation_count FROM research_artifacts a WHERE run_id=? "
                "ORDER BY created_at DESC,artifact_id DESC",
                (run_id,),
            ).fetchall()
        return [ResearchArtifactSummary(
            artifact_id=row["artifact_id"],
            run_id=row["run_id"],
            title=row["title"],
            created_at=row["created_at"],
            manifest_hash=row["manifest_hash"],
            annotation_count=row["annotation_count"],
        ) for row in rows]

    def add_annotation(self, note: ResearchAnnotation) -> ResearchAnnotation:
        with self.store._lock, self.store._connection() as connection:
            connection.execute(
                "INSERT INTO research_annotations (annotation_id,artifact_id,author,text,created_at) "
                "VALUES (?,?,?,?,?)",
                (
                    note.annotation_id, note.artifact_id, note.author,
                    note.text, note.created_at.isoformat(),
                ),
            )
        return note

    def annotations(self, artifact_id: str) -> list[ResearchAnnotation]:
        with self.store._connection() as connection:
            rows = connection.execute(
                "SELECT * FROM research_annotations WHERE artifact_id=? "
                "ORDER BY created_at,annotation_id",
                (artifact_id,),
            ).fetchall()
        return [ResearchAnnotation(
            annotation_id=row["annotation_id"],
            artifact_id=row["artifact_id"],
            author=row["author"],
            text=row["text"],
            created_at=row["created_at"],
        ) for row in rows]
