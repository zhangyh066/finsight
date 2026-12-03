# FinSight 事件候选人工复核第十八阶段

验收日期：2026-12-03。

## 1. 实际交付

将原来只读的事件候选列表升级为人工复核工作台，入口：

`http://127.0.0.1:3000/events`

- 候选按 `needs_review / candidate / confirmed / rejected` 筛选，默认展示 12 条待核查记录。
- 左侧候选队列，右侧展示两条材料标题、feed、原始发布时间、平台详情和原始链接。
- 展示语义分、标题相似度、时间间隔、共享词、检测依据和冲突原因，明确语义分不是概率。
- 确认时填写事件标题、事件类型、实际评审人和至少 10 字符核查说明。
- 拒绝时无需事件标题，但仍需实际评审人和核查说明。
- 已确认/拒绝候选展示评审人、服务器复核时间、说明及关联事件，不继续显示编辑表单。
- 新增同源 `POST /api/events/review` 转发，FastAPI 的 404/409/422 等错误原样保留。
- 后端 `EventReviewRequest.reviewer` 新增实际人工标识校验，模型、FinCUGE、Agent、AI、auto 等名称返回 422。

实现位于 `web/app/events/page.tsx`、`web/components/EventReviewWorkspace.tsx`、`web/app/api/events/review/route.ts` 和 `app/finsight/models.py`。候选检测算法和自动合并规则未修改。

## 2. 构建与测试

首次 TypeScript 检查发现前端类型遗漏 `left_feed_id / right_feed_id / published_at / match_version`，已按真实 API 契约补齐并重新构建。

最终：

- `npm run typecheck`：通过。
- `npm run build`：通过，包含 `/events` 和 `/api/events/review` 动态路由。
- 后端全量回归：**202 passed in 25.92s**。
- 新增测试证明自动评审人被拒绝后，候选仍为 needs_review，reviewer=null，且不创建事件。

## 3. 服务恢复与根因

验收前发现 FastAPI、Next.js 和 FinCUGE 原后台任务已失效，PostgreSQL 便携服务也未运行。FastAPI 同时配置 pgvector 和 PostgreSQL 调度状态时在初始化阶段无法继续，Next 因 8100 不可用返回 500。

按既有 `docs/PostgreSQL本地启动.md` 配置恢复 PostgreSQL 后，FastAPI 正常返回：

- `enabled=true`
- `storage_backend=postgres`
- `running=true`

没有通过切换 file/SQLite 后端掩盖问题，没有重建数据库或修改原数据。本阶段不需要 FinCUGE 推理，因此未重新加载模型。

## 4. 真实浏览器验收

### 候选与证据展示

实际页面显示：

- 已复核事件 1 个。
- 待核查候选当前筛选 12 条。
- 首条候选 `candidate:cca50b852a4575f07114010b`，BGE cosine=0.997544，标题相似度=0.962963，时间间隔 10 天。
- 两条材料均来自 stats_zxfb，保留 `different_source_document_id` 和 `numeric_or_unit_difference`，没有因高分自动合并。
- 可展开查看共享词、实体弱提示和 source_document_ids。

### 无效复核零写入

在真实页面填写：

- reviewer=`FinCUGE`。
- action=`confirm`。
- 事件标题=`自动评审人拒绝验证`。
- 完整的测试核查说明。

Next 同源转发后，FastAPI 返回真实 422：

```text
评审人必须是实际人工标识，不能使用模型或 Agent 名称
```

随后直接检查数据库，与提交前完全一致：

| 项目 | 提交前 | 提交后 |
|---|---:|---:|
| 候选总数 | 217 | 217 |
| needs_review | 216 | 216 |
| confirmed | 1 | 1 |
| 已确认事件 | 1 | 1 |
| 事件成员 | 2 | 2 |

目标候选仍为 `needs_review`，`reviewer=null`、`verification_notes=null`，没有生成测试事件。

截图：`docs/screenshots/16-FinSight事件候选人工复核.png`。

### 已确认筛选

切换 `status=confirmed` 后，页面显示 1 条历史候选及其 reviewer、服务器复核时间、说明和事件链接，不再显示复核编辑表单。整个浏览器过程未提交有效人工评审，未修改任何真实候选或事件。

## 5. 当前限制

- 有效确认/拒绝流程由既有后端测试覆盖，但本阶段没有代替实际人员在真实库中提交有效评审，因此真实事件 Precision/Recall 仍未产生。
- 当前 217 条候选仍只有 1 条已确认事件，216 条待核查；Web 可用不代表候选质量已验证。
- 没有评审账号、权限、双人盲审和自动一致性计算，reviewer 只是责任标识。
- 候选确认表示人工关联判断，不证明事实独立、来源独立或因果关系。
- 下一步应由实际人员按统一标准复核候选，记录接受、拒绝和理由，再计算事件级评估指标。
