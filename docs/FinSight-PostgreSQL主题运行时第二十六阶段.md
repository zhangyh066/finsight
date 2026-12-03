# FinSight PostgreSQL 主题运行时第二十六阶段

验收日期：2026-12-03。

## 1. 实际交付

完成第四个 PostgreSQL 业务 Repository 纵切：**主题定义、新闻主题关联和主题构建批次现在可以显式使用 PostgreSQL 读写**。

- 新增 `PostgresTopicRepository`，实现关联写入、主题统计、主题新闻、相关事件 ID、原始发布时间、构建批次和列表。
- `FIP_FINSIGHT_TOPIC_STORE` 支持 `sqlite / postgres`，默认仍为 sqlite。
- 主题父定义继续使用不删除关联的 UPSERT，避免重启级联清空。
- 查询只在当前新闻 content_hash 与关联 input_hash 一致时计数，趋势仍使用原始发布时间。
- `topics / news_topics / topic_runs` 作为一组进行迁移跳过和分叉检查，新定义、新关联或新批次均受保护。
- 主题与事件仍分开，字面别名不被解释为 FinCUGE 主题模型、事件聚类或市场热度。

实现位于 `app/finsight/topic_store.py`、`app/main.py`、`app/config.py`、`app/finsight/postgres_migration.py` 和 `scripts/finsight_migrate_business_postgres.py`。

## 2. 配置

```bash
FIP_FINSIGHT_SCHEDULER_STORE=postgres \
FIP_FINSIGHT_BRIEFING_STORE=postgres \
FIP_FINSIGHT_AGENT_STORE=postgres \
FIP_FINSIGHT_TOPIC_STORE=postgres \
FIP_FINSIGHT_RETRIEVAL_BACKEND=pgvector \
./.venv/Scripts/python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8100
```

四后端业务迁移使用同样四个变量，跳过七张运行表：`scheduler_state`、`briefings`、`agent_sessions`、`agent_tool_logs`、`topics`、`news_topics`、`topic_runs`，其余 10 张 SQLite 权威表继续逐行核验。

## 3. 自动化测试

新增 6 项测试：

- 主题定义不删除父行，关联重复写入返回 false。
- 主题统计、主题新闻、相关事件 ID 和原始时间 ISO 格式。
- 构建批次 start/finish/list 生命周期。
- 七张运行表一起跳过，运行数据不变。
- PostgreSQL 新主题批次阻止未配置迁移。
- PostgreSQL 新主题关联阻止未配置迁移。

相关测试 25 项通过，全量回归：**234 passed in 29.00s**，原 228 项继续通过。

## 4. 真实 PostgreSQL 构建与查询

通过 `POST /api/finsight/topics/build` 执行：

| 项目 | 实际值 |
|---|---|
| run_id | `fc2fbd4d267640fbbadb065b9edcbea6` |
| processed_news_count | 289 |
| assignment_count | 313 |
| new_assignment_count | 0 |
| existing_assignment_count | 313 |
| errors | [] |

数据库直接检查：

| 存储 | 主题定义 | 主题关联 | 构建批次 |
|---|---:|---:|---:|
| PostgreSQL | 9 | 313 | 9 |
| SQLite | 9 | 313 | 8 |

SQLite 不包含新 run_id，证明构建日志只写 PostgreSQL，没有双写。

真实主题详情 `/topics/artificial_intelligence` 返回：

- 人工智能新闻 11 条，event_count=0。
- 2026-11-27 为 4 条，2026-12-03 为 7 条。
- 最新构建 run_id 与上述 PostgreSQL 批次一致。

带四后端配置的迁移：其余 10 张表逐行核验 **1,457 行**，跳过七张运行表。遗漏 `FIP_FINSIGHT_TOPIC_STORE=postgres` 时迁移以退出码 1 拒绝，PostgreSQL 仍保持 313 条关联和 9 个批次。

## 5. 当前限制

- 这是调度、简报、Agent 和主题四个 Repository 的 PostgreSQL 运行时切换；其他业务 Repository 仍使用 SQLite，旧 `platform.db` 未迁移。
- 其他 10 张表仍靠显式迁移同步，没有双写或持续同步。
- 主题数量和趋势只描述当前 feed 样本及字面别名命中，不表示市场热度、投资者关注度或模型分类准确率。
- 关联没有新增不代表主题覆盖完整，通用别名仍可能过宽，需要人工主题可接受率评估。
