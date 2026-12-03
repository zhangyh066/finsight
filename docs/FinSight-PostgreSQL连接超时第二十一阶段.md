# FinSight PostgreSQL 连接超时第二十一阶段

验收日期：2026-12-03。

## 1. 问题与修复

此前恢复服务时确认：PostgreSQL 未运行会使同时启用 pgvector 和 PostgreSQL 调度状态的 FastAPI 在初始化阶段持续等待，Next.js 随后因 8100 不可用而返回错误。

本次在统一 `PgVectorNewsStore` 连接工厂加入：

```python
psycopg.connect(dsn, connect_timeout=connect_timeout)
```

- 默认每次连接超时 5 秒，可构造参数设置为 1–60 秒。
- 非法值 0、负数或大于 60 会直接拒绝。
- `PostgresSchedulerRepository`、pgvector 检索和业务迁移均复用该 Store，因此同样获得有限连接超时。
- 自定义 connection_factory 的既有测试与调用方式保持兼容。

实现位于 `app/finsight/pgvector_store.py`。

## 2. 测试与实际启动验证

新增 5 项测试：

- 正常初始化传递指定 connect_timeout。
- 0、-1、61 三种非法值被拒绝。
- 回环不可用端口在有限时间内抛出 `psycopg.OperationalError`。

进一步使用不可用回环端口执行完整 `import app.main`，同时启用 pgvector 和 PostgreSQL 调度：

- 应用以退出码 1 明确失败。
- 最终异常为 `psycopg.errors.ConnectionTimeout: connection timeout expired`。
- 总耗时约 8.945 秒；应用包含多个独立 PostgreSQL 初始化，因此总耗时不等于单次 connect_timeout。
- 不再把数据库不可用表现为无限等待或伪造可用状态。

随后恢复真实 5433 配置并重启 FastAPI，状态为：

- `storage_backend=postgres`
- `enabled=true`
- `running=true`

全量回归：**216 passed in 26.67s**，原 211 项测试继续通过。

## 3. 运维边界

- 启动前仍应先执行 `pg_isready`，超时只负责明确失败，不负责自动恢复数据库。
- 连接超时不是 SQL 查询超时、迁移超时或分布式锁；长时间查询和迁移仍有各自脚本超时控制。
- 数据库恢复后需要重新启动因初始化失败而退出的 FastAPI。
- 不得通过静默切换 file/SQLite、伪造健康状态或继续提供过期数据掩盖 PostgreSQL 故障。
