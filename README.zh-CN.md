# <img src="frontend/public/brand/ontology-reasoning.png" width="32" height="32" alt="" /> Prompt-to-Ontology

一个探索 **Agent 原生本体设计**的开源工作台。用带类型的业务对象、明确的关系、版本化规则和可追溯的来源证据，让人和 Agent 能核对同一个业务判定，并在变更生效前审核提案。

**先看一个例子：** 同款台灯、同一天签收，为什么一笔订单能退、另一笔已超期？如果没有签收记录，系统不猜，而是返回「无法判定」。

[本地运行](#快速开始) · [接入 Coding Agent](#coding-agent-接入) · [已发布版本 v0.4.1](https://github.com/wenhaoyu-bryan/Prompt-to-Ontology/releases/tag/v0.4.1) · [English](README.md)

[![最新版本](https://img.shields.io/github/v/release/wenhaoyu-bryan/Prompt-to-Ontology?label=Latest%20release)](https://github.com/wenhaoyu-bryan/Prompt-to-Ontology/releases/latest)
[![CI](https://github.com/wenhaoyu-bryan/Prompt-to-Ontology/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/wenhaoyu-bryan/Prompt-to-Ontology/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue)](LICENSE)

## 快速开始

安装 Git 和 Docker Compose v2 后运行：

```bash
git clone https://github.com/wenhaoyu-bryan/Prompt-to-Ontology.git
cd Prompt-to-Ontology
cp .env.example .env
docker compose up --build
```

打开[电商退货](http://localhost:5173/returns)，用 `demo` / `demo` 登录。任选一笔订单，点击**查看判定依据**。Compose 默认使用 5173、8765、7474 分别提供网页、后端 API 和 Neo4j Browser。请在可信的本地网络运行。演示登录仅用于前端体验，后端 API 没有接入身份认证。 [本地安装和配置](docs/local-docker-setup.md)

## 退货案例能看什么

订单明细和签收记录是有明确含义的业务对象；下单时间选择政策版本，签收时间启动退货窗口。判定由规则执行，不由模型决定。

- **核对判定。** 查看适用政策、截止时间和实际使用的来源记录。缺签收证据时返回「无法判定」。
- **重算历史输入。** 固定链接记录 SQLite 输入快照和判定代码版本。两者仍可用时，可以重新计算当时的结果。
- **试算草稿政策。** 在同一快照上把 `RET-02` 的退货窗口从 14 天改为 21 天，查看会影响哪些判定。试算期间，现行政策继续生效。

[样例数据](sample-data/retail-returns) · [本体设计笔记](https://github.com/wenhaoyu-bryan/Prompt-to-Ontology/wiki/从一笔退货判定理解本体设计)

## Coding Agent 接入

通过本机只读 MCP，Coding Agent 可以查到和网页一致的退货判定，并打开同一份证据。工具会返回判定结果、政策版本、截止时间、来源记录 ID 和网页链接。

| 客户端 | 本项目的验证状态 |
| --- | --- |
| <img src="https://raw.githubusercontent.com/lobehub/lobe-icons/9a9e08440e63dceb699a86fd0334f2fc4f0e998b/packages/static-svg/icons/codex-color.svg" width="20" height="20" alt="" /> **Codex CLI** | 已端到端实测三条订单明细，并据此起草回归测试 |
| <img src="https://raw.githubusercontent.com/lobehub/lobe-icons/9a9e08440e63dceb699a86fd0334f2fc4f0e998b/packages/static-svg/icons/codex-color.svg" width="20" height="20" alt="" /> **Codex 桌面端** | 提供本机 Streamable HTTP 配置，端到端调用待验证 |
| <img src="https://raw.githubusercontent.com/lobehub/lobe-icons/25a96c0f3212728510360f29c8ffe3ea82a1e6b8/packages/static-svg/icons/claudecode-color.svg" width="20" height="20" alt="" /> **Claude Code** | 已验证连接和工具发现，端到端调用待验证 |

按[快速开始](#快速开始)克隆仓库并复制环境文件，再启动 MCP 并注册到 Codex CLI。

```bash
docker compose --profile mcp up --build -d
codex mcp add retail-returns --url http://127.0.0.1:8767/mcp
```

> 用 `check_return_eligibility` 对比 `LINE-A` 和 `LINE-B` 在 `2026-12-06T12:00:00Z` 的退货判定。解释两笔结果，附上证据链接，再查一下 `LINE-C` 缺哪条签收记录。

判定在本地执行，无需模型 API Key。 [各客户端配置与预期结果](docs/retail-returns-mcp.md)

## Pet Food 工作台能做什么

从侧栏进入**宠物食品工作区**。这个参考案例用 Neo4j 查询图谱，展示候选改动如何经过人工审核再应用。

| 操作 | 支持的输入和结果 |
| --- | --- |
| **导入实例** | 支持 CSV、扁平 JSON、NDJSON 和单个 Excel 工作表。核对字段映射和候选变更，再去审核队列审批、应用。 |
| **设计本体草稿** | 支持 CSV、扁平 JSON、NDJSON 及受支持的 PostgreSQL/MySQL DDL。可搭配 Markdown 给 Build Agent 补充语义。草稿可保存、导出或在本体管理器编辑。运行时仍使用已配置的 YAML 模型。 |
| **问答和评测** | 可以浏览对象和关系路径，运行固定参考题，或核对 Analyst Agent 的工具调用和图谱路径。评测覆盖样例数据上已配置的检查。 |

[辅助构建与支持的输入](docs/assisted-build.md) · [问答工作台](docs/query-workbench.md) · [评测与模型配置](docs/question-set-evaluation.md)

## 正在研究的问题

这个独立项目始于对 Palantir Foundry Ontology 的学习。我先做了可运行的图谱和审核流程，后来把验证问题收窄：当 Agent 已经能调结构化工具、读业务记录时，**共享的业务对象与关系在哪些情况下值得单独建模？**

当前是使用样例数据的参考实现，不是企业生产系统。退货案例已通过只读 MCP 查询判定；Pet Food 的辅助构建会提出定义和映射，由人审核，运行时仍使用配置好的 YAML。下一步想验证的是：Coding Agent 能否经由受限工具起草对象、关系和映射，在来源依据、验证、差异与审批都可见的前提下减少手工建模。通过 MCP 构建和应用本体，不是当前只读接口已提供的能力。

## 项目演进

<details>
<summary>早期探索 · Pet Food 工作流录像</summary>

2026 年 11 月 2 日录制于早期 Pet Food 版本。103 秒录像展示了向已有图谱增量导入数据、人工审核、在 Neo4j 中核验，以及一次实际的 DeepSeek 查询。界面和流程对应当时的实现。

https://github.com/user-attachments/assets/0e0b9ad5-71e1-483a-8989-9ebf2512f713

[下载归档 MP4](https://github.com/wenhaoyu-bryan/Prompt-to-Ontology/releases/download/archive/v0.6.0/prompt-to-ontology-v0.6.0-demo.mp4) · [历史源码（`archive/v0.6.0`）](https://github.com/wenhaoyu-bryan/Prompt-to-Ontology/tree/refs/tags/archive/v0.6.0) · [录制说明和截图](media/README.md)

更早的两段录像和英文字幕见 [`archive/v0.3.1` 归档发布](https://github.com/wenhaoyu-bryan/Prompt-to-Ontology/releases/tag/archive/v0.3.1)。

</details>

[发布历史](docs/release-history.md) 记录了供应链原型、Pet Food 工作台和退货预览三个阶段。

## 开发与文档

`frontend/` 是 React 和 Vite 应用。`backend/` 包含 FastAPI、本体工作流和 MCP 接口。`ontology/` 存放 Pet Food 的 YAML 定义，`sample-data/` 存放案例输入和验收数据。

退货案例用 SQLite 保存版本化输入，Pet Food 工作台用 Neo4j 存放图谱实例。

[文档索引](docs/README.md) · [本地开发与贡献指南](CONTRIBUTING.zh-CN.md) · [UI 设计规范](DESIGN.md) · [发版流程](docs/releasing.md)

设计参考包括 [Palantir Foundry Ontology](https://www.palantir.com/docs/foundry/ontologies/ontologies-overview) 和 [Semantica](https://github.com/semantica-agi/semantica)。图谱浏览器使用 Sigma.js 和 Graphology，答案路径使用 React Flow。

[MIT 许可](LICENSE) · [录制与音乐署名](media/README.md#music-credit) · [客户端图标来源](https://github.com/lobehub/lobe-icons)
