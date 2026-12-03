# FinSight FinCUGE 恢复验证第二十二阶段

验收日期：2026-12-03。

## 1. 背景与操作

检查时发现 7860 FinCUGE 服务已停止，但新闻、索引和已保存的 759 次分析没有变化。为避免后续新采集无法进入模型流程，恢复原项目的单 GPU 常驻服务。

启动前：

- 7860 连接被拒绝。
- 进程检查未发现实际运行的 webui.py 实例。
- 使用 `<FINCUGE_ROOT>` 原环境、原模型和离线配置启动，未复制模型、未重训、未启动第二个实例。

健康检查最终返回：

```json
{"ok": true, "batch": true}
```

## 2. 真实推理验证

使用数据库已有新闻 `news:c8bd2e4fcdbf7a3b4f11ce31` 的真实 feed 内容，调用现有 FinCUGE Adapter 的 emotion 任务。本次仅验证模型，不保存为新的分析结果。

| 项目 | 实际值 |
|---|---|
| 标题 | A股大爆发 全市场超5300只个股上涨 |
| answer | 积极 |
| decision | auto |
| confidence | 0.9648 |
| request_id | `1c4b15923b05430aa110ff1c51558b9c` |
| adapter_version | `1f6a1525a00401a0` |

该结果只描述输入文本，不构成市场走势判断或投资建议。

## 3. 数据与平台状态

验证后数据库直接检查：

- 新闻仍为 253 条。
- 已保存分析结果仍为 759 条。
- 本次健康验证 request_id 在 news_analysis 中为 0 条，证明没有伪造新任务或重复入库。

FastAPI `/api/health`：FinCUGE=available、MinerU=available、EFDW=error。整体 partial 是因为 EFDW 当前未启动，不再因为 FinCUGE 不可用。

本阶段未修改平台代码，因此没有新增测试数量；既有全量回归仍为 216 passed。
