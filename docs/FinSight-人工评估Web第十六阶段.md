# FinSight 人工评估 Web 第十六阶段

验收日期：2026-11-27。

## 1. 实际交付

在上一阶段人工评审 API 基础上，新增真实 Next.js 标注工作台：

- 页面：`http://127.0.0.1:3000/evaluation`。
- 固定队列：全部来源 253 条，每页显示 30 条，可按三个 feed 筛选。
- 左侧新闻队列，右侧逐条评审；展示标题、feed 摘要、原始链接、发布时间和 content_hash。
- 情绪、领域、主体分别展示模型答案、decision、置信度、Adapter 版本和真实 request_id。
- 人工标签不从模型答案预填；已有人工评审只在重新打开该记录时显示。
- 支持人工评审人、reviewed / needs_review / adjudicated、产品分类映射、主体文本与类型、复核说明。
- 显示当前评审状态、历史版本和真实指标；保存成功后才更新队列记录并重新请求指标。

实现文件：

- `web/app/evaluation/page.tsx`
- `web/components/EvaluationWorkspace.tsx`
- `web/app/api/evaluation/review/route.ts`
- `web/app/api/evaluation/metrics/route.ts`
- `web/lib/api.ts`、`web/app/layout.tsx`、`web/app/globals.css`

## 2. 同源转发与输入边界

浏览器不直接调用 FastAPI，也不接触数据库。

- `POST /api/evaluation/review` 只转发允许的新闻 ID、正文哈希、状态、评审人、说明和人工标签字段，不转发 model_outputs 或客户端评审时间。
- `GET /api/evaluation/metrics` 只读获取真实指标。
- 请求格式由 Next 路由初检，FastAPI/Pydantic 继续执行完整校验。
- FastAPI 的 409/422 等状态会保留给页面，不统一伪装成成功或 502。
- 保存响应返回前不做成功乐观更新；保存只写独立人工评审库，不修改新闻或模型结果。

## 3. 构建与回归

实际执行：

```bash
cd /d/financial-intelligence-platform/web
npm run typecheck
npm run build
```

结果：TypeScript 无错误，生产构建成功。构建路由明确包含 `/evaluation`、`/api/evaluation/review`、`/api/evaluation/metrics`，均为动态真实数据路由。

后端全量回归：**201 passed in 24.34s**。本阶段没有新增后端测试数量，既有测试继续通过。

## 4. 真实浏览器验收

使用 Kimi Code Desktop 内置浏览器访问实际 Next.js 生产服务。

### 首屏与零标签

- 页面正常展示人工评估导航、队列和指标，不是 404 或静态原型。
- 全部来源当前队列 253 条、本页 30 条、已提交评审 0、待复核 0、过期 0、分析不完整 0。
- 情绪 Macro-F1、领域 Macro-F1、主体严格匹配均显示“未计算”，每项有效标签为 0。
- 首条新闻模型情绪为“积极”，人工情绪标签仍为空；领域和主体人工输入同样为空。
- 三项模型 request_id、decision 和置信度均来自真实 API。

截图：`docs/screenshots/14-FinSight人工评估工作台.png`。

### 来源筛选

选择 `stats_zxfb` 并点击“加载固定队列”，实际 URL 变为：

```text
/evaluation?feed_id=stats_zxfb
```

队列从 253 条变为 **100 条**，其他指标仍保持真实全局口径。

### 自动评审人拒绝

在真实页面填写 `reviewer=FinCUGE`，选择一个情绪标签后提交。后端实际返回 HTTP 422，页面显示：

```text
评审人必须是实际人工标识，不能使用模型或 Agent 名称
```

这证明请求经过 Next 同源转发并到达 FastAPI 校验，不是仅前端提示。提交后数据库直接检查：

```text
evaluation_reviews = 0
evaluation_current = 0
```

指标仍为 `evaluation_status=unlabeled`、三个任务 evaluated_count=0、macro_f1=null。

截图：`docs/screenshots/15-FinSight人工评估拒绝自动标签.png`。

### 启动问题处理

第一次 Next 重启遇到 `EADDRINUSE`，旧进程残留导致浏览器曾出现 404，未将其当成新页面通过。核对 PID 32 的命令行明确属于本项目 `next start` 后，只停止该残留进程并启动新构建，随后重新加载完成上述验收。

## 5. 明确未验收事项与限制

- **没有在真实评审库中提交有效人工标签**，因此浏览器里的非空指标、真实人工修订和终审保存尚未进行真实人员验收。有效保存及指标计算已由后端临时数据测试覆盖。
- 当前仍为 0 条真实人工评审，不能宣称 Macro-F1 达标，也不能把页面可填写等同于模型准确。
- 当前没有评审账号、登录、权限和多人盲审；reviewer 是责任标识，不是经过认证的用户身份。
- 服务仅绑定回环地址，不应直接暴露公网。
- 有效评审需要实际人员按 `docs/FinSight-人工评估闭环第十五阶段.md` 的指南完成，不能由 Agent 代填。

## 6. 当前运行状态

- Next.js：`127.0.0.1:3000`，人工评估页面已加载。
- FastAPI：`127.0.0.1:8100`，人工评估 API 正常。
- FinCUGE：复用 `127.0.0.1:7860` 原实例，本阶段未触发模型推理。
- PostgreSQL：调度状态和 pgvector 保持此前配置，本阶段未改变数据库后端。
