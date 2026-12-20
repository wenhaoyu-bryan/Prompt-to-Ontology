# <img src="frontend/public/brand/ontology-reasoning.png" width="32" height="32" alt="" /> Prompt-to-Ontology

**[命令行快速开始](#快速开始)** · [在线体验](https://wenhaoyu-bryan.github.io/Prompt-to-Ontology/zh/) · [网页工作台](#网页工作台) · [接入 MCP](#coding-agent-接入) · [English](README.md)

Prompt-to-Ontology 是一个开源本体工作台。Coding Agent 可以用 `p2o` [创建本地本体](docs/ontology-cli.md)，[探索陌生的对象、关系和规则](docs/ontology-cli.md#explore-an-unfamiliar-workspace)，并追溯每次判定的依据。

[![最新版本](https://img.shields.io/github/v/release/wenhaoyu-bryan/Prompt-to-Ontology?label=Latest%20release)](https://github.com/wenhaoyu-bryan/Prompt-to-Ontology/releases/latest)
[![CI](https://github.com/wenhaoyu-bryan/Prompt-to-Ontology/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/wenhaoyu-bryan/Prompt-to-Ontology/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue)](LICENSE)

## 快速开始

**本地 CLI** · 在 macOS 或 Linux 上准备好 Git 和 Python 3.11+。安装后可离线运行，无需 Docker、模型密钥或后端服务。

```sh
git clone --depth 1 https://github.com/wenhaoyu-bryan/Prompt-to-Ontology.git p2o-cli
cd p2o-cli
python3 -m venv .venv
. .venv/bin/activate
python -m pip install .
p2o check return-eligibility --data sample-data/retail-returns \
  --line LINE-A --line LINE-B --line LINE-C --at 2026-12-06T12:00:00Z
```

同款台灯，同一天签收。第 20 天申请退货时，`LINE-A` 适用 30 天政策，结果为 `eligible`。`LINE-B` 适用 14 天政策，结果为 `ineligible`。`LINE-C` 缺少签收记录，返回 `unknown`。[在线把 14 天改成 21 天试算](https://wenhaoyu-bryan.github.io/Prompt-to-Ontology/zh/#demo)。

给 Coding Agent 调用时，加上 `--json`，读取 `decisions` 中每一项的 `status`、`reason_code` 和 `evidence`。退出码 0 表示判定已完成。还可以[测试业务包、固定快照或检查 GitHub 发版条件](docs/cli.md)。

### 用 Coding Agent 创建本地本体

让 Agent 从文件夹里识别项目、人员、交付物、版本和验收记录，只建立有原文依据的关系。[样例文档](sample-data/project-records/brief.md)提到两个人，其中只有一人明确负责项目。

```sh
d=sample-data/project-records
p2o ontology create pilot --schema "$d/schema.json"
p2o facts import "$d/facts.jsonl" --workspace pilot --source-root "$d"
p2o relations import "$d/relations.jsonl" --workspace pilot --source-root "$d"
p2o validate --workspace pilot --source-root "$d" --json
p2o relations list --workspace pilot --source-id P1 --type OWNED_BY --json
```

SQLite 在本机保存 6 个对象和 4 条关系，最后一条命令只查到负责人 `U1`。接下来用 [JSON 规则](sample-data/project-records/decisions.json)检查项目是否有负责人、是否交付了版本，以及每个关联版本是否通过验收。

```sh
p2o ontology apply "$d/decisions.json" --workspace pilot
p2o check ontology --workspace pilot --decision delivery-ready --id P1
```

`P1` 的结果是 `passed`。验收明确拒绝时返回 `failed`，缺少验收记录时返回 `unknown`，并指出哪个版本缺证据。可以[分别试算这两种情况，再按旧快照重查](docs/ontology-cli.md#run-a-decision)。换成自己的资料时，让 Agent 先读 `p2o ontology describe --json`，再用 JSON 绑定对象和关系属性，无需编写 Python 适配器。

### 让 Agent 探索陌生的工作区

只需告诉 Agent 工作区名称。以上面的 `pilot` 为例，Agent 可以先查看有哪些类型和规则，再用项目名中的一个词找到项目。

```sh
p2o explore overview --workspace pilot --json
p2o explore search Harbor --workspace pilot --json
p2o explore neighbors --workspace pilot --type Project --id P1 --json
p2o explore path --workspace pilot --type Project --id P1 --to-type Acceptance --to-id A1 --json
p2o explore rules --workspace pilot --type Acceptance --json
```

只给出两个端点，CLI 就能找到 `P1 → D1 → V1 ← A1`，并返回每一跳的关系方向和来源。找到验收记录后，还要确认验收是否通过。沿 `next_commands` 提供的命令在同一快照上查看规则、运行 `check ontology`，即可获得判定。[查看完整探索流程](docs/ontology-cli.md#explore-an-unfamiliar-workspace)。

### 改之前，先看哪些判定会受影响

如果移除一条验收关系，哪些判定会缺少证据？只给 Agent 拟议改动，它就能找出受影响的对象，无需提前指定对象 ID 或规则名。

```sh
p2o ontology impact --workspace pilot --json
p2o ontology impact "$d/missing-review.json" --workspace pilot --filter new-gaps --json
```

第一条命令检查已有缺口。第二条会找到项目 `P1`，指出版本 `V1` 将失去一条指向它的 `REVIEWS` 关系，交付判定将从 `passed` 变为 `unknown`。两次查询均不会改动工作区。[试算对象和规则改动，或比较已保存的快照](docs/ontology-cli.md#analyze-decision-impact)。

### 回到原始资料查证，先试算再审核

给 Agent 一个本地资料目录，[`p2o repair propose`](docs/evidence-repair.md) 会检查当前快照的证据缺口，按明确的结构化记录、Markdown 属性或双链生成带原文行号的提案。正文中只提到某个对象时，保留为查阅线索。

[`p2o repair diagnose`](docs/evidence-repair.md#diagnose-the-cause) 能区分在指定资料中找不到依据、有原文但图中缺少关系、字段可能绑错和规则假设需要复核。Agent 可以把待审项逐条加入已选组合试算，展示哪些路径的判定出现分歧。证据不足时会保留疑问。

用 [`p2o repair select`](docs/evidence-repair.md#review-individual-items) 逐条建议采纳、拒绝或保留待审。每次调整都会重新试算已选组合对全部判定的影响。审核人核对原文，在终端确认这份清单后才写入。`repair history` 可以查阅审批记录和理由，`repair resume` 会用最新证据重新检查待审项。

如果两份验收记录一份通过、一份拒绝，项目应该算通过吗？[`p2o repair compare`](docs/rule-options.md) 会在同一组证据上逐个试算备选规则，检查整个工作区，标出哪些通过结果掩盖了反例。审核人可以用 `repair choose` 记录选择，当前规则和待审证据保持原样。

如果现有数据无法区分两种规则，CLI 会在内存里构造边界案例。[`p2o repair test`](docs/rule-options.md#test-a-tie) 可以导出不含预测结果的验收题，按业务负责人给出的答案逐项核对各方案。

审核人可以在本地工作区[把规则和验收题一起发布](docs/rule-options.md#publish-a-local-rule-version)。后续改规则时，CLI 自动重跑历史题。Agent 也能在提交方案前运行 `p2o ontology regress change.json --workspace pilot --json`。出现退化时，CLI 会指出原版本、题号、预期与实际结论，并阻止写入。

**如果业务要求真的变了呢？** [`p2o ontology evolve`](docs/rule-options.md#review-a-business-requirement-change) 用新旧两套验收标准分别检查两条规则，按有原文依据的需求逐题提出调整建议。仍有回归未解释时，发布会被拦截。审核人确认后，规则和新答案一起生效，历史版本仍可按当时的答案复验。

**从文档或 SOP 开始。** [`p2o ontology discover`](docs/rule-options.md#discover-requirements-in-documents) 在本地 Markdown 和文本中查找候选需求，列出适用对象、规则、例外条件和待作答的验收题。即使还没有运行规则，审核人也可以先登记一条需求，持续跟踪原文。

[`p2o ontology triage`](docs/requirement-triage.md) 把重复和等价表述归组，标出潜在冲突，区分业务候选、历史要求、个人观点和待澄清内容。Agent 可以按优先级提交到本地审核队列，每条原文都能追溯。

**资料更新后，哪些规则和验收题要复核？** [`p2o ontology audit-sources`](docs/rule-options.md#monitor-source-changes) 会从已登记的原文定位到相关规则和题目。加上 `--watch 30` 可以在本地持续检查。Agent 可起草调整方案并试算影响，审核前原规则继续生效。

[用隔离工作区试一次验收记录缺失](docs/evidence-repair.md#try-it-offline)。找回证据后，可能发现项目验收被拒绝。

### 运行一个业务包

| 业务包 | 判定对象 | 通过 / 拒绝 / 证据不足 |
| --- | --- | --- |
| [电商退货](sample-data/retail-returns/README.zh-CN.md) | 指定 UTC 申请时间的一条订单明细 | `eligible` / `ineligible` / `unknown` |
| [发版准备度](sample-data/release-readiness/) | Git 提交及采集到的 GitHub 证据 | `ready` / `blocked` / `unknown` |

### 让 Coding Agent 调整规则

试着给台灯增加一条 14 天的退货上限。Agent 可以先查可用字段，校验 JSON 草稿，再用同一批订单对比修改前后的判定。预览全程只读，业务包和已安装的工作区保持原样。

```sh
p2o rules describe return-eligibility --json
p2o rules validate return-eligibility sample-data/rule-examples/retail-returns.json --json
p2o rules preview sample-data/retail-returns --rules sample-data/rule-examples/retail-returns.json
```

5 条明细中，只有 `LINE-A` 从可退变成不可退。把额外上限调到 21 天，A 又可退。`LINE-B` 仍受购买时 14 天政策限制，`LINE-C` 仍缺签收记录。预览命令加上 `--json` 可查看每条规则读到的事实和判定依据。[两个业务包的规则示例](docs/decision-rules.md)还提供了 v0.5.0 发布前的真实记录，可以离线试算发版条件。

### 使用独立工作区

先验证目录，再安装业务包。每个工作区使用独立的 SQLite 文件保存数据、政策和版本历史。默认目录为 `~/.p2o/workspaces`，可通过 `P2O_HOME` 指定其他绝对路径作为存储根目录。

```sh
p2o package test sample-data/retail-returns
p2o package install sample-data/retail-returns --workspace shop-a
p2o check return-eligibility --workspace shop-a \
  --line LINE-B --at 2026-12-06T12:00:00Z --json
p2o package show --workspace shop-a
```

退货样例覆盖 5 条明细。`package replace` 在切换版本前先跑新包的验收题。`package rollback` 可以恢复指定修订版。只想重算历史输入时，传入 `--snapshot-id` 和 `--evaluation-version` 即可，不会切换当前版本。[替换、固定快照和回滚](docs/cli.md#install-a-workspace) · [使用自己的 CSV](docs/retail-returns-mcp.md#use-your-own-orders)

**让其他 Agent 查询已审核的版本。** 本地替换业务包后，共享查询仍使用上次确认的版本。[配置业务包判定](docs/shared-workspaces.md)后，网页可对比历史结果，MCP 可以返回固定快照的证据链接。原有退货演示继续使用独立的数据库。

### 检查 GitHub 发版条件

[四项 CI 都通过](https://github.com/wenhaoyu-bryan/Prompt-to-Ontology/actions/runs/49062331475)，为什么没发新版？可以直接查询这个仓库当时的证据快照。

```sh
p2o check release-readiness --data sample-data/release-readiness \
  --commit a0f4aa7d964f4c8195c251311f4697fe2756782e --at 2026-12-14T06:00:00Z --json
```

判定是 `blocked`，原因是 `version_already_released`。当时版本文件仍写着已经发布的 `v0.4.1`。也可以用 GitHub CLI [重新采集证据](sample-data/release-readiness/#collect-fresh-evidence)。采集只读，实际发布仍由维护者和 GitHub Actions 完成。

## 网页工作台

请另开终端，先安装 Git 和 Docker Compose v2。本地体验只需下载 `main` 的最新代码。如需完整历史和其他分支，请去掉 `--depth 1`。

```bash
git clone --depth 1 https://github.com/wenhaoyu-bryan/Prompt-to-Ontology.git
cd Prompt-to-Ontology
cp .env.example .env
docker compose up --build
```

打开[电商退货](http://localhost:5173/returns)，用 `demo` / `demo` 登录。任选一笔订单，点击**查看判定依据**。Compose 默认使用 5173、8765、7474 分别提供网页、后端 API 和 Neo4j Browser。请在可信的本地网络运行。演示登录仅用于前端体验，后端 API 没有接入身份认证。 [本地安装和配置](docs/local-docker-setup.md)

## 退货案例能看什么

下单时间决定适用的政策版本，退货期从签收时算起。两笔订单都在签收 20 天后申请退货。`LINE-A` 适用 30 天政策，仍可退货。`LINE-B` 适用 14 天政策，已超过期限。

- **核对判定。** 查看适用政策、截止时间和实际使用的来源记录。缺签收证据时返回「无法判定」。
- **重算历史输入。** 固定链接记录 SQLite 输入快照和判定代码版本。两者仍可用时，可以重新计算当时的结果。
- **试算草稿政策。** 在同一快照上把 `RET-02` 的退货窗口从 14 天改为 21 天，查看会影响哪些判定。试算期间，现行政策继续生效。

**换成自己的订单。** [导入三张 CSV 和一份政策文件](docs/retail-returns-mcp.md#use-your-own-orders)后，在网页或 MCP 输入订单明细 ID 和 UTC 申请时间即可查询。无需演示题或标准答案。

[样例数据](sample-data/retail-returns) · [本体设计笔记](https://github.com/wenhaoyu-bryan/Prompt-to-Ontology/wiki/从一笔退货判定理解本体设计)

## Coding Agent 接入

**独立工作区。** [本机开启共享](docs/shared-workspaces.md)后，Agent 可以用 `list_workspaces` 和 `check_workspace` 查询退货和发版准备度，用 `p2o check … --workspace NAME --approved --json` 核对证据。Agent 可用 CLI [提交规则文件](docs/shared-workspaces.md#review-a-rule-proposal)，审核人在网页检查影响，再由本机维护者应用。MCP 只读。

**退货演示。** 下面的默认配置开放原有的 `check_return_eligibility` 工具。

在本地运行应用后，Coding Agent 可以通过只读 MCP 调用网页使用的同一套退货规则。工具会返回判定结果、政策版本、截止时间、来源记录 ID 和证据链接。在线 Demo 展示预先计算的样例结果。

| 客户端 | 本项目的验证状态 |
| --- | --- |
| <img src="https://raw.githubusercontent.com/lobehub/lobe-icons/9a9e08440e63dceb699a86fd0334f2fc4f0e998b/packages/static-svg/icons/codex-color.svg" width="20" height="20" alt="" /> **Codex CLI** | 已端到端实测三条订单明细，并据此起草回归测试 |
| <img src="https://raw.githubusercontent.com/lobehub/lobe-icons/9a9e08440e63dceb699a86fd0334f2fc4f0e998b/packages/static-svg/icons/codex-color.svg" width="20" height="20" alt="" /> **Codex 桌面端** | 提供本机 Streamable HTTP 配置，端到端调用待验证 |
| <img src="https://raw.githubusercontent.com/lobehub/lobe-icons/25a96c0f3212728510360f29c8ffe3ea82a1e6b8/packages/static-svg/icons/claudecode-color.svg" width="20" height="20" alt="" /> **Claude Code** | 已验证连接和工具发现，端到端调用待验证 |

按[网页工作台](#网页工作台)克隆仓库并复制环境文件，再启动 MCP 并注册到 Codex CLI。

```bash
docker compose --profile mcp up --build -d
codex mcp add retail-returns --url http://127.0.0.1:8767/mcp
```

> 用 `check_return_eligibility` 对比 `LINE-A` 和 `LINE-B` 在 `2026-12-06T12:00:00Z` 的退货判定。解释两笔结果，附上证据链接，再查一下 `LINE-C` 缺哪条签收记录。

判定在本地执行，无需模型 API Key。 [各客户端配置与预期结果](docs/retail-returns-mcp.md)

## Pet Food 工作台能做什么

在[本体工作区](http://localhost:5173/workspace)选择**宠物食品**。这个参考案例用 Neo4j 查询图谱，展示候选改动如何经过人工审核再应用。

| 操作 | 支持的输入和结果 |
| --- | --- |
| **导入实例** | 支持 CSV、扁平 JSON、NDJSON 和单个 Excel 工作表。核对字段映射和候选变更，再去审核队列审批、应用。 |
| **设计本体草稿** | 支持 CSV、扁平 JSON、NDJSON 及受支持的 PostgreSQL/MySQL DDL。可搭配 Markdown 给 Build Agent 补充语义。草稿可保存、导出或在本体管理器编辑。运行时仍使用已配置的 YAML 模型。 |
| **问答和评测** | 可以浏览对象和关系路径，运行固定参考题，或核对 Analyst Agent 的工具调用和图谱路径。评测覆盖样例数据上已配置的检查。 |

[辅助构建与支持的输入](docs/assisted-build.md) · [问答工作台](docs/agents/query-workbench.md) · [评测与模型配置](docs/agents/question-set-evaluation.md)

## 正在研究的问题

这个项目始于对 Palantir Foundry Ontology 的学习。做完图谱和审核流程后，我开始思考建模的价值。**当 Agent 已经能调用结构化工具、读取业务记录时，哪些业务对象和关系还值得单独建模？**

这套参考实现使用样例数据，供本地验证。退货 MCP 仅支持查询判定。Pet Food 的构建助手可以起草本体定义和字段映射，供人审核。下一步计划尝试让 Coding Agent 通过 MCP 起草对象、关系和映射，供审核者在应用变更前核对来源、校验结果和具体差异。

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

两个 CLI 业务包都使用[统一执行内核](backend/p2o/)对指定版本的输入进行判定。[架构说明](docs/architecture.md)

`frontend/` 是 React 和 Vite 应用。`backend/` 包含 FastAPI、本体工作流和 MCP 接口。`ontology/` 存放 Pet Food 的 YAML 定义，`sample-data/` 存放案例输入和验收数据。

退货案例用 SQLite 保存版本化输入，Pet Food 工作台用 Neo4j 存放图谱实例。

[文档索引](docs/README.md) · [本地开发与贡献指南](CONTRIBUTING.zh-CN.md) · [UI 设计规范](DESIGN.md) · [发版流程](docs/releasing.md)

设计参考包括 [Palantir Foundry Ontology](https://www.palantir.com/docs/foundry/ontologies/ontologies-overview) 和 [Semantica](https://github.com/semantica-agi/semantica)。图谱浏览器使用 Sigma.js 和 Graphology，答案路径使用 React Flow。

[MIT 许可](LICENSE) · [录制与音乐署名](media/README.md#music-credit) · [客户端图标来源](https://github.com/lobehub/lobe-icons)
