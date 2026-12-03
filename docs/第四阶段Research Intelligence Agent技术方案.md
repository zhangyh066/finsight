# 第四阶段 Research Intelligence Agent 技术方案

> 状态：第四阶段已全部实现并通过真实验收；最终结果见 `docs/第四阶段验收报告.md`。

## 1. 核心结论

建议使用**确定性问题路由器 + 固定 LangGraph 证据子图 + 最多一次补充检索**，而不是开放动态 Agent。

原因：

- 当前没有外部 LLM，FinCUGE 是专用模型，不能承担通用问题规划和自由报告生成。
- 第二、第三阶段已有固定工具、材料管理、来源组、事件和引用校验，可直接复用。
- 金融回答的关键不是自由探索，而是证据需求可表达、结论可验证、缺失可拒绝。
- 固定结构会牺牲部分开放式表达能力，但能显著降低虚构 evidence_id、无依据推断和因果误读。

对于真正需要多跳探索的问题，只允许由“缺失证据规则”触发一次额外查询；不允许模型自主形成无限工具循环。

## 2. 事实、来源陈述、推断与未知

新增 `AtomicClaim` 契约：

| 字段 | 用途 |
|---|---|
| `claim_id` | 由规范化结论内容和实际 evidence_id 确定性生成 |
| `claim_type` | `fact / source_statement / inference / unknown` |
| `subject / predicate` | 企业、指标、事件或行业对象及关系 |
| `value / unit / period` | 数值、单位、报告期或事件时间 |
| `evidence_ids` | 只能来自本次 EvidenceRegistry |
| `support_status` | `supported / partially_supported / unsupported / conflicting` |
| `source_group_ids / event_id` | 保留来源独立性和事件关系 |
| `rule_id` | 推断使用的确定性规则；原始事实不得填写 |
| `quote_start / quote_end` | 来源陈述对应的原文片段位置 |
| `limitations` | 结论的已知边界 |

`inference` 与 `fact` 必须分栏。`unknown` 不是负面或正面结论，而是缺失材料及其原因。

## 3. Research Intelligence Agent 工作流图

```mermaid
flowchart TD
    Q[用户企业研究问题] --> R[确定性问题解析]
    R --> C[EFDW 企业消歧与统一 company_id]
    C --> P[生成 EvidenceRequirement<br/>指标/期间/来源/材料类型]

    P --> E[EFDW 只读财务查询]
    P --> M[SQLite 材料与事件查询]
    P --> D[MinerU 离线研究方法检索]

    E --> G[EvidenceRegistry<br/>实际工具输出白名单]
    M --> G
    D --> G

    G --> B[类型化 AtomicClaim 构造]
    B --> S{结构、权限、语义支持和冲突校验}
    S -->|证据充分| T[确定性回答模板]
    S -->|可补充缺口| F{是否已补充过一次}
    F -->|否| P
    F -->|是| U[标记 unknown / 缺失材料]
    S -->|不可补充或存在冲突| U
    U --> T
    T --> V[引用存在性与 claim 支持校验]
    V --> A[事实/来源陈述/推断/未知分栏回答]
```

约束：

- 补充检索最多一次，MinerU 不因重试产生外部生成 API 调用。
- 不在该工作流中重新训练或重新推理既有新闻；FinCUGE 只复用已保存输出。
- EFDW 仍只允许现有只读接口。
- 任何问题都可以返回证据不足，不以“必须回答”为目标。

## 4. 防止虚构 evidence_id

采用四层约束：

1. **工具输出注册**：EvidenceRegistry 只接收本次 EFDW、材料和 MinerU 实际返回的 ID。
2. **程序化引用**：`cite()` 只接受 Registry 中的键，模板或模型不能自由输入新 ID。
3. **类型化结论绑定**：财务结论绑定具体 EFDW 指标、年份和原值；来源陈述绑定原文片段；MinerU 绑定实际 chunk_id。
4. **输出后校验**：扩展现有引用校验到 AtomicClaim；未知 ID、未声明引用和声明未引用都报错，相关 claim 被移除或降级为 unknown。

不存在“模型先写引用、系统再猜它想引用哪条”的路径。

## 5. 验证引用是否真正支持结论

引用存在不等于语义支持。需要类型化校验器：

### 财务事实

- company_id、指标名、年份、单位和数值必须与 EFDW EvidenceItem 完全一致。
- 年度变化必须使用同一企业、同一指标、相同单位和两个真实年度值。
- 任何差值由代码计算并保存输入值，不能由模型心算或补全 NULL。

### 来源陈述

- 必须有原始材料、原始 URL、发布者、发布时间和权限允许的文本。
- 使用 quote_start/quote_end 或精确文本哈希核对引用片段。
- 内容超出片段时只能降级为 unknown，不能凭全文印象回答。
- `original_checked` 只证明核查过原文，不证明陈述为真。

### 推断

- 必须列出 rule_id、全部前提 evidence_id 和限制。
- 推断单独展示，不改写为“事实表明”。
- 缺少任一必要前提时不得生成推断。

### 冲突

- 对同一企业、指标、报告期、单位和事件比较不同来源陈述。
- 数字不同或口径不明时并列展示，不按来源数量投票，不自动选边。
- 一致性只写“来源表述一致”，不写“事实已证实”。

## 6. 避免相关性与因果关系混淆

- 年度共同变化只能写成“同时发生/指标变化”，不能写“导致”。
- 行业增长与宁德时代财务增长不能直接构成公司因果结论。
- FinCUGE 情绪不能作为经营改善、风险消失或股价预测的证据。
- 若原文自身提出因果主张，只能作为该来源的陈述引用，不能升级为平台事实。
- 不引入自动因果评分；因果问题在缺少研究设计和直接证据时返回 unknown。

## 7. 现有模块复用

| 现有能力 | 第四阶段复用方式 |
|---|---|
| EFDW Adapter | 只读企业解析、年度指标和原始单位 |
| SQLite materials/revisions | 按企业、期间、来源类型、document_type、事件查询 |
| source_group / duplicate_of / event_id | 独立性、内容重复和事件归属 |
| Source Coverage | 判断样本与来源缺口，不输出客观性总分 |
| FinCUGE 原始输出 | 作为材料的情绪、分类和主体分析，不承担问题规划 |
| MinerU Adapter | 只读学术方法检索，with_llm=False |
| EvidenceItem 与引用校验 | 注册证据、结构校验、未知引用拦截 |
| evidence_template | 以 AtomicClaim 为输入生成确定性回答 |
| Streamlit | 问题输入、分栏回答、证据卡片和缺失材料展示 |

## 8. API 设计

### 8.1 新增研究问答

`POST /api/research/ask`

请求：

```json
{
  "question": "宁德时代2025年营收和净利润如何变化？",
  "company_query": "300750",
  "period_start": 2024,
  "period_end": 2025,
  "source_types": ["company_official", "financial_media"],
  "top_k": 5
}
```

- `company_query` 可省略，但问题无法唯一确定企业时返回 `needs_input`。
- 不提供 `use_llm`、模型名称或任意工具名称参数。
- `top_k` 只控制离线文献检索，不允许无限扩表。

响应核心结构：

```json
{
  "status": "available | partial | missing | needs_input | error",
  "answer": {
    "direct_answer": "确定性文本",
    "facts": [],
    "source_statements": [],
    "inferences": [],
    "unknowns": []
  },
  "claims": [],
  "evidence": [],
  "source_coverage": {},
  "tool_trace": [],
  "errors": [],
  "limitations": [],
  "trace_id": "..."
}
```

### 8.2 现有接口增量

- `GET /api/materials`：增加 source_type、document_type、event_id、报告期和年份过滤，不改变旧响应兼容字段。
- `GET /api/source-coverage/{stock_code}`：增加核心元数据、original_checked、全文范围、权限和来源组覆盖指标。
- `POST /api/research/report`：继续保留现有综合报告，不与自由问题接口耦合。

### 8.3 错误与拒绝

- `needs_input`：企业、报告期或问题类型不明确。
- `missing`：没有所需证据，并列出缺失材料。
- `partial`：部分问题可回答，其余进入 unknowns。
- `error`：工具或校验失败，不生成替代结论。

## 9. 开发任务拆解与预计工作量

以下为本机 MVP 的工程人日估计，不含寻找和授权新数据源的外部等待时间。

| 任务 | 内容 | 预计工作量 |
|---|---|---:|
| 0. 审计修正 | PDF 来源类型、完整率拆分、证据分层展示、回归测试 | 0.5 人日 |
| 1. 证据与结论契约 | EvidenceRegistry、AtomicClaim、权限和引用语义校验 | 1.0 人日 |
| 2. 问题解析与证据计划 | 企业、指标、年份、来源需求路由和 needs_input | 1.0 人日 |
| 3. 支持与冲突校验 | 数值/单位核对、原文片段、推断规则、冲突和 unknown | 1.5 人日 |
| 4. 工作流、API 与页面 | 固定 LangGraph、一次补充检索、研究问答页面 | 1.0 人日 |
| 5. 真实验收 | 当前真实材料、异常、降级、浏览器和文档 | 1.0 人日 |
| **合计** | 不含外部数据授权等待 | **约 6 人日** |

## 10. 风险清单

| 风险 | 等级 | 控制措施 |
|---|---|---|
| 引用存在但不支持结论 | 高 | 类型化语义校验、原文片段、精确财务比对 |
| 模型生成不存在的 evidence_id | 高 | Registry 白名单、程序化 cite、输出后校验 |
| 把媒体转载当成独立验证 | 高 | source_group 与 claim 级原始事实来源 |
| 把相关变化写成因果 | 高 | 推断分栏、禁用无证据因果措辞、unknown |
| 小样本被解释为整体经营 | 高 | Source Coverage、样本不足、禁止综合评级 |
| 单位或精度差异导致错误合并 | 高 | 单位规范化、冲突并列、人工核查依据 |
| 片段被当成完整全文 | 中高 | content_scope、quote span、权限与范围校验 |
| MinerU 学术结果被当成企业证据 | 中高 | research_reference 隔离，仅用于方法问题 |
| 动态 Agent 无限检索 | 中高 | 固定子图、最多一次补充、无自主工具循环 |
| 为了回答问题而补造结论 | 高 | unsupported 直接拒绝，缺失材料显式返回 |
| 新接口破坏既有系统 | 中 | 保留 58 项测试和旧 API，分阶段增量实施 |

## 11. 验收标准

### 必须保持

- 原 58 项测试继续通过，EFDW 只读、FinCUGE 不重训、无付费 API 或外部 LLM。
- 第二、第三阶段接口和材料历史不被重写。
- 官方 PDF 来源分类和完整率口径先完成修正。

### 核心正确性

1. 财务回答与 EFDW 原值、年份、单位完全一致。
2. 任意未知 evidence_id 都不能进入正式回答。
3. 引用存在但数值、期间或原文片段不匹配时，claim 被拒绝。
4. 事实、来源陈述、推断和未知在 API 与页面上明确分区。
5. 同一事件转载不增加独立事实证据；多源一致不标为事实已证实。
6. 相关性、行业趋势或情绪不能自动变成公司因果结论。
7. 冲突来源并列展示，保留原始链接、报告期和单位。
8. 缺证据时列出缺失材料，不生成无依据回答。
9. 相同问题可重复执行，工具轨迹和结论状态可审计。

### 真实场景

- “2025 年营收和净利润如何变化”：只使用 EFDW 实际值。
- “财联社与公司年报是否完全一致”：展示精度、单位和来源陈述差异，不宣称独立审计。
- “行业装车量增长是否证明宁德时代份额提升”：指出行业材料不能直接证明该家公司结论。
- “近期是否存在监管风险”：监管材料缺失时回答无法判断，而不是“无风险”。
- 注入伪造 evidence_id、错误年份或错误单位：校验必须拒绝。

## 12. 实施门槛

本方案已获实施授权。第三阶段专项审计的三个修正已完成并验证，现按 EvidenceRegistry、AtomicClaim 和固定问答工作流的顺序实施，避免把已有统计口径问题带入第四阶段。


## 13. 实施记录：EvidenceRegistry 与 AtomicClaim

已完成：

- EvidenceRegistry 只接受真实 EvidenceItem，重复 ID、未知 ID 和证据类型不匹配均会拒绝。
- `cite()` 由 Registry 白名单生成引用，不接受模型自由指定证据。
- AtomicClaim 区分 fact、source_statement、inference、unknown；默认 support_status=unsupported。
- claim_id 由规范化结论、证据、单位、期间、规则和限制确定性生成，调用方不能自定义。
- inference 必须有 rule_id，非推断不得使用 rule_id；原文 quote_start/quote_end 成对校验。
- unknown 可以只包含缺失原因和所需材料，不创建虚假证据。

自动化测试达到 **67 passed**，原第二阶段 23 项继续通过。真实报告 245 条证据全部注册成功，未知 evidence_id 被拒绝；真实验证 trace_id 为 `8823832f2384426c932e4bc71a7efbd9`。

下一步：确定性问题解析、EvidenceRequirement 和固定证据计划。


## 14. 实施记录：确定性问题解析与证据计划

已实现 ResearchQuestionParser、ResearchQuestion、EvidenceRequirement 和 EvidencePlan：

- 识别七类问题：财务趋势、企业事件、行业分析、来源核对、方法论、综合研究和未知。
- 支持企业代码、公司查询、财务指标别名、年份/年份区间、来源筛选和因果诉求识别。
- 每个证据需求包含来源、类型、是否必需、最小材料数、指标、期间、来源类型和用途。
- 所有计划最多允许一次补充检索；未知企业、多个代码、起止年份冲突和未知问题类型均进入 missing_inputs。
- 不调用 FinCUGE 或外部 LLM 作为问题规划器。
- 来源核对问题会把识别到的指标传入 EFDW 查询；监管风险问题明确要求监管与披露材料；行业问题只允许行业来源承担近期行业证据。

自动化测试达到 **75 passed**，原第二阶段 23 项继续通过。真实问题路由已验证：财务趋势、来源核对、行业因果边界和监管风险均生成正确证据需求，没有缺失输入被静默忽略。

下一步：AtomicClaim 的财务一致性、原文片段、推断规则、冲突和 unknown 校验。


## 15. 实施记录：支持、冲突、推断与未知校验

已实现 ClaimValidator：

- 财务事实逐项核对 company_id、指标、年份、单位和 EFDW 原值，NULL 或错误值不能通过。
- 来源陈述核对权限、content_scope、报告期和精确原文 quote span；original_checked 不等于事实已证实。
- 推断目前只支持注册的 `year_over_year_delta`，必须有两个真实年度值，差值由确定性代码核对。
- 未知证据 ID 会转成 unknown、清空伪造值与引用，并列出原因。
- 数值冲突按企业、指标、期间和单位规范化检测；元/千元/万元/亿元及百分比可统一比较。
- 舍入精度兼容不会被误判为事实冲突；真正冲突双方标记为 conflicting，不按来源数量投票。

自动化测试达到 **83 passed**，原第二阶段 23 项继续通过。

真实校验 trace_id 为 `516367a2cce4489da035b80b0e73b5cf`：EFDW 精确营收通过，错误数值失败，官方 PDF 精确片段通过，权限未知正文失败，FinCUGE 输出作为财务事实被拒绝。

下一步：将 Registry、问题解析和 ClaimValidator 接入固定研究问答工作流、API 与 Streamlit 页面。


## 16. 最终实施与验收

第四阶段已全部实现并通过真实验收，见 [第四阶段验收报告](第四阶段验收报告.md)。

- 最终实现与本方案一致：确定性路由、固定 LangGraph、EvidenceRegistry、AtomicClaim、ClaimValidator 和 evidence_template。
- 新增 `POST /api/research/ask` 与 Streamlit 研究问答页面。
- 真实场景覆盖财务、来源核对、行业因果、监管缺失、MinerU 方法和 needs_input。
- MinerU 中断和 EFDW 实际中断均不生成替代事实；恢复后健康检查全可用。
- 最终 **92 passed**，原第二阶段 23 项和第三阶段 58 项继续通过。
