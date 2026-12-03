# FinSight 事件评估口径第十九阶段

验收日期：2026-12-03。

## 1. 实际交付

新增候选评审评估服务与页面展示，避免把极少量人工决定包装成事件聚类准确率。

- `GET /api/finsight/events/evaluation` 返回候选总数、人工评审数、确认/拒绝数、待评审数、覆盖率、已评审候选接受率及样本状态。
- 事件页展示四项真实统计，并明确待评审不能当作负样本。
- 至少 30 条人工评审后才计算候选 Precision 和 Wilson 95% 区间。
- 事件聚类 Precision/Recall 始终需要独立真值集，当前保持 null，不用候选接受率替代。
- 路由放在 `/events/{event_id}` 前，新增测试防止被误解析为事件详情。

实现位于 `app/finsight/event_evaluation.py`、`app/finsight/events.py`、`app/finsight/router.py` 和 `web/app/events/page.tsx`。

## 2. 指标定义

### 评审覆盖率

```text
已确认或已拒绝候选数 / 已保存候选总数
```

needs_review 和 candidate 不计入已评审，也不能自动当作不同事件的负样本。

### 已评审候选接受率

```text
已确认候选数 / 已评审候选数
```

这是当前人工决定的描述统计，哪怕为 100%，也不等于事件聚类准确率。

### 候选 Precision

公式与已评审接受率相同，但只有有效评审达到 30 条才展示，并同时给出 Wilson 区间。它仍然只是**候选新闻对级别**的指标，不是完整事件聚类 Precision。

### 事件聚类 Precision / Recall

需要额外真值来判断：

- 不应合并的新闻是否被错误合并。
- 同一真实事件是否被过度拆分。
- 未进入候选或被候选截断的真实事件对是否遗漏。

当前没有这样的完整事件真值集，因此两个字段均为 null。

状态：`unlabeled`（0 条评审）、`insufficient`（少于 30 条）、`partial`（达到 30 条但仍有未评审候选）、`available`（已评审覆盖全部已保存候选）。`available` 也不表示事件聚类指标自动可用。

## 3. 自动化测试与构建

新增 4 项测试：

- 空候选返回 unlabeled 和 null。
- 1 条 confirmed 可以展示接受率，但不能生成候选 Precision 或事件聚类准确率。
- 30 条评审计算候选对 Precision 与 Wilson 区间，事件聚类指标仍为 null。
- `/events/evaluation` 不被动态事件详情路由截获。

结果：

- 相关测试：13 passed。
- 全量后端回归：**206 passed in 24.10s**。
- `npm run typecheck`：通过。
- `npm run build`：通过。

## 4. 真实 API 与浏览器结果

真实 API 返回：

| 字段 | 实际值 |
|---|---:|
| status | insufficient |
| candidate_total | 217 |
| reviewed_candidate_count | 1 |
| confirmed_candidate_count | 1 |
| rejected_candidate_count | 0 |
| pending_candidate_count | 216 |
| review_coverage | 0.004608294930875576 |
| observed_acceptance_rate | 1.0 |
| candidate_precision | null |
| event_cluster_precision | null |
| event_cluster_recall | null |

页面显示：候选 217、已人工评审 1、覆盖率 0.5%、待评审 216、接受率 100.0%。同时明确显示：

```text
数据不足
候选 Precision：未计算
事件聚类 Precision / Recall：未计算 / 未计算
有效评审少于 30 条时不计算候选 Precision
```

截图：`docs/screenshots/17-FinSight事件评估数据不足.png`。

本阶段没有提交新的人工评审，真实候选、事件和人工评估库均未修改。

## 5. 当前限制

- 100% 仅表示当前 1/1 的人工候选接受结果，绝不能写成“聚类准确率 100%”。
- 30 条只是开始计算候选指标的小样本门槛，不是证明模型达到 PRD 指标的充分条件。
- 历史候选保留和每轮前 200 条截断会影响评估覆盖，不能将候选库视为完整真值集。
- 仍需实际人员按统一标准复核，并补充未进入候选的真实事件对，才能评估错误合并、过度拆分和漏检。
