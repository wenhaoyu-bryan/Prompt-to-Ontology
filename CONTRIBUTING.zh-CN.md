# 参与 Prompt-to-Ontology

[English guide](CONTRIBUTING.md)

较大的功能或边界不清的需求，请先开 [Issue](https://github.com/wenhaoyu-bryan/Prompt-to-Ontology/issues) 讨论。小修复可以直接提交范围明确的 Pull Request（PR）。

## 仓库目录

| 路径 | 职责 |
| --- | --- |
| `frontend/` | React 和 Vite 应用。页面路由在 `src/pages/` 组装，功能界面放在 `src/components/`，复用现有 API 客户端和 Provider。共用文案放在 `src/i18n/locales/`。 |
| `backend/` | FastAPI、本体工作流、存储和 MCP。新增业务逻辑放进对应功能模块，路由在 `main.py` 注册。 |
| `ontology/` 与 `sample-data/` | 本体运行时定义，以及公开输入和验收样例。SQLite 文件、Neo4j 数据和生成状态留在本地运行环境。 |
| `docs/`、`media/` 与 `scripts/` | 产品和开发文档、公开视频素材、仓库级自动化。 |

退货案例用 SQLite 保存版本化输入。退货 MCP 在 Compose 中独立运行，复用后端镜像，通过 FastAPI 调用退货判定。Pet Food 工作台从 `ontology/pet_food/` 读取 YAML 定义，图谱实例存放在 Neo4j。[MCP 契约](docs/retail-returns-mcp.md#tool-contract) · [本体运行时](docs/graph/ontology-kernel.md)

## 本地启动

只开发[本地 CLI](docs/cli.md) 时，在 Python 3.11 或更新版本的虚拟环境里执行 `python -m pip install .`。命令入口和[执行契约](backend/p2o/execution.py)位于 `backend/p2o/`。`pyproject.toml` 列出了打包范围，CI 会在源码目录外测试安装后的命令。

安装 Git 和 Docker Compose v2 后，从仓库根目录运行以下命令。

```bash
cp .env.example .env
docker compose up --build --wait -d
```

打开 <http://localhost:5173>，用 `demo` / `demo` 登录。API 位于 <http://localhost:8765>。默认首次启动加载 Pet Food 数据，内置流程无需 LLM 密钥。用 `docker compose down` 停止服务可保留数据。[Docker 环境指南](docs/local-docker-setup.md)

需要前端热更新时，用 `docker compose up --build --wait -d neo4j backend` 启动依赖。如果 Compose 前端已运行，先执行 `docker compose stop frontend`。然后用 Node.js 20 在 `frontend/` 运行 `npm ci` 和 `npm run dev`。Vite 默认代理到本地 API 端口 8765。若修改了后端端口，启动 Vite 时设置 `VITE_API_TARGET`。

## 规划改动

从最新的 `origin/main` 开分支。每个 PR 都应方便单独审核和撤回。分支名可用 `codex/refactor-rule-studio-router`，提交标题可用 `refactor(backend): extract Rule Studio router`。命名属于协作约定。CI 检查 PR 正文中的版本影响选项，审核人判断选择是否合理。

拆分 API 时，每个 PR 只迁移一组路由。请求处理放在对应模块的 `api.py`，在 `main.py` 启动服务前注册路由，业务逻辑保留在服务层。重构时发现 Bug，先用测试复现，再单独提修复 PR。

## 验证改动

| 改动 | 验证 |
| --- | --- |
| 后端逻辑或 API | 行为变化时，在 `backend/tests/` 补针对性覆盖。启动 Compose 后运行 `docker compose exec -T backend python -m unittest discover -s tests`。CI 使用 Python 3.11，也会运行 `backend/scripts/` 下的场景检查。 |
| 路由拆分 | 对比拆分前后的 OpenAPI 和完整应用的实际 HTTP 响应，检查路径、匹配顺序、参数默认值、状态码、响应结构与错误。核对从 `backend/` 运行 `python main.py` 与 `uvicorn main:app` 时注册的路由一致，并通过完整应用对照 Web 和 MCP 在当前及固定快照上的退货判定。 |
| 图谱写入、映射或规则 | 用独立样例数据跑对应的 Neo4j 集成检查，记录源记录、预期对象或关系与实际结果。 |
| 退货判定、证据或 MCP | 用 `python3 sample-data/retail-returns/verify.py` 检查内置数据集。契约有变化时，核对 Web 和 MCP 的判定、证据、快照 ID 和判定版本是否一致，按需覆盖证据缺失与历史输入。 |
| 前端 | 在 `frontend/` 用 Node.js 20 运行 `npm ci`、`npm run build`、`npx playwright install chromium` 和 `npm run test:smoke -- --workers=1`。运行 Playwright 时保持应用启动，前端端口改动时设置 `PLAYWRIGHT_BASE_URL`。 |

测试数据使用公开或合成样例。密钥、内部资料和运行状态留在本地。新增公开文档时，检查 `.gitignore` 是否需要对该文件显式放行。[CI 配置](.github/workflows/ci.yml)

## 提交 Pull Request

1. 说明用户可见的变化、验证结果和已有客户端或存量数据需要的迁移。涉及输入范围或错误响应时，引用已发布的契约，并举例说明修改前后的差异。
2. UI 改动遵循[设计规范](DESIGN.md)，共用文案同步更新中英文，并附上受影响流程的截图或短录屏。
3. 保留[版本影响](docs/releasing.md#version-policy)的三个复选框，只选一项。对外行为不变选 **None**，兼容性修复选 **Patch**，新增能力、改变已支持的契约或明显调整工作流时，在 `0.x` 阶段选 **Minor**。
4. 合并前同步最新 `main`，确认当前 PR 的最新提交通过 Backend module checks、Neo4j integration checks、Frontend build 和 Playwright UI smoke 四项检查。

版本文件只在独立发版 PR 中更新。可以持续合并多个小 PR，待发布范围确定后再审核和合并 `codex/release-next`。[发版流程](docs/releasing.md)
