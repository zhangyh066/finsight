# FinSight RSS 定时调度第十一阶段

验收日期：2026-11-27。

## 1. 实际交付

新增 `APScheduler 3.11.3` 定时采集，复用已有 `FinSightIngestionService`、三个固定 RSS 来源和 SQLite 新闻 Repository，不重写采集逻辑。

- 调度默认关闭；只有 `FIP_FINSIGHT_SCHEDULE_ENABLED=true` 才随 FastAPI 生命周期启动。
- 默认每 60 分钟运行一次，允许 5–1440 分钟；时区为 `Asia/Shanghai`。
- 首次定时运行安排在启动后的一个完整间隔，不在服务启动时立即抓取。
- 单批次内按 `stats_zxfb → stats_sjjd → chinanews_finance` 顺序采集，不接受任意 URL。
- `coalesce=true`、`max_instances=1`、`misfire_grace_time=300`，另有非阻塞锁防止手动和定时批次重入。
- 定时运行遇到未完成的批次会跳过；并发手动运行返回 409。
- 调度只采集 RSS，不自动执行 FinCUGE、Embedding、pgvector 迁移、主题构建、事件确认或 EFDW 写入。
- FastAPI shutdown 会停止调度器；停止定时任务不会冒充取消一个正在执行的手动批次。

实现位于 `app/finsight/scheduler.py`、`app/finsight/scheduler_store.py`、`app/finsight/router.py` 和 `app/main.py`。

## 2. 配置与启动

```bash
cd /d/financial-intelligence-platform
FIP_FINSIGHT_SCHEDULE_ENABLED=true \
FIP_FINSIGHT_COLLECT_INTERVAL_MINUTES=60 \
FIP_FINSIGHT_RETRIEVAL_BACKEND=pgvector \
PYTHONDONTWRITEBYTECODE=1 \
./.venv/Scripts/python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8100
```

不设置调度变量时，`enabled=false`、`running=false`，不会创建后台调度线程。手动批次仍可使用。

调度使用单个 FastAPI 进程。不得用多个 uvicorn worker 同时运行同一新闻库的定时任务；多实例部署需要独立调度进程或分布式锁，目前未实现。

## 3. API

| API | 方法 | 行为 |
|---|---|---|
| `/api/finsight/scheduler/status` | GET | 返回启用状态、线程调度状态、批次锁、间隔、固定 feed、下次运行时间、最近状态和累计执行次数 |
| `/api/finsight/scheduler/run` | POST | 同步执行一次全部启用 feed 的手动采集，即使定时调度关闭也可使用 |
| `/api/finsight/scheduler/start` | POST | 启动调度；未启用配置时返回 403；重复启动不重复注册 job |
| `/api/finsight/scheduler/stop` | POST | 停止后台调度并清空下次运行时间；重复停止安全 |

手动批次重入返回 409。配置未注入调度器的旧测试工厂保持兼容，对应路由返回 503。

`SchedulerRunResult` 保存批次 ID、手动/定时触发方式、起止时间、状态、真实 `CollectionRun` 明细、新增/更新/未变数量、错误和耗时。`partial` 表示至少一个来源有部分可用结果或明确的采集限制，不能解释为全部成功。

## 4. 状态持久化与恢复

`data/finsight.db` 新增单行 `scheduler_state`：累计实际开始批次数和最近批次 JSON。每个来源的完整历史仍在 `collection_runs`，不会因为只保留最近批次摘要而丢失。

- `run_count` 是已开始批次数，不是成功批次数。
- 异常写为 `partial/error`，不会写成成功。
- 进程异常中断后若最近状态停在 `running`，状态接口明确提示该批次不能视为成功。
- 停止后 `enabled` 仍表示进程配置是否允许调度，`running` 才表示当前调度器是否运行。
- 该状态表仍属于 SQLite；本次没有把其他业务表迁入 PostgreSQL。

## 5. 测试

新增 `tests/test_finsight_scheduler.py`，共 12 项测试用例，覆盖：

- 默认关闭时手动采集、重复采集幂等和状态持久化。
- 禁用启动返回 403，手动 API 仍可运行。
- 重复启动、下次运行时间和停止清理。
- 真实 APScheduler 后台线程触发一次测试采集并干净停止。
- 手动/定时并发防重入。
- 单来源失败为 `partial`，全部失败为 `error`。
- 非法间隔和进程中断留下的 `running` 状态。

全量回归命令：

```bash
PYTHONDONTWRITEBYTECODE=1 ./.venv/Scripts/python.exe -m pytest -q -p no:cacheprovider
```

实际结果：**176 passed in 20.32s**，原 164 项测试继续通过。

## 6. 真实 RSS 验收

FastAPI 实际以 `enabled=true`、60 分钟间隔和 pgvector 后端启动，状态返回 `running=true`，固定 feed 为三个已配置来源。重复 `/start` 的 `next_run_at` 不变，`/stop` 后为 `running=false`，再次启动生成新的下一次运行时间。

### 首次手动批次

批次：`schedule:20261127064818109530`，耗时 5,900 ms，状态 `partial`。

| feed | HTTP | 返回 | 接受 | 新增 | 未变 | 跳过 | 状态 |
|---|---:|---:|---:|---:|---:|---:|---|
| `stats_zxfb` | 200 | 500 | 100 | 0 | 100 | 400 | partial |
| `stats_sjjd` | 200 | 500 | 100 | 0 | 100 | 400 | partial |
| `chinanews_finance` | 200 | 30 | 30 | 10 | 20 | 0 | available |
| **合计** | | | **230** | **10** | **220** | **800** | **partial** |

国家统计局两个 feed 的 `partial` 是因为各返回 500 条、当前配置只处理前 100 条，不是网络失败。中国新闻网财经新增 10 条真实记录，新闻总数从 230 增至 **240**。这些新增记录均保留真实 URL、发布时间和 feed 摘要，没有伪造新闻。

只读审计确认 240 个唯一 news_id、240 个唯一规范化 URL、240 个不同正文哈希，缺少标题/内容/发布时间的记录均为 0。这里的内容完整只表示 feed 字段非空，不表示完整正文或信息代表性。

### 重复手动批次

批次：`schedule:20261127064907743271`，耗时 5,407 ms，状态 `partial`。三个来源分别为 100、100、30 条 `unchanged`，新增 0、更新 0；新闻总数保持 **240**。

最终状态为 `enabled=true`、`running=true`、`run_in_progress=false`、`run_count=2`。生产服务未等待完整 60 分钟，因此这里只证明真实调度已注册并可启停，不宣称已观察到生产定时回调；APScheduler 的真实后台回调已由独立测试执行验证。

## 7. 新记录后的检索一致性

首次新增 10 条后、索引重建前，检索状态正确返回 `stale/current=false`，没有静默使用旧索引。随后显式执行：

```bash
PYTHONPATH=. ./.venv/Scripts/python.exe scripts/finsight_build_index.py
PYTHONPATH=. ./.venv/Scripts/python.exe scripts/finsight_migrate_postgres.py
PYTHONPATH=. ./.venv/Scripts/python.exe scripts/finsight_build_topics.py
```

实际结果：

- BGE CPU 文件索引：240 条、512 维，`llm_called=false`。
- 当前 manifest：`d8d79bfd7304f088b3de959c3a44d7a200786795c6aef69336e53ec0555b6e00`。
- PostgreSQL：240 条新闻、240 条向量，样本最近邻与自身 news_id 相同，余弦相似度 1.0。
- pgvector 检索状态：`available/current=true`，文档数 240。
- 主题：处理 240 条，新增 11 条关联、保留 246 条，合计 **257** 条真实字面别名关联。

## 8. 尚未自动完成的处理与限制

- 新增 10 条没有自动调用 FinCUGE。当前为 **230 条完整分析、0 条部分分析、10 条未分析**，仍是 690 次成功任务、0 次调用错误。
- 仍没有人工真值，`evaluation_status=unlabeled`、`macro_f1=null`，不能宣称情绪或分类准确率达标。
- 候选事件和今日简报没有自动重建；原有 200 条候选与 1 个开发复核事件仍是此前 230 条快照的结果，不能称为覆盖全部 240 条。
- 自动索引和自动模型处理没有被偷偷加入定时任务。若定时批次产生新记录，检索会先显示过期，运维者必须显式执行后续处理。
- 调度只覆盖三个来源的 feed 摘要，不代表全网新闻、完整正文、独立事实验证或市场热度。
- 尚未提供多实例锁、公网鉴权、系统服务、Docker Compose 或自动失败告警。
