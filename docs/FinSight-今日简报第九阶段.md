# FinSight 今日简报第九阶段：确定性证据简报与 Web 页面

验收日期：2026-11-27。

## 1. 交付范围

已实现指定日期的确定性财经简报、覆盖统计、原文引用、历史持久化、幂等 ID、FastAPI 和 Next.js 页面。未调用外部 LLM，不生成开放式新闻摘要。

固定五段：

1. 已复核事件。
2. 本日信息概况。
3. 政策相关原文。
4. 产业与科技动态。
5. 待核查事项。

## 2. 真实简报

- 日期：2026-11-27
- briefing_id：`briefing:f48ab96d57ab3af5103d1e33`
- 状态：`partial`
- 当日材料：19 条，全部来自 `chinanews_finance`。
- 已复核事件：1 个，包含 2 篇材料。
- 政策相关原文：3 条。
- 产业与科技动态：3 条。
- 待核查事项：2 条。
- 去重证据：22 条，全部保留原始来源链接。

状态为 `partial`，因为 19 条材料全部为 feed 摘要，不能解释为全文覆盖。新闻数量只描述当前样本，不表示市场热度。

![FinSight 今日简报](screenshots/13-FinSight今日简报.png)

## 3. 关键实现

- 按 Asia/Shanghai 的原始发布日期筛选新闻、事件和候选，不能用采集时间替代。
- 事件档案、主题原文和候选分别处理，不用主题或候选冒充已确认事件。
- 每条 section item 保存 evidence_ids，并在生成前验证全部 ID 存在。
- briefing_id 由模板版本、日期、top_k、新闻 ID 和事件 ID 哈希生成，重复生成不创建重复简报。
- Next.js 使用同一 FastAPI 结果，页面与后端保持一致。

## 4. 发现并修复的问题

主题注册原先使用 SQLite `INSERT OR REPLACE`，服务重启时会删除并重建父主题，触发 `ON DELETE CASCADE` 清空主题关联，导致简报政策与产业部分为空。现已改为不删除父行的 UPSERT，并新增重新初始化不丢关联的回归测试。真实主题已重建，简报五段内容均恢复。

空日期 `2020-01-01` 已实际验证：`missing`、0 条材料、0 条证据，各段明确显示无材料，不生成虚构新闻。

## 5. 自动化与浏览器验收

- 完整后端回归：**159 passed**，覆盖五段结构、证据校验、幂等、空日期、候选日期过滤、API 和主题注册防级联删除。
- `npm run typecheck` 与 `npm run build` 通过，新增 `/briefings` 动态路由。
- 浏览器实际显示 19 条材料、22 条证据、政策原文、产业新闻和待核查事项。
- 空日期浏览器页面也显示 `missing`，不是只检查后端。

## 6. 使用方式

FastAPI：

```text
POST /api/finsight/briefings/generate
GET  /api/finsight/briefings
GET  /api/finsight/briefings/{briefing_id}
```

生成参数：`date=YYYY-MM-DD`、`top_k=1–10`。未指定日期时使用 Asia/Shanghai 当前日期。

CLI：

```bash
PYTHONPATH=. ./.venv/Scripts/python.exe scripts/finsight_generate_briefing.py \
  --date 2026-11-27 --top-k 3
```

Web：`http://127.0.0.1:3000/briefings?date=2026-11-27`

## 7. 剩余限制

- 简报是确定性证据编排，不是新闻摘要、投资评级或全面市场回顾。
- 当前日期覆盖以来源配置为限，不代表全网全部重要事件。
- 待核查事项只说明需要复核，不代表负面风险或事实成立。
- PostgreSQL/pgvector 迁移、定时采集和完整人工验收仍需后续完成。
