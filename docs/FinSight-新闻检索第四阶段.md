# FinSight 新闻检索第四阶段：BGE + 精确词法混合召回

验收日期：2026-11-27。

## 1. 本阶段边界

已完成：独立 BGE 新闻向量索引、版本一致性、幂等构建、精确词法召回、RRF 融合、来源/时间过滤、过期索引拒绝和真实 API 查询。

本阶段不是完整 RAG 回答系统：没有生成答案、没有外部 LLM、没有事件聚类，也没有完成 PostgreSQL/pgvector 部署。文件索引是当前可替换 Adapter 的实现，MinerU 的 2,636 块学术索引保持只读且未复用为新闻数据。

## 2. 真实索引

| 项目 | 实际结果 |
|---|---|
| 新闻文档 | 230 |
| 跳过文档 | 0 |
| 向量维度 | 512 |
| 模型 | `BAAI/bge-small-zh-v1.5` |
| 设备 | CPU 独立子进程 |
| LLM | `llm_called=false` |
| manifest_hash | `6e799c4a71c5883d0fcd1d4d873b8d1c8210bb22e8ffb615bb9f5179c2bce4fc` |
| 初次构建耗时 | 约 61 秒 |
| 重复构建 | `already_current`，不重复编码 |

索引位于本机 `data/finsight_news_index/`，已被 Git 忽略。每个版本使用新闻 ID 与正文哈希生成 manifest，完整写入 `documents.jsonl / vectors.npz / meta.json` 后才原子更新 `current.json`。查询同时校验清单，旧版本返回 `stale`，API 返回 409。

BGE 子进程强制：`CUDA_VISIBLE_DEVICES=""`、离线模型加载、禁止自动下载、清除 LLM 环境变量。GPU 进程列表仍只有原 FinCUGE 实例。

## 3. 混合召回

召回分两部分：

1. BGE 标题 + feed 摘要向量余弦相似度排名。
2. MinerU 中文分词后的精确词法排名：命中标题计 3、命中内容计 1；长查询保留紧凑短语匹配。

两路只通过 RRF 排名融合，不把余弦相似度与词法次数直接相加：

```text
RRF(d) = 1 / (60 + vector_rank)
       + 1 / (60 + lexical_rank)（仅有词法命中时）
```

返回字段：

- `score`：RRF 排名分，不是概率。
- `semantic_score`：BGE 余弦相似度。
- `lexical_score`：可解释词法命中分。
- `recall_sources`：`vector`、`lexical` 或 `vector+lexical`。
- `lexical_hit_count`：本次精确词法命中的候选数。

没有词法命中时，API 明确提示“结果仅为语义近邻，不能作为精确事实证据”。

## 4. 真实查询结果

### 4.1 已知主题

查询：`人工智能+制造专项行动`。

第一条为真实目标新闻《我国加速推进“人工智能+制造”专项行动》：

- news_id：`news:22fd3c90d9bbebc27a39be34`
- BGE `semantic_score=0.8069100379943848`
- `lexical_score=16`
- `recall_sources=vector+lexical`
- [原始来源](https://www.chinanews.com.cn/cj/2026/11-27/10738600.shtml)

目标新闻在 Top-5 中排名第一，详情 ID 与前期新闻记录一致。

### 4.2 精确词法对纯向量的修正

查询：`货币政策 存款准备金率`。

纯向量测试曾将《2027丁未（羊）年贵金属纪念币今日发行》排在第一，说明语义近邻可能偏离精确主题。加入词法召回后：

1. 《超6000亿元就位 回购增持再贷款如何构建资本市场“缓冲垫”？》升至第一，含真实“货币政策”词法命中，`recall_sources=vector+lexical`。
2. 纪念币新闻降为第二，`recall_sources=vector`、`lexical_score=0`。

数据库精确搜索“存款准备金率”实际为 0 条，没有通过生成或改写标题制造命中。

### 4.3 缺失、过滤和版本边界

- 单独查询“存款准备金率”：`lexical_hit_count=0`，API 明确提示只有语义近邻，不能把近邻结果当作该政策的直接证据。
- `feed_id=chinanews_finance`：返回结果全部属于该 feed。
- 查询 2027 年时间范围：`status=missing`、`hits=[]`，不生成未来新闻。
- 正文清单改变后：状态为 `stale`，检索返回 409，不混用旧向量。

## 5. API 与测试

- `GET /api/finsight/retrieval/status`：230 条、512 维、CPU、`current=true`。
- `GET /api/finsight/retrieval/search?q=...`：真实混合召回及原始链接。
- 重复构建：`already_current`。
- 完整回归：**131 passed**。

覆盖：幂等构建、向量形状、词法融合、RRF、feed/时间过滤、空查询、过期索引、缺失索引、损坏元数据、CPU/离线环境、LLM 变量清理和 API 错误映射。

## 6. 验收限制

- 当前是真实检索 smoke，不是人工标注问题集上的 Recall、MRR 或 nDCG 评估。
- 语义得分和 RRF 分都不是正确率、事实置信度或事件聚类置信度。
- 词法命中只证明文本含有该词，不证明新闻讨论同一事件，更不证明因果。
- 当前没有生成式回答，因此没有宣称 RAG 来源覆盖率或事实支持率达标。
- PostgreSQL/pgvector、混合结果持久化、事件聚类、Agent 和 Next.js 仍需后续实现。

## 7. 复现

```bash
# 构建或幂等确认索引
PYTHONPATH=. ./.venv/Scripts/python.exe scripts/finsight_build_index.py

# 真实 API
curl "http://127.0.0.1:8100/api/finsight/retrieval/status"
curl --get "http://127.0.0.1:8100/api/finsight/retrieval/search" \
  --data-urlencode "q=人工智能+制造专项行动" --data-urlencode "top_k=5"
```

下一阶段应使用这些候选进行独立事件关联：向量与词法只形成候选，结合主体、时间、数字、公告编号和修订关系，不自动合并成事实事件。
