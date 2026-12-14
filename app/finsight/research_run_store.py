from app.finsight.models import ResearchRunResponse


SCHEMA = """
CREATE TABLE IF NOT EXISTS research_runs (
    run_id TEXT PRIMARY KEY,
    company_id TEXT NOT NULL,
    status TEXT NOT NULL,
    current_stage TEXT NOT NULL,
    board_id TEXT,
    created_at TEXT NOT NULL,
    finished_at TEXT,
    run_json TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_research_runs_company ON research_runs(company_id,created_at);
"""


class ResearchRunRepository:
    def __init__(self, store):
        self.store = store
        with self.store._connection() as connection:
            connection.executescript(SCHEMA)

    def save(self, run: ResearchRunResponse) -> ResearchRunResponse:
        with self.store._lock, self.store._connection() as connection:
            connection.execute(
                "INSERT INTO research_runs (run_id,company_id,status,current_stage,board_id,"
                "created_at,finished_at,run_json) VALUES (?,?,?,?,?,?,?,?) "
                "ON CONFLICT(run_id) DO UPDATE SET status=excluded.status,"
                "current_stage=excluded.current_stage,board_id=excluded.board_id,"
                "finished_at=excluded.finished_at,run_json=excluded.run_json",
                (
                    run.run_id,
                    f"cn_share:{run.request.stock_code}" if run.request.stock_code else "policy:global",
                    run.status,
                    run.current_stage, run.board_id, run.created_at.isoformat(),
                    run.finished_at.isoformat() if run.finished_at else None,
                    run.model_dump_json(),
                ),
            )
        return run

    def get(self, run_id: str) -> ResearchRunResponse | None:
        with self.store._connection() as connection:
            row = connection.execute(
                "SELECT run_json FROM research_runs WHERE run_id=?", (run_id,)
            ).fetchone()
        return ResearchRunResponse.model_validate_json(row["run_json"]) if row else None

    def list(self, limit: int = 20) -> list[ResearchRunResponse]:
        with self.store._connection() as connection:
            rows = connection.execute(
                "SELECT run_json FROM research_runs ORDER BY created_at DESC,run_id DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [ResearchRunResponse.model_validate_json(row["run_json"]) for row in rows]

    def interrupt_unfinished(self) -> int:
        with self.store._lock, self.store._connection() as connection:
            rows = connection.execute(
                "SELECT run_id FROM research_runs WHERE status IN ('queued','running')"
            ).fetchall()
        for row in rows:
            run = self.get(row["run_id"])
            if run is None:
                continue
            self.save(run.model_copy(update={
                "status": "interrupted",
                "current_stage": "finished",
                "errors": [*run.errors, "service_restarted"],
                "limitations": [
                    *run.limitations,
                    "服务在研究任务完成前重启；已保存的新闻、分析和快照仍然保留，可重新发起研究。",
                ],
            }))
        return len(rows)
