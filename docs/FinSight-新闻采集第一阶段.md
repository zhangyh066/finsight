# FinSight 新闻采集第一阶段：真实 RSS 纵切

验收日期：2026-11-27。

## 1. 本阶段边界

已完成：公开来源核查、RSS 获取、HTML/文本清洗、时间与 URL 规范化、独立 SQLite 新闻库、内容哈希去重、历史版本、采集日志、新闻查询与详情 API。

未包含：定时调度、全文网页抓取、FinCUGE 批量分析、主题提取、Embedding、事件聚类、Agent、Next.js 和 PostgreSQL 迁移。该阶段不是完整 FinSight MVP 验收。

旧 `data/platform.db` 和企业研究报告保持独立；新数据写入 `data/finsight.db`，该文件不纳入 Git。

## 2. 来源清单与使用边界

| feed | 来源证据 | 使用方式 | 权限与内容范围 |
|---|---|---|---|
| 国家统计局·数据发布 `stats_zxfb` | [官方 RSS 订阅页](https://www.stats.gov.cn/wzgl/rss/202302/t20230217_1912859.html)、[feed](https://www.stats.gov.cn/sj/zxfb/rss.xml) | 官方公开 RSS，最多处理最新 100 条 | `official_public / excerpt_only`；保存 feed 摘要，不推断全文转载权 |
| 国家统计局·数据解读 `stats_sjjd` | 同一官方 RSS 订阅页、[feed](https://www.stats.gov.cn/sj/sjjd/rss.xml) | 官方公开 RSS，最多处理最新 100 条 | 同上 |
| 中国新闻网·财经新闻 `chinanews_finance` | [robots.txt](https://www.chinanews.com/robots.txt)、[feed](https://www.chinanews.com/rss/finance.xml) | robots 允许公开路径，原生 RSS 返回实时条目 | `official_public / excerpt_only`；只保存 feed 摘要，不逐篇抓正文 |

所有 feed 都必须使用配置中的固定 URL；原文链接主机另有白名单。HTTP 重定向默认拒绝，响应上限 12MB，解析失败或部分条目失败不会整体伪报成功。

### 未采用的候选来源

- **FT 中文网**：robots.txt 对除指定搜索引擎外的爬虫 `Disallow: /`，已排除，不绕过。
- **经济观察网**：robots 允许，但金融 RSS 实际停留在 2011 年且缺少标准发布时间，不作为每日新闻源。
- **新浪财经**：官方 RSS 可访问，但原始 XML 的频道时间为 2018 年、新闻条目为 0，已移除。失败采集日志保留在数据库中，不删除历史。

公开可访问不等于可以全文转载。当前统一采用保守的 `excerpt_only`，没有将 feed 中的全文内容额外保存为可再分发全文库。

## 3. 真实采集结果

首次成功纵切：

| feed | HTTP | feed 返回条目 | 本次处理/入库 | 状态 | 说明 |
|---|---:|---:|---:|---|---|
| `stats_zxfb` | 200 | 500 | 100 | partial | 按配置只处理前 100 条，400 条未处理 |
| `stats_sjjd` | 200 | 500 | 100 | partial | 按配置只处理前 100 条，400 条未处理 |
| `chinanews_finance` | 200 | 30 | 30 | available | 全部入库 |

合计 **230 条**：国家统计局 200 条、中国新闻网 30 条。latest successful run IDs：

- `stats_zxfb`：`57aea471bf95443fb7729f4f6a212876`
- `stats_sjjd`：`0d2c497f52cc4162adaafa724a42b126`
- `chinanews_finance`：`c7b798b8776e4a57b9a0c2326bccdd42`

本轮 3/3 配置 feed HTTP 成功，纳入处理的 230/230 条目入库。它不代表长期采集成功率已经达到 95%，也不代表 feed 全部历史条目已经处理。

## 4. 数据质量审计

只读脚本：

```bash
PYTHONPATH=. ./.venv/Scripts/python.exe scripts/finsight_audit.py
```

实际结果：

- 新闻 230 条；规范化 URL 230 个；news_id 230 个。
- 标题、内容哈希均为 230 个不同值，`duplicate_of=0`。
- 标题、feed 内容、发布时间缺失均为 0。
- HTTPS URL 为 230/230。
- 200 条国家统计局记录有来源文档 ID；其余 30 条使用稳定原始 URL。
- 发布时间范围：2026-04-17 至 2026-11-27；采集时间与发布时间分别保存。
- 内容长度最小 14、中位数 154.5、最大 247 字符。

**内容存在率是 230/230，但全文覆盖率不是 100%。** 当前保存的是 feed 摘要或必要片段，`content_scope=excerpt`，不据此声称正文完整。

## 5. 真实重复运行

再次执行同一采集命令：

- `stats_zxfb`：100 条 `unchanged`，0 新增。
- `stats_sjjd`：100 条 `unchanged`，0 新增。
- `chinanews_finance`：30 条 `unchanged`，0 新增。

数据库仍为 230 条，没有重复新闻。采集时间可以更新，内容语义变化才生成历史版本。

## 6. 实际 API 验收

平台 FastAPI 在 `127.0.0.1:8100` 实际运行，完成以下真实调用：

- `GET /api/finsight/stats`：返回 230 条及分来源统计。
- `GET /api/finsight/sources`：返回上述三个配置 feed。
- `GET /api/finsight/news?q=人工智能&limit=3`：返回 1 条中国新闻网当日报道《我国加速推进“人工智能+制造”专项行动》。
- `GET /api/finsight/news/news:22fd3c90d9bbebc27a39be34`：详情 ID 与搜索结果一致。
- [原始报道](https://www.chinanews.com.cn/cj/2026/11-27/10738600.shtml)保留在详情 `original_url`。
- `GET /api/finsight/collections?limit=3`：最近批次分别为 available、partial、partial，重复运行 unchanged 数量正确。
- 不带时区的时间过滤返回 422，不静默解释为本地时间。

## 7. 自动化测试

- 基线：92 项通过。
- 新增 RSS、权限、主机白名单、超限、重定向、日期、幂等、历史版本、部分失败和 API 测试 13 项。
- 当前完整回归：**105 项通过**。

测试夹具只写临时目录，不进入真实新闻库。真实验收另使用上述 230 条记录，不以单元测试代替真实采集。

## 8. 启动与复现

```bash
cd /d/financial-intelligence-platform

# 启动平台 API
PYTHONDONTWRITEBYTECODE=1 ./.venv/Scripts/python.exe -m uvicorn app.main:app \
  --host 127.0.0.1 --port 8100

# 手工触发三个已配置 feed；不会启动定时任务
PYTHONIOENCODING=utf-8 PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. \
  ./.venv/Scripts/python.exe scripts/finsight_collect.py

# 只采集一个 feed
PYTHONPATH=. ./.venv/Scripts/python.exe scripts/finsight_collect.py \
  --feed chinanews_finance

# 只读数据质量审计
PYTHONPATH=. ./.venv/Scripts/python.exe scripts/finsight_audit.py

# 完整回归
PYTHONDONTWRITEBYTECODE=1 ./.venv/Scripts/python.exe -m pytest -q -p no:cacheprovider
```

## 9. 下一阶段入口

1. 在这批真实新闻上执行 FinCUGE 单 GPU 串行分析，保存三任务原始输出、截断和 decision。
2. 建立独立的新领域人工评估集，不能把原 FinCUGE 指标直接当作新数据成绩。
3. 明确摘要与主题实现，不把主体抽取改称主题提取。
4. 数据质量通过后，再进入 PostgreSQL/pgvector、候选事件和 Agent；当前不提前宣称这些能力。
