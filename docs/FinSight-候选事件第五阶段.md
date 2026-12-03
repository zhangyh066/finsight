# FinSight 候选事件第五阶段：候选检测与复核时间线

验收日期：2026-11-27。

## 1. 本阶段边界

已完成：复用新闻向量矩阵的候选检测、时间/重复过滤、主体弱提示、数字与修订冲突、候选持久化、人工复核、稳定 event_id、事件时间线、历史版本和 API。

本阶段不使用 DBSCAN 自动确认事件，不输出未经标注的聚类准确率，也不把语义相似解释为同一事实。现有单企业事件模块保持不变，FinSight 使用独立事件表。

## 2. 真实候选检测

检测版本：`event-candidate-v1`
首轮 run_id：`cdb2a20730064ebaa3be372ea96f91ee`

| 指标 | 实际结果 |
|---|---:|
| 新闻对总数 | 26,335 |
| 时间窗口排除 | 22,804 |
| 重复内容对排除 | 0 |
| 文档 ID 不同提示 | 744 |
| 最终保留候选 | 200 |
| 超过上限未写入候选 | 561 |
| 自动创建事件 | 0 |

状态为 `partial`，原因是只保留语义分前 200 条，不是执行失败。候选全部带有至少一个核查信号，因此初始均为 `needs_review`，没有为了得到“干净候选”而隐藏冲突。

典型边界：连续流通领域价格周报 BGE 相似度可超过 0.99，但报告期、文档 ID 和数值不同，仍保持待核查，没有合并成同一事件。

## 3. 复核规则

候选综合使用：

- BGE 余弦相似度、标题相似度、共享主题词和 14 天时间窗口。
- 不同来源文档 ID、修订/后续标记、数字或单位差异。
- FinCUGE 主体输出的相同/不同/缺失弱提示。

这些信号不是校准置信度。候选只分为 `candidate / needs_review`；复核后才分为 `confirmed / rejected`。同一候选重复检测不覆盖审核结果。

## 4. 唯一开发复核事件

候选：`candidate:72309219d788eebb1b4b8ee9`
事件：`event:05ce2954b10e45c1a6b51564`
类型：`macro_statistics_release`
复核人：`development_review`

事件标题：2026年1—10月份全国规模以上工业企业利润数据发布与解读。

成员：

1. [国家统计局：1-10月份全国规模以上工业企业利润增长16.0%](https://www.chinanews.com.cn/cj/2026/11-27/10738531.shtml)，2026-11-27 01:32:41 UTC。
2. [国家统计局：1-10月份规模以上工业企业利润保持较快增长](https://www.chinanews.com.cn/cj/2026/11-27/10738543.shtml)，2026-11-27 01:52:00 UTC。

复核依据：两篇原始 feed 均明确引用国家统计局同一报告期数据，核心“利润同比增长16.0%”一致；第二篇增加统计师解读和行业分项，数值集合增加但没有矛盾。系统没有因 `numeric_or_unit_difference` 自动合并，而是在读取两篇原文后确认关联。

当前没有检索到同一报告期的国家统计局原始发布材料，因此事件保持两名成员，不强行包装成多来源独立验证。

## 5. 幂等与历史版本

- 重复确认同一候选返回相同 event_id。
- 事件详情包含两名成员及原始发布时间，`revision_count=0`。
- 再次执行候选检测：`new_candidate_count=0`、`existing_candidate_count=200`，审核状态保持 confirmed。
- 追加新成员时复用已有 event_id，并保存修改前版本；两个不同已确认事件不能直接合并。

事件 `first_seen_at / last_seen_at` 来自原始发布时间，`created_at / updated_at` 是平台处理时间，不能混用。

## 6. API

- `POST /api/finsight/events/candidates/detect`：检测当前索引，不自动创建事件。
- `GET /api/finsight/events/candidates`：按状态和分页查看候选及证据。
- `GET /api/finsight/events/candidates/{candidate_id}`：单条候选与审核状态。
- `GET /api/finsight/events/candidate-runs`：真实检测批次。
- `POST /api/finsight/events/review`：确认或拒绝，记录事件标题、类型、复核人和依据。
- `GET /api/finsight/events`：事件列表。
- `GET /api/finsight/events/{event_id}`：稳定事件档案、原文时间线和历史版本数。

实际事件详情：`http://127.0.0.1:8100/api/finsight/events/event:05ce2954b10e45c1a6b51564`

## 7. 测试与限制

完整回归：**139 passed**。覆盖占位符与持久化、重复检测、冲突提示、确认/拒绝、稳定 ID、追加版本、跨事件冲突、API 和过期索引。

尚未完成：

- 没有人工标注事件对/簇，不能计算聚类 Precision、Recall 或准确率。
- 目前只有 1 个开发复核事件，不代表 200 条候选都是真实事件，也不代表全量事件覆盖完成。
- 候选规则与阈值需要真实标注评估，不能凭 BGE 高分自动确认。
- 事件关联不证明事实独立、来源独立或因果关系。
- PostgreSQL/pgvector、Agent、每日简报和 Next.js 仍未实现。

## 8. 复现

```bash
PYTHONPATH=. ./.venv/Scripts/python.exe scripts/finsight_detect_events.py
```

下一阶段应先用候选和事件工具支撑有据可查的检索问答，再评估是否增加自动聚类；不能让 Agent 直接确认事实关系。
