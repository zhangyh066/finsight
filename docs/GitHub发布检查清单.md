# GitHub 发布检查清单

验收日期：2026-12-03。

## 已完成

### 仓库边界

- [x] `.venv/`（约 421 MB）、`.postgres/`（约 1.2 GB）、`.pgdata/`（约 74 MB）均被 Git 忽略。
- [x] `web/node_modules/`（约 377 MB）、`web/.next/`（约 47 MB）均被 Git 忽略。
- [x] 真实数据库、上传文件、评估库、新闻索引和原模型不纳入上传。
- [x] 添加 `.gitattributes` 统一文本换行并标记二进制文件。
- [x] 常见敏感关键词检查未发现真实生产凭据；默认 PostgreSQL trust 仅限回环。上传前仍需人工复核。
- [x] GitHub Token、云访问密钥、OpenAI 风格密钥、JWT、私钥及带密码 PostgreSQL DSN 的高置信度模式检查均为 0 匹配，未发现 PEM/PKCS 密钥文件。

### 可复现性

- [x] MinerU 默认根目录改为项目同级 `../mineru`，保留本机 `<MINERU_ROOT>` 行为并支持 `FIP_MINERU_ROOT`。
- [x] MinerU 独立 Python 路径支持 Windows `.venv/Scripts/python.exe` 和 POSIX `.venv/bin/python`。
- [x] 新虚拟环境按 `requirements-dev.txt` 安装成功。
- [x] 不含真实数据库、原模型、原仓库和 `node_modules` 的临时副本：后端 **237 passed**。
- [x] 同一干净副本：前端 `npm ci` 零已知漏洞、TypeScript 通过、生产构建通过。
- [x] 首页、贡献指南和文档索引的相对链接检查无缺失。
- [x] 临时验证目录已删除，没有留在工作区。
- [x] `pip check` 无依赖冲突，生产依赖 `npm audit --omit=dev` 为 0 漏洞。
- [x] 全部文档 65 个相对链接有效，无失效目标。
- [x] 待上传的 225 个文件合计约 3.46 MiB，最大单文件约 0.174 MiB，无大模型或数据库文件。
- [x] FastAPI、Next.js、FinCUGE 和 PostgreSQL 当前运行正常；EFDW 未启动时健康检查明确降级，未伪造成可用。

### 工程文档与 CI

- [x] README 提供真实功能、Quick Start、架构、测试、目录结构和限制。
- [x] `CONTRIBUTING.md` 记录开发、评审、测试与发布约束。
- [x] `docs/README.md` 提供文档导航。
- [x] `.github/workflows/ci.yml` 配置后端与前端两组任务，无密钥依赖。
- [x] `scripts/check_docs.py` 可重复检查全部文档相对链接，已加入 CI；同时加入 `pip check` 与生产依赖 `npm audit`。
- [x] `NOTICE.md` 记录第三方模型、项目、RSS 内容和 pgvector 构建的使用边界。

## 上传前仍需维护者处理

- [x] **选择项目 License**。维护者已授权决定，采用 MIT License，见 `LICENSE` 与 `NOTICE.md`。
- [x] 人工复核 `git status`、全部待上传文件和第三方声明，并移除 `web/tsconfig.tsbuildinfo` 构建缓存。
- [x] 创建首次 commit：`e0d585a feat: add FinSight financial intelligence platform`。
- [x] 创建并推送公开仓库：`https://github.com/zhangyh066/finsight`，默认分支 `main`。
- [x] GitHub Actions 已实际通过：运行 `47075916060` 的 backend 与 frontend 均为 success。首次运行发现 Windows 专用 `os.O_BINARY` 和 MinerU 测试路径问题，已由 `d164582 fix: support Linux CI environments` 修复并复验通过。
- [ ] 若需生产部署，另行解决 Docker 环境、鉴权、备份恢复、多实例锁和 PostgreSQL 供应链审查。

## 明确不纳入本次发布验收

- 人工新闻标签和 Macro-F1：当前真实评审仍为 0，指标为 null。
- 事件聚类 Precision/Recall：候选多但人工真值不足。
- 全网舆情、股吧完整覆盖或市场风险偏好评价。
- 生产级投资研究、自动交易或股票买卖建议。
