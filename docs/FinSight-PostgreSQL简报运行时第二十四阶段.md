# FinSight PostgreSQL 简报运行时第二十四阶段

验收日期：2026-12-03。

## 1. 实际交付

在 PostgreSQL 调度状态之后，完成第二个业务 Repository 的运行时切换：**确定性财经简报现在可以显式使用 PostgreSQL 读写**。

- 新增 `PostgresBriefingRepository`，与 SQLite 同样提供 `save / get / list`，并复用原新闻只读引用。
- `FIP_FINSIGHT_BRIEFING_STORE` 支持 `sqlite / postgres`，默认仍为 sqlite。
- 业务迁移在该后端启用时同时跳过 `scheduler_state` 和 `briefings`。
- 忘记简报后端配置时，如果 PostgreSQL 存在新增简报或同 ID 较新版本，迁移在写其他表之前拒绝，避免旧 SQLite 覆盖运行数据。
- 不改变简报确定性模板、证据生成、新闻内容或模型结果。

实现位于 `app/finsight/briefing_store.py`、`app/main.py`、`app/config.py`、`app/finsight/postgres_migration.py` 和 `scripts/finsight_migrate_business_postgres.py`。

## 2. 启动与迁移配置

```bash
FIP_FINSIGHT_SCHEDULE_ENABLED=true \
FIP_FINSIGHT_COLLECT_INTERVAL_MINUTES=60 \
FIP_FINSIGHT_SCHEDULER_STORE=postgres \
FIP_FINSIGHT_BRIEFING_STORE=postgres \
FIP_FINSIGHT_RETRIEVAL_BACKEND=pgvector \
./.venv/Scripts/python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8100
```

PostgreSQL 简报后端下执行业务迁移：

```bash
FIP_FINSIGHT_SCHEDULER_STORE=postgres \
FIP_FINSIGHT_BRIEFING_STORE=postgres \
PYTHONPATH=. ./.venv/Scripts/python.exe scripts/finsight_migrate_business_postgres.py
```

切换前原有 SQLite 与 PostgreSQL 两份简报已通过逐行核验，hash 保持 `8c11801a...`。

## 3. 自动化测试

新增 6 项测试：

- SQLite/PostgreSQL 的 save/get/list、更新和 backend 契约一致。
- 空记录与 JSON 文本读取。
- PostgreSQL 业务 schema 初始化。
- 同时跳过 scheduler_state 和 briefings，运行数据不变。
- PostgreSQL 额外简报阻止未配置迁移。
- 同 briefing_id 的较新 PostgreSQL 版本阻止未配置迁移。

相关测试 19 项通过，最终全量回归：**222 passed in 27.88s**，原 216 项继续通过。

## 4. 真实 PostgreSQL 读写验收

通过 `POST /api/finsight/briefings/generate` 生成 2026-12-03 简报：

| 项目 | 实际值 |
|---|---|
| briefing_id | `briefing:cb316224aff227ccce62bd06` |
| 状态 | partial（feed 摘要和待核查候选边界） |
| 当日材料 | 30 条，全部 chinanews_finance |
| 去重证据 | 30 条 |
| 已复核事件 | 0，明确 missing |
| 待核查候选 | 3 |
| 外部 LLM | 未使用 |

数据库直接检查：

- PostgreSQL briefings=3，包含新简报及此前两份。
- SQLite briefings=2，`sqlite_has_new_id=0`，证明没有双写。
- API list 返回 3 份，包含新 ID。
- 重复生成返回同一 briefing_id，PostgreSQL 仍为 3，没有重复记录。

使用双后端配置迁移：15 张 SQLite 权威表逐行核验 **1,843 行**，跳过 `briefings` 和 `scheduler_state`。遗漏 `FIP_FINSIGHT_BRIEFING_STORE=postgres` 时，真实迁移以退出码 1 拒绝，PostgreSQL 仍保持 3 份。

## 5. Web 端到端验收

访问 `http://127.0.0.1:3000/briefings?date=2026-12-03`：

- 页面显示同一 briefing_id。
- 当日材料 30、feed 摘要 30、待核查候选 3、已复核事件 0。
- 显示 30 条去重证据及真实来源链接。
- 没有已复核事件时明确显示缺失，不以候选替代事件档案。

截图：`docs/screenshots/18-FinSight-PostgreSQL简报.png`。

## 6. 当前限制

- 这是调度状态与简报两个 Repository 的 PostgreSQL 运行时切换；其他业务 Repository 仍使用 SQLite，旧 `platform.db` 未迁移。
- 其他 15 张表仍靠显式迁移同步，没有双写或持续同步。
- 简报为确定性证据编排，partial 不代表 PostgreSQL 写入失败，也不代表完整新闻正文或投资评级。
- Docker 和 docker-compose 当前不可用，未编写或宣称通过容器部署验收。
- 模型与事件人工指标仍未因数据库切换而改善。
