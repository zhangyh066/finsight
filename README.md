# FinSight

<div align="center">

**今天，先看懂正在发生什么。**

以真实财经 NLP、事件关联和可追溯证据，帮助用户理解财经信息，而不是预测市场。

[![CI](https://github.com/zhangyh066/finsight/actions/workflows/ci.yml/badge.svg)](https://github.com/zhangyh066/finsight/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Python 3.13](https://img.shields.io/badge/Python-3.13-blue.svg)](https://www.python.org/)
[![Node 24](https://img.shields.io/badge/Node.js-24-green.svg)](https://nodejs.org/)

[产品能力](#产品能力) · [多轮架构](#多轮架构与工程创新) · [快速开始](#快速开始) · [技术架构](#技术架构) · [真实验收](#真实验收) · [文档](#文档)

<img src="docs/screenshots/20-FinSight证据研究台.png" alt="FinSight 财经信息首页" width="900">

</div>

## 为什么是 FinSight

财经信息工具通常只负责展示新闻。FinSight 进一步完成：

- **真实模型服务化**：复用 FinCUGE 微调模型完成情绪、新闻分类和主体抽取，不重训、不重复加载。
- **新闻到事件的组织**：通过去重、语义检索和候选关联减少重复信息，再由人工决定是否形成事件。
- **证据优先的回答**：财务数据、模型输出、原始材料和人工判断分开保存，缺失信息明确显示。
- **可复核的 AI 工程**：支持人工标注、候选复核、修订历史、工具轨迹、索引版本和端到端测试。

FinSight 面向研究、产品演示和二次开发，**不是自动荐股工具，也不把新闻情绪解释为股票涨跌预测**。

## 产品能力

| 模块 | 实现能力 |
|---|---|
| 财经新闻中心 | RSS 定时/手动采集、AKShare 个股新闻实验源、来源与权限、正文版本、重复检测、模型分析 |
| 官方披露 | 巨潮公告只读查询、巨潮 ID 与材料类型、同源 PDF 必要片段、`metadata_only` 降级与原文追溯 |
| 语义检索 | BGE CPU 向量、精确词法与 RRF 混合召回、文件索引与 pgvector、带时效标记的最后成功快照 |
| 企业监控 | 企业关注列表、多对多公司新闻关联、按代码串行批量采集、停用后历史保留 |
| 财经事件中心 | 候选检测、双原文对照、人工确认/拒绝、事件时间线和覆盖评估 |
| 热点主题中心 | 版本化别名、原文命中位置、相关事件分离、按原始发布时间趋势 |
| AI 财经助手 | 多轮消息与结构化上下文、企业/时间/证据继承、原始 Qwen3 受约束查询改写、受限工具调用、证据校验、对话回放与缺失拒答 |
| 统一研究任务 | 企业代码直达、自动采集与分析、真实阶段进度、失败降级、持久化恢复；无需手动维护流水线 |
| 研究项目与 Artifact | 最近项目、不可变无脚本 HTML、独立批注、关联对话与回放；不覆盖原始证据 |
| Research Playbooks | 公司事件、两期比较、政策追踪；规则优先，原始 Qwen3 仅做受约束计划解析 |
| 证据研究简报 | 高相关材料筛选、积极/压力/背景分栏、数值口径对照、信息缺口、公开时间截断、Markdown 导出、不可变快照回放与差异比较 |
| 模拟评审 | 独立模拟规则、FinCUGE 分歧队列、过期正文隔离；不进入人工指标 |
| 今日财经简报 | 确定性模板、五段内容、覆盖统计和真实来源引用 |
| 人工评估工作台 | 情绪/领域/主体标签、终审、修订历史、正文过期保护、指标降级 |
| 企业研究扩展 | EFDW 只读财务面板、MinerU 学术引用、固定证据研究报告 |

三个常驻 RSS feed 为国家统计局「数据发布」「数据解读」和中国新闻网「财经新闻」。AKShare 个股新闻之外，已增加东方财富、富途牛牛、同花顺多频道适配器；财联社和新浪当前契约缺少逐篇原文链接，保留配置但禁止进入正式库。官方披露纵切通过现有 AKShare 只读查询巨潮公告，并用 MinerU 独立环境的 PDF 解析提取必要片段，保留巨潮 ID、材料类型和原文链接；不代表巨潮官方授权 API、完整公告库或全文转载授权。仅保存摘要或必要片段，**不代表全网新闻、完整正文或全文转载授权**。

打开 `http://127.0.0.1:3000/research` 后，输入六位企业代码和研究目标即可开始。统一研究任务自动完成个股新闻、巨潮公告、三个财经频道采集，以及 FinCUGE 分析、索引更新和研究简报，展示真实阶段进度；新企业自动建立本地研究对象。每个来源独立降级，频道按企业名称或代码直接命中建立关联，不把聚合频道数量当成独立来源验证。任务与现有维护共用防重入锁，重启后未完成任务明确标为中断，已保存数据不丢失。采集、模型或索引失败时可降级使用已有真实材料，但不会把降级结果包装成最新完整研究。

研究简报默认只让标题直接涉及企业的材料进入结论，隔离多股行情汇总与低相关正文提及，并分别披露数量；用户可显式纳入复查。研究目标只记录到快照，不伪装成开放语义推理。结果支持 Markdown 导出、公司直达和 `board_id` 链接回放，快照链接需要访问同一 FinSight 实例。

公开时间截断按来源 `published_at` 过滤并保存口径，不等于当时完整信息环境回放。两个研究快照可比较材料、来源陈述和未知事项的增删，以及同一新闻的内容版本变化；不把材料退出解释为撤回，也不把缺口消失解释为已经解决。新闻清单变化后，检索可读取最后成功索引快照并明确标记时效；Agent 只使用快照内嵌证据，禁止旧向量拼接当前正文，事件候选更新仍要求当前索引。

Research Playbooks 将研究组织为公司事件复核、两期证据比较和政策材料追踪。规则可以解析时不调用模型；歧义请求才复用同一原始 Qwen3，仅输出工作手册与参数 JSON。企业、日期、主题、证据 ID 和链接均经本地校验，执行与事实控制仍由确定性工作流负责。项目与 Artifact 复用同一研究任务，支持不可变 HTML 导出、独立批注和关联对话回放。

## 多轮架构与工程创新

FinSight 的一项重要进展，是不增加第二份模型、不调用付费 API，就把同一份 Qwen3 0.6B 从“三个专用微调任务的推理底座”扩展为“专用任务 + 通用语言理解”的双模服务。

这里不是把 0.6B 包装成长对话模型，也不是宣称模型自身获得了长期记忆。**真正的设计是：模型负责理解追问，结构化状态负责记住研究现场，证据系统负责决定能够回答什么。**

### 一份底座，两种角色

```text
                     同一份冻结的 Qwen3 底座
                    /                        \
        加载任务 LoRA                      临时禁用全部 LoRA
              |                                  |
      情绪 / 分类 / 主体抽取                连续追问的查询改写
              |                                  |
       新闻结构化分析                    只输出独立检索问题 JSON
                    \                        /
                     同一实例、同一锁、串行执行
```

- 微调后的三个任务继续使用原 Harness、原 Adapter、原输出契约和原判定逻辑。
- 查询改写通过平台桥接入口执行，在同一锁内临时调用 `disable_adapter()`，结束后恢复任务 Adapter。
- 不重复加载底座，不修改原训练代码，不让两种推理并发切换而相互污染。
- 已通过“原始底座 → 三个微调任务 → 原始底座”的真实往返测试，而不是只检查模块能否导入。

### 记忆存在哪里？

每段研究对话都有 `conversation_id`，每次提问仍是独立的 `session_id` 审计轮次。SQLite/PostgreSQL 保存的不是一大段容易失控的聊天文本，而是可检查的研究状态：

| 状态 | 用途 |
|---|---|
| 当前企业与股票代码 | 解析“它”“这家公司” |
| 当前时间范围 | 让“那它的风险呢？”沿用上一轮区间 |
| 当前事件 | 继续查询事件时间线 |
| 有序证据 ID | 精确执行“对比前两篇”“查询第二条” |
| 父子轮次与改写记录 | 回放每次原始问题、实际检索问题和工具轨迹 |

因此，**记忆来自外部结构化状态，而不是模型隐藏状态**。原始 Qwen3 只把自然语言追问补全为独立查询，随后仍需经过本地校验、重新检索和证据验证。历史回答不会被直接当成新事实。

### 为什么小模型也可以承担这项工作？

系统没有要求 0.6B 完成开放式金融研究，只给它一个范围很窄的任务：把一句追问改写成可执行的问题。

```text
用户：宁德时代近期经营怎么样？
系统：检索真实材料，返回有来源的回答。

用户：那它的风险呢？
规则：继承宁德时代和上一轮 30 天范围，重新检索。

用户：继续说刚才那个事情
原始 Qwen3：改写为“宁德时代近期经营情况及风险分析”。
本地校验：确认企业未丢失、没有伪造证据 ID。
证据工作流：再次检索并生成模板回答，不让模型补造分析。
```

模型如果漏掉企业、生成未知 ID、返回非法 JSON、超时或不可用，系统会要求用户澄清，而不是假装理解。**小模型可以犯错，但错误不能越过证据边界。**这比单纯增加模型规模更适合当前项目的目标和资源约束。

### 设计边界：只做 3–5 轮短连续研究

本阶段的目标是让用户围绕一个研究对象连续追问 3–5 个问题，解决指代继承、时间继承和证据定位，不追求开放领域长对话、复杂多跳规划或长期用户画像。这个范围与 0.6B 的能力相匹配，也符合 FinSight“帮助理解财经信息”的产品初衷。

因此，现阶段不以大规模人工多轮评测集作为交付前置，而以可复现的真实短对话、自动化异常测试和证据追溯作为验收依据。超出短连续研究范围时，系统应要求明确输入，而不是继续发挥。

这项工作的价值属于**项目级工程创新**：不是发明了新的基础模型，而是把已有微调资产、原始底座、外部记忆、工具调用和证据治理组合成一个能够真实运行、可以解释失败原因的产品架构。

## 快速开始

### 环境要求

- Python 3.13、Node.js 24。
- 使用 pgvector 或 PostgreSQL Repository 时，需要 PostgreSQL 16+ 与 pgvector。
- 新增模型分析时，需要现有 FinCUGE 单 GPU HTTP 服务；一键启动默认复用或启动本地实例。
- 构建或查询 BGE 索引时，需要 MinerU 独立 Python 环境。
- 不需要 `.env`，不调用付费 API，不读取原项目凭据。

### 克隆与安装

```bash
git clone https://github.com/zhangyh066/finsight.git
cd finsight

python -m venv .venv
./.venv/Scripts/python.exe -m pip install -r requirements-dev.txt

cd web
npm ci
```

Linux/macOS 使用 `.venv/bin/python`；Windows 使用 `.venv/Scripts/python.exe`。

### 一键启动（推荐）

完成克隆后，也可以跳过下面的手动安装，直接运行：

```bash
python scripts/start_finsight.py
```

启动器会准备独立 Python 环境和普通前端依赖，构建 Web，然后启动 API 与产品页面并打开浏览器。优先使用项目 `.venv`，不会把全局 Python 版本误当成项目环境；没有可用的 Python 3.13 时会明确提示，不自动覆盖已有环境。默认只监听 `127.0.0.1`，使用 SQLite 和文件索引；不会自动下载模型、调用付费 API 或停止已有服务。

FinCUGE 默认使用 `--fincuge auto`：已有健康实例直接复用；发现本地安装时用原环境和离线模型文件启动；未安装时保留已有数据并明确降级。平台启动的实例通过 `scripts/fincuge_bridge.py` 复用原 Harness 和全部 API，并增加仅限本机的 `/api/base/generate`：在同一锁内临时禁用 LoRA，用原始 Qwen3 改写连续追问，不重复加载底座、不修改三任务推理。已有旧版健康实例不会被强行重启，但只能使用规则继承，复杂改写会明确降级。可用 `--fincuge off` 关闭，或用 `required` 要求模型必须就绪。`FIP_FINCUGE_ROOT` 配置安装目录，退出时只清理本次创建的进程。

- Windows 可双击 `scripts/start_finsight.bat`。
- Linux/macOS 可运行 `sh scripts/start_finsight.sh`。
- `Ctrl+C` 会停止本次启动的 API 与 Web。
- `--no-browser` 不打开浏览器，`--dev` 使用前端开发模式，`--skip-build` 复用已有生产构建。
- `--smoke-test` 验证真实 API 与页面后自动停止，`--skip-install` 禁止自动安装依赖。
- `--api-port` 与 `--web-port` 可更换端口；端口已占用时明确失败，不清理别人的进程。

FinCUGE、EFDW、MinerU 和 PostgreSQL 仍按各自项目方式独立启动。未接入这些可选依赖时，页面展示真实的 `partial/missing` 状态，不生成替代数据。

### 手动启动 API（可选）

默认使用文件检索和 SQLite Repository，定时采集关闭：

```bash
PYTHONDONTWRITEBYTECODE=1 ./.venv/Scripts/python.exe -m uvicorn \
  app.main:app --host 127.0.0.1 --port 8100
```

使用完整的 PostgreSQL 配置时，先按 [PostgreSQL 本地启动](docs/PostgreSQL本地启动.md) 检查 `pg_isready`，再运行：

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

### 启动产品前端

```bash
cd web
npm run typecheck
npm run build
npm run start -- --hostname 127.0.0.1 --port 3000
```

| 入口 | 地址 |
|---|---|
| 财经首页 | `http://127.0.0.1:3000` |
| 证据研究简报 | `http://127.0.0.1:3000/research` |
| 新闻中心 | `http://127.0.0.1:3000/news` |
| 事件中心 | `http://127.0.0.1:3000/events` |
| 主题中心 | `http://127.0.0.1:3000/topics` |
| 今日简报 | `http://127.0.0.1:3000/briefings` |
| 人工评估 | `http://127.0.0.1:3000/evaluation` |
| AI 财经助手 | `http://127.0.0.1:3000/agent` |
| OpenAPI 文档 | `http://127.0.0.1:8100/docs` |

Next 服务端默认请求 `http://127.0.0.1:8100`，可通过 `FINSIGHT_API_BASE_URL` 修改，浏览器不直接访问数据库。

### 新采集后的维护

```bash
FIP_FINSIGHT_SCHEDULER_STORE=postgres \
FIP_FINSIGHT_BRIEFING_STORE=postgres \
FIP_FINSIGHT_AGENT_STORE=postgres \
FIP_FINSIGHT_TOPIC_STORE=postgres \
PYTHONPATH=. ./.venv/Scripts/python.exe scripts/finsight_refresh.py
```

刷新顺序：**待分析新闻 → BGE 索引 → pgvector → 主题 → 事件候选 → 业务迁移**。失败即停并返回结构化错误；没有待分析新闻时不会调用模型。Web 新闻中心的“完成待处理新闻”使用轻量核心流程，不强制要求 PostgreSQL；“仅重建新闻索引”可独立更新到当前清单，不调用 FinCUGE。更新前最后成功快照仍可用于带时效标记的检索，但不能冒充最新数据。

采集宁德时代个股新闻实验数据：

```bash
PYTHONPATH=. ./.venv/Scripts/python.exe scripts/finsight_collect_stock_news.py --stock-code 300750
```

**真实数据库不随仓库分发。** 新环境从 `missing/partial` 状态开始，不会生成模拟新闻或财务值。

### 常用配置

| 变量 | 默认值 | 用途 |
|---|---|---|
| `FIP_MINERU_ROOT` | 项目同级 `../mineru` | MinerU 独立环境根目录 |
| `FIP_FINCUGE_BASE_URL` | `http://127.0.0.1:7860` | 原 FinCUGE 单实例地址 |
| `FIP_FINCUGE_ROOT` | 项目同级 `../ai` | 可选 FinCUGE 本地安装根目录 |
| `FIP_FINCUGE_BASE_REWRITE_ENABLED` | `true` | 使用共享原始 Qwen3 补全复杂追问；关闭后保留规则继承 |
| `FIP_LLM_ENABLED` | `false` | 是否启用外部模型适配器；默认只用内部 Agent |
| `FIP_DEEPSEEK_MODEL` | `deepseek-4.1-flash` | 外部启用时的默认模型 ID，可配置 |
| `FIP_EFDW_BASE_URL` | `http://127.0.0.1:8000` | EFDW 只读服务地址 |
| `FIP_FINSIGHT_PG_DSN` | `postgresql://postgres@127.0.0.1:5433/finsight` | 本机 PostgreSQL 连接 |
| `FIP_FINSIGHT_RETRIEVAL_BACKEND` | `file` | `file` 或 `pgvector` |
| `FIP_FINSIGHT_SCHEDULE_ENABLED` | `false` | 是否启用 RSS 定时采集 |
| `FIP_FINSIGHT_COLLECT_INTERVAL_MINUTES` | `60` | 采集间隔，5–1440 分钟 |
| `FIP_FINSIGHT_*_STORE` | `sqlite` | 各 Repository 独立选择 `sqlite/postgres` |

## 技术架构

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
+ 无 LoRA 查询改写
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

调度、简报、Agent 会话日志和主题已验证 PostgreSQL 运行时；其他业务 Repository 仍使用 SQLite，并通过显式迁移和分叉保护同步副本。

| 层 | 技术 |
|---|---|
| 后端 | FastAPI、Pydantic、模块化单体、只读 Adapter |
| 前端 | Next.js、React、TypeScript、服务端真实数据获取 |
| 模型 | Qwen3-0.6B + 三个 LoRA、单 GPU HTTP 服务、串行推理 |
| 检索 | BAAI/bge-small-zh-v1.5、CPU、RRF、pgvector |
| 数据 | SQLite、PostgreSQL、版本化 JSON/JSONB、历史修订 |
| 调度 | APScheduler、非重入锁、失败状态持久化 |
| 测试 | pytest、Hypothesis 属性测试、Node 生成案例、真实只读验收、GitHub Actions |

## 真实验收

以下是 **2026-12-03 本机验收快照**，不是对外承诺的线上数据规模：

| 项目 | 当前结果 |
|---|---:|
| 真实新闻 | 313 |
| FinCUGE 有效推理 | 939 次，错误 0 |
| BGE 新闻向量 | 313 条、512 维、CPU |
| 主题关联 | 337 条 |
| 事件候选 | 250 条：249 待核查、1 已确认 |
| 人工新闻评审 | 0 条，Macro-F1 为 `null` |
| 后端测试 | **237 passed** |
| 前端 | TypeScript 与生产构建通过 |
| GitHub Actions | backend / frontend 均为 `success` |

CI 实际运行：[GitHub Actions #47076337572](https://github.com/zhangyh066/finsight/actions/runs/47076337572)。

最新产品验收：后端 **412 项测试**，前端 TypeScript、5 项 Node 测试和生产构建通过。统一研究任务、巨潮披露纵切和项目 Artifact 均已真实验收：新增 18 份官方公告，1 份仅保留元数据，372/373 份完成模型分析、372 份进入索引；最终研究简报包含 12 份可追溯官方公告。原始 Qwen3 已真实完成受约束两期计划解析；真实两期比较返回新增 7、退出 3、保持不变 13，政策追踪返回 20 份官方材料并分离 5 份媒体转述。招商银行独立链路也已打通：3 条个股新闻与 3 份巨潮公告进入研究，三个财经频道均成功采集但没有直接命中该公司，因此未冒充新增公司证据。项目恢复、Artifact 导出和关联对话均已实际验收。此前的统一任务幂等、快照差异、低相关隔离、Markdown 导出和回放见 [产品审查与研究简报](docs/FinSight-产品审查与研究简报第二十九阶段.md)。

此前真实数据验收包含宁德时代与平安银行、346 条新闻、1,038 次有效模型任务和 346 条当前索引，其中 29 项属性测试执行 580 个生成案例，前端动态 ID 测试执行 512 个生成案例。详见 [多公司关注与 AKShare](docs/FinSight-多公司监控与AKShare第二十七阶段.md) 与 [证据研究板与多源情报](docs/FinSight-证据研究板与多源情报第二十八阶段.md)。PostgreSQL 主题构建的同口径基准、适用边界和复现方式见 [主题运行时与性能测试](docs/FinSight-PostgreSQL主题运行时第二十六阶段.md)。

详细证据见 [Scheduled 自动采集与刷新](docs/FinSight-Scheduled自动采集与刷新第二十三阶段.md)、[人工评估指南](docs/FinSight-人工评估闭环第十五阶段.md) 和 [事件评估口径](docs/FinSight-事件评估口径第十九阶段.md)。

## 测试与发布质量

```bash
PYTHONDONTWRITEBYTECODE=1 ./.venv/Scripts/python.exe -m pytest -q -p no:cacheprovider
./.venv/Scripts/python.exe -m pip check
./.venv/Scripts/python.exe scripts/check_docs.py

cd web
npm run typecheck
npm test
npm run build
npm audit --omit=dev
```

CI 在 push 和 pull request 时执行相同检查，不依赖 FinCUGE、EFDW、PostgreSQL、MinerU 或任何密钥。Fake Adapter 只用于单元测试，真实集成结果单独记录，不互相冒充。

## 项目结构

```text
app/
  adapters/          # EFDW、FinCUGE、MinerU 与材料存储
  finsight/          # 新闻、检索、事件、主题、简报、Agent、评估和维护
  services/          # 企业、证据、权限、覆盖、上传与健康检查
  main.py            # FastAPI 入口
  config.py          # 跨平台路径与后端配置
scripts/             # 采集、分析、索引、迁移、评估、刷新和文档检查
tests/               # 后端测试，外部系统使用明确 Fake 或临时数据
web/                 # Next.js + React + TypeScript 产品前端
ui/                  # 原 Streamlit 企业研究界面
docs/                # 架构、API、限制、启动与真实验收记录
.github/workflows/   # 后端与前端 CI
```

## Roadmap

- **当前**：统一研究任务、多公司与多频道采集、巨潮官方披露纵切、研究项目与不可变 Artifact、受约束 Research Playbooks、多源真实采集、FinCUGE 分析、企业关注与多对多关联、混合检索与最后成功索引快照、高相关材料筛选、公开时间截断、可导出研究简报、Claim Ledger、数值口径对照、研究快照回放与差异比较、候选复核、主题、带结构化上下文与本地 Qwen3 查询改写的多轮 Agent，以及人工/模拟分账评估。
- **下一阶段**：由实际人员完成固定分层盲审，形成最小人工真值并建立可比较的 Precision/Recall；继续改进材料相关性评估。
- **后续工程**：评估其余 Repository 的 PostgreSQL 切换、备份恢复、鉴权、多实例锁和容器部署。

## 数据与使用限制

- 当前新闻来源有限，不能外推为全网舆情、企业完整经营情况或市场风险偏好。
- 模型成功推理不代表分类准确；没有人工标签时不计算 Macro-F1。
- 候选关联不等于同一事件，候选接受率不等于聚类准确率。
- 研究相关性筛选是可解释的启发式规则，可能漏掉标题未点名的深度报道；低相关材料可显式复查。
- 财务数值只能来自 EFDW；NULL 不按 0 填补。
- MinerU 学术文献仅作研究方法参考，不充当企业公告或近期事实。
- ChainAtlas 不进入核心依赖，推断产业链关系不得作为真实供货事实。
- 服务默认仅绑定 `127.0.0.1`；本机 PostgreSQL `trust` 配置禁止公网使用。
- 当前没有经验证的 Docker 部署、生产鉴权或公网安全方案。

完整限制见 [已知问题与数据限制](docs/已知问题与数据限制.md)。

## 文档

- [文档索引](docs/README.md)
- [系统架构图](docs/架构图.md)
- [API 说明](docs/API.md)
- [PostgreSQL 本地启动](docs/PostgreSQL本地启动.md)
- [备份与恢复](docs/备份与恢复.md)
- [贡献与开发约束](CONTRIBUTING.md)
- [GitHub 发布检查清单](docs/GitHub发布检查清单.md)
- [外部依赖与安装边界](docs/EXTERNAL_DEPENDENCIES.md)

欢迎通过 GitHub Issues 提交可复现的问题、数据边界问题和改进建议。提交前请先阅读 `CONTRIBUTING.md`。

## License 与第三方声明

本项目采用 [MIT License](LICENSE)。

FinCUGE、EFDW、MinerU、BGE、Next.js、PostgreSQL、pgvector 和新闻内容分别受各自许可与使用条款约束，详见 [NOTICE.md](NOTICE.md)。本仓库不分发这些模型、原项目或新闻数据库。
