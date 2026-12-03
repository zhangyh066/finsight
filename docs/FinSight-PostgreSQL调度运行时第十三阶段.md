# FinSight PostgreSQL 调度运行时第十三阶段

验收日期：2026-11-27。

## 1. 本次交付

在上一阶段“业务数据复制到 PostgreSQL”的基础上，完成第一个真实业务 Repository 运行时切换：**RSS 调度状态现在可以显式使用 PostgreSQL 读写**。

- 新增 `PostgresSchedulerRepository`，与 SQLite 版本同样提供 `begin / finish / snapshot`。
- `FIP_FINSIGHT_SCHEDULER_STORE` 支持 `sqlite / postgres`，默认仍为 `sqlite`，旧部署不变。
- `GET /api/finsight/scheduler/status` 新增 `storage_backend`，直接展示实际 Repository，而不是只显示环境配置。
- PostgreSQL `begin` 在事务内原子递增 `run_count`；`finish` 找不到初始化状态时会报错，不伪造完成记录。
- 其他新闻、分析、事件、主题、简报和 Agent Repository 仍使用 SQLite；本次不是全平台数据库切换。

实现位于 `app/finsight/scheduler_store.py`、`app/finsight/scheduler.py`、`app/finsight/models.py` 和 `app/main.py`。

## 2. 启动方式

```bash
cd /d/financial-intelligence-platform
FIP_FINSIGHT_SCHEDULE_ENABLED=true \
FIP_FINSIGHT_COLLECT_INTERVAL_MINUTES=60 \
FIP_FINSIGHT_SCHEDULER_STORE=postgres \
FIP_FINSIGHT_RETRIEVAL_BACKEND=pgvector \
PYTHONDONTWRITEBYTECODE=1 \
./.venv/Scripts/python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8100
```

已有 SQLite 调度记录应先通过 `scripts/finsight_migrate_business_postgres.py` 迁移，再切换后端。本次切换前，两种存储均为 `run_count=2`、`run_id=schedule:20261127064907743271`。

未设置 `FIP_FINSIGHT_SCHEDULER_STORE` 时继续使用 SQLite。该设置只控制调度状态，不改变 RSS 新闻入库位置，也不启用 FinCUGE。

## 3. 防止迁移覆盖运行时状态

调度使用 PostgreSQL 后，SQLite 中的 `scheduler_state` 仍是旧快照。业务迁移脚本提供两层保护：

1. 当 `FIP_FINSIGHT_SCHEDULER_STORE=postgres` 时，自动跳过 `scheduler_state`，同步其余 16 张 SQLite 权威业务表，报告 `runtime_backend=mixed` 和 `runtime_postgres_tables=[scheduler_state]`。
2. 即使忘记设置该变量，迁移器也会比较双方 `run_count` 和最近 `run_id`。如果 PostgreSQL 状态较新或已经分叉，迁移在写入任何业务表之前失败，不覆盖 PostgreSQL。

PostgreSQL 调度后端下应始终使用：

```bash
FIP_FINSIGHT_SCHEDULER_STORE=postgres PYTHONPATH=. \
  ./.venv/Scripts/python.exe scripts/finsight_migrate_business_postgres.py
```

如果从 PostgreSQL 切回 SQLite，并产生更新的 SQLite 调度状态，则 SQLite 计数更大时允许按正常迁移同步。相同或更小计数下的不同批次会被视为分叉并要求处理，不自动猜测权威来源。

## 4. 自动化测试

新增 8 项测试，覆盖：

- SQLite/PostgreSQL Repository 的 begin、finish、snapshot 契约一致。
- 已有计数原子递增、空状态、JSONB/JSON 文本读取。
- 未初始化状态不能 finish。
- 状态接口明确返回 `storage_backend=postgres`。
- 迁移跳过 PostgreSQL 调度表，其他表仍精确迁移。
- 非法跳过表名被拒绝。
- PostgreSQL 调度状态较新或分叉时，在新闻等业务表写入前拒绝迁移。

最终全量回归：**189 passed in 21.01s**。原 181 项测试继续通过。

## 5. 真实 PostgreSQL 读写验收

FastAPI 重启后，状态接口返回：

- `storage_backend=postgres`。
- `enabled=true`、`running=true`。
- 切换前继承 `run_count=2`。

随后通过 `POST /api/finsight/scheduler/run` 执行真实批次：

| 项目 | 实际结果 |
|---|---|
| run_id | `schedule:20261127072029464631` |
| 状态 | partial（国家统计局 feed 前 100 条限制） |
| 耗时 | 5,492 ms |
| 新增 | 13 |
| 更新 | 1 |
| 未变 | 216 |
| 新闻总数 | 240 → **253** |
| PostgreSQL run_count | 2 → **3** |
| SQLite run_count | 保持 **2** |

这证明调度状态实际写入 PostgreSQL，而不是双写或继续写 SQLite。RSS 新闻仍由现有 SQLite Ingestion 保存，边界没有混淆。

## 6. 真实迁移保护验收

新记录出现后，先显式完成后续处理：

- BGE 文件索引与 pgvector 更新至 **253 条、253 个 512 维向量**。
- 当前 manifest：`bc40ee574de5fa74e1bd75057ec41d9dd9f98af5022d7384aac7bc17342ff82d`。
- 最近邻 news_id 与自身一致，余弦相似度 1.0。
- 主题处理 253 条，关联从 257 增至 **270**。

随后执行带 `FIP_FINSIGHT_SCHEDULER_STORE=postgres` 的业务迁移：

- `table_count=16`，明确跳过 `scheduler_state`。
- 其余表迁移并逐行核验 **1,528 行**。
- 其中 news=253、news_revisions=1、collection_runs=18、news_analysis=690、news_topics=270、topic_runs=6。
- PostgreSQL 业务表总计为 1,529 行，即这 1,528 行加 PostgreSQL 自己维护的 1 行调度状态；向量与索引元数据另计。

另外实际执行了不带后端变量的迁移命令：按预期以退出码 1 拒绝，错误为“PostgreSQL 调度状态较新或已分叉，禁止用 SQLite 覆盖”。再次执行带保护变量的迁移返回 available，PostgreSQL 仍保持 `run_count=3` 和原 run_id。

首次保护命令的父进程输出读取曾遇到 Windows GBK 解码错误；改为显式 UTF-8 后重跑才形成上述验收结论，没有把脚本解码失败当作保护通过。

## 7. 当前边界

- 这是**调度状态单 Repository**的 PostgreSQL 运行时切换，其他业务 Repository 仍使用 SQLite。
- 其他 16 张表仍靠显式迁移同步，不是持续双写；后续发生变化时需要重跑带保护配置的迁移。
- 旧 `platform.db` 仍未迁移，不能称为全平台 PostgreSQL 化。
- 当前 253 条新闻中，230 条完整分析、23 条待分析，当前有效任务仍为 690 次、调用错误 0；没有自动补跑 FinCUGE。
- 更新的 1 条新闻原本就在待分析集合中，因此没有使既有完整分析失效。
- 仍无人工真值，`macro_f1=null`；候选事件、简报和模型准确率没有因数据库切换而提高。
- 下一阶段仍需逐个实现其他 PostgreSQL Repository，并为每个运行时表提供同样的迁移所有权保护。
