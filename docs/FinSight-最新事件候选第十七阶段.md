# FinSight 最新事件候选第十七阶段

验收日期：2026-11-27。

## 1. 本次范围

将事件候选从此前 230 条新闻快照推进到当前 **253 条新闻**。使用已经验证为 `current=true` 的 BGE 索引，manifest：

`bc40ee574de5fa74e1bd75057ec41d9dd9f98af5022d7384aac7bc17342ff82d`

本轮只生成和复核候选关联，不自动创建事件、不确认新闻事实、不重新运行 FinCUGE，也不计算没有人工真值的聚类准确率。

## 2. 基线与真实检测

检测前：

- 新闻 253 条，候选 200 条：199 条 needs_review、1 条 confirmed。
- 已确认事件 1 个、成员 2 篇。
- 两次历史 candidate_runs 仍使用旧 manifest `6e799c4a...`，与当前索引不一致。

执行：

```bash
PYTHONPATH=. ./.venv/Scripts/python.exe scripts/finsight_detect_events.py
```

首次最新检测批次：`8d155e3d228c4a39ab6f62b8cefd9f86`。

| 项目 | 实际值 |
|---|---:|
| 检查新闻对 | 31,878 |
| 新增候选 | 17 |
| 本轮已有候选 | 183 |
| 文档差异对 | 744 |
| 时间窗口排除对 | 27,082 |
| 仅保留前 200 而截断的候选 | 588 |
| 精确正文重复对 | 0 |
| 错误 | 0 |

31,878 等于 253×252÷2，证明全部当前新闻对都进入既定规则检查，而不是只检查新增新闻。

最高相似候选仍有 `different_source_document_id` 和 `numeric_or_unit_difference`。即使 semantic_score 超过 0.997、标题相似度超过 0.96，也保留 needs_review，没有自动合并。

## 3. 重复执行与持久化口径

第二次执行批次：`a5c5c807fe0047308fcafd96a579adca`。

- 同样检查 31,878 对。
- `new_candidate_count=0`。
- `existing_candidate_count=200`。
- 没有新增重复候选。

最终数据库审计：

| 项目 | 数量 |
|---|---:|
| 唯一候选记录 | 217 |
| needs_review | 216 |
| confirmed | 1 |
| 唯一新闻对 + match_version | 217 |
| candidate_runs | 4 |
| 已确认事件 | 1 |
| 事件成员 | 2 |

需要区分两个口径：

- 候选检测每次只对当前排序前 200 条执行保存，因此批次的 needs_review_count=200、首次 existing_candidate_count=183。
- 数据库不会删除掉出前 200 的历史候选，因此最终保留 217 条：原 200 条加新增 17 条。
- 第二次前 200 均已存在，所以新增为 0；历史 217 条仍全部保留。

`partial` 表示存在待核查候选和截断，不是执行错误；两批 errors 均为空。候选数量、语义分与截断数量不是聚类 Precision、Recall 或事实置信度。

## 4. PostgreSQL 同步与回归

在 PostgreSQL 调度后端保护配置下执行业务迁移：

```bash
FIP_FINSIGHT_SCHEDULER_STORE=postgres PYTHONPATH=. \
  ./.venv/Scripts/python.exe scripts/finsight_migrate_business_postgres.py
```

结果：

- 其余 16 张 SQLite 权威业务表迁移并逐行核验 **1,619 行**。
- event_candidates=217，SHA-256：`b49bff90ad39cd00a3451df5776e9334e1c6df5c6800a8b8e6821aadd23203ab`。
- candidate_runs=4，SHA-256：`96ee1dcd0493633f3ac2f96f1eead781e969240884b012a8771002d58c149e39`。
- 继续跳过 scheduler_state，不改变 PostgreSQL 调度运行状态。

全量回归：**201 passed in 24.11s**。本轮没有新增业务代码或测试数量。

## 5. 仍未完成

- 217 条候选中只有 1 条已形成开发复核事件，绝大多数尚未人工判断，不能宣称自动聚类准确率。
- 尚未建立事件级人工标注集，无法给出 Precision/Recall；必须分别评估错误合并和过度拆分。
- 候选只表示可能相关，不证明同一事件、来源独立、事实相同或因果关系。
- FinCUGE 主体输出只作弱提示，不作为标准实体。
- 旧简报没有因新候选自动重建；新闻情绪仍不构成市场预测或投资建议。
- 后续已提供候选人工复核 Web、接受/拒绝及理由留存，见 `docs/FinSight-事件候选人工复核第十八阶段.md`；真实事件评估集仍需实际人员完成。
