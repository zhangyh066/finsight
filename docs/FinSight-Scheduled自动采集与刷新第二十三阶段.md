# FinSight Scheduled 自动采集与刷新第二十三阶段

验收日期：2026-12-03。

## 1. 本次验收目标

此前已验证 APScheduler 测试回调和生产服务启停，但未观察完整间隔后的真实生产自动批次。本次临时将间隔改为 5 分钟，等待真实 `trigger=scheduled` 执行，再对新增数据完成模型、索引、主题、事件候选和业务迁移，最终恢复 60 分钟配置。

未手动触发本次采集，未使用模拟新闻，未预置分析结果。

## 2. 真实 scheduled 自动批次

基线：新闻 253 条、有效 FinCUGE 结果 759 条、候选 217 条。

临时调度于 `2026-12-03T07:20:02.854269Z` 自动开始，`07:20:12.215738Z` 完成：

- run_id：`schedule:20261203072002854269`。
- `last_trigger=scheduled`。
- run_count 从 3 增至 4。
- 耗时 9,361 ms。
- 新增 36 条、更新 0 条、未变 194 条。
- last_status=partial，last_error=null；partial 来自国家统计局 feed 前 100 条限制。

新增来源分布：

| feed | 新增 | 未变 | HTTP |
|---|---:|---:|---:|
| stats_zxfb | 4 | 96 | 200 |
| stats_sjjd | 2 | 98 | 200 |
| chinanews_finance | 30 | 0 | 200 |
| **合计** | **36** | **194** | |

新闻总数从 253 增至 **289**，待分析 36 条，索引按设计变为 `stale/current=false`，没有静默使用旧索引。

只读审计确认 289 个唯一 news_id、289 个规范化 URL、289 个不同正文哈希，缺少标题、内容、发布时间的记录均为 0。内容字段非空不等于全文覆盖，feed 摘要仍有长短差异。

## 3. 真实模型与一键刷新

停止下一轮采集后，使用已恢复健康的 FinCUGE 单 GPU 服务执行 `scripts/finsight_refresh.py`。总耗时约 333 秒。

### 模型

| 批次 | 新闻 | 成功任务 | 错误 |
|---|---:|---:|---:|
| `3a751fca357f44db831a14176114cbb3` | 20 | 60 | 0 |
| `5a00dcb94fca41a3b3ff973ef32c6c92` | 16 | 48 | 0 |
| `198f6ed2cfd541618fb0e40a3a777404` | 0 | 0 | 0 |
| **合计** | **36** | **108** | **0** |

最终 289/289 新闻三项分析完整，未分析 0、部分分析 0，有效任务 **867**，历史调用错误 0。

### 索引、主题、事件与业务迁移

- BGE 文件索引：289 条、512 维、CPU、llm_called=false。
- 新 manifest：`e957843e6f2e647ac25824bb0b0798d88b6da74521774bc41f2e1a1ea935befa`。
- pgvector：289 条新闻、289 个向量，最近邻匹配自身 news_id，余弦相似度 1.0，`current=true`。
- 主题：处理 289 条，新增 43 条关联，合计 **313** 条。
- 事件候选：检查 41,616 对，新增 28 条，数据库累计 **245** 条（244 待核查、1 已确认）；不自动创建事件。
- 业务迁移：其余 16 张 SQLite 权威表逐行核验 **1,845 行**，继续跳过 scheduler_state。
- 整体 `partial/completed=true` 仅因事件候选仍需人工核查和截断，不是失败。

## 4. 恢复正式配置与测试

完成刷新后，FastAPI 恢复 `FIP_FINSIGHT_COLLECT_INTERVAL_MINUTES=60`：

- `enabled=true`、`running=true`、`storage_backend=postgres`。
- 保留真实自动批次 run_id 和 `last_trigger=scheduled`。
- run_count 保持 4，没有重复采集。

事件评估仍为 insufficient：245 条候选仅 1 条已评审，候选 Precision 和事件聚类 Precision/Recall 均为 null。

在真实刷新期间运行全量回归：**216 passed in 26.73s**。本次是运行与数据链路验收，没有新增业务代码或测试数量。

## 5. 当前边界

- scheduled 只负责 RSS 采集，后续 FinCUGE、索引、主题、候选和迁移仍需显式运行 `scripts/finsight_refresh.py`，没有暗中接入自动执行。
- 新数据后 old index 先变 stale，再经真实构建恢复 current；该顺序不能被省略。
- 36 条新增新闻成功推理不代表分类准确；Macro-F1 仍需实际人员标注。
- 候选增加不代表事件聚类效果提高，仍需要人工事件评估集。
- 三个 feed 的样本不能外推为全网舆情、企业经营全貌或市场预测。
