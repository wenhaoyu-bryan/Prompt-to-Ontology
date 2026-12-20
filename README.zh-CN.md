# <img src="frontend/public/brand/ontology-reasoning.png" width="32" height="32" alt="" /> Prompt-to-Ontology

**[命令行快速开始](#快速开始)** · [在线试算](https://wenhaoyu-bryan.github.io/Prompt-to-Ontology/zh/#demo) · [图谱截图](#从判定追到原始记录) · [网页工作台](#网页工作台) · [MCP](#coding-agent-接入) · [English](README.md)

**用本地数据建本体，让每一次业务判定都能追溯到规则和原始记录。** Coding Agent 可以用 `p2o` 从文件建立对象和关系、试算规则变化，并把证据缺口和有冲突的需求交给人审核。

[![最新版本](https://img.shields.io/github/v/release/wenhaoyu-bryan/Prompt-to-Ontology?label=Latest%20release)](https://github.com/wenhaoyu-bryan/Prompt-to-Ontology/releases/latest)
[![CI](https://github.com/wenhaoyu-bryan/Prompt-to-Ontology/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/wenhaoyu-bryan/Prompt-to-Ontology/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue)](LICENSE)

## 从一句需求到可运行的本体

**85 秒英文演示** · 看 Coding Agent 如何从四份文件设计本体，再用 `p2o` 构建和验证。沿图谱追到原始记录，就能看出为什么仅凭发货记录无法确认签收。

https://github.com/user-attachments/assets/749f8fec-b160-4c6a-aa73-3a7224707815

[英文字幕](media/prompt-to-ontology.en.srt) · [章节与录制说明](media/README.md#building-an-ontology-with-the-cli)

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

## 从判定追到原始记录

[启动网页工作台](#网页工作台)后，[查看 LINE-B 的判定依据](http://localhost:5173/graph?ontology=retail-returns&view=trace&order_line_id=LINE-B&requested_at=2026-12-06T12%3A00%3A00Z&format=map)。订单 `ORD-B` 适用政策 `RET-02`。签收记录 `EV-B-DEL` 确定了起算时间，第 20 天申请已超出 14 天时限 6 天。

![判定依据视图展示签收记录、订单和政策如何得出 LINE-B 不可退的结论](media/retail-returns/trace-zh.png)

<details>
<summary>展开查看模型、对象关系和缺少签收记录的例子</summary>

**模型** · 选中 `policy`，检查订单时间如何匹配政策生效时间。

![订单、订单明细、履约事件和政策版本的模型及字段绑定](media/retail-returns/model-zh.png)

**对象关系** · 展开 `ORD-B`，在同一快照中查看关联的政策、发货和签收记录。

![从订单明细展开 ORD-B 后可查看政策 RET-02 和两条履约事件](media/retail-returns/objects-zh.png)

**证据缺口** · [查看 LINE-C](http://localhost:5173/graph?ontology=retail-returns&view=trace&order_line_id=LINE-C&requested_at=2026-12-06T12%3A00%3A00Z&format=map)。这笔明细只有发货记录，无法确定签收时间。页面显示“无法判定”，CLI 返回 `unknown`。

![缺少签收记录时，图谱标明证据缺口，无法计算退货截止时间](media/retail-returns/gap-zh.png)

</details>

截图使用[公开样例](sample-data/retail-returns/)。网页默认运行独立的演示数据。[配置共享工作区](docs/shared-workspaces.md#browse-graph-views)后，可以在网页查看指定的 CLI 工作区。

## 用 Coding Agent 创建本地本体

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

### 让 Agent 提出修改，交给人审核

| 遇到的问题 | Agent 可以做什么 | 人来决定什么 |
| --- | --- | --- |
| 缺少验收记录 | [查证并诊断](docs/evidence-repair.md)资料、关系、字段绑定和规则假设，试算采纳不同提案的影响 | 核对原文，逐条采纳、拒绝或保留待审，再确认写入 |
| 多份验收记录结论不同 | [比较规则](docs/rule-options.md)，用边界案例区分现有数据下结果相同的方案 | 独立给出预期答案，审核并一起发布规则与验收题 |
| 历史验收题失败 | [重跑旧题，比较新旧业务要求](docs/rule-options.md#review-a-business-requirement-change)，列出仍无法解释的差异 | 根据业务依据判断是规则退化还是需求变更 |
| SOP 更新或条款冲突 | [发现需求](docs/rule-options.md#discover-requirements-in-documents)、归并重复条款，[跟踪来源变化](docs/rule-options.md#monitor-source-changes) | 区分现行要求、历史做法和个人观点，逐条登记需要监控的要求 |

**试一下需求整理。** 安装好 CLI 后运行下面的示例。工作区、样例 SOP 和报告都保存在临时目录。

```sh
(
  set -eu
  umask 077
  work="$(mktemp -d)"
  export P2O_HOME="$work"
  mkdir "$work/sources"
  printf '%s\n' 'Orders must ship within 2 days.' 'Orders shall be dispatched within 48 hours.' \
    'Orders must not ship within 2 days.' > "$work/sources/dispatch.md"
  p2o ontology create dispatch
  p2o ontology triage --workspace dispatch --source-root "$work/sources" --json > "$work/review.json"
  p2o ontology submit-review "$work/review.json" --workspace dispatch --source-root "$work/sources" --dry-run --json
)
```

三条要求归成两组。“2 天”和“48 小时”合并保留两处引用，禁止在两天内发货的条款单独列出，双方优先审核。`--dry-run` 只预览提交。正式提交后仍需人工登记。[查看待审队列和原文](docs/requirement-triage.md) · [试着修复缺失的验收关系](docs/evidence-repair.md#try-it-offline)

## 运行一个业务包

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
