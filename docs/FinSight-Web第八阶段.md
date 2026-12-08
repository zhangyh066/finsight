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
cd finsight
./.venv/Scripts/python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8100

cd finsight/web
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


## 8. 证据研究台界面与一键启动

本轮参考 [frontend-design skill](https://github.com/anthropics/skills/tree/main/skills/frontend-design) 重新设计现有 Next.js 产品，不改变真实 API、证据约束和人工复核流程。界面使用墨绿导航、冷灰绿工作区和清晰的操作色，首页直接展示一条真实材料及其证据边界，不使用模拟数据、虚构实时状态或模板化指标英雄区。

实际浏览器验收：

- 首页显示 325 条真实新闻、939 次已完成模型任务、313 条新闻向量和 1 个已复核事件；索引需要更新时如实显示。
- 新闻搜索「人工智能」返回 4 条真实记录；点击带冒号的新闻 ID 能打开详情，缺失的当前正文模型结果明确展示。
- 事件中心保留候选与已复核事件的边界，双原文和人工表单可用；未自动提交任何人工决定。
- Agent 对「最近有哪些新闻？」实际调用 `search_news`，返回 3 条带来源的材料和工具轨迹，没有调用外部 LLM。
- 简报在指定日期没有材料时显示缺失，不生成替代政策或产业事件。
- 人工评估显示 0 个有效标签和未计算指标，不自动生成金标。
- 桌面 1440px 和移动 390px 均检查导航、文字、表单与数据区域；移动端导航可横向滚动，支持键盘焦点与减少动态效果。

截图：[桌面证据研究台](screenshots/20-FinSight证据研究台.png)、[移动端首页](screenshots/21-FinSight移动端.png)。

### 一键启动

```bash
python scripts/start_finsight.py
```

Windows 可双击 `scripts/start_finsight.bat`，Linux/macOS 可运行 `sh scripts/start_finsight.sh`。启动器只使用 Python 标准库完成启动管理，优先复用项目 `.venv`，全局 Python 版本不同不会阻止使用有效的项目环境。按需准备普通 Python/Node 依赖，构建前端，并启动 FastAPI 和 Next.js。默认只监听 `127.0.0.1`，不读取 `.env`，不自动下载模型或调用付费 API。

支持 `--dev`、`--skip-build`、`--skip-install`、`--no-browser`、`--smoke-test`、`--api-port` 和 `--web-port`。端口冲突时不会停止已有进程；`Ctrl+C` 或冒烟测试结束会清理本次创建的子进程。

真实验收结果：23 项启动生命周期测试通过；生产模式下 API 返回 200、健康状态为 `partial`、Web 返回 200。外部依赖未全部就绪不会被隐藏。冒烟测试与浏览器预览结束后，8100 和 3000 端口均已释放。
