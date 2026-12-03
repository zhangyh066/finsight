# FinSight 人工评估闭环第十五阶段

验收日期：2026-11-27。

## 1. 已交付与真实状态

已把原来只有空 JSONL 种子的评估入口，升级为可持久化的人工评审闭环：

- 独立 `data/evaluation.db`，不与新闻、模型输出或 PostgreSQL 业务副本混写。
- 从真实新闻和当前三项模型结果生成评审队列，人工标签默认全部为空。
- 支持 `reviewed / needs_review / adjudicated`，记录 reviewer、服务器实际评审时间、指南版本和复核说明。
- 每次修订追加历史，当前记录与历史记录分开；已终审记录只能由新的终审修订覆盖。
- 提交时核对当前 content_hash，正文变化后旧标签不再计入指标。
- 按真实有效人工标签计算分类指标、主体严格匹配、分来源/长度切片和 Wilson 区间。

**当前真实评审库仍为 0 条。没有由 Agent 填写任何人工标签，也没有生成 Macro-F1。**

实现位于：

- `app/finsight/evaluation_store.py`
- `app/finsight/evaluation_service.py`
- `app/finsight/evaluation.py`
- `scripts/finsight_evaluation_report.py`

原 `data/evaluation/finsight_annotation_seed.jsonl` 和保护写入逻辑保留，未覆盖原种子。

## 2. 人工标注工作口径

以下是当前 `finsight-eval-v1` 工作口径，用于保证评审一致，不代表重新训练模型或已经验证模型覆盖全部财经场景。

### 通用原则

1. 只根据队列展示的标题和 feed 摘要判断，不用外部事实补写标签。
2. 原文、模型输出和人工标签是三种不同数据。模型输出仅供对照，不能复制为“自动金标”。
3. 无法可靠判断时使用 `needs_review` 并填写原因，不勉强选择标签。
4. 摘要不足不代表原文或企业事实不足，评审结论只适用于所展示的文本版本。

### 情绪 `emotion`

- `积极`：文本主要表达积极、改善、支持或有利情绪。
- `消极`：文本主要表达负面、恶化、担忧或不利情绪。
- `中性`：主要是客观陈述、数据发布或没有明显倾向。
- 不根据股票后续涨跌、投资价值或企业经营真相判断情绪。

### 领域 `newscat`

保留模型原七类，不直接改名：

| 标签 | 工作口径 |
|---|---|
| 公司 | 以特定公司经营、业绩、公告或公司事件为主 |
| 新冠 | 以新冠疫情及相关影响为主 |
| 经济 | 宏观经济、经济数据、国内国际经济现象，且不属于更具体类别 |
| 行业 | 以产业、行业、供应链或行业变化为主 |
| 大盘 | 以股票市场整体、指数或全市场表现为主 |
| 政策 | 以政策、监管、政府措施及其发布解读为主 |
| 其它 | 不属于以上类别的内容 |

`product_category` 可另外记录产品分类映射，但不参与原七类模型指标，不能把映射后的分类冒充模型原标签。

### 主体 `entity`

- `text` 填写文本中明确出现的主要事件主体原文，保持精确字符串，不做未经文本支持的规范化。
- `entity_type` 可选 `organization / person / location / concept / other`。
- 没有明确主体时，使用 `entity_type=none` 且 `text=null`。
- 多主体无法确定、主体未明确出现或需要外部知识才能判断时，使用 `needs_review`。
- 当前指标是严格匹配与预测是否出现在原文中，不等于 FinESE 特定事件主体指标，也不等于完整实体识别 F1。

## 3. 评审流程与 API

### 获取队列

```bash
curl --get "http://127.0.0.1:8100/api/finsight/evaluation/queue" \
  --data-urlencode "feed_id=chinanews_finance" \
  --data-urlencode "limit=10"
```

建议使用固定抽样规则，例如三个 feed 各取最新 10 条，共 30 条。不要根据模型答案挑选“容易”的样本。队列返回真实 `news_id` 和 `content_hash`，提交时必须原样带回。

| API | 方法 | 用途 |
|---|---|---|
| `/api/finsight/evaluation/queue` | GET | 查看真实文本、模型输出、人工标签和评审状态，支持 feed/limit/offset |
| `/api/finsight/evaluation/review` | POST | 提交人工评审；不接受客户端传入模型输出或评审时间 |
| `/api/finsight/evaluation/metrics` | GET | 按当前正文和有效人工标签计算真实指标 |
| `/api/finsight/evaluation/history/{news_id}` | GET | 查看某新闻全部评审修订 |

### 提交人工评审

以下仅是**格式示例，不是任何真实新闻的人工标签**。必须替换为 queue 返回的 news_id、content_hash，并由实际人员独立判断后修改标签：

```json
{
  "news_id": "news:000000000000000000000000",
  "content_hash": "0000000000000000000000000000000000000000000000000000000000000000",
  "status": "reviewed",
  "reviewer": "your_name",
  "review_notes": "仅根据当前摘要复核",
  "guidelines_version": "finsight-eval-v1",
  "human_labels": {
    "emotion": {"label": "中性", "notes": null},
    "newscat": {"label": "经济", "product_category": "宏观经济", "notes": null},
    "entity": {"text": null, "entity_type": "none", "notes": null}
  }
}
```

- `reviewer` 必须是实际人工责任标识，不能使用 FinCUGE、Agent、AI、auto 等名称。当前 API 没有账号认证，这一约束不能替代真实人员管理。
- `reviewed/adjudicated` 至少需要一个人工标签或明确的无实体判断；允许分任务逐步完成，各任务只统计有效标签。
- `needs_review` 必须提供至少 5 个字符的原因，且不会计入准确率。
- 评审时间由服务器生成。额外的 `model_outputs` 字段会被拒绝，模型结果只从当前新闻分析库读取。
- 同一新闻的最新提交成为当前评审并保留历史；如果当前为 `adjudicated`，普通 `reviewed/needs_review` 不能覆盖，必须提交新的 `adjudicated`。
- 正文变化后需要基于新 content_hash 和新模型结果重新评审，旧评审仍在历史但不会进入当前指标。

## 4. 指标口径

命令行与 API 使用同一服务：

```bash
PYTHONPATH=. ./.venv/Scripts/python.exe scripts/finsight_evaluation_report.py
```

返回：

- 情绪和分类：evaluated_count、excluded_count、accuracy、Macro-F1、各类 Precision/Recall/F1/support、混淆矩阵、decision 分组指标。
- 主体：严格匹配准确率、预测原文出现率、abstain_count。
- accuracy 和主体严格匹配提供 Wilson 95% 区间；少于 30 条时明确提示小样本。
- 按 feed 和文本长度切片，定位来源或长度差异。
- `review_coverage` 分别展示总新闻、完整分析记录、已评审、待复核、过期评审、排除数量和各任务有效标签数。
- Macro-F1 对金标或预测中实际出现的标签求平均，同时公开 `labels_evaluated` 和各类 support；缺少标签覆盖时不能宣称完整七类能力。

`/api/finsight/analysis/stats` 保留推理统计，并把评审状态显示为 `unlabeled/partial/available`。其单一 `macro_f1` 字段保持 null，避免把多个任务混为一个分数；具体指标以 `/api/finsight/evaluation/metrics` 为准。

## 5. 真实验收

真实 FastAPI 和命令行均返回：

- `record_count=253`、`eligible_record_count=253`、`incomplete_count=0`。
- `reviewed_record_count=0`、`needs_review_count=0`、`stale_review_count=0`。
- `evaluated_by_task={emotion:0,newscat:0,entity:0}`。
- `evaluation_status=unlabeled`。
- emotion/newscat `macro_f1=null`，entity `strict_match_accuracy=null`。
- 数据库直接检查：`evaluation_reviews=0`、`evaluation_current=0`。
- 队列仍展示真实模型答案，但 `human_labels` 全为空，证明没有自动复制预测。

新增 12 项测试，覆盖空标签、独立人工标签、真实指标、历史修订、终审保护、正文过期、无法判断、自动评审人拒绝、实体一致性和 API 状态。

最终全量回归：**201 passed in 23.95s**。

## 6. 尚未完成与限制

- 尚未由实际人员完成 30 条评审，因此 PRD 的情绪/分类 Macro-F1 ≥0.85 仍未验证。
- 本阶段交付时仅提供 API；后续 Web 标注页面及真实浏览器验收见 `docs/FinSight-人工评估Web第十六阶段.md`，当前真实评审仍为 0 条。
- `evaluation.db` 是独立人工标签库，不包含在现有 FinSight PostgreSQL 业务迁移中，也没有自动备份或同步。
- 现有离线 JSONL 种子不会自动导入评审库，避免覆盖人工修改；当前真实种子仍为空标签。
- 没有评审账号、权限、双人独立盲审和自动一致性计算；`adjudicated` 是流程状态，不证明已经由多人复核。
- 情绪、分类和主体输出仍不构成投资建议、经营事实或市场预测。
