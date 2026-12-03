# FinSight · 财经信息智能分析平台

[GitHub 仓库](https://github.com/zhangyh066/finsight) · [GitHub Actions CI](https://github.com/zhangyh066/finsight/actions/workflows/ci.yml) · [MIT License](LICENSE)

FinSight 是一个面向财经新闻理解、事件关联和证据检索的 AI 信息分析平台。项目以真实 FinCUGE 微调模型、BGE 检索、固定证据工作流和人工复核为核心，帮助用户理解市场正在发生什么，而不是替用户预测市场或生成投资建议。

当前版本适合研究、产品演示和二次开发。**它不是生产级投资研究系统，也不宣称模型或事件聚类已经通过人工准确率验收。**

## 当前真实状态

- **289 条真实新闻**，完成 **867 次 FinCUGE 推理**：情绪、新闻分类和主体抽取各 289 次。
- **289 条、512 维 BGE 新闻索引**，支持文件索引和 PostgreSQL + pgvector。
- **245 条事件候选**：244 条待核查、1 条已形成开发复核事件；不自动合并高相似新闻。
- **313 条主题关联**，来自版本化字面别名，不解释为市场热度。
- **人工新闻评审为 0 条**，Macro-F1 保持 `null`，没有由 Agent 自动生成金标。
- **237 项后端测试通过**，Next.js 类型检查和生产构建通过。

详细验收见 [Scheduled 自动采集与刷新](docs/FinSight-Scheduled自动采集与刷新第二十三阶段.md) 和 [已知问题与数据限制](docs/已知问题与数据限制.md)。

## 已实现能力

| 模块 | 实际实现 | 明确边界 |
|---|---|---|
| 新闻采集 | 国家统计局两个 RSS、中国新闻网财经 RSS；定时/手动采集、去重、历史版本 | 仅 feed 摘要或必要片段，不是全网或完整正文 |
| FinCUGE | 复用原 Qwen3-0.6B + 三个 LoRA 的单 GPU HTTP 服务，串行推理 | 不重训、不重复加载；情绪不等于股价或经营预测 |
| 检索 | BGE CPU、精确词法与 RRF 混合召回、索引过期拒绝 | 语义分不是事实置信度或聚类准确率 |
| 事件中心 | 候选检测、双原文对照、人工确认/拒绝、事件时间线 | 候选不是事实事件，尚未形成事件级 Precision/Recall |
| 主题中心 | 字面别名、原文命中位置、按原始发布时间趋势 | 主题与事件分离，数量不代表投资者关注度 |
| 财经简报 | 确定性模板、当日覆盖、五段内容和原始证据 | 不使用外部 LLM，不生成投资评级 |
| AI 财经助手 | 受限工具选择、混合检索、证据校验、会话与工具轨迹 | 不使用自由 SQL、外部 LLM 或开放式金融推断 |
| 人工评估 | 独立评审库、Web 标注、修订历史、终审、正文版本校验 | 当前真实评审为 0，未计算 Macro-F1 |
| PostgreSQL | pgvector，以及调度、简报、Agent 会话日志、主题 Repository | 其他业务仍使用 SQLite，无双写；旧 `platform.db` 未迁移 |

另保留原企业研究链路：EFDW 只读企业信息与 2018–2025 年财务面板、MinerU 离线学术文献引用、固定证据报告和 Streamlit 页面。财务数值只能来自 EFDW；学术文献仅作研究方法参考，不能充当企业公告。

ChainAtlas 不进入 MVP 核心依赖，推断产业链关系不得作为真实供货事实。

## 架构

```text
国家统计局 / 中国新闻网 RSS
              |
              v
      固定 RSS Adapter
              |
              v
       新闻采集与版本库
              |
      +-------+--------+
      |                |
      v                v
FinCUGE 单 GPU     BGE CPU 独立子进程
情绪/分类/主体     新闻向量与 manifest
      |                |
      |                +--> PostgreSQL + pgvector
      |                         |
      +------ 证据与来源 -------+------+
                                |
                    事件候选 / 主题 / 简报 / Agent
                                |
                          FastAPI 统一 API
                                |
                     Next.js Web / Streamlit
```

Repository 后端可独立选择。调度、简报、Agent 会话日志和主题已验证 PostgreSQL 运行时；其余业务 Repository 仍使用 SQLite，并通过显式迁移和分叉保护同步副本。

## Quick Start

### 1. 环境要求

- Windows 本机验证环境：Python **3.13.5**、Node.js **24.14.1**。
- Python 包：`requirements-dev.txt`；前端：`web/package-lock.json`。
- 使用 pgvector 或 PostgreSQL Repository 时，需要 PostgreSQL 16+ 与 pgvector。
- 需要新增模型分析时，复用 `<FINCUGE_ROOT>` 的 FinCUGE 原 HTTP 服务，**不得重复启动第二个实例**。
- 需要构建或查询 BGE 索引时，需要 MinerU 独立 Python 环境。默认根目录为项目同级 `../mineru`，可用 `FIP_MINERU_ROOT` 覆盖。
- 原企业财务接口仅在使用旧企业研究功能时需要 EFDW。

无需 `.env`，不调用付费 API，不读取原项目凭据。

### 2. 安装

```bash
cd /d/financial-intelligence-platform
python -m venv .venv
./.venv/Scripts/python.exe -m pip install -r requirements-dev.txt

cd web
npm ci
```

Linux/macOS 的 Python 激活路径和 MinerU 独立 Python 为 `.venv/bin/python`；Windows 为 `.venv/Scripts/python.exe`。CI 使用 Linux + Python 3.13 + Node 24 的相同测试命令。

### 3. 启动 FastAPI

默认使用文件检索和 SQLite Repository，定时采集关闭：

```bash
cd /d/financial-intelligence-platform
PYTHONDONTWRITEBYTECODE=1 ./.venv/Scripts/python.exe -m uvicorn \
  app.main:app --host 127.0.0.1 --port 8100
```

使用当前已验证的 PostgreSQL 配置时，先按 [PostgreSQL 本地启动](docs/PostgreSQL本地启动.md) 检查 `pg_isready`，再启动：

```bash
FIP_FINSIGHT_SCHEDULE_ENABLED=true \
FIP_FINSIGHT_COLLECT_INTERVAL_MINUTES=60 \
FIP_FINSIGHT_SCHEDULER_STORE=postgres \
FIP_FINSIGHT_BRIEFING_STORE=postgres \
FIP_FINSIGHT_AGENT_STORE=postgres \
FIP_FINSIGHT_TOPIC_STORE=postgres \
FIP_FINSIGHT_RETRIEVAL_BACKEND=pgvector \
PYTHONDONTWRITEBYTECODE=1 \
./.venv/Scripts/python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8100
```

### 4. 启动 Next.js

```bash
cd /d/financial-intelligence-platform/web
npm run typecheck
npm run build
npm run start -- --hostname 127.0.0.1 --port 3000
```

访问：

- 财经首页：`http://127.0.0.1:3000`
- 新闻中心：`http://127.0.0.1:3000/news`
- 事件中心：`http://127.0.0.1:3000/events`
- 主题中心：`http://127.0.0.1:3000/topics`
- 今日简报：`http://127.0.0.1:3000/briefings`
- 人工评估：`http://127.0.0.1:3000/evaluation`
- AI 助手：`http://127.0.0.1:3000/agent`
- API 文档：`http://127.0.0.1:8100/docs`

Next 服务端默认请求 `http://127.0.0.1:8100`，可用 `FINSIGHT_API_BASE_URL` 修改，不向浏览器暴露数据库。

### 5. 采集与维护

```bash
# 仅当 7860 原 FinCUGE 已运行时才会执行新模型推理
FIP_FINSIGHT_SCHEDULER_STORE=postgres \
FIP_FINSIGHT_BRIEFING_STORE=postgres \
FIP_FINSIGHT_AGENT_STORE=postgres \
FIP_FINSIGHT_TOPIC_STORE=postgres \
PYTHONPATH=. ./.venv/Scripts/python.exe scripts/finsight_refresh.py
```

刷新顺序：待分析新闻 → 索引 → pgvector → 主题 → 事件候选 → 业务迁移。失败即停并输出结构化错误；没有待分析新闻时不会调用模型。

**真实业务数据不随仓库分发。** 新环境从 `missing/partial` 状态开始，不会生成模拟新闻或财务值。示例图位于 `docs/screenshots/`。

## 测试与 CI

```bash
PYTHONDONTWRITEBYTECODE=1 ./.venv/Scripts/python.exe -m pytest -q -p no:cacheprovider

cd web
npm run typecheck
npm run build
```

当前本机结果：**237 passed**，前端构建成功。

`.github/workflows/ci.yml` 在 push 和 pull request 时运行两组任务：

- Ubuntu + Python 3.13：安装锁定依赖、完整 pytest、`pip check` 和文档相对链接检查。
- Ubuntu + Node 24：`npm ci`、TypeScript 检查、Next.js 生产构建和生产依赖漏洞审计。

CI 不需要 FinCUGE、EFDW、PostgreSQL、MinerU 或任何密钥；测试使用临时目录、Fake Adapter 和明确的不可用端口。真实集成结果与单元测试分开记录，不以 Fake 结果冒充真实能力。

## 项目结构

```text
app/
  adapters/          # EFDW、FinCUGE、MinerU 与材料存储
  finsight/          # 新闻、检索、事件、主题、简报、Agent、评估和维护
  services/          # 企业、证据、权限、覆盖、上传与健康检查
  main.py            # FastAPI 入口
  config.py          # 跨平台路径与后端配置
scripts/             # 采集、分析、索引、迁移、评估和刷新命令
tests/               # 后端测试，外部系统使用明确 Fake 或临时数据
web/                 # Next.js + React + TypeScript 产品前端
ui/                  # 原 Streamlit 企业研究界面
docs/                # 架构、API、限制、启动与真实验收记录
.github/workflows/   # 后端与前端 CI
```

## 数据、模型与安全边界

- 数据库、上传文件、原模型、原仓库和本地 PostgreSQL 数据不纳入 Git。
- 新闻摘要仅按 `excerpt_only` 保存，公开可访问不等于全文转载或商业使用授权。
- 财务数值只来自 EFDW；NULL 不按 0 填补。
- 模型结果只描述输入文本，不构成市场预测、经营事实或投资建议。
- 相同正文哈希只建立重复关系，不自动确定首发来源或事实独立性。
- 服务默认仅绑定 `127.0.0.1`；本机 PostgreSQL `trust` 配置禁止公网使用。
- 当前环境没有 Docker/docker-compose，**未提供经过验证的容器部署**。生产鉴权、备份恢复和多实例锁仍需另行设计。

完整限制见 [已知问题与数据限制](docs/已知问题与数据限制.md)。

## 文档

- [文档索引](docs/README.md)
- [系统架构图](docs/架构图.md)
- [API 说明](docs/API.md)
- [PostgreSQL 本地启动](docs/PostgreSQL本地启动.md)
- [人工评估指南](docs/FinSight-人工评估闭环第十五阶段.md)
- [一键维护刷新](docs/FinSight-一键维护刷新第二十阶段.md)
- [事件评估口径](docs/FinSight-事件评估口径第十九阶段.md)

开发约束见 [CONTRIBUTING.md](CONTRIBUTING.md)。

## License 与第三方资产

本项目采用 [MIT License](LICENSE)。第三方模型、项目、依赖和新闻内容的声明见 [NOTICE.md](NOTICE.md)；发布步骤见 [GitHub 发布检查清单](docs/GitHub发布检查清单.md)。本仓库不分发这些模型、原项目或新闻数据库。
