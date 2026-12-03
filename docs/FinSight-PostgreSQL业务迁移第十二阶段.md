# FinSight PostgreSQL 业务迁移第十二阶段

验收日期：2026-11-27。

## 1. 本次范围

已将 `data/finsight.db` 的 **17 张业务表、1,498 行**复制到本机 PostgreSQL，并在事务提交前完成逐表逐行核验。

本次包含：新闻完整字段、新闻历史版本、采集记录、FinCUGE 结果与批次、事件候选与已复核事件、主题与关联、简报、Agent 会话与工具日志、RSS 调度最近状态。

明确不包含：

- 旧 `data/platform.db` 企业材料、企业事件与来源组，仍待独立迁移。
- `news_embeddings` 和 `index_metadata`，它们继续由既有 `scripts/finsight_migrate_postgres.py` 维护，不计入本次 1,498 行。
- API 业务读写切换。当前运行时仍使用 SQLite，没有双写，也没有宣称 PostgreSQL 已成为业务主库。

实现位于：

- `app/finsight/postgres_business.py`：PostgreSQL 表结构、17 张表的字段/主键/JSON/时间契约。
- `app/finsight/postgres_migration.py`：只读快照、参数化迁移、序列同步与逐行核验。
- `scripts/finsight_migrate_business_postgres.py`：实际迁移入口。
- `app/finsight/pgvector_store.py`：初始化完整 FinSight 业务表结构，并补齐新闻处理状态、发布时间精度和重复关联字段。

## 2. 迁移与回滚约束

1. SQLite 使用 `mode=ro`、`query_only=ON` 和显式只读事务，保证同一快照读取全部表。
2. 发现未登记的 SQLite 业务表会在连接 PostgreSQL 前终止，避免新版本表被静默遗漏。旧版本缺少的已登记表按零行处理并明确标记。
3. 所有表名和字段来自固定契约；新闻正文、JSON、时间和错误信息全部使用 SQL 参数，不拼接进 SQL。
4. 按原主键 `ON CONFLICT DO UPDATE`，保留复合主键、原始 JSON、历史记录和来源 ID。
5. `news_revisions`、`finsight_event_revisions`、`agent_tool_logs` 保留原整数 ID，并同步 PostgreSQL identity 序列。
6. 目标表在同一事务内重新读取，与来源逐行比较。JSON 按解析后的值比较，时间统一核验为带时区的 UTC。
7. 行数或内容不一致、缺少时区、JSON 无效、外键冲突都会抛出错误并回滚，不返回成功报告。
8. 本迁移采用非破坏式 UPSERT，不擅自删除 PostgreSQL 多余数据；如果目标出现来源中不存在的多余行，精确行数核验会失败并要求处理。

## 3. 使用方式

先确保 PostgreSQL/pgvector 可用，再执行：

```bash
cd /d/financial-intelligence-platform
PYTHONPATH=. ./.venv/Scripts/python.exe scripts/finsight_migrate_business_postgres.py
```

使用 `FIP_FINSIGHT_PG_DSN` 指定数据库，默认 `postgresql://postgres@127.0.0.1:5433/finsight`。命令输出每张表的行数、SHA-256 和 `exact_ordered_rows` 核验结果。

SQLite 业务写入仍可能在迁移后继续发生，因此输出代表一次只读快照，不是永久同步状态。产生新新闻、分析、事件、主题、简报、Agent 或调度记录后，需要重新执行本迁移；当前没有自动双写。

## 4. 自动化测试

新增 `tests/test_finsight_business_migration.py` 5 项测试：

- 17 张表全部字段和主键与当前 SQLite 契约一致。
- 未登记来源表在接触 PostgreSQL 前失败。
- 重复迁移保持相同行数和摘要，正文与标题只作为 SQL 参数传递。
- 目标缺行时返回错误而不是成功。
- 无时区时间被拒绝。

全量回归：

```text
181 passed in 21.53s
```

原 176 项测试继续通过。测试夹具仅使用临时目录，不作为真实金融数据。

## 5. 真实迁移结果

首次与第二次真实迁移均返回 `status=available`、`table_count=17`、`migrated_row_count=1498`，各表行数与 SHA-256 完全一致。

| 表 | 行数 | 迁移后 SHA-256 |
|---|---:|---|
| news | 240 | `ba33794eca3f6c899abbfd8c6c2f683fc3343ce48cb94a58a1ad5f11bb1dc1db` |
| news_revisions | 0 | `4f53cda18c2baa0c0354bb5f9a3ecbe5ed12ab4d8e11ba873c2f11161202b945` |
| collection_runs | 15 | `00aff7d845b253493d2b83a8b180451867f3646e8f610987193aa531c2bb3069` |
| news_analysis | 690 | `c0daea4b9bd335a42fbc51c3ae7d867a35c0c2a0e02c6def30b444d295207c61` |
| analysis_runs | 18 | `96d662b626fee8ac8e5c3411374bb8ceaf7b85b52a21de4d76c854c681784d3b` |
| event_candidates | 200 | `952fd319cb27800f809d74dd35e7ec17146626ccf10ef4b2a3dad4f708937cd5` |
| candidate_runs | 2 | `0bf4e4cc57a755209ce641dea53e62c64e9bb8abf7caf2b289411f775dc1f1c9` |
| finsight_events | 1 | `86a40d72172abd764a57c4d9fc4570aa2c652dd39c3af806e575eda663b64b44` |
| finsight_event_members | 2 | `bde5f87f89fd7536a51acbe880bd597e081e46f46db50617e9b6addd6bc1bb65` |
| finsight_event_revisions | 0 | `4f53cda18c2baa0c0354bb5f9a3ecbe5ed12ab4d8e11ba873c2f11161202b945` |
| topics | 9 | `e93ee08019fa7be73dccba6cac646ae3e0afb050c1263e60d1c157ca81603c7e` |
| news_topics | 257 | `956539322bbc5a04e0820b24291b65b73c6bca9584d4fd0b7789199cd2d82f8c` |
| topic_runs | 5 | `0bab57882730bbe6418dbf0a5789507e9852b71566b62da3a64a769d4cd932d3` |
| briefings | 2 | `8c11801ab3b0bbf6cf73518a728342208857f31a0bda2a19181955e619bc7a6f` |
| agent_sessions | 22 | `3966bdd8f2a6709f937ffb033d9b91fd163e538f6615936e6fa062137b56510e` |
| agent_tool_logs | 34 | `e9de53fd8e9e3092102e747b025b1b8ea49e4b923fede98b529039c6052239c4` |
| scheduler_state | 1 | `9b7126a72c0bffbb663a1b594a5c427e71b68df802450481f8d8085f5bc410cb` |
| **合计** | **1,498** | |

自增序列实际检查：

- `agent_tool_logs`：`last_value=34`、`is_called=true`，下一次不会从 1 开始碰撞。
- `finsight_event_revisions`：`last_value=1`、`is_called=false`。
- `news_revisions`：`last_value=1`、`is_called=false`。

PostgreSQL 同时保留此前已迁移的 240 条新闻、240 条 512 维向量和当前索引元数据。此次没有新增或修改金融事实、FinCUGE 输出、事件判断或模型准确率。

## 6. 尚未完成

- 业务 Repository 的 PostgreSQL 实现与显式后端切换尚未完成，API 仍读取和写入 SQLite。
- 没有双写或持续同步，后续真实写入后必须重跑迁移才能更新 PostgreSQL 副本。
- 旧 `platform.db` 尚未迁移，不能把本次结果称为整个平台全部业务数据已迁移。
- 新增 10 条新闻仍待 FinCUGE 分析；人工真值和 Macro-F1 仍未建立。
- 正式部署仍需备份恢复、迁移回滚演练、数据库权限、密钥管理和多实例并发方案。
