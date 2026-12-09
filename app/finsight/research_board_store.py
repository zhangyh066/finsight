from app.finsight.models import ResearchBoardResponse


SCHEMA = """
CREATE TABLE IF NOT EXISTS research_boards (
    board_id TEXT PRIMARY KEY,
    company_id TEXT NOT NULL,
    question TEXT NOT NULL,
    created_at TEXT NOT NULL,
    response_json TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_research_boards_company ON research_boards(company_id,created_at);
"""


class ResearchBoardRepository:
    def __init__(self, store):
        self.store = store
        with self.store._connection() as connection:
            connection.executescript(SCHEMA)

    def save(self, response: ResearchBoardResponse) -> ResearchBoardResponse:
        with self.store._lock, self.store._connection() as connection:
            connection.execute(
                "INSERT INTO research_boards (board_id,company_id,question,created_at,response_json) "
                "VALUES (?,?,?,?,?)",
                (
                    response.board_id, response.company.company_id, response.question,
                    response.created_at.isoformat(), response.model_dump_json(),
                ),
            )
        return response

    def get(self, board_id: str) -> ResearchBoardResponse | None:
        with self.store._connection() as connection:
            row = connection.execute(
                "SELECT response_json FROM research_boards WHERE board_id=?", (board_id,)
            ).fetchone()
        return ResearchBoardResponse.model_validate_json(row["response_json"]) if row else None

    def list(self, company_id: str, limit: int = 50) -> list[ResearchBoardResponse]:
        with self.store._connection() as connection:
            rows = connection.execute(
                "SELECT response_json FROM research_boards WHERE company_id=? "
                "ORDER BY created_at DESC,board_id DESC LIMIT ?",
                (company_id, limit),
            ).fetchall()
        return [ResearchBoardResponse.model_validate_json(row["response_json"]) for row in rows]
