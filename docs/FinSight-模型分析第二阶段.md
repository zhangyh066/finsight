# FinSight 模型分析第二阶段：真实 FinCUGE 串行批处理

验收日期：2026-11-27。

## 1. 本阶段边界

已完成：真实 FinCUGE 单 GPU 串行分析、三任务原始输出持久化、当前正文哈希关联、失败记录、断点续跑、重复跳过、分析批次与统计 API、真实三来源小批量验收，以及人工标注种子导出。

本阶段没有重新训练模型、没有启动第二个模型实例、没有调用外部 LLM，也没有形成人工真值或完成全量 230 条分析。**请求成功不等于分类准确。**

## 2. 真实推理范围与结果

从三个 feed 各取最新 10 条待分析新闻：

| feed | run_id | 新闻 | 成功任务 | 状态 |
|---|---|---:|---:|---|
| `stats_zxfb` | `449f01ab1b094b0f9431ecef1dc13cd7` | 10 | 30 | available |
| `stats_sjjd` | `993bd25eeacd4003b298da1cf0bf6d6f` | 10 | 30 | available |
| `chinanews_finance` | `4071065b82144557985662eb6b188660` | 10 | 30 | available |

合计：

- 完成新闻 **30 条**，待分析 **200 条**。
- 当前正文版本的成功任务 **90 次**，每个任务各 30 次。
- 90 个 analysis_id 和 90 个模型 request_id 全部唯一。
- 调用错误 0、输入截断 0、孤儿分析 0、当前正文哈希错配 0。
- 原始新闻标题、正文、来源和发布时间没有被模型输出覆盖。

## 3. 模型版本与运行轨迹

| 任务 | adapter_version | prompt_version |
|---|---|---|
| emotion | `1f6a1525a00401a0` | `build_user_text_v1` |
| newscat | `f14e58388914a5aa` | `build_user_text_v1` |
| entity | `fa880a42f284e10a` | `build_user_text_v1` |

上游单任务 `wall_ms`：最小 226、中位数 756、P95 6541、最大 7295。主体抽取低置信投票会产生明显长尾，不能按情绪/分类延迟估算全批时间。

平台旧新闻服务与 FinSight 使用同一个带锁的 FinCUGE Adapter；原模型 HTTP 服务继续单实例串行执行。真实分析 API：`http://127.0.0.1:8100/api/finsight/analysis/stats`。

## 4. 输出分布，不是准确率

| 任务 | auto | hint | abstain |
|---|---:|---:|---:|
| emotion | 5 | 22 | 3 |
| newscat | 0 | 30 | 0 |
| entity | 0 | 22 | 8 |

情绪答案分布：积极 19、中性 9、消极 2。该分布只描述本次 30 条 feed 摘要，不能解释为市场积极、企业改善、投资者风险偏好或股票走势。

主体输出中出现行业、概念、媒体、地点和非机构短语。它们按原模型结果保留，没有改成看似合理的公司名。真实批处理统一 `event_type=无`，属于通用主体探索，不能直接套用 FinESE 特定事件类型评估结论。

## 5. 真实幂等与恢复设计

对已完成新闻再次提交：

- `task_success_count=0`
- `task_error_count=0`
- `skipped_existing_count=3`
- 状态 `available`

真实重复批次：`af2b4838da274d7792e8f069dc6b29d0`。没有新增模型请求，完成统计仍为 30 条、90 次任务。

实现规则：

1. 每个成功任务立即落库，不等待整批结束。
2. 同一新闻同一正文哈希的已完成任务跳过。
3. 模型失败保存 error 及原始 Adapter 错误，批次停止，剩余新闻保持待分析。
4. 恢复后只请求缺失任务，成功与失败历史均保留。
5. `news_id + task + request_id` 防止重复保存；当前正文哈希不匹配的结果不用于当前统计。

## 6. 实际 API 验收

- `GET /api/finsight/analysis/stats`：30 条完整分析、200 条未分析、90 次成功任务。
- `GET /api/finsight/news/news:22fd3c90d9bbebc27a39be34/analysis`：返回 emotion/newscat/entity 三项真实结果、request_id 和 adapter 版本。
- `POST /api/finsight/analysis/run`：对同一 news_id 返回 `skipped_existing_count=3`，没有重复推理。
- `GET /api/finsight/analysis/runs`：保留真实批次和重复运行记录。

完整回归：**114 passed**，包括失败恢复、进度计数、API、权限、空批次、历史错误和标注文件防覆盖测试。

## 7. 未标注评估入口

已生成：

- `data/evaluation/finsight_annotation_seed.jsonl`：30 条，三个 feed 各 10 条。
- `data/evaluation/manifest.json`：记录样本范围、文件哈希与 `evaluation_status=unlabeled`。
- SHA-256：`61574d4a684658b5cc2c5500c33cee6d5f3858db61301e88a60cee47474813a0`。
- [人工标注指南](FinSight-新领域评估标注指南.md)。

种子中 `human_labels` 全部为 null，`model_outputs` 只供复核。重复导出返回 `already_current`；内容不同的既有文件会被拒绝覆盖，防止擦除人工修改。目录已被 Git 忽略，不公开再分发来源内容。

**当前 `macro_f1=null`，不是 0，也不是达标。** 只有完成独立人工标注后，才允许计算 Macro-F1、混淆矩阵、主体严格匹配和分来源指标。

## 8. 命令

```bash
# 启动原有 FinCUGE 单实例（已在运行时不得重复启动）
cd <FINCUGE_ROOT>
HF_HOME=<FINCUGE_ROOT>/hf HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 \
  ./venv/Scripts/python.exe -u webui.py --host 127.0.0.1 --port 7860

# 平台目录
cd /d/financial-intelligence-platform

# 每个 feed 分析最多 10 条；已完成自动跳过，失败后可恢复
PYTHONPATH=. ./.venv/Scripts/python.exe scripts/finsight_analyze.py \
  --feed stats_zxfb --limit 10

# 指定新闻重复提交，验证跳过
PYTHONPATH=. ./.venv/Scripts/python.exe scripts/finsight_analyze.py \
  --news-id news:22fd3c90d9bbebc27a39be34

# 或续跑全部待分析新闻，每批最多 20 条、最多 20 批
PYTHONPATH=. ./.venv/Scripts/python.exe scripts/finsight_analyze.py \
  --all-pending --chunk-size 20 --max-batches 20

# 只读分析审计与未标注种子导出
PYTHONPATH=. ./.venv/Scripts/python.exe scripts/finsight_analysis_audit.py
PYTHONPATH=. ./.venv/Scripts/python.exe scripts/finsight_evaluation_export.py --limit 30
```

## 9. 剩余工作

- 其余 200 条新闻仍需分批分析，本阶段不冒充全量完成。
- 完成独立人工标注后，才能评价新领域真实准确率与 PRD 门槛。
- 主题提取和摘要仍是独立任务，不能用主体输出替代。
- 尚未进行新闻 Embedding、事件聚类、Agent、PostgreSQL 迁移或 Next.js 开发。
