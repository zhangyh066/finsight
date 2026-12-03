# FinSight Web 第八阶段：Next.js 产品界面与浏览器验收

验收日期：2026-11-27。

## 1. 交付范围

已实现真实 Next.js + React + TypeScript 产品前端，使用 App Router 和服务端数据获取，不包含模拟新闻、静态模型结论或虚构 Agent 回答。

页面：

- 财经首页：新闻覆盖、最新新闻、主题与已复核事件。
- 新闻列表/详情：来源、feed 摘要、FinCUGE 输出、原始链接与处理记录。
- 事件列表/详情：候选与已复核分离、时间线、复核说明和版本。
- 主题列表/详情：别名、命中位置、相关事件与按日趋势。
- AI 助手：多工具回答、类型化结论、证据、未知、错误、工具轨迹和会话 ID。

## 2. 技术实现

- Next.js 16.4.6、React 19.3.1、TypeScript 5.9.3，依赖版本及 lockfile 固定。
- 页面使用 `cache: no-store`，不把构建时结果当实时数据。
- Next 服务端请求 `FINSIGHT_API_BASE_URL`，默认 `http://127.0.0.1:8100`。
- Agent 浏览器请求只访问同源 `/api/agent`，再由 Next Route Handler 转发到受限 FastAPI Agent。
- 新闻和事件详情在浏览器 URL 中使用编码 ID，但后端请求使用原始 `news:` / `event:`，解决 `%3A` 引起的 404。
- 空数据、缺失、错误、权限与正文范围直接展示，不用前端补全。

## 3. 构建验证

实际执行并通过：

```bash
npm run typecheck
npm run build
```

构建包含全部动态路由：`/`、`/news`、`/news/[id]`、`/events`、`/events/[id]`、`/topics`、`/topics/[id]`、`/agent`、`/api/agent`。

生产服务：`http://127.0.0.1:3000`。

后端既有回归保持 **154 passed**，没有新增前端测试框架或虚构前端覆盖率。

## 4. 真实浏览器验收

### 4.1 首页

实际显示：230 条真实新闻、690 次 FinCUGE 任务、512 维 BGE 索引、1 个已复核事件及 9 个主题。最新新闻和主题均来自 FastAPI，不是静态卡片。

![FinSight 首页](screenshots/10-FinSight首页.png)

### 4.2 新闻详情

实际打开 `news:22fd3c90d9bbebc27a39be34`，显示：

- 真实 feed 原文及原始链接。
- 情绪积极、分类政策、主体央视网。
- 置信度、耗时、adapter/request ID 和实体投票标记。

### 4.3 事件详情

实际打开 `event:05ce2954b10e45c1a6b51564`，显示 2 篇材料、原始发布时间线、复核依据、事件 ID 和版本信息。

![FinSight 事件时间线](screenshots/12-FinSight事件时间线.png)

### 4.4 主题详情

人工智能主题显示 2 条真实命中、别名、偏移和趋势，不包含不相关的 AIT 新闻。

### 4.5 Agent 多工具回答

在浏览器实际提交“国家统计局1—10月份工业企业利润有哪些相关事件？”：

- 显示 1 个已复核事件、3 条证据和 3 条类型化结论。
- 工具轨迹为 `search_news → search_events → get_event_detail`。
- 会话：`cb8d5af845f347f4b0119c8eda1ae766`。

### 4.6 Agent 缺失

在浏览器实际提交“宁德时代近期经营怎么样？”：

- 状态 `missing`。
- 0 条证据、0 条经营结论，明确显示指定主体未直接命中和缺少原始材料。
- 会话：`bc2a1efe4f85418994b7c7e8774ec81e`。

![FinSight 缺失研究助手](screenshots/11-FinSight缺失研究助手.png)

## 5. 发现并修复的问题

- 动态详情页最初将 ID 中的冒号编码为 `%3A`，FastAPI 返回 404；已分离浏览器 URL 与后端 ID 形式并重新构建验证。
- 重启时旧 Next 子进程仍占用 3000；已核对进程命令，仅停止本项目旧进程后启动修正版。
- Agent 页面实测多工具调用与缺失拒答，不是仅检查首页或编译。

## 6. 启动

```bash
cd /d/financial-intelligence-platform
./.venv/Scripts/python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8100

cd /d/financial-intelligence-platform/web
npm install
npm run typecheck
npm run build
npm run start -- --hostname 127.0.0.1 --port 3000
```

详见 `web/README.md`。

## 7. 剩余限制

- 当前为本机生产构建，未配置公网鉴权、TLS、Docker 或部署环境。
- 首页和详情展示真实覆盖，但不代表新闻数量等于市场热度、模型准确率或经营结论。
- 主题别名与事件候选仍需人工评估；当前没有前端自动化覆盖率或人工 RAG 准确率。
- 定时采集、每日简报、PostgreSQL/pgvector 迁移和完整人工验收仍是后续工作。
