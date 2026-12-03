# FinSight 一键维护刷新第二十阶段

验收日期：2026-12-03。

## 1. 实际交付

新增显式维护命令，将原先需要逐条执行的后续处理串成有失败边界的流程：

```bash
FIP_FINSIGHT_SCHEDULER_STORE=postgres PYTHONPATH=. \
  ./.venv/Scripts/python.exe scripts/finsight_refresh.py
```

固定顺序：

1. `finsight_analyze.py --all-pending --chunk-size 20 --max-batches 50`
2. `finsight_build_index.py`
3. `finsight_migrate_postgres.py`
4. `finsight_build_topics.py`
5. `finsight_detect_events.py`
6. `finsight_migrate_business_postgres.py`

实现位于 `app/finsight/maintenance.py` 和 `scripts/finsight_refresh.py`。

本命令**没有接入 RSS 定时调度器**。FinCUGE 仍只复用原单 GPU 实例并串行执行；有待分析新闻时必须先恢复 7860 原服务，无待分析新闻时不会调用模型。若简报也使用 PostgreSQL 运行时，还需同时设置 `FIP_FINSIGHT_BRIEFING_STORE=postgres`；若 Agent 会话日志也使用 PostgreSQL，还需设置 `FIP_FINSIGHT_AGENT_STORE=postgres`；若主题也使用 PostgreSQL，还需设置 `FIP_FINSIGHT_TOPIC_STORE=postgres`，使最后的业务迁移跳过对应运行表，配置示例见 `docs/FinSight-PostgreSQL简报运行时第二十四阶段.md`、`docs/FinSight-PostgreSQL-Agent运行时第二十五阶段.md` 和 `docs/FinSight-PostgreSQL主题运行时第二十六阶段.md`。

## 2. 成功与失败契约

刷新器不仅检查进程退出码，还验证实际结果：

- 分析：未分析和部分分析必须为 0，所有批次必须为 available。
- 索引：必须 `status=available` 且 `current=true`。
- pgvector：迁移必须 available，最近邻 news_id 必须匹配。
- 主题：批次必须 available 且 errors 为空。
- 事件候选：允许 available/partial，但 errors 必须为空；partial 保留待人工核查和截断边界。
- 业务迁移：必须 available 且逐行核验通过。

任一失败都会：

- 返回 `status=error`、`completed=false`。
- 记录失败步骤、耗时和错误。
- 停止后续步骤，进程退出码为 1。
- 提示修复后从头重跑，不把前一部分步骤包装成完整成功。

子进程使用固定脚本和参数、明确超时、UTF-8 输出及 JSON 校验，不经过 shell，不接受任意 URL 或任意脚本。PostgreSQL 调度后端下继续使用既有 `FIP_FINSIGHT_SCHEDULER_STORE=postgres`，业务迁移自动跳过运行中的 scheduler_state。

## 3. 自动化测试

新增 5 项测试：

- 六步按固定顺序执行，事件 partial 不伪装成 available。
- 有待分析新闻时在索引前停止。
- 数据库进程失败保留错误且不执行后续步骤。
- 索引过期时阻止向量迁移。
- 非 JSON 输出不能作为成功。

最终全量回归：**211 passed in 24.90s**，原 206 项测试继续通过。

## 4. 真实维护验收

为避免维护期间 RSS 改变输入，先通过 API 停止定时触发，完成后恢复。调度配置和 PostgreSQL 存储后端不变，恢复后 `running=true`。

真实命令在约 **11.5 秒**内完成全部六步：

| 步骤 | 状态 | 实际结果 |
|---|---|---|
| analysis | available | requested_count=0、task_success_count=0；253/253 已分析，无新模型调用 |
| index | available | already_current，253 条、512 维、llm_called=false |
| vector | available | 253 个向量，最近邻匹配自身 news_id，余弦相似度 1.0 |
| topics | available | 主题构建完成，无错误 |
| events | partial | 31,878 对检查，新增候选 0、existing=200、errors=[] |
| business | available | 16 张 SQLite 权威表逐行核验 1,622 行，跳过 scheduler_state |

当前 manifest 保持：

`bc40ee574de5fa74e1bd75057ec41d9dd9f98af5022d7384aac7bc17342ff82d`

整体结果为 `status=partial`、`completed=true`，原因仅为事件候选仍需人工核查且每轮最多保存前 200 条，不是采集、模型、索引或迁移失败。

真实空分析批次：`7ef6895b931547d6b802d8dc52ba17b8`，真实事件检测批次：`803ab2c7415d4042a1bf331e053b6e0b`。

## 5. 数据一致性检查

维护后：

| 项目 | 数量 |
|---|---:|
| 新闻 | 253 |
| 当前有效 FinCUGE 结果 | 759 |
| analysis_runs | 22 |
| 候选 | 217 |
| candidate_runs | 5 |
| 主题关联 | 270 |
| topic_runs | 7 |
| 已确认事件 | 1 |

新闻数、759 次有效模型任务和候选数均未因维护重复增加。PostgreSQL 调度状态仍为 `run_count=3` 和原 run_id，没有被业务迁移覆盖。

## 6. 使用边界

- 建议维护前停止定时采集，完成后恢复，避免输入在流程中途变化；命令当前不直接控制调度启停。
- 新采集新闻仍需显式运行本命令；没有实现采集后自动模型和索引联动。
- 如果 FinCUGE 不可用且存在待分析新闻，命令会在第一步失败，不会继续构建一个看似完整的后续结果。
- 维护成功不生成人工标签、模型 Macro-F1、事件聚类指标或投资结论。
- 当前仍是单进程本机维护入口，没有分布式锁、系统服务、自动告警或生产部署编排。
