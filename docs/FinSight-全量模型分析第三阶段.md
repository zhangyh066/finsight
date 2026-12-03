# FinSight 全量模型分析第三阶段：230 条真实新闻验收

验收日期：2026-11-27。

## 1. 最终范围

在第二阶段 30 条、90 次任务基础上，使用 `--all-pending --chunk-size 20 --max-batches 20` 完成剩余 200 条新闻。全量后台任务耗时约 25 分钟，10 个正式批次各处理 20 条，随后一个空批次确认没有待处理记录，`stopped_early=false`。

- 首批 run_id：`428d374fa3f04447b845ada02e0e4375`
- 最后一批 20 条：`1bf2747adf53498ebed46c027f4c3d5d`
- 最终空批次：`6a9c84b980424d5aa1587939993acdc5`

**当前 230/230 条新闻均完成三项真实 FinCUGE 推理，共 690 次成功任务。** 这表示处理覆盖完成，不表示分类、情绪或主体抽取准确率达到验收线。

## 2. 全量审计结果

| 检查项 | 实际结果 |
|---|---:|
| 新闻总数 | 230 |
| 完整分析新闻 | 230 |
| 未分析新闻 | 0 |
| 当前正文版本成功任务 | 690 |
| 唯一 analysis_id | 690 |
| 唯一模型 request_id | 690 |
| 调用错误 | 0 |
| 输入截断 | 0 |
| 孤儿分析 | 0 |
| 当前正文哈希错配 | 0 |
| SQLite integrity_check | ok |
| 外键违规 | 0 |

分 feed 完整分析：`stats_zxfb=100`、`stats_sjjd=100`、`chinanews_finance=30`。

持续写入期间执行 20 个并发新闻/统计读取请求，全部成功，没有数据库锁导致的失败。FinCUGE 始终使用原有单 GPU 进程，没有启动第二个模型实例。

## 3. 输出分布与解释边界

| 任务 | auto | hint | abstain |
|---|---:|---:|---:|
| emotion | 51 | 161 | 18 |
| newscat | 3 | 227 | 0 |
| entity | 8 | 174 | 48 |

- 情绪答案：积极 148、中性 67、消极 15。
- 分类答案：经济 148、行业 36、其它 29、政策 14、大盘 1、新冠 1、公司 1。
- 主体拒答 48 条，主体 auto 仅 8 条，说明主体结果必须保留人工复核入口。
- 主体输出包含机构、行业、概念、媒体、地点和其它短语，不能统一视为企业实体事实。

这些分布只描述国家统计局和中国新闻网已采集的 230 条 feed 摘要。**积极比例不能解释为市场积极、经济改善、投资者风险偏好或股票上涨；分类输出分布不能解释为模型准确率。**

## 4. 延迟与版本

三个 adapter 与 prompt 版本保持固定：

- emotion：`1f6a1525a00401a0`
- newscat：`f14e58388914a5aa`
- entity：`fa880a42f284e10a`
- prompt：`build_user_text_v1`

全量上游单任务 `wall_ms`：最小 177、中位数 757、P95 6093、最大 7334。主体低置信投票构成长尾，不能用分类任务延迟估算全部批处理耗时。

## 5. 全量幂等验证

全量完成后再次执行 `run_all_pending`：

- 只有一个 `requested_count=0` 的空批次。
- `task_success_count=0`。
- `stopped_early=false`。
- 完成数保持 230，成功任务保持 690。

没有重复新闻、重复模型请求或为了展示进度而重新计算已完成记录。

## 6. 评估能力与当前状态

新增离线 `scripts/finsight_evaluation_metrics.py`：

- 仅接受 `reviewed/adjudicated` 的人工标签；未标注、无法判断和越界样本不进入指标。
- 情绪与分类输出各类 Precision/Recall/F1、Macro-F1、混淆矩阵和 decision 分组。
- 主体输出严格匹配、原文包含率、拒答数和 Wilson 95% 区间。
- 支持按 feed 和文本长度切片。
- 小样本明确提示，不为 Macro-F1 编造置信区间。

真实未标注种子运行结果：三个 feed 各 10 条，短文本 28 条、200–799 字符 2 条、长文本 0 条；所有准确率与 Macro-F1 保持 `null`。

**全量模型输出不等于全量人工标注。当前仍是 `evaluation_status=unlabeled`，不能宣称 PRD 的 Macro-F1 ≥0.85 已达成。**

## 7. API 与自动化验证

- `GET /api/finsight/analysis/stats` 返回 230 条完整分析、0 未分析、690 次成功任务及各 feed 完整数量。
- `GET /api/finsight/news/{news_id}/analysis` 返回三项真实输出和模型版本。
- `GET /api/finsight/analysis/runs` 保留分批、空批次和历史运行记录。
- `scripts/finsight_analysis_audit.py` 以 `mode=ro&immutable=1` 只读复核，不依赖 API 成功状态自我证明。

完整回归：**124 passed**。新增覆盖全量续跑、批次上限、失败停止、分来源/长度评估、非法 confidence/decision 持久化、并发读取和防覆盖测试。

## 8. 复现命令

```bash
# 已运行的 FinCUGE 单实例不得重复启动
PYTHONPATH=. ./.venv/Scripts/python.exe scripts/finsight_analyze.py \
  --all-pending --chunk-size 20 --max-batches 20

# 只读全量审计
PYTHONPATH=. ./.venv/Scripts/python.exe scripts/finsight_analysis_audit.py

# 未标注评估与人工复核后的只读指标计算
PYTHONPATH=. ./.venv/Scripts/python.exe scripts/finsight_evaluation_export.py --limit 30
PYTHONPATH=. ./.venv/Scripts/python.exe scripts/finsight_evaluation_metrics.py

# 完整回归
PYTHONDONTWRITEBYTECODE=1 ./.venv/Scripts/python.exe -m pytest -q -p no:cacheprovider
```

## 9. 下一阶段

1. 对种子样本进行独立人工标注，评估新领域 Macro-F1 和主体错误类型。
2. 在新闻检索前明确主题/摘要方法，不把主体抽取当主题提取。
3. 数据质量门槛通过后，再建设新闻 Embedding、候选事件和 Agent。
4. PostgreSQL/pgvector、定时采集和 Next.js 仍属于后续工作，本阶段未提前宣称完成。
