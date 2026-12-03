# Contributing

## 开发原则

- 先修复真实数据、证据和可复现性问题，再增加页面或 Agent 功能。
- 不以模拟新闻、财务值、人工标签或模型指标冒充真实验收结果。
- 不修改 FinCUGE、EFDW、MinerU 原仓库核心业务逻辑，不重训模型，不调用付费 API。
- EFDW 只读；禁止通过平台触发导入、重建、抓取或刷新。
- FinCUGE 只复用现有单 GPU HTTP 实例并串行调用，不重复加载模型。
- 新闻必须保留来源，文档必须保留文献名与片段；缺失使用 `partial/missing/error`，不补造闭环。
- 情绪不等于股票预测，候选不等于事件，主题关联不等于事实关联，多源一致不等于事实已证实。

## 修改流程

1. 阅读 `README.md`、`docs/已知问题与数据限制.md` 和相关模块测试。
2. 优先沿用现有 Adapter、Repository、Pydantic Schema 和前端模式，避免重写工作链路。
3. 新功能应附失败路径、空数据、权限和证据约束测试。
4. 修改行为时同步更新 API、README、启动说明和受影响的历史说明。
5. 不提交数据库、模型、上传文件、构建输出、日志或本机路径凭据。

## 必跑检查

```bash
PYTHONDONTWRITEBYTECODE=1 ./.venv/Scripts/python.exe -m pytest -q -p no:cacheprovider

./.venv/Scripts/python.exe -m pip check
./.venv/Scripts/python.exe scripts/check_docs.py

cd web
npm run typecheck
npm run build
npm audit --omit=dev
```

涉及真实 Adapter 或外部服务时，还需执行对应的真实只读验证，并记录服务版本、输入来源、请求 ID、数据状态和失败边界。单元测试中的 Fake 不得替代真实验收。

## 数据与评审

- 测试夹具只放临时目录，不作为产品演示数据。
- 人工标签必须由实际人员填写，保留 reviewer、时间、说明和修订历史。
- 不用模型输出充当人工真值，不为了正负面平衡补造材料。
- 新模型指标必须同时报告样本量、标签覆盖和限制；小样本显示数据不足。

## Git 与发布

- 不将 `.venv/`、`web/node_modules/`、`.postgres/`、`.pgdata/`、`data/` 中的真实数据库或 `web/.next/` 提交。
- 未经维护者确认，不提交 License 变更、不创建公开仓库、不执行 push。
- 发布前运行完整测试和干净环境复验，并检查 `git status`、敏感信息及大文件。
