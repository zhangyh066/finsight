from __future__ import annotations

from datetime import datetime

from app.finsight.models import CompanyNewsItem, CompanyWatchItem, NewsItem
from app.schemas import utc_now


SCHEMA = """
CREATE TABLE IF NOT EXISTS company_watchlist (
    company_id TEXT PRIMARY KEY,
    stock_code TEXT NOT NULL UNIQUE,
    display_name TEXT NOT NULL,
    name_source TEXT NOT NULL,
    enabled INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS company_news (
    company_id TEXT NOT NULL REFERENCES company_watchlist(company_id),
    news_id TEXT NOT NULL REFERENCES news(news_id) ON DELETE CASCADE,
    query_stock_code TEXT NOT NULL,
    matched_alias TEXT,
    match_type TEXT NOT NULL,
    first_collected_at TEXT NOT NULL,
    last_collected_at TEXT NOT NULL,
    PRIMARY KEY (company_id, news_id)
);
CREATE INDEX IF NOT EXISTS idx_company_news_company ON company_news(company_id,last_collected_at);
CREATE INDEX IF NOT EXISTS idx_company_news_news ON company_news(news_id);
"""


class CompanyRepository:
    def __init__(self, store):
        self.store = store
        with self.store._connection() as connection:
            connection.executescript(SCHEMA)
        self.migrate_legacy_stock_news()

    def _company_from_row(self, row) -> CompanyWatchItem:
        return CompanyWatchItem(
            company_id=row["company_id"],
            stock_code=row["stock_code"],
            display_name=row["display_name"],
            name_source=row["name_source"],
            enabled=bool(row["enabled"]),
            created_at=datetime.fromisoformat(row["created_at"]),
            updated_at=datetime.fromisoformat(row["updated_at"]),
            news_count=row["news_count"] if "news_count" in row.keys() else 0,
        )

    def get(self, stock_code: str) -> CompanyWatchItem | None:
        with self.store._connection() as connection:
            row = connection.execute(
                "SELECT w.*, COUNT(n.news_id) AS news_count FROM company_watchlist w "
                "LEFT JOIN company_news n ON n.company_id=w.company_id "
                "WHERE w.stock_code=? GROUP BY w.company_id",
                (stock_code,),
            ).fetchone()
        return self._company_from_row(row) if row else None

    def list(self, include_disabled: bool = False) -> list[CompanyWatchItem]:
        where = "" if include_disabled else "WHERE w.enabled=1"
        with self.store._connection() as connection:
            rows = connection.execute(
                "SELECT w.*, COUNT(n.news_id) AS news_count FROM company_watchlist w "
                "LEFT JOIN company_news n ON n.company_id=w.company_id "
                f"{where} GROUP BY w.company_id "
                "ORDER BY w.enabled DESC, w.stock_code"
            ).fetchall()
        return [self._company_from_row(row) for row in rows]

    def register(
        self,
        stock_code: str,
        display_name: str,
        enabled: bool = True,
        name_source: str = "user_provided",
    ) -> CompanyWatchItem:
        now = utc_now()
        company_id = f"cn_share:{stock_code}"
        candidate = CompanyWatchItem(
            company_id=company_id,
            stock_code=stock_code,
            display_name=display_name.strip(),
            name_source=name_source,
            enabled=enabled,
            created_at=now,
            updated_at=now,
        )
        with self.store._lock, self.store._connection() as connection:
            connection.execute(
                "INSERT INTO company_watchlist "
                "(company_id,stock_code,display_name,name_source,enabled,created_at,updated_at) "
                "VALUES (?,?,?,?,?,?,?) ON CONFLICT(stock_code) DO UPDATE SET "
                "display_name=CASE WHEN company_watchlist.name_source='user_provided' "
                "AND excluded.name_source='stock_code' THEN company_watchlist.display_name "
                "ELSE excluded.display_name END,enabled=excluded.enabled,updated_at=excluded.updated_at,"
                "name_source=CASE WHEN company_watchlist.name_source='user_provided' "
                "THEN company_watchlist.name_source ELSE excluded.name_source END",
                (
                    candidate.company_id, candidate.stock_code, candidate.display_name,
                    candidate.name_source, int(candidate.enabled), now.isoformat(), now.isoformat(),
                ),
            )
        return self.get(stock_code)

    def disable(self, stock_code: str) -> CompanyWatchItem:
        with self.store._lock, self.store._connection() as connection:
            cursor = connection.execute(
                "UPDATE company_watchlist SET enabled=0,updated_at=? WHERE stock_code=?",
                (utc_now().isoformat(), stock_code),
            )
        if not cursor.rowcount:
            raise KeyError(stock_code)
        return self.get(stock_code)

    def associate(self, company: CompanyWatchItem, record: NewsItem, collected_at=None) -> CompanyNewsItem:
        collected_at = collected_at or utc_now()
        text = f"{record.title}\n{record.content}".casefold()
        if company.stock_code.casefold() in text:
            matched_alias = company.stock_code
            match_type = "stock_code"
        elif company.display_name.casefold() in text:
            matched_alias = company.display_name
            match_type = "company_name"
        else:
            matched_alias = None
            match_type = "upstream_only"
        with self.store._lock, self.store._connection() as connection:
            connection.execute(
                "INSERT INTO company_news "
                "(company_id,news_id,query_stock_code,matched_alias,match_type,first_collected_at,last_collected_at) "
                "VALUES (?,?,?,?,?,?,?) ON CONFLICT(company_id,news_id) DO UPDATE SET "
                "query_stock_code=excluded.query_stock_code,matched_alias=excluded.matched_alias,"
                "match_type=excluded.match_type,last_collected_at=excluded.last_collected_at",
                (
                    company.company_id, record.news_id, company.stock_code, matched_alias,
                    match_type, collected_at.isoformat(), collected_at.isoformat(),
                ),
            )
        return CompanyNewsItem(
            company_id=company.company_id,
            news_id=record.news_id,
            query_stock_code=company.stock_code,
            matched_alias=matched_alias,
            match_type=match_type,
            first_collected_at=collected_at,
            last_collected_at=collected_at,
            news=record,
        )

    def news(self, stock_code: str, limit: int = 30, offset: int = 0) -> list[CompanyNewsItem]:
        with self.store._connection() as connection:
            rows = connection.execute(
                "SELECT n.*, r.record_json FROM company_news n "
                "JOIN company_watchlist w ON w.company_id=n.company_id "
                "JOIN news r ON r.news_id=n.news_id WHERE w.stock_code=? "
                "ORDER BY n.last_collected_at DESC,n.news_id LIMIT ? OFFSET ?",
                (stock_code, limit, offset),
            ).fetchall()
        return [CompanyNewsItem(
            company_id=row["company_id"],
            news_id=row["news_id"],
            query_stock_code=row["query_stock_code"],
            matched_alias=row["matched_alias"],
            match_type=row["match_type"],
            first_collected_at=datetime.fromisoformat(row["first_collected_at"]),
            last_collected_at=datetime.fromisoformat(row["last_collected_at"]),
            news=NewsItem.model_validate_json(row["record_json"]),
        ) for row in rows]

    def news_count(self, stock_code: str) -> int:
        with self.store._connection() as connection:
            return connection.execute(
                "SELECT COUNT(*) FROM company_news n JOIN company_watchlist w "
                "ON w.company_id=n.company_id WHERE w.stock_code=?",
                (stock_code,),
            ).fetchone()[0]

    def company_ids_for_news(self, news_id: str) -> list[str]:
        with self.store._connection() as connection:
            rows = connection.execute(
                "SELECT company_id FROM company_news WHERE news_id=? ORDER BY company_id",
                (news_id,),
            ).fetchall()
        return [row["company_id"] for row in rows]

    def migrate_legacy_stock_news(self) -> None:
        legacy = [
            record for record in self.store.list(limit=100000)
            if record.feed_id == "eastmoney_stock_news"
            and record.source_item_id
            and len(record.source_item_id) == 6
            and record.source_item_id.isdigit()
        ]
        for record in legacy:
            company = self.get(record.source_item_id)
            if company is None:
                company = self.register(
                    record.source_item_id,
                    record.source_item_id,
                    name_source="stock_code",
                )
            self.associate(company, record, record.collected_at)
