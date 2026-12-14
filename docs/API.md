# 平台 API

基础地址：`http://127.0.0.1:8100`。交互式 OpenAPI 文档：`/docs`。

除健康检查外，业务响应统一包含 `status / data / company / evidence / errors / limitations / trace_id`。状态含义：

- `available`：请求的数据可用，不代表覆盖所有外部信息。
- `partial`：部分分支可用或候选需要确认。
- `missing`：没有真实数据，返回空结果和原因。
- `error`：调用或校验失败，不使用替代数据冒充成功。

## 系统

### `GET /api/health`

返回平台、EFDW、FinCUGE 和 MinerU 状态。MinerU 健康检查只读取索引元数据，不加载模型；实际检索由独立子进程完成。任一依赖不可用，整体为 `partial`，HTTP 仍为 200。

## 企业

### `GET /api/companies/resolve?q=宁德时代`

- 六位代码：通过 EFDW 公司查询验证。
- 企业名称：只使用 EFDW `POST /api/resolve` 的结果。
- 子串/模糊候选返回 `partial`，前端必须人工确认。
- 未命中返回 `missing`，不静默选择其他企业。

### `GET /api/companies/{stock_code}/profile`

返回 `CompanyProfile`、逐年 `FinancialMetrics` 和逐项 EvidenceItem。金额单位为元，比率保留原始 ratio；NULL 保留为 `null`，不等于 0。

示例：

```bash
curl "http://127.0.0.1:8100/api/companies/300750/profile"
```

## 新闻

### `POST /api/news/analyze`

对一篇有来源新闻串行执行 FinCUGE 情绪、分类和主体抽取，并保存原文与全部模型输出。

```json
{
  "stock_code": "300750",
  "title": "真实新闻标题",
  "text": "真实新闻正文",
  "source": "真实发布机构",
  "published_at": "2026-03-10T00:00:00+08:00",
  "published_at_precision": "date",
  "url": "https://www.catl.com/news/9654.html",
  "event_type": "无"
}
```

`published_at_precision=date` 表示来源只提供日期，午夜只用于时间字段存储，不表示真实发布时刻；已知具体时间时使用 `datetime`。`url` 必须是 HTTP/HTTPS 原始链接。相同企业、URL、标题和正文重复提交时更新同一条记录。

### `POST /api/news/upload`

`multipart/form-data` 上传字段：

- `file`：UTF-8 编码的 `.txt`、`.md` 或 `.markdown`，不超过 200,000 字节、50,000 字符。
- `stock_code / title / source / published_at / url`：同 JSON 接口。
- `published_at_precision`：可选，`date` 或 `datetime`。
- `event_type`：默认 `无`。

FinCUGE 任一项推理失败时不保存未经完整分析的新闻记录。

### `GET /api/news?stock_code=300750`

查询已录入新闻与模型输出。`stock_code` 可省略。没有记录时返回 `status=missing` 和空数组，不生成新闻。

## 文献

### `POST /api/documents/search`

```json
{
  "query": "金融科技对银行流动性创造的影响",
  "top_k": 3
}
```

使用 MinerU 当前 BGE 索引，返回 `doc_name / heading / excerpt / index / chunk_id / retrieval_score / recall_sources`。所有结果默认 `knowledge_scope=research_reference`，不是企业公告。`top_k` 范围 1–20；报告接口限制为 1–10。

## 固定研究工作流

### `POST /api/research/report`

```json
{
  "query": "300750",
  "top_k": 3,
  "document_query": null
}
```

固定顺序：

```text
resolve_company
→ get_financial_metrics
→ search_company_news
→ analyze_financial_news
→ retrieve_research_documents
→ validate_evidence
→ generate_research_report
→ validate_report_citations
```

新闻分析复用录入时保存的 FinCUGE 真实结果，避免每次报告重复推理。`document_query` 为空时检索财务分析研究方法。报告模式固定为 `evidence_template`，没有外部 LLM 开关或自主工具循环。

## 错误示例

上游不可用时，企业查询返回 HTTP 503：

```json
{
  "status": "error",
  "data": null,
  "errors": [
    {"source": "EFDW", "code": "unavailable", "message": "EFDW 查询失败：ConnectError"}
  ],
  "trace_id": "..."
}
```

企业不存在返回 HTTP 404；输入校验失败由 FastAPI 返回 HTTP 422。报告内部单一新闻/文献分支失败时尽量保留其他真实证据，并在 `errors` 和 `limitations` 中披露。


## 第三阶段增量来源字段

`NewsArticle` 已增加 `source_name / source_type / publisher / collected_at / original_url / access_basis / content_rights / source_independence / verification_status / verification_notes / source_group_id / duplicate_of / event_id / content_scope / collection_method` 等字段。旧 `source` 和 `url` 保留为兼容字段。

`access_basis` 只说明材料取得方式，`content_rights` 才控制平台能否保存、分析和展示正文。`unknown` 或 `metadata_only` 不进入新的 FinCUGE 分析；迁移得到的权限未知正文只保留用于审计，API 新闻视图会遮蔽正文，但保留原始链接和历史模型结果。


## 材料、来源组与事件关联（第三阶段阶段 2）

### `GET /api/materials?stock_code=300750`

返回带来源元数据、权限、内容哈希、重复关系和事件归属的材料视图。权限受限正文仍按服务层规则遮蔽。

### `PUT /api/materials/{news_id}/source-group`

人工确认来源组，请求包含 `source_group_id / origin_publisher / source_independence / syndication_of / verification_notes`。`source_independence=unknown` 不能用于人工确认；同组首发机构或首发材料冲突时返回 HTTP 409。相同正文不会自动调用或替代这一核查步骤。

### `GET /api/events/candidates?stock_code=300750`

返回标题相似候选及冲突原因。候选只表示可能相关，不设置材料的正式 `event_id`。

### `POST /api/events/candidate`

### `POST /api/events/confirm`

两者均接收：

```json
{
  "news_ids": ["material-id-1", "material-id-2"],
  "verification_notes": "人工核查依据"
}
```

候选簇和 `needs_review` 不参与正式重复率统计。确认前检查公告编号、案号、报告期、修订标记和数字单位冲突；同一材料不能进入两个已确认事件。重复确认同一集合保持同一 event_id。事件确认仅表示关联已核查，不表示事实已独立证实。

### `GET /api/events?stock_code=300750&status=confirmed`

按企业或状态查询事件簇，返回全部材料 ID、首次发布时间、最后更新时间和核查说明。


## 来源覆盖统计（第三阶段阶段 3）

### `GET /api/source-coverage/{stock_code}`

返回来源类型、独立来源组、时间范围、事件重复率、FinCUGE 原始情绪计数、证据完整率及无效材料。

正式事件重复率为 `1 - 已确认的不同事件数 / 有效材料数`：已确认同事件材料只计一个事件，未确认归属的有效材料各自计数，候选事件不参与，无效材料不进入分母并单独列出。

独立事件少于 5 个时 `sample_status=insufficient`，HHI 和最大来源组占比返回 `null`。来源组未知时单独计数，不当作已确认独立来源。所有指标只用于诊断已录入材料，不是企业客观性评分，也不证明相关事实已经独立验证。


## 六部分研究视图（第三阶段阶段 4）

`POST /api/research/report` 的 ResearchReport 新增 `analysis_sections` 和 `source_coverage`，旧 `sections` 继续保留为兼容与证据附录。

`analysis_sections` 固定包含：财务表现、积极因素（来源表述）、风险与负面信息、行业与竞争环境、关键事件时间线、信息缺口与研究结论。积极或消极文本标签不直接构成经营事实；行业章节只接受 `industry_source`；覆盖统计使用 `coverage:{company_id}` 派生证据并参与同一引用校验。


## 统一多源输入与文件安全（第三阶段阶段 5A）

### `POST /api/materials/analyze`

使用 `MaterialInput`，默认 `content_rights=unknown`。必须明确提供 `full_text` 或 `excerpt_only` 才能执行正文分析；来源组声明需要明确独立性和 `verification_notes`，原文/交叉核查状态也需要核查说明。JSON 入口校验失败按 FastAPI 标准返回 422。

### `POST /api/materials/upload`

除原有文本字段外，支持 `source_type / publisher / original_url / access_basis / content_rights / source_independence / verification_status / verification_notes / source_group_id / origin_publisher / syndication_of / document_type / document_id / case_number / reporting_period`。

安全规则：仅 TXT/Markdown、200,000 字节和 50,000 字符上限、UTF-8；服务器 UUID 隔离目录与文件名、独占创建、路径边界检查、解析后清理。路径穿越文件名不会成为写入路径。解析、元数据或模型失败均不创建正式材料记录。旧 `/api/news/upload` 也使用同一安全实现。


## 证据完整率与分层审计（第四阶段前置修正）

`SourceCoverage.evidence_coverage` 新增核心元数据与文本完整率、original_checked、全文/片段范围、分析权限、来源组、独立性和核查说明覆盖。`live_url_access_rate` 只有真实带时间戳探测才可填写，否则为 `null/not_measured`；`fact_independence_status` 固定为 `not_assessed`，不把字段覆盖解释成事实独立性。

ResearchReport 新增 `evidence_audit`，包含证据类型分层、唯一 evidence_id、底层记录/片段数、正式章节与兼容章节引用次数、重复引用和未引用附件数量。未直接进入正文的 EFDW 面板项仍是审计附件，不属于引用错误。

官方 PDF 的实际来源类型已修正为 `company_official`，`document_type=annual_report`、来源组、事件和模型历史保持不变。


## Research Intelligence Agent（第四阶段已验收）

### `POST /api/research/ask`

请求字段：`question`、可选 `company_query`、可选 `period_start/period_end`、可选 `source_types` 和 `top_k`。没有 `use_llm`、模型名称或任意工具参数。

响应使用 ResearchResponse，包含统一 `status / data / company / evidence / errors / limitations / trace_id`，并增加 `claims / tool_trace / source_coverage`。

`data.direct_answer` 为确定性回答；`facts / source_statements / inferences / conflicts / unknowns` 分区返回 AtomicClaim。unsupported 结论不会进入事实区，未知 evidence_id 不会进入证据集。状态覆盖 `available / partial / missing / needs_input / error`。

固定节点为 parse_question → resolve_company → collect_efdw → collect_materials → retrieve_documents → build_claims → validate_claims → render_answer。MinerU 最多一次补充检索，FinCUGE 只复用已保存结果，EFDW 保持只读。


## FinSight 通用新闻采集（独立数据库）

以下路由使用 `data/finsight.db`，与上述旧企业材料 `data/platform.db` 分离。响应直接使用 FinSight Schema，不套用旧 ResponseEnvelope。来源只能来自后端固定配置，API 不接受任意 feed URL。

### `GET /api/finsight/sources`

返回国家统计局数据发布、数据解读和中国新闻网财经新闻三个 feed，以及发布机构、访问依据、内容权限和原文主机白名单。

### `POST /api/finsight/collections/{feed_id}`

手工触发一次 RSS 采集，不启动定时任务。返回 `CollectionRun`：HTTP 状态、feed 大小、返回/接受/新增/更新/未变/跳过条数、错误与限制。状态为 `available / partial / error`；失败不会创建虚构新闻。

### `GET /api/finsight/collections?limit=20`

按时间倒序查询真实采集批次及错误历史。

### `GET /api/finsight/scheduler/status`

返回调度配置是否启用、实际 `storage_backend=sqlite/postgres`、调度器是否运行、批次锁、间隔、固定 feed、下次运行时间、最近批次状态、错误、耗时和累计执行次数。`enabled` 与 `running` 分开；`run_count` 是已开始次数，不是成功次数。

### `POST /api/finsight/scheduler/run`

同步执行全部启用 feed 的手动采集，即使定时调度关闭也可使用。返回 `SchedulerRunResult` 及每个真实 `CollectionRun`。已有批次运行时返回 409，不重复执行。

### `POST /api/finsight/scheduler/start` 与 `POST /api/finsight/scheduler/stop`

启动或停止后台定时采集。只有进程以 `FIP_FINSIGHT_SCHEDULE_ENABLED=true` 启动时才允许 start，否则返回 403；重复启动不重复注册 job，重复停止安全。间隔由 `FIP_FINSIGHT_COLLECT_INTERVAL_MINUTES` 设置，默认 60，范围 5–1440 分钟。首次任务在一个完整间隔后运行。

调度仅顺序调用固定 RSS Adapter，不自动执行 FinCUGE、索引迁移、主题构建或事件确认。新记录产生后必须显式更新检索和主题，否则检索按契约显示过期。调度状态默认保存在 SQLite `scheduler_state`，设置 `FIP_FINSIGHT_SCHEDULER_STORE=postgres` 后改用 PostgreSQL Repository；该变量不改变新闻等其他业务的默认 SQLite 存储，也不启用双写；简报后端由 `FIP_FINSIGHT_BRIEFING_STORE` 独立配置。PostgreSQL 调度或简报后端下，业务迁移自动跳过对应运行表，并检测忘记配置时的状态分叉。真实验收见 `docs/FinSight-RSS定时调度第十一阶段.md`、`docs/FinSight-PostgreSQL调度运行时第十三阶段.md` 和 `docs/FinSight-PostgreSQL简报运行时第二十四阶段.md`。

### `GET /api/finsight/news`

查询参数：

- `q`：标题或 feed 内容的字面量搜索，最长 100 字符，不执行 SQL。
- `source_id`：可选来源过滤。
- `published_after / published_before`：必须带时区的 ISO 时间；不带时区返回 422。
- `processing_status`：`collected` 或 `partial`。
- `limit`：1–100，默认 20；`offset`：非负分页偏移。

返回 `status / items / total / limit / offset / limitations`。`content_scope=excerpt` 表示 feed 摘要或必要片段，不代表全文；`published_at` 与 `collected_at` 不得混用。

### `GET /api/finsight/news/{news_id}`

返回一条真实新闻的来源、原始链接、发布时间、内容范围、内容哈希、采集时间和处理状态；不存在返回 404。

### `GET /api/finsight/stats`

返回新闻总数、feed 内容与发布时间覆盖、重复关联数、分来源数量和时间范围。内容覆盖不等于全文覆盖，样本范围不等于全网或市场热度。

采集命令与真实 230 条验收见 `docs/FinSight-新闻采集第一阶段.md`。

### `POST /api/finsight/analysis/run`

对已有新闻执行真实 FinCUGE 串行分析，不接收任意模型地址或自由任务。请求体：

```json
{"feed_id": "chinanews_finance", "limit": 10}
```

也可用 `news_id` 指定一条新闻；`feed_id` 可省略，`limit` 为 1–20。已完成当前正文哈希的任务自动跳过。情绪、分类、主体分别保存原始响应、request_id、adapter/prompt 版本、decision、flags 和输入哈希；`input_scope` 区分 `content` 与 `title`，统一研究只生成标题情绪，独立维护保留完整三任务。模型失败会保存错误并停止批次，恢复后只补缺失任务。

### `GET /api/finsight/analysis/runs?limit=20`

返回分析批次的选择范围、处理/完成/部分/待处理新闻数、成功/失败/跳过任务数和错误历史。

### `GET /api/finsight/analysis/stats`

返回当前正文版本下的完整/部分/未分析新闻数、各 feed 完整分析数、成功任务、历史失败请求、decision 与答案分布、截断数量。`evaluation_status` 来自独立人工评审库；单一 `macro_f1` 字段保持 null，避免混合多个任务，具体指标以 `/api/finsight/evaluation/metrics` 为准。未标注不是零分或验收达标。

### `GET /api/finsight/news/{news_id}/analysis`

返回当前正文版本的三项分析结果及历史数量。模型输出只描述 feed 输入，不构成企业事实、市场预测或投资建议；旧正文对应的历史输出不混入当前版本。

真实 30 条、90 次任务验收见 `docs/FinSight-模型分析第二阶段.md`；前 230 条、690 次任务验收见 `docs/FinSight-全量模型分析第三阶段.md`；此前 253 条、759 次任务、幂等与哈希审计见 `docs/FinSight-新增新闻模型分析第十四阶段.md`；当前 289 条、867 次任务及 scheduled 自动采集刷新见 `docs/FinSight-Scheduled自动采集与刷新第二十三阶段.md`。

## FinSight 人工评估

### `POST /api/finsight/evaluation/samples`

```json
{"target_count": 30, "seed": "finsight-minimum-truth-v1"}
```

创建固定、可恢复的分层盲审样本，按来源与文本长度轮换，目标 3–100 条。相同样本重复创建返回同一 `eval:<24位hex>`，不复制任务。不足目标数量返回 partial，不补入已评审或模拟记录。提交前 `model_outputs={}`，不展示模型答案；实际人员提交后才显示模型对照、真实进度和指标。样本分布不代表总体新闻分布。

### `GET /api/finsight/evaluation/samples/{sample_id}`

返回固定样本、人工评审状态和有效进度；已复核记录显示模型对照，未复核记录继续保持盲审。样本不存在返回 404。Agent 不得代填人工标签，模拟评审与人工真值继续分账。

### `GET /api/finsight/evaluation/queue`

按 `feed_id / limit / offset` 获取真实文本、当前模型输出、独立人工标签和评审状态。只返回三项当前正文分析完整的新闻，另报告不完整、已评审、待复核和过期评审数量。模型预测不会自动复制到 human_labels。

### `POST /api/finsight/evaluation/review`

提交 `news_id / content_hash / status / reviewer / human_labels / review_notes / guidelines_version`。支持 `reviewed / needs_review / adjudicated`；评审时间由服务器生成，额外 model_outputs 字段被拒绝。已终审记录只能由新的终审修订覆盖，正文哈希不匹配或分析不完整返回 409，新闻不存在返回 404。每次修订均保留历史。

### `GET /api/finsight/evaluation/metrics`

根据当前正文和有效人工标签计算情绪/分类 Macro-F1、混淆矩阵、decision 分组、主体严格匹配、Wilson 区间、来源与长度切片，并返回 review_coverage。无有效标签时明确返回 `evaluation_status=unlabeled` 和 null，不生成准确率。

### `GET /api/finsight/evaluation/history/{news_id}`

返回该新闻全部人工评审修订，最新记录为当前评审；正文变化后的历史记录不参与当前指标。

人工标签独立保存于 `data/evaluation.db`，不属于现有 FinSight PostgreSQL 业务迁移。标注口径、示例和真实零标签验收见 `docs/FinSight-人工评估闭环第十五阶段.md`。

### `GET /api/finsight/retrieval/status`

返回 FinSight 新闻索引的文档数、BGE 模型、向量维度、CPU 设备、manifest_hash 和 `available / stale / missing / error`。只有索引清单与当前新闻正文哈希完全一致时才为 `current=true`。`stale` 表示当前指针仍指向最后一次成功构建的快照，并返回 `snapshot_created_at / snapshot_complete`；可查询时必须明确展示时效，不能冒充最新索引。事件候选检测仍要求当前索引。

### `GET /api/finsight/retrieval/search`

参数：`q`（必填，最长 1000 字符）、`top_k`（1–20）、可选 `feed_id / source_id / published_after / published_before`。时间过滤必须带时区。查询向量与分词使用 MinerU 独立 Python 子进程和现有 BGE，强制 CPU、离线和 `llm_called=false`；索引可选 FinSight 版本化文件或 PostgreSQL + pgvector，不读取或改写 MinerU 学术索引。

返回真实 news_id、标题、原始链接、发布时间、feed 摘要和 `retrieval_method=hybrid_rrf`。`score` 是 RRF 排名分，不是概率；`semantic_score` 是 BGE 余弦相似度；`lexical_score` 是可解释词法命中；`recall_sources` 区分 `vector / lexical / vector+lexical`。语义相似和词法命中只表示候选相关，不证明同一事件、事实相同或因果关系。没有词法命中时明确提示仅为语义近邻。

`snapshot_current=false` 时返回最后成功快照的 `manifest_hash / snapshot_created_at`，结果不包含尚未重建的采集或正文变化。新格式文件快照和 pgvector 快照内嵌当时的原始记录，Agent 不得按 news_id 读取当前正文来拼接旧向量。升级前的旧格式缺少独立快照证据时，Agent 会要求先重建或迁移一次，而不是静默混用；严格调用仍可要求 `require_current=true`。索引缺失、快照损坏或子进程失败明确报错，不调用生成模型补答案。

构建命令：`PYTHONPATH=. ./.venv/Scripts/python.exe scripts/finsight_build_index.py`。文件索引是默认兼容实现；另有已验证的 PostgreSQL + pgvector 后端，使用 `FIP_FINSIGHT_RETRIEVAL_BACKEND=pgvector` 和 `FIP_FINSIGHT_PG_DSN` 启用。向量迁移见 `scripts/finsight_migrate_postgres.py`、`docs/PostgreSQL本地启动.md` 和 `docs/FinSight-PostgreSQL检索第十阶段.md`。24 张 FinSight 业务表可用 `scripts/finsight_migrate_business_postgres.py` 复制并逐行核验，包含公司关联、研究快照、研究任务、Artifact 与独立批注。调度状态、简报、Agent 会话日志和主题可分别通过 `FIP_FINSIGHT_SCHEDULER_STORE=postgres`、`FIP_FINSIGHT_BRIEFING_STORE=postgres`、`FIP_FINSIGHT_AGENT_STORE=postgres`、`FIP_FINSIGHT_TOPIC_STORE=postgres` 切换运行时，迁移会跳过对应运行表并检测分叉；其他业务读写仍为 SQLite，旧 `platform.db` 不在该脚本范围内，详见 `docs/FinSight-PostgreSQL业务迁移第十二阶段.md`、`docs/FinSight-PostgreSQL简报运行时第二十四阶段.md`、`docs/FinSight-PostgreSQL-Agent运行时第二十五阶段.md` 和 `docs/FinSight-PostgreSQL主题运行时第二十六阶段.md`。

## FinSight 候选事件与复核

### `POST /api/finsight/events/candidates/detect`

复用当前向量矩阵检查新闻对，不重新调用 BGE，不自动创建事件。返回新闻对数量、候选数、时间/重复排除、文档差异、截断数量和 manifest_hash。索引过期返回 409。

### `GET /api/finsight/events/candidates`

支持 `status=candidate/needs_review/confirmed/rejected`、`limit`（1–100）和 `offset`。返回两篇原始新闻、语义分、标题相似度、时间差、共享词、主体弱提示、冲突原因和证据。

### `GET /api/finsight/events/candidates/{candidate_id}`

返回单条候选及 `event_id`、reviewer、verification_notes 和 reviewed_at；不存在返回 404。

### `GET /api/finsight/events/candidate-runs`

返回真实检测批次及 `available/partial/error` 状态。

### `POST /api/finsight/events/review`

请求包含 candidate_id、confirm/reject、可选事件标题与类型、reviewer 和 10–3000 字符 verification_notes。首次确认需要至少 3 个字符的事件标题。reviewer 必须是实际人工标识，模型、FinCUGE、Agent、AI、auto 等名称返回 422；无效请求不得修改候选或创建事件。

```json
{
  "candidate_id": "candidate:...",
  "action": "confirm",
  "event_title": "经复核的事件标题",
  "event_type": "macro_statistics_release",
  "reviewer": "development_review",
  "verification_notes": "至少 10 个字符的原文核查依据"
}
```

`action=reject` 不需要 event_title。首次 confirm 需要至少 3 个字符的标题；已有事件只追加成员并保留稳定 event_id，修改前保存历史版本。拒绝后不能再次确认，跨不同已确认事件返回 409。确认关联不代表事实已独立验证。

### `GET /api/finsight/events/evaluation`

返回已保存候选总数、人工确认/拒绝/待评审数、评审覆盖率和已评审候选接受率。有效评审少于 30 条时 candidate_precision 与 Wilson 区间为 null。候选接受率不等于事件聚类 Precision；事件聚类 Precision/Recall 需要独立完整真值集，当前均为 null。真实小样本验收见 `docs/FinSight-事件评估口径第十九阶段.md`。

### `GET /api/finsight/events` 与 `GET /api/finsight/events/{event_id}`

返回事件标题、类型、复核说明、首次/最近原始发布时间、平台创建/修改时间、成员时间线和 revision_count。早期复核见 `docs/FinSight-候选事件第五阶段.md`；当前 253 条、217 条候选及重复检测见 `docs/FinSight-最新事件候选第十七阶段.md`。

## FinSight 受限 Agent

### `POST /api/finsight/agent/chat`

首轮请求：

```json
{"question": "宁德时代近期经营怎么样？", "top_k": 3}
```

同一对话的后续请求传入首轮返回的 `conversation_id`：

```json
{"question": "那它的风险呢？", "top_k": 3, "conversation_id": "conv:<32位小写十六进制>"}
```

`question` 最长 2000 字符，`top_k` 为 1–10。每次生成新的 `session_id` 作为审计轮次，并通过 `parent_session_id` 关联上一轮。`resolved_question` 是实际用于检索的独立问题，`query_rewrite` 记录规则或 `qwen3_base` 改写方式，`conversation_context` 保存企业、时间、事件和有序证据 ID。历史回答不会直接作为新事实。

多轮设计面向 3–5 轮短连续研究，不承诺开放长对话。规则优先处理明确的企业指代、时间继承和“前两篇/第二条”等证据序号。规则无法明确时，可调用共享 Qwen3 原始底座，仅输出查询 JSON；底座与三个 LoRA 共用一份权重并在同一锁内串行执行。改写结果丢失当前企业、引入上下文之外的证据 ID、包含链接、超时或服务不可用时返回 needs_input，不执行模糊检索。`FIP_FINCUGE_BASE_REWRITE_ENABLED=false` 可关闭底座改写，规则与证据回答仍可用。

每次最多 4 次工具调用、最长 30 秒。工具仅限 search_news、search_events、get_event_detail、get_news_detail、compare_news，不开放 SQL、任意 URL、EFDW 写操作或事件确认。

返回：

- `status`：available / partial / missing / needs_input / error。
- `direct_answer`：确定性回答，不是外部 LLM 生成。
- `claims`：fact / source_statement / unknown，含 evidence_ids 和允许的计算规则。
- `evidence`：news_article 或 event_archive，含原文标题、来源、URL、时间和片段。
- `unknowns`：缺失主体、材料或事件档案。
- `tool_trace`：参数、状态、耗时、返回 ID 和错误。
- `coverage`：时间范围、索引 manifest、词法命中和最高语义分。
- `conversation_id / parent_session_id / resolved_question / query_rewrite / conversation_context`：多轮继承与审计信息；旧记录可为空。

指定公司及其别名必须在原文直接出现；通用公司经营问题也要求公司名称直接命中。低分语义近邻和其它报告期新闻不得用来支持企业结论。未知 evidence_id、原文不含引用或规则不允许时，回答失败而不输出伪造事实。

### `GET /api/finsight/agent/conversations/{conversation_id}`

按 `turn_sequence` 顺序返回一段对话的完整轮次，支持 `limit=1–100`，默认 50。用于前端刷新后的消息与结构化上下文恢复；不会自动把旧证据作为新一轮结论。新证据 ID 统一为 `news:<id>:article` 和 `event:<id>:archive`；早期快照中的双前缀记录保持原样用于审计，不回写篡改历史。

### `GET /api/finsight/agent/sessions`

返回已完成会话，按创建时间倒序。

### `GET /api/finsight/agent/sessions/{session_id}`

回放完整问题、回答、证据、覆盖范围和限制；不存在或仍在运行返回 404。

### `GET /api/finsight/agent/sessions/{session_id}/tools`

返回该会话的全部工具日志，便于检查调用顺序与结果 ID。

真实多工具验收见 `docs/FinSight-受限Agent第六阶段.md`。

## FinSight 主题中心

### `POST /api/finsight/topics/build`

对当前新闻执行版本化字面别名匹配，不调用外部模型，不自动创建事件。返回处理新闻数、关联数、新增/已存在数量和错误。

### `GET /api/finsight/topics`

返回规范主题、别名、主题类型、当前新闻数和已复核关联事件数。`q` 可搜索规范名或别名，例如 `q=人工智能` 或 `q=国产GPU`。

### `GET /api/finsight/topics/{topic_id}`

返回主题详情、原始新闻链接、发布时间、命中别名、title/content 字段、偏移和上下文片段，以及已复核相关事件与按日趋势。主题关联不等于事件关联。

### `GET /api/finsight/topics/{topic_id}/trend`

按原始发布时间转换为 Asia/Shanghai 日期，按 news_id 去重统计。可选 `start_at/end_at`，必须带时区。趋势只描述当前采集样本，不代表市场热度、投资者关注度或经济景气程度。

### `GET /api/finsight/topics/runs`

返回主题构建批次、版本、关联数和错误历史。

真实验收见 `docs/FinSight-主题中心第七阶段.md`。

## FinSight 今日财经简报

### `POST /api/finsight/briefings/generate`

```json
{"date": "2026-11-27", "top_k": 3}
```

`date` 可选，格式为 YYYY-MM-DD，默认使用 Asia/Shanghai 当前日期；`top_k` 为 1–10。按原始发布时间筛选，生成确定性五段简报：已复核事件、信息概况、政策相关原文、产业科技动态和待核查事项。

返回 briefing_id、状态、五段 items、去重证据、feed 分布、摘要数量、事件/候选数量和发布时间范围。所有 section item 的 evidence_ids 均经后端存在性校验，不使用外部 LLM。feed 全部为摘要时状态为 `partial`，无材料时为 `missing`。

### `GET /api/finsight/briefings`

按生成时间倒序返回历史简报，重复生成相同 ID 不会创建重复记录。

### `GET /api/finsight/briefings/{briefing_id}`

返回指定简报的完整内容、覆盖统计、证据和限制；不存在返回 404。

真实验收见 `docs/FinSight-今日简报第九阶段.md`。


## FinSight 个股新闻与核心维护

### `POST /api/finsight/stock-news/collections`

请求：

```json
{"stock_code": "300750", "limit": 100}
```

通过 AKShare 同源查询获取东方财富聚合的真实个股新闻。当前包装函数固定返回 10 条，适配器使用其同源传输并按 `limit` 设置 `pageSize`、`sort=time`，默认研究任务获取最近 100 条候选。保留上游 `文章来源`、发布时间、原始链接和必要摘要片段；`source_id=feed_id=eastmoney_stock_news`，`source_type=aggregated_news`，`source_item_id` 保存查询代码。缺少标题、文章来源或链接的记录不会入库，不使用聚合平台冒充原始发布者。相同 URL 幂等更新，内容重复不推断首发或来源独立。

该接口是实验性数据接入，不是东方财富官方开放授权 API，也不承诺全文、历史完整性或上游持续可用。`limit` 为 1–100。空结果不生成替代新闻；部分失败返回 `partial` 和逐项错误。

### `POST /api/finsight/maintenance/refresh`

执行本机核心维护：全部待分析新闻 → BGE 索引 → 主题 → 事件候选。失败即停并返回各步骤状态，不强制迁移 PostgreSQL。FinCUGE 未启动时，分析步骤失败，后续步骤不会假装完成。事件候选仍需人工复核。

### `POST /api/finsight/retrieval/rebuild`

只重建当前新闻清单对应的 BGE 文件索引，不调用 FinCUGE 或外部 LLM。用于修复 `index_stale`；构建失败返回 HTTP 503，不保留成功假象。

上述采集和维护操作在本机 API 进程内防重入，冲突返回 HTTP 409。


## FinSight 多公司关注与批量采集

### `PUT /api/finsight/companies/{stock_code}`

新增、更新或恢复关注企业。路径为六位股票代码，请求：

```json
{"display_name": "宁德时代", "enabled": true}
```

企业 ID 为 `cn_share:<六位代码>`。`display_name` 是用户提供的原文匹配别名，不表示 EFDW 已核验。已有历史关联不会因名称更新或停用而删除。

### `GET /api/finsight/companies?include_disabled=false`

返回关注企业和去重后的关联新闻数。默认只返回启用项；`include_disabled=true` 包含已停用项。

### `DELETE /api/finsight/companies/{stock_code}`

停用关注项，不删除新闻或 `company_news` 关联。可通过 PUT 恢复。

### `GET /api/finsight/companies/{stock_code}/news`

返回企业与新闻的多对多关联。每项包含：

- `query_stock_code`：本次上游查询代码。
- `matched_alias`：原文实际命中的名称或代码。
- `match_type`：`company_name`、`stock_code` 或 `upstream_only`。
- `first_collected_at / last_collected_at`：首次和最近采集时间。
- `news`：原始材料、真实文章来源和链接。

同一新闻可关联多家企业。`upstream_only` 没有原文直接命中，不得作为 Agent 的企业直接证据。

### `POST /api/finsight/companies/collections`

```json
{"stock_code": null, "limit": 10}
```

`stock_code` 为代码时只采集该关注企业；为 `null` 时按股票代码顺序串行采集全部启用企业。`limit` 为每家 1–100 条。单家失败不取消后续公司，返回 `company_count / succeeded_count / failed_count`、各公司 CollectionRun 和逐项错误。

用户主动设置的 `limit` 截断不算失败，与上游、元数据和存储错误分开。采集后仍需 `/maintenance/refresh` 完成 FinCUGE、索引、主题与事件候选；不会自动并发调用模型。


## FinSight 多频道与研究板

### `GET /api/finsight/sources/akshare`

返回五个 AKShare 频道配置、支持状态、方法名、内容权限和限制。当前只有东方财富、富途、同花顺正式启用；财联社和新浪因缺少逐篇链接或标题而禁用。配置支持不代表上游实时可用，以采集批次为准。

### `POST /api/finsight/collections/akshare/{feed_id}`

```json
{"limit": 20}
```

通过独立子进程采集指定频道，限制按来源为 20–200 条。超时、空标题、缺链接和部分记录失败分别返回；用户设置的 limit 不算错误。采集后需核心维护才能进入最新模型与索引。

### `POST /api/finsight/disclosures/cninfo/collections`

```json
{
  "stock_code": "300750",
  "limit": 10,
  "start_date": "20261101",
  "end_date": "20261214"
}
```

通过现有 AKShare 只读查询巨潮公告元数据，单次处理 1–20 份；日期为有效 `YYYYMMDD`，缺省查询最近 45 天。保留巨潮 announcementId、材料类型、报告期和详情页，并构造同源静态 PDF 地址提取必要片段。企业必须先存在；统一研究任务会自动创建企业，不需要手动调用此接口。

返回 `fetched_count`（上游本次总数）、`accepted_count`（实际成功入库数）、新增/已有/更新数量及结构化错误。另有未采集数量只属于用户上限，不算失败。PDF 提取失败的记录保留 `metadata_only` 并计入降级，不能按元数据数量宣称正文覆盖。该接口不是巨潮官方授权 API，也不表示完整公告库或全文转载权。

### `POST /api/finsight/research/runs`

启动统一研究任务，HTTP 202 返回 `research_run:<32位小写hex>`。请求体在 `ResearchBoardRequest` 基础上增加可选 `company_name` 和 `collect_limit`（1–100，默认 100）：

```json
{
  "stock_code": "300750",
  "company_name": "宁德时代",
  "question": "这家公司近期有哪些重要新闻？",
  "limit": 100,
  "comparison_limit": 0,
  "collect_limit": 100,
  "include_low_relevance": true
}
```

`playbook` 默认为 `auto`，可选 `company_event_review / period_comparison / policy_tracking`。规则优先解析，只有歧义请求才复用同一 FinCUGE 原始 Qwen3 底座生成候选计划；最多 256 tokens，继续单实例串行，不加载第二份模型。`period_before / period_after` 用于两期比较，`policy_topic` 用于政策追踪；`stock_code` 仅政策追踪可留空。非法 JSON、未知企业、证据 ID、链接、缺失参数或日期倒置不会进入模糊研究。

三种返回结构分别为：公司事件 `board`；两期比较 `board + comparison_board + comparison`；政策追踪 `policy_result`（官方材料、覆盖统计、未知事项和 manifest_hash）。`planning_method` 区分 `explicit / rules / qwen3_base`，`planning_reason` 保存可解释的计划依据。政策材料只做官方来源字面命中，媒体转述单独计数，不生成政策影响或市场判断。

任务按 `collection → analysis → index → research` 执行，只完成研究所需步骤，不隐式宣称主题、事件候选或 PostgreSQL 迁移已更新。采集阶段依次尝试 AKShare 个股新闻、巨潮公告和启用的东方财富、富途牛牛、同花顺财经频道，每个来源独立降级；频道按企业名称或代码直接命中建立关联，未命中只保留上游线索。新代码自动建立本地企业研究对象，不要求先到公司管理页注册。研究选择先按时间排序，再按 `title_identity`（全半角、大小写与空白归一，保留数字和标点差异）去除相同标题，最多选取 `limit=100` 条；`duplicate_title_count` 单独统计。模型阶段只对入选新闻调用一次 `emotion`，输入严格为标题，按标题哈希复用结果，不扫描全库或重复执行分类、主体抽取。`AnalysisResult.input_scope=title` 用于区分旧的正文结果；完整三任务仍由显式分析维护入口执行。

`current_stage / steps / limitations` 提供真实进度。采集、模型或索引失败时可降级使用已有真实材料并返回 `partial`，不生成模拟新闻、模型结果或最新索引；研究简报生成失败才返回 `error`。同一 API 进程与采集、维护共用防重入锁，并发任务返回 409。未完成任务在服务启动时标记 `interrupted`，已保存数据保留，可重新发起；不会将重启前的 running 永久保留。恢复只由 FastAPI 启动事件触发，导入 `app.main` 或构建普通测试路由不会修改正在执行的任务。

### `GET /api/finsight/research/runs/{run_id}`

返回任务当前状态、已完成步骤、结构化错误代码、降级说明以及完成后的 `board_id / board`。用于前端轮询，不需要用户理解或手动调用维护接口。任务不存在返回 404。

### `GET /api/finsight/research/projects`

按创建时间倒序返回最近研究项目。`project_id` 直接复用 `research_run_id`，包含企业或政策主题、状态、材料数、更新时间和 Artifact 数，不复制新闻或快照。

### `GET /api/finsight/research/projects/{run_id}`

返回研究任务、同企业历史快照、Artifact 列表和 `conversation_ids`。对话只按 `research_run_id` 归集，不按名称猜测；政策项目的 boards 为空，policy_result 保留完整材料与缺口。

### `POST /api/finsight/research/projects/{run_id}/artifact`

为已完成公司或政策研究创建幂等 Artifact。请求体 `{"title": null}` 可使用默认标题；同一任务与输入清单重复调用返回同一 `artifact_id`，不生成副本。尚无研究结果返回 422。

### `GET /api/finsight/research/artifacts/{artifact_id}`

返回 Artifact 元数据、原研究任务、独立批注及边界。动态 ID 在客户端使用 URL 编码，后端解码后由 Pydantic 模型校验。

### `GET /api/finsight/research/artifacts/{artifact_id}/export`

导出不可变、无脚本 HTML，包含真实来源、材料、未知事项和执行记录；政策 Artifact 使用官方材料视图，两期 Artifact 附差异计数。导出前重新校验 manifest_hash，篡改版本返回 409。响应带 CSP、`nosniff`；`download=true` 增加下载响应头。该文件不是公网托管或全文转载授权。

### `POST /api/finsight/research/artifacts/{artifact_id}/annotations`

```json
{"author": "实际人员标识", "text": "独立复核意见"}
```

追加人工批注，不修改证据 HTML、原研究快照或模型输出。作者与内容均不能为空，最长分别为 100 和 3000 字符；批注不是自动事实或人工模型指标。

### `POST /api/finsight/research/board`

```json
{
  "stock_code": "300750",
  "question": "这家公司近期有哪些重要新闻？",
  "limit": 100,
  "comparison_limit": 0,
  "include_low_relevance": false,
  "published_before": "2026-12-08T15:59:59.999Z"
}
```

返回新闻标题、摘要、标题情绪、原始来源和覆盖统计。相同标题在选择阶段去重，`comparisons` 字段仅为兼容保留，默认不再计算或展示数值口径栏目；`unknowns` 只在确实缺少相关公司材料时返回，不附加无关的通用缺口。只使用公司直接关联材料；`upstream_only` 不进入公司结论。此独立接口默认只让标题直接包含企业名称或股票代码的材料进入研究，统一研究任务默认 `include_low_relevance=true`，同时展示相关提及和行业动态。

`question` 是记录在快照中的研究目标，不会伪装成开放式语义推理。`coverage` 分别返回 `direct_candidate_count / direct_material_count / excluded_mention_count / excluded_market_roundup_count / included_low_relevance_count`，避免用原始关联数量冒充实际研究材料数量。快照保存到 SQLite。

`published_after / published_before` 必须带时区，按来源 `published_at` 过滤并包含边界；开始时间晚于截止时间返回 422。`coverage.published_after / published_before / time_filter_basis / excluded_by_time_filter_count` 保存本次口径。缺失发布时间的材料在时间截断时不进入研究；这不等于回放当时完整信息环境。Web 截止日期按 Asia/Shanghai 当日 23:59:59.999 转换为 UTC。

### `GET /api/finsight/research/boards?stock_code=300750&limit=50`

按生成时间倒序列出同一企业的快照摘要，包含材料数量、公开时间截断和输入清单哈希，供前端选择比较，不返回整份正文。企业不存在返回 404。

### `GET /api/finsight/research/boards/{board_id}`

精确返回保存时的研究快照，不随新采集变化。快照不存在返回 404。

### `POST /api/finsight/research/boards/compare`

```json
{
  "before_board_id": "board:<32位小写hex>",
  "after_board_id": "board:<32位小写hex>"
}
```

比较同一企业、按生成时间排列的两个已保存快照，返回新增/退出材料、同一 news_id 的内容或元数据版本变化、来源陈述增删、未知事项新增/不再出现及未变化数量。同一快照、不同企业或前后顺序错误返回 422，不存在返回 404。差异只描述证据视图，受时间、相关性开关和数量上限共同影响；退出的材料不等于被撤回，不再出现的未知事项不等于已解决，不自动判断企业事实被证明或推翻。

### `POST /api/finsight/research/compare`

```json
{"left_news_id": "news:...", "right_news_id": "news:..."}
```

比较不同 news_id，返回 `same / rounded_match / period_mismatch / subject_mismatch / unit_mismatch / revision / numeric_conflict / incomparable`。同一 news_id 返回 422；缺主体、指标、期间或单位时不强行判断冲突。

### `POST /api/finsight/evaluation/simulated/run`

```json
{"limit": 20, "news_id": null}
```

运行 `simulated_rules_v1` 预标注并生成与 FinCUGE 的分歧队列。只写模拟评审表，不改变人工评审和人工指标。

### `GET /api/finsight/evaluation/simulated/report`

返回当前正文版本的模拟记录数、任务分歧及解释边界。分歧不是错误率，不能替代人工 Macro-F1、Precision 或 Recall。

### `GET/POST /api/finsight/companies/scheduler`

统一查看或启停 RSS、AKShare 和关注企业调度。启用定时采集仍需启动配置允许；手动采集不绕过 disabled 配置。
