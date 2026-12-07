from __future__ import annotations

import argparse
import json
import tempfile
from time import perf_counter
from uuid import uuid4

import psycopg
from psycopg import sql

from app.config import settings
from app.finsight import topics
from app.finsight.models import NewsItem
from app.finsight.store import SQLiteFinSightStore
from app.finsight.topic_definitions import TOPIC_DEFINITIONS
from app.finsight.topic_store import PostgresTopicRepository
from app.finsight.topics import FinSightTopicService


class PerAssignmentRepository:
    def __init__(self, repository):
        self.repository = repository

    def start_run(self, run):
        return self.repository.start_run(run)

    def finish_run(self, run):
        return self.repository.finish_run(run)

    def save_assignment(self, assignment):
        return self.repository.save_assignment(assignment)


def measured_build(repository, records):
    started = perf_counter()
    run = FinSightTopicService(repository, None).build(records)
    return run, perf_counter() - started


def run_benchmark(dsn: str, limit: int | None) -> dict:
    with psycopg.connect(dsn, connect_timeout=5) as connection:
        rows = connection.execute(
            "SELECT record_json FROM public.news ORDER BY news_id"
        ).fetchall()
    records = [NewsItem.model_validate(row[0]) for row in rows]
    if limit is not None:
        records = records[:limit]
    if not records:
        raise RuntimeError("基准需要现有真实新闻，未找到记录")
    results = {}
    cached_alias_pattern = topics._alias_pattern
    with tempfile.TemporaryDirectory() as directory:
        for mode in ("per_assignment", "batch"):
            schema = f"finsight_benchmark_{uuid4().hex}"
            topics._alias_pattern = (
                cached_alias_pattern.__wrapped__ if mode == "per_assignment" else cached_alias_pattern
            )
            cached_alias_pattern.cache_clear()
            try:
                with psycopg.connect(dsn, connect_timeout=5) as connection:
                    connection.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))

                def connection_factory():
                    return psycopg.connect(
                        dsn,
                        connect_timeout=5,
                        options=f"-c search_path={schema},public",
                    )

                repository = PostgresTopicRepository(
                    SQLiteFinSightStore(f"{directory}/{mode}.db"),
                    TOPIC_DEFINITIONS,
                    dsn,
                    connection_factory,
                )
                if mode == "per_assignment":
                    repository = PerAssignmentRepository(repository)
                with connection_factory() as connection:
                    columns = (
                        "news_id,canonical_url,source_id,feed_id,title,content,published_at,"
                        "published_at_precision,collected_at,content_hash,content_scope,"
                        "processing_status,duplicate_of,record_json"
                    )
                    copy_query = (
                        f"INSERT INTO news ({columns}) SELECT {columns} FROM public.news ORDER BY news_id"
                    )
                    parameters = ()
                    if limit is not None:
                        copy_query += " LIMIT %s"
                        parameters = (limit,)
                    connection.execute(copy_query, parameters)
                first, first_seconds = measured_build(repository, records)
                repeated, repeated_seconds = measured_build(repository, records)
                with connection_factory() as connection:
                    stored = connection.execute(
                        "SELECT COUNT(*) FROM news_topics"
                    ).fetchone()[0]
                assert stored == first.assignment_count == repeated.assignment_count
                assert first.new_assignment_count == stored
                assert repeated.new_assignment_count == 0
                assert repeated.existing_assignment_count == stored
                assert first.status == repeated.status == "available"
                probe = [
                    item.model_copy(update={"match_version": "topic-write-benchmark"})
                    for record in records for item in topics.extract_topics(record)
                ]
                started = perf_counter()
                if mode == "per_assignment":
                    inserted = sum(repository.save_assignment(item) for item in probe)
                else:
                    inserted, skipped = repository.save_assignments(probe)
                    assert skipped == 0
                write_seconds = perf_counter() - started
                assert inserted == len(probe)
                results[mode] = {
                    "news": len(records),
                    "assignments": stored,
                    "initial_seconds": round(first_seconds, 4),
                    "repeat_seconds": round(repeated_seconds, 4),
                    "write_seconds": round(write_seconds, 4),
                    "initial_errors": first.errors,
                    "repeat_errors": repeated.errors,
                }
            finally:
                topics._alias_pattern = cached_alias_pattern
                with psycopg.connect(dsn, connect_timeout=5) as connection:
                    connection.execute(
                        sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(sql.Identifier(schema))
                    )
    for phase in ("initial", "repeat"):
        results[f"{phase}_speedup"] = round(
            results["per_assignment"][f"{phase}_seconds"]
            / results["batch"][f"{phase}_seconds"],
            1,
        )
    results["write_speedup"] = round(
        results["per_assignment"]["write_seconds"] / results["batch"]["write_seconds"], 1
    )
    results["scope"] = "FinSightTopicService.build (extraction, run records and PostgreSQL writes); not a whole-platform benchmark"
    return results


def main():
    parser = argparse.ArgumentParser(description="在独立临时 schema 中测量主题构建的真实 PostgreSQL 加速比")
    parser.add_argument("--dsn", default=settings.finsight_pg_dsn)
    parser.add_argument("--limit", type=int, default=None)
    arguments = parser.parse_args()
    print(json.dumps(run_benchmark(arguments.dsn, arguments.limit), indent=2))


if __name__ == "__main__":
    main()
