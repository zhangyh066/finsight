# FinSight 文档索引

## 开始使用

- [项目首页与 Quick Start](../README.md)
- [系统架构图](架构图.md)
- [API 说明](API.md)
- [PostgreSQL 本地启动](PostgreSQL本地启动.md)
- [备份与恢复](备份与恢复.md)
- [外部依赖与安装边界](EXTERNAL_DEPENDENCIES.md)
- [贡献与开发约束](../CONTRIBUTING.md)
- [GitHub 发布检查清单](GitHub发布检查清单.md)

## 当前能力与验收

- 3–5 轮短连续研究对话：一份 Qwen3 底座的双模推理、结构化企业/时间/证据继承、原始底座受约束查询改写、前端消息回放；当前完整后端回归 370 项，详见 [API 说明](API.md) 与 [已知问题与数据限制](已知问题与数据限制.md)。
- [产品审查与研究简报第二十九阶段](FinSight-产品审查与研究简报第二十九阶段.md)：行情噪声隔离、研究相关性口径、Markdown 导出、快照分享、公司直达与 355 项测试。
- [证据研究板与多源情报第二十八阶段](FinSight-证据研究板与多源情报第二十八阶段.md)：多频道、Claim Ledger、对照、快照、模拟分账与 353 项测试。
- [多公司关注与 AKShare 第二十七阶段](FinSight-多公司监控与AKShare第二十七阶段.md)：关注列表、多对多关联、两家公司真实采集、1,020 次推理与 327 项测试。
- [Scheduled 自动采集与刷新第二十三阶段](FinSight-Scheduled自动采集与刷新第二十三阶段.md)：真实自动采集、36 条新增、289 条新闻与 867 次推理。
- [一键维护刷新第二十阶段](FinSight-一键维护刷新第二十阶段.md)：六步维护顺序、失败即停与真实幂等结果。
- [PostgreSQL 连接超时第二十一阶段](FinSight-PostgreSQL连接超时第二十一阶段.md)：数据库不可用时明确失败。
- [PostgreSQL 简报运行时第二十四阶段](FinSight-PostgreSQL简报运行时第二十四阶段.md)
- [PostgreSQL Agent 运行时第二十五阶段](FinSight-PostgreSQL-Agent运行时第二十五阶段.md)
- [PostgreSQL 主题运行时第二十六阶段](FinSight-PostgreSQL主题运行时第二十六阶段.md)

## 人工评估与事件

- [人工评估闭环第十五阶段](FinSight-人工评估闭环第十五阶段.md)：标签口径、评审流程、指标与零标签边界。
- [人工评估 Web 第十六阶段](FinSight-人工评估Web第十六阶段.md)：标注工作台与自动评审人拒绝。
- [最新事件候选第十七阶段](FinSight-最新事件候选第十七阶段.md)
- [事件候选人工复核第十八阶段](FinSight-事件候选人工复核第十八阶段.md)
- [事件评估口径第十九阶段](FinSight-事件评估口径第十九阶段.md)：覆盖率、候选接受率与小样本降级。

## 数据、权限与限制

- [已知问题与数据限制](已知问题与数据限制.md)
- [第三阶段专项审计报告](第三阶段专项审计报告.md)
- [第三阶段验收报告](第三阶段验收报告.md)
- [第四阶段验收报告](第四阶段验收报告.md)

## 历史阶段文档

`FinSight-*第*.md` 文件按实施顺序保留新闻采集、模型分析、检索、事件、Agent、主题、简报、PostgreSQL 和人工评估的真实增量记录。它们是历史验收证据，不应被理解为当前全部指标均已达标。

早期企业研究设计与验收：

- [第二阶段验收报告](验收报告.md)
- [第三阶段实施与迁移方案](第三阶段实施与迁移方案.md)
- [第四阶段 Research Intelligence Agent 技术方案](第四阶段Research Intelligence Agent技术方案.md)
- [第四阶段 Research Intelligence Agent 验收](第四阶段验收报告.md)

## 截图

`screenshots/` 保存真实浏览器验收图，包括新闻、事件时间线、简报、人工评估和 PostgreSQL 运行时页面。截图只用于展示，不代替可复现测试或真实数据。
