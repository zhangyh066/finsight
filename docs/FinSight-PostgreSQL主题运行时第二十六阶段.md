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


## 6. 性能与属性回归更新

本轮保持主题定义、匹配语义、运行记录和存储接口不变，完成以下优化：

- PostgreSQL 主题关联使用类型明确的 `jsonb_to_recordset` 批量写入，并正确区分新增、重复和并发冲突。
- 一次主题构建复用一个连接；开始、关联写入和完成仍是三个独立事务，批量失败保留逐条回退。
- 有限的主题别名使用最多 256 项的有界正则缓存，避免在每条新闻上重复转义和编译。
- SQLite 使用单事务批量写入；各存储共享连接、事务和 JSONB 解码实现，向量迁移复用同一个 `upsert` 方法。

真实基准使用 **325 条真实新闻、349 次主题关联**，在独立临时 PostgreSQL schema 中执行，完成后清理临时对象。对照组使用原先的逐条写入、独立连接和未缓存别名编译，不改变原始新闻或正式业务表。

| 场景 | 原实现 | 优化后 | 加速比 |
|---|---:|---:|---:|
| 仅 349 次关联写入 | 23.6561 秒 | 0.1204 秒 | 196.5 倍 |
| 首次完整主题构建 | 23.7071 秒 | 0.1898 秒 | 124.9 倍 |
| 重复完整主题构建 | 19.4994 秒 | 0.2383 秒 | 81.8 倍 |

这些数字只代表上述本机数据、PostgreSQL 配置和主题工作流，不是全平台性能承诺，也不表示每个场景都达到 100 倍。基准不调用 FinCUGE、EFDW、MinerU 或外部 LLM。

复现命令：

```bash
PYTHONPATH=. PYTHONIOENCODING=utf-8 \
  ./.venv/Scripts/python.exe scripts/benchmark_topics.py
```

Linux/macOS 使用 `.venv/bin/python`。基准需要可访问的 PostgreSQL、现有真实新闻以及创建和删除独立 schema 的权限；CI 不依赖此本地服务。

复用后的向量迁移脚本已在临时数据库中实际完成 **313 条新闻、313 条真实索引向量**的写入和最近邻校验，没有生成替代金融数据或向量。

该轮完整回归为 **269 项后端测试**。其中 `tests/test_regression_properties.py` 使用固定版本 Hypothesis，对历史缺陷和本轮修复执行 **27 项、540 个生成案例**，覆盖连接与事务原子性、主题父行保留、过期分析与索引、来源独立性、证据引用、指定主体、重复事件、上传边界、非法模型输出、平台路径和失败停止。普通单元测试继续负责具体接口与示例，属性测试不被解释为形式化证明或模型准确率。

前端使用 Node 内置测试运行器执行 **512 个动态 ID 生成案例**，验证浏览器编码后的 ID 经路由解码后，以原始形式传递到后端，不发生二次编码。`npm test` 已加入前端 CI；不需要新增浏览器或模型服务。
