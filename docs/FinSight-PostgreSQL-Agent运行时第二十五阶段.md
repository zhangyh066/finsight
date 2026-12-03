# FinSight PostgreSQL Agent 运行时第二十五阶段

验收日期：2026-12-03。

## 1. 实际交付

完成第三个 PostgreSQL 业务 Repository 纵切：**受限 Agent 会话与工具日志现在可以显式使用 PostgreSQL 读写**。

- 新增 `PostgresAgentRepository`，实现 `start / log / finish / get / list / tool_logs` 完整生命周期。
- running 会话不返回半成品，完成后才能查询；工具日志按 sequence 和自增 ID 排序。
- `FIP_FINSIGHT_AGENT_STORE` 支持 `sqlite / postgres`，默认仍为 sqlite。
- `agent_sessions` 与 `agent_tool_logs` 作为一组进行迁移跳过和分叉检查。
- PostgreSQL 新会话、同会话不同 JSON 或新增工具日志都会阻止未配置的 SQLite 迁移覆盖。
- 不改变 Agent 工具选择、证据校验、回答模板、检索和事件逻辑。

实现位于 `app/finsight/agent_store.py`、`app/main.py`、`app/config.py`、`app/finsight/postgres_migration.py` 和 `scripts/finsight_migrate_business_postgres.py`。

## 2. 配置

```bash
FIP_FINSIGHT_SCHEDULER_STORE=postgres \
FIP_FINSIGHT_BRIEFING_STORE=postgres \
FIP_FINSIGHT_AGENT_STORE=postgres \
FIP_FINSIGHT_RETRIEVAL_BACKEND=pgvector \
./.venv/Scripts/python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8100
```

三后端业务迁移使用同样三个变量。跳过表为 `scheduler_state`、`briefings`、`agent_sessions`、`agent_tool_logs`，其余 13 张 SQLite 权威表继续逐行核验。

## 3. 自动化测试

新增 6 项测试：

- SQLite/PostgreSQL 会话开始、日志、完成、查询、列表和工具轨迹契约一致。
- 未初始化会话不能 finish。
- schema 初始化与 JSON 文本读取。
- 四张运行表一起跳过，运行数据不变。
- PostgreSQL 新会话阻止未配置迁移。
- PostgreSQL 新工具日志阻止未配置迁移。

测试中的 Fake Connection 初次未模拟 JSONB 解码，已修正为返回字典/列表后重跑；不是生产代码绕过校验。最终相关测试 27 项通过，全量回归：**228 passed in 28.58s**，原 222 项继续通过。

## 4. 真实多工具问答

使用 PostgreSQL Agent 存储执行：

```text
国家统计局1—10月份工业企业利润有哪些相关事件？
```

结果：

- session_id：`f16c2e9a77f2485caaabca4ca6cb82d4`。
- status=available。
- 工具轨迹：`search_news → search_events → get_event_detail`。
- 返回 3 条证据，事件为 `event:05ce2954b10e45c1a6b51564`。
- 可通过 session 和 tools API 回放相同 3 个工具调用。

另一次 AI 产业问题 session `ef0e035c236e48d5be6bab87e54bd200` 使用 1 个工具，返回 3 条新闻线索。第一次 curl 中文 JSON 请求因 Windows 编码返回 400，改用项目现有 httpx 以 UTF-8 JSON 提交后才完成推理，未把编码错误当成 Agent 成功。

数据库直接检查：

| 存储 | 会话 | 工具日志 |
|---|---:|---:|
| PostgreSQL | 24 | 38 |
| SQLite | 22 | 34 |

PostgreSQL 新增会话 ef0e... 为 1 条日志、f16c... 为 3 条日志；SQLite 不包含多工具测试会话，证明没有双写。

带三后端配置的业务迁移：

- 13 张 SQLite 权威表逐行核验 **1,787 行**。
- 跳过 `scheduler_state`、`briefings`、`agent_sessions`、`agent_tool_logs`。
- 遗漏 `FIP_FINSIGHT_AGENT_STORE=postgres` 时，迁移以退出码 1 拒绝。
- PostgreSQL 仍保持 24 个会话和 38 条工具日志。

## 5. 当前限制

- 这是调度、简报和 Agent 三个 Repository 的 PostgreSQL 运行时切换；其他业务 Repository 仍使用 SQLite，旧 `platform.db` 未迁移。
- 其他 13 张表仍靠显式迁移同步，没有双写或持续同步。
- Agent 仍是受限工具协调者，不使用外部 LLM；PostgreSQL 切换不提高回答准确率，也不产生人工 RAG 评估。
- 会话可回放证明调用被真实记录，不等于每条结论已经得到独立事实验证。
