import json

from app.config import settings
from app.finsight.pgvector_store import PgVectorNewsStore
from app.finsight.postgres_migration import PostgresBusinessMigration


def main():
    skip_tables = set()
    if settings.finsight_scheduler_store == "postgres":
        skip_tables.add("scheduler_state")
    if settings.finsight_briefing_store == "postgres":
        skip_tables.add("briefings")
    if settings.finsight_agent_store == "postgres":
        skip_tables.update({"agent_sessions", "agent_tool_logs", "agent_conversations"})
    if settings.finsight_topic_store == "postgres":
        skip_tables.update({"topics", "news_topics", "topic_runs"})
    migration = PostgresBusinessMigration(
        settings.finsight_db_path,
        PgVectorNewsStore(settings.finsight_pg_dsn),
        skip_tables=skip_tables,
    )
    print(json.dumps(migration.migrate(), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
