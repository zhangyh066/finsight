# FinSight 新增新闻模型分析第十四阶段

验收日期：2026-11-27。

## 1. 本次范围

将前两轮 RSS 采集积累的 **23 条待分析新闻**补做真实 FinCUGE 推理，并验证幂等、来源关联、当前正文哈希和 PostgreSQL 同步。

本轮没有修改模型、训练代码、Adapter 契约或平台业务代码，没有启动第二个 FinCUGE 实例，没有调用外部 LLM 或付费 API。

## 2. 真实推理结果

执行：

```bash
PYTHONPATH=. ./.venv/Scripts/python.exe scripts/finsight_analyze.py \
  --all-pending --chunk-size 20 --max-batches 2
```

复用 `127.0.0.1:7860` 已有单 GPU 服务，健康检查返回 `{"ok":true,"batch":true}`，平台按既有串行分析流程执行。

| 批次 run_id | 新闻数 | 成功任务 | 失败任务 | 状态 |
|---|---:|---:|---:|---|
| `488145e726e4420ea14fa2545f632797` | 20 | 60 | 0 | available |
| `6fe4b4fc06404561b0940ed6f093ddbb` | 3 | 9 | 0 | available |
| **合计** | **23** | **69** | **0** | |

处理后：

- 新闻：253 条。
- 完整三项分析：**253/253**。
- 部分分析：0；未分析：0。
- 当前有效任务：**759**，即情绪、分类、主体各 253 次。
- 分来源完整分析：国家统计局数据发布 100、数据解读 100、中国新闻网财经 53。
- 历史调用错误：0；输入截断：0。

`stopped_early=true` 表示待处理队列已经清空，不是失败。

## 3. 幂等与证据关联审计

再次执行相同命令，只产生一个空工作批次：

- run_id：`5e745182712f4d0b88e0e06ce5df9f45`。
- `requested_count=0`、`processed_count=0`、`task_success_count=0`。
- 没有重复调用模型，新闻数和 759 次有效任务保持不变。

只读审计结果：

| 检查 | 实际值 |
|---|---:|
| unique analysis_id | 759 |
| unique 模型 request_id | 759 |
| 孤儿分析 | 0 |
| 当前正文哈希错配 | 0 |
| 错误请求 | 0 |
| 输入截断 | 0 |

真实推理耗时：最小 176 ms、中位数 756 ms、P95 6,089 ms、最大 7,334 ms。耗时是模型服务返回的实际 wall_ms，不是估算。

三个任务继续保留原适配器版本：

- emotion：`1f6a1525a00401a0`。
- newscat：`f14e58388914a5aa`。
- entity：`fa880a42f284e10a`。
- prompt_version 均为 `build_user_text_v1`。

## 4. API 端到端抽查

通过真实 FastAPI 查询中国新闻网最新新闻及其分析：

- news_id：`news:c8bd2e4fcdbf7a3b4f11ce31`。
- 标题：`A股大爆发 全市场超5300只个股上涨`。
- 原始链接：`https://www.chinanews.com.cn/cj/2026/11-27/10738736.shtml`。
- 当前新闻 content_hash 与分析响应 current_input_hash 一致，三项各自 input_hash 也全部一致。

| 任务 | 模型输出 | decision | request_id |
|---|---|---|---|
| emotion | 积极 | auto | `65b765d4835245839a241bc24f71b78b` |
| newscat | 大盘 | hint | `d9ba12bb20734b58b9760628dd963504` |
| entity | A股 | hint | `f38f62fba13641aabd35285e8d5a7e0e` |

这些输出只描述该新闻输入文本。“积极”不能解释为股票将上涨、企业经营改善或市场风险偏好上升。

额外样本检查脚本第一次因命令嵌套引号产生 NameError，修正后重新调用真实 API 才得到以上结果；未把脚本错误当成样本验收通过。

## 5. PostgreSQL 同步

在调度状态使用 PostgreSQL 的配置下执行：

```bash
FIP_FINSIGHT_SCHEDULER_STORE=postgres PYTHONPATH=. \
  ./.venv/Scripts/python.exe scripts/finsight_migrate_business_postgres.py
```

结果：

- 16 张 SQLite 权威业务表迁移并逐行核验 **1,600 行**，继续跳过 `scheduler_state`。
- `news_analysis=759`，SHA-256：`1291ff7f03b5a296d4aefe82aa6797e5bffe4c28bfa240fc5b91b7df989284d8`。
- `analysis_runs=21`，包含本次两个真实工作批次和一个零工作重复检查批次。
- PostgreSQL 调度状态保持 `run_count=3` 和原 run_id，没有被 SQLite 旧状态覆盖。
- PostgreSQL 业务表含调度状态合计 1,601 行；向量与索引元数据另计。

新闻正文没有在本轮修改，因此不需要重建向量。检索仍为 253 条、`current=true`，manifest 保持 `bc40ee574de5fa74e1bd75057ec41d9dd9f98af5022d7384aac7bc17342ff82d`。

## 6. 回归测试

```text
189 passed in 21.37s
```

本轮没有新增业务代码或测试数量；测试用于确认真实数据处理没有影响既有功能。

## 7. 仍然不能宣称的指标

- `evaluation_status=unlabeled`、`macro_f1=null`。759 次成功调用只证明推理与存储贯通，**不证明分类正确或达到 PRD 的 Macro-F1 ≥0.85**。
- 当前情绪输出为积极 169、中性 69、消极 15，只描述这三个 feed 的当前样本，不能外推为整体市场情绪。
- decision 分布：emotion auto 57 / hint 177 / abstain 19；newscat auto 4 / hint 249；entity auto 8 / hint 192 / abstain 53。大量 hint/abstain 需要保留，不能都当成高置信自动结论。
- 主体输出中存在“我不确定”和需要人工判断的短语，不能把主体抽取结果直接当作已核实企业事实。
- 下一步必须建立人工标注集，分别评估情绪、领域和主体抽取，并保留来源、时间、文本长度与版本分层结果。
