# FinSight Web

Next.js + React + TypeScript 的 FinSight 产品前端。页面只读取真实 FastAPI 数据，不包含模拟新闻、静态分析结论或虚构 Agent 回答。

## 技术栈

- Next.js 16.4.6
- React 19.3.1
- TypeScript 5.9.3
- App Router 与服务端数据获取
- 同源 Next Route Handler 转发 Agent 请求

## 启动

推荐使用项目根目录的一键启动器，自动准备依赖、构建前端并同时启动 API 与 Web：

```bash
python scripts/start_finsight.py
```

Windows 可双击 `scripts/start_finsight.bat`，Linux/macOS 可运行 `sh scripts/start_finsight.sh`。`Ctrl+C` 停止本次启动的服务；`--no-browser` 不自动打开浏览器，`--smoke-test` 验证后自动停止。

以下方式仅用于手动启动。先启动 FastAPI：

```bash
cd finsight
./.venv/Scripts/python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8100
```

开发模式：

```bash
cd finsight/web
npm install
npm run dev -- --hostname 127.0.0.1 --port 3000
```

生产模式：

```bash
cd finsight/web
npm run typecheck
npm test
npm run build
npm run start -- --hostname 127.0.0.1 --port 3000
```

访问：`http://127.0.0.1:3000`。

FastAPI 默认地址为 `http://127.0.0.1:8100`，可用 `FINSIGHT_API_BASE_URL` 覆盖。该变量由 Next 服务端使用，浏览器不直接请求 FastAPI，因此不需要为其开放额外跨域访问。

## 页面

- `/`：数据覆盖、最新新闻、主题和已复核事件。
- `/news`：新闻搜索与来源筛选、AKShare 个股新闻采集、FinCUGE 待处理状态、核心维护与独立索引重建。
- `/news/[id]`：原始材料、FinCUGE 输出、模型版本、来源与处理记录。
- `/research`：积极/压力/背景/未知研究板、Claim Ledger、数值口径对照、自定义双原文比较和不可变快照回放。
- `/companies`：企业关注列表、多公司串行采集、停用恢复与公司新闻命中依据。
- `/events`：已复核事件、候选筛选、双原文对照、人工接受/拒绝复核，以及带小样本降级的评审覆盖指标。
- `/events/[id]`：事件时间线、复核依据和历史版本。
- `/topics`：主题与数量边界。
- `/topics/[id]`：别名命中证据、相关事件与按日趋势。
- `/briefings`：指定日期的确定性财经简报、覆盖统计、五段内容和原始证据。
- `/evaluation`：真实人工评审队列、独立标签表单、模型对照、修订状态和指标；不自动填充金标。
- `/agent`：多工具研究问答、结论、证据、未知项和工具轨迹。
- `/api/agent`：仅允许 question/top_k 的同源 Agent 转发。
- `/api/stock-news`：六位股票代码的 AKShare 实验采集转发。
- `/api/akshare-collections`：多频道 AKShare 采集转发。
- `/api/research-board`：研究板生成与历史快照回放。
- `/api/research-compare`：双原文与数值口径对照。
- `/api/companies`：关注企业新增、名称更新、恢复与停用转发。
- `/api/company-collections`：单家或全部启用企业的串行采集转发。
- `/api/maintenance`：FinCUGE、索引、主题和事件候选核心维护转发。
- `/api/retrieval`：独立 BGE 索引重建转发。
- `/api/evaluation/review`：仅允许人工评审字段的同源提交，保留 FastAPI 校验状态。
- `/api/evaluation/metrics`：同源只读获取真实人工评估指标。
- `/api/evaluation/simulated`：独立模拟评审与分歧队列，不影响人工指标。
- `/api/events/review`：候选确认/拒绝的同源转发，保留 FastAPI 校验状态。

## 数据边界

- 所有页面使用 `cache: no-store`，不把构建时数据当实时结果。
- 页面不补充缺失数据，错误显示真实 API 状态。
- 新闻内容是 feed 摘要或必要片段，不是完整正文。
- 事件关联与主题关联分开，模型输出与原文分开。
- `news:` / `event:` 在浏览器 URL 中可编码，但 Next 服务端请求 FastAPI 时使用原始 ID，避免 `%3A` 导致 404。
- 默认仅监听本机回环地址，未配置生产鉴权、TLS、公网部署或 Docker。

完整浏览器验收见 `../docs/FinSight-Web第八阶段.md`。人工评估页面、零标签和自动评审人拒绝验收见 `../docs/FinSight-人工评估Web第十六阶段.md`。
