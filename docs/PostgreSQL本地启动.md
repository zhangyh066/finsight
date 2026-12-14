# FinSight 本机 PostgreSQL + pgvector 启动说明

本文对应已完成验证的 Windows 当前用户便携部署，不使用管理员权限。

## 路径

- 程序：`<PROJECT_ROOT>/.postgres/pgsql/pgsql/`
- 数据：`<PROJECT_ROOT>/.pgdata/`
- 日志：`<PROJECT_ROOT>/.postgres/pg.log`
- 数据库：`finsight`
- 端口：`5433`
- DSN：`postgresql://postgres@127.0.0.1:5433/finsight`

`.postgres/` 与 `.pgdata/` 不得提交 Git。不要将这些目录暴露到公网。

## 启动与状态检查

```bash
cd /d/financial-intelligence-platform

./.postgres/pgsql/pgsql/bin/pg_ctl.exe \
  -D "<PROJECT_ROOT>/.pgdata" \
  -o "-h 127.0.0.1 -p 5433" \
  -l "<PROJECT_ROOT>/.postgres/pg.log" start

./.postgres/pgsql/pgsql/bin/pg_isready.exe -h 127.0.0.1 -p 5433
```

`pg_ctl start` 返回后，数据库以独立进程持续运行，不由 FastAPI 管理。停止数据库时才使用：

```bash
./.postgres/pgsql/pgsql/bin/pg_ctl.exe \
  -D "<PROJECT_ROOT>/.pgdata" stop
```

## 首次初始化（已完成，不要重复执行）

```bash
./.postgres/pgsql/pgsql/bin/initdb.exe \
  -D "<PROJECT_ROOT>/.pgdata" \
  -U postgres --auth=trust --encoding=UTF8 --locale=C

./.postgres/pgsql/pgsql/bin/createdb.exe \
  -h 127.0.0.1 -p 5433 -U postgres finsight

./.postgres/pgsql/pgsql/bin/psql.exe \
  -h 127.0.0.1 -p 5433 -U postgres -d finsight \
  -c "CREATE EXTENSION IF NOT EXISTS vector;"
```

`initdb` 会创建数据文件，已有 `.pgdata` 时不得重复初始化。

## 迁移新闻向量

先确认 FinSight 文件索引为当前版本，再执行：

```bash
PYTHONPATH=. ./.venv/Scripts/python.exe scripts/finsight_migrate_postgres.py
```

脚本会检查 manifest、新闻 ID、文档数和向量数，使用事务写入，并验证最近邻。它不会删除或修改 SQLite/文件索引。

迁移 FinSight 的其他业务表并逐行核验。调度状态使用 SQLite 时：

```bash
PYTHONPATH=. ./.venv/Scripts/python.exe scripts/finsight_migrate_business_postgres.py
```

调度状态、简报、Agent 会话日志和主题使用 PostgreSQL 时，必须携带对应后端配置，脚本会跳过 `scheduler_state`、`briefings`、`agent_sessions`、`agent_tool_logs`、`topics`、`news_topics` 和 `topic_runs`：

```bash
FIP_FINSIGHT_SCHEDULER_STORE=postgres \
FIP_FINSIGHT_BRIEFING_STORE=postgres \
FIP_FINSIGHT_AGENT_STORE=postgres \
FIP_FINSIGHT_TOPIC_STORE=postgres \
PYTHONPATH=. ./.venv/Scripts/python.exe scripts/finsight_migrate_business_postgres.py
```

如果忘记携带且 PostgreSQL 调度状态、简报、Agent 会话、工具日志、主题关联或构建批次较新、存在额外运行记录或已分叉，脚本会在写入其他表之前拒绝迁移，避免 SQLite 旧状态覆盖运行状态。旧 `platform.db` 不在迁移范围内。详见 `docs/FinSight-PostgreSQL业务迁移第十二阶段.md`、`docs/FinSight-PostgreSQL调度运行时第十三阶段.md`、`docs/FinSight-PostgreSQL简报运行时第二十四阶段.md`、`docs/FinSight-PostgreSQL-Agent运行时第二十五阶段.md` 和 `docs/FinSight-PostgreSQL主题运行时第二十六阶段.md`。

## 启动 FastAPI 的 pgvector 后端

启用 `pgvector` 检索或 PostgreSQL 调度状态前，必须先确认 `pg_isready` 接受连接。数据库未运行时，FastAPI 无法完成这些后端的初始化，Next.js 也会因 8100 不可用而返回错误；不得通过伪造成功状态或静默切换后端掩盖。统一 Store 默认每次连接超时 5 秒（可设 1–60 秒），超时会明确抛出 `ConnectionTimeout`；应用包含多个初始化时总耗时可能超过单次超时。详见 `docs/FinSight-PostgreSQL连接超时第二十一阶段.md`。

```bash
FIP_FINSIGHT_RETRIEVAL_BACKEND=pgvector \
FIP_FINSIGHT_PG_DSN=postgresql://postgres@127.0.0.1:5433/finsight \
PYTHONDONTWRITEBYTECODE=1 \
./.venv/Scripts/python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8100
```

验证：

```bash
curl "http://127.0.0.1:8100/api/finsight/retrieval/status"
curl --get "http://127.0.0.1:8100/api/finsight/retrieval/search" \
  --data-urlencode "q=人工智能+制造专项行动" --data-urlencode "top_k=5"
```

默认未设置后端时为 `file`，可显式保留原文件检索兼容配置。只有 `pgvector` 才表示使用 PostgreSQL 距离计算。RSS 定时采集独立配置，默认关闭；需要时增加 `FIP_FINSIGHT_SCHEDULE_ENABLED=true` 和可选的 `FIP_FINSIGHT_COLLECT_INTERVAL_MINUTES=60`，详见 `docs/FinSight-RSS定时调度第十一阶段.md`。调度状态默认 SQLite，另设 `FIP_FINSIGHT_SCHEDULER_STORE=postgres` 才使用 PostgreSQL，实际后端由 `/api/finsight/scheduler/status` 的 `storage_backend` 返回，详见 `docs/FinSight-PostgreSQL调度运行时第十三阶段.md`。简报默认 SQLite，另设 `FIP_FINSIGHT_BRIEFING_STORE=postgres` 才使用 PostgreSQL，详见 `docs/FinSight-PostgreSQL简报运行时第二十四阶段.md`。Agent 会话与工具日志默认 SQLite，另设 `FIP_FINSIGHT_AGENT_STORE=postgres` 才使用 PostgreSQL，详见 `docs/FinSight-PostgreSQL-Agent运行时第二十五阶段.md`。主题定义、关联与构建批次默认 SQLite，另设 `FIP_FINSIGHT_TOPIC_STORE=postgres` 才使用 PostgreSQL，详见 `docs/FinSight-PostgreSQL主题运行时第二十六阶段.md`。

## 日常检查

```bash
./.postgres/pgsql/pgsql/bin/psql.exe \
  -h 127.0.0.1 -p 5433 -U postgres -d finsight \
  -c "SELECT (SELECT COUNT(*) FROM news) AS news_count,(SELECT COUNT(*) FROM news_embeddings) AS vector_count,(SELECT extversion FROM pg_extension WHERE extname='vector') AS pgvector_version;"
```

当前验收：289 条新闻、289 条向量、pgvector 0.8.6。若后续采集产生新记录，应先重建文件索引再执行迁移，并以实际统计为准。

## 部署限制

- `postgres + trust` 仅适用于回环地址，禁止公网暴露。
- 调度状态、简报、Agent 会话日志与主题已真实切换 PostgreSQL，其余业务 Repository 仍使用 SQLite；当前 24 张业务表均已登记，其他 16 张表通过显式迁移同步，旧 `platform.db` 尚未迁移，没有双写或持续同步。
- 社区非官方 pgvector 构建只在本机使用，生产前需另行审查来源、许可和升级策略。
- 当前环境没有 Docker/docker-compose，未编写或宣称通过容器部署验收；系统服务、备份恢复和正式部署方案仍未提供。
