# FinSight PostgreSQL + pgvector 检索第十阶段

验收日期：2026-11-27。

## 1. 实际交付

已在 Windows 当前用户目录部署便携 PostgreSQL，完成 pgvector 扩展验证、230 条新闻向量迁移、幂等迁移、pgvector 检索 Adapter 和真实 Agent 调用。

**本次迁移范围是新闻、新闻向量和当前索引元数据。** 其他材料、事件、主题、简报、Agent 会话等表仍使用 SQLite，不宣称全系统已完成 PostgreSQL 迁移。

## 2. 环境与安全边界

| 项目 | 实际值 |
|---|---|
| PostgreSQL | 16.11，官方便携包 |
| pgvector | 0.8.6，社区非官方 Windows 编译版本 |
| 数据库 | `finsight` |
| 地址 | `127.0.0.1:5433` |
| 用户 | `postgres` |
| 数据目录 | `.pgdata/` |
| 便携程序目录 | `.postgres/pgsql/pgsql/` |
| Python 驱动 | `psycopg[binary]==3.3.9` |

未使用管理员权限、系统服务或 Docker。`.postgres/`、`.pgdata/` 均被 Git 忽略。

SHA-256：

- PostgreSQL zip：`3761aee1252a2083679020b5dc79c75df2d567eea708a2cbb9f6ff5402e27101`
- pgvector zip：`faeaecb100488397ce5d38424b8c931be0f29e1668be7d4e75c26fe2eb056522`

pgvector 来自 [andreiramani/pgvector_pgsql_windows](https://github.com/andreiramani/pgvector_pgsql_windows)，仅在本机使用，未二次分发。生产采用前仍需审查其构建来源、许可和供应链安全。官方 pgvector 仓库当前没有可直接使用的 Windows Release 资产。

本机使用 `postgres + trust`，只适合回环地址，**不得暴露到局域网或公网**。

## 3. 扩展验证

实际执行 `CREATE EXTENSION vector`，版本为 0.8.6。测试向量结果：

| 向量 | 与 `[1,0]` 的余弦相似度 |
|---|---:|
| `[1,0]` | 1.0 |
| `[1,1]` | 0.7071067811865475 |
| `[0,1]` | 0.0 |

这证明 `<=>` 操作符和向量距离计算真实可用，不是用 Python 分数模拟 pgvector。

## 4. 新闻向量迁移

迁移脚本：`scripts/finsight_migrate_postgres.py`。

- 新闻：230 条。
- 向量：230 条，均为 512 维。
- 模型：`BAAI/bge-small-zh-v1.5`。
- manifest_hash：`6e799c4a71c5883d0fcd1d4d873b8d1c8210bb22e8ffb615bb9f5179c2bce4fc`。
- 原子事务写入新闻、向量和当前 manifest；首次 SQL 占位符错误已回滚并修复。
- 重复迁移再次返回 230 条，样本最近邻仍为相同 news_id，未产生重复记录。

迁移不修改 SQLite 或文件索引，旧后端可以显式保留用于兼容。

## 5. 实际检索与 Agent 验收

当前 FastAPI 使用：

```bash
FIP_FINSIGHT_RETRIEVAL_BACKEND=pgvector
```

查询向量与分词仍由独立 BGE CPU 子进程生成，数据库实际执行 `<=>` 相似度计算，随后进行精确词法与 RRF 排名融合。

实际结果：

- “人工智能+制造专项行动”目标新闻排名第一，pgvector `semantic_score=0.8069099302941617`。
- “货币政策 存款准备金率”中，包含“货币政策”的真实报道排名第一，`vector+lexical`。
- “存款准备金率”词法命中为 0，返回明确缺失提示，不把近邻当直接政策证据。
- `GET /api/finsight/retrieval/status` 返回 230 条、512 维、`current=true`。
- 受限 Agent 事件问答同样通过：session `353d5293a928463d8e75472d5ac905ae`，返回 1 个事件、3 条证据及完整工具轨迹。

完整回归：**164 passed**，覆盖数据库相似度、SQL 参数化、RRF、过期索引、缺失状态和查询编码。

## 6. 后端选择与剩余限制

- `FIP_FINSIGHT_RETRIEVAL_BACKEND=file` 保留文件后端用于兼容；`pgvector` 才是本次实际验证的数据库后端。
- 其他业务表仍待迁移，不能把“新闻向量已迁移”写成“全部数据库已迁移”。
- 当前 230 条规模没有必要使用近似索引；语义排序仍结合精确词法，不能将向量分数解释为事实置信度。
- 便携数据库和社区扩展适用于本机 MVP，正式部署需重新评估安装方式、权限、备份、升级与许可。
- 尚未配置 PostgreSQL 定时任务、全量迁移工具、Docker Compose 或公网安全部署。
