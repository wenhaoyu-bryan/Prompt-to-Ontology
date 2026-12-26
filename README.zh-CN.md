# <img src="frontend/public/brand/ontology-reasoning.png" width="32" height="32" alt="" /> Prompt-to-Ontology

与 Coding Agent 一起构建业务本体的开源学习实验室与工具箱。

## [在线体验本体工作区 →](https://wenhaoyu-bryan.github.io/Prompt-to-Ontology/zh/#playground)

在示例图谱里对比两版快照，追溯判定依据，查看原文。无需安装，也无需 API Key。

[官网](https://wenhaoyu-bryan.github.io/Prompt-to-Ontology/zh/) · [让 Agent 跑第一道题](#让-coding-agent-跑第一道题) · [安装 CLI](#快速开始) · [跟着系列做](#building-an-ontology-system-with-coding-agents) · [参与贡献](#参与贡献) · [English](README.md)

[![最新版本](https://img.shields.io/github/v/release/wenhaoyu-bryan/Prompt-to-Ontology?label=Latest%20release)](https://github.com/wenhaoyu-bryan/Prompt-to-Ontology/releases/latest)
[![CI](https://github.com/wenhaoyu-bryan/Prompt-to-Ontology/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/wenhaoyu-bryan/Prompt-to-Ontology/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue)](LICENSE)

**当 Coding Agent 已经能够读取文档、查询数据库、编写代码时，我们为什么还需要本体？**

两位顾客买了同款台灯，同一天签收，都在 20 天后申请退货。为什么只有一位能退？第三笔订单只有发货记录，退货期限开始算了吗？

查一次订单，写条 SQL 就够了。客服、工程师和各自的 Agent 都要反复回答这类问题时，值得把业务口径写成能复用、能检验的模型。下单时间决定适用哪版政策，签收时间决定何时开始计时。只有发货记录，就无法算出截止时间。

## 从一句需求到可运行的本体

**85 秒英文演示** · 看 Coding Agent 如何用四份文件建模。视频展示单独构建的图谱，快速开始用同一批数据运行内置的退货规则。[在线试算](https://wenhaoyu-bryan.github.io/Prompt-to-Ontology/zh/#demo)可以直接对比两种政策下预先算好的结果。

https://github.com/user-attachments/assets/749f8fec-b160-4c6a-aa73-3a7224707815

[英文字幕](media/prompt-to-ontology.en.srt) · [章节与录制说明](media/README.md#building-an-ontology-with-the-cli)

## 让 Coding Agent 跑第一道题

在 Codex 或其他能执行终端命令的 Coding Agent 中打开本仓库，粘贴下面这段话。你用自然语言提问，Agent 在本地调用 `p2o`。

```text
按 README 的快速开始安装 p2o，已安装就跳过，不用重新克隆。
用 --json 运行退货样例，申请时间固定为 2026-12-06T12:00:00Z。
为什么 LINE-A 和 LINE-B 结论不同？LINE-C 缺什么证据？
核对原始文件，引用政策和事件 ID。复制一份样例到临时目录，
只把 RET-02 从 14 天改成 21 天。对比三笔结果，再复查原版。
保留原始样例和已有工作区不变。
```

| 订单明细 | 现行政策 | 试算 21 天 | 回到原文核对 |
| --- | --- | --- | --- |
| `LINE-A` | 可退 `eligible` | 可退 | `RET-01` 规定从 `EV-A-DEL` 签收起算 30 天。 |
| `LINE-B` | 超期 `ineligible` | 可退 | 适用 `RET-02`，签收记录始终是 `EV-B-DEL`。 |
| `LINE-C` | 无法判定 `unknown` | 无法判定 | `EV-C-SHIP` 只证明已发货，缺少签收记录。 |

对照[订单](sample-data/retail-returns/orders.csv)、[订单明细](sample-data/retail-returns/order_lines.csv)、[履约事件](sample-data/retail-returns/fulfillment_events.csv)和[退货政策](sample-data/retail-returns/policies.json)，你可以自己检查 Agent 的回答。

## 快速开始

在 macOS 或 Linux 上准备 Git 和 Python 3.11 及以上版本。已在仓库根目录时跳过前两行。安装完成后 CLI 可离线运行，无需 Docker 或模型密钥。

```sh
git clone --depth 1 https://github.com/wenhaoyu-bryan/Prompt-to-Ontology.git p2o-cli
cd p2o-cli
python3 -m venv .venv
. .venv/bin/activate
python -m pip install .
p2o check return-eligibility --data sample-data/retail-returns \
  --line LINE-A --line LINE-B --line LINE-C --at 2026-12-06T12:00:00Z
```

末尾加 `--json`，逐条查看 `decisions` 中的 `status`、`reason_code` 和 `evidence`。退出码 0 表示命令执行成功，业务结论仍可能是 `unknown`。[CLI 指南](docs/cli.md) · [测试业务包](docs/cli.md#install-a-workspace) · [检查 GitHub 发版条件](docs/cli.md#check-a-github-release)

## Building an Ontology System with Coding Agents

我最初做这个项目，是想弄懂 [Foundry Ontology](docs/references.md#设计参考) 怎么把业务概念和一条具体记录连起来。我从供应链原型开始，后来做了[宠物食品工作台](docs/product-workflow.md)。当时我在界面上保存了新定义，查询时却仍在用原来的模型。于是我开始追问，这次回答到底用的是哪一版？

我用 **vibe coding** 的方式和 Codex 一起做了界面、CLI 和测试。后来发现，最有用的提示词往往是对上一个答案的追问。只有发货记录，没有签收记录，你凭什么说这笔退货超期了？我负责选案例、核对原文，再让 Agent 把这些质疑写成能反复跑的测试。

这个系列直接在仓库里做。每一课都从一个可以问自己团队的问题开始。

| 动手练习 | 跟着做 | 怎么验收 |
| --- | --- | --- |
| 1. 什么能算事实？ | [从一页项目简报建模](#用-coding-agent-创建本地本体) | 参加启动会的人能认定为负责人吗？ |
| 2. 什么会改变判定？ | [试算两种变化](docs/ontology-cli.md#run-a-decision) | 缺少验收记录和明确驳回，结论有区别吗？ |
| 3. 怎么证明规则有问题？ | [给两套规则找反例](docs/rule-options.md#test-a-tie) | 找出一个让两套合理方案得出不同结论的案例。 |
| 4. 谁批准修改？ | [审核变更提案](docs/shared-workspaces.md#review-a-rule-proposal) | 启用业务包前，先看哪些判定会改变。 |

设计证据视图时，我也参考了 [Semantica](docs/references.md#设计参考)。[参考笔记](docs/references.md#简体中文)分开列出了设计启发、实际使用的开源库和想用 txtai 验证的想法。

[项目演进](docs/release-history.md#简体中文) · [文档导航](docs/README.md)

## 用 Coding Agent 创建本地本体

第一次设计本体，可以先给 Agent [这份项目简报](sample-data/project-records/brief.md)和[建模指南](docs/ontology-cli.md#give-this-to-an-agent)。

> 从简报中识别项目、人员、交付物、版本和验收记录。每条关系都要引用原文行号，拿不准的单独列出来。先用 `--dry-run` 给我看提案，等我审核。

把提案与样例的[对象定义](sample-data/project-records/schema.json)和[关系列表](sample-data/project-records/relations.jsonl)对照。要复现参考答案，在刚才的终端运行以下命令。它们会在临时目录中新建 SQLite 工作区。

```sh
export P2O_HOME="$(mktemp -d)"
d=sample-data/project-records
p2o ontology create pilot --schema "$d/schema.json"
p2o facts import "$d/facts.jsonl" --workspace pilot --source-root "$d"
p2o relations import "$d/relations.jsonl" --workspace pilot --source-root "$d"
p2o validate --workspace pilot --source-root "$d" --json
p2o relations list --workspace pilot --source-id P1 --type OWNED_BY --json
p2o ontology apply "$d/decisions.json" --workspace pilot
p2o check ontology --workspace pilot --decision delivery-ready --id P1
```

预期有 6 个对象、4 条关系和 1 位负责人 `U1`。Morgan（`U2`）参加了启动会，简报只明确指定 Alex 负责。`P1` 的[交付检查](sample-data/project-records/decisions.json)通过。[试算移除验收关系](docs/ontology-cli.md#run-a-decision)后，结论变成 `unknown`，明确驳回才是 `failed`。

**换成你团队的流程。** 选一个经常要做的判断、一段制度和三条已知结果的脱敏案例，其中一条故意留出证据缺口。先请同事写下预期答案，再让 Agent 拟规则。私有资料、草稿和导出文件都放在 Git 仓库之外。[自己建模](docs/ontology-cli.md) · [梳理需求](docs/requirement-triage.md) · [修复证据缺口](docs/evidence-repair.md)

[探索已有工作区](docs/ontology-cli.md#explore-an-unfamiliar-workspace) · [查看图谱截图](#从判定追到原始记录) · [通过 MCP 接入](#coding-agent-接入)

## 网页工作台

在可信的本机环境使用 Docker Compose v2，从仓库根目录启动。演示账号仅用于网页登录，后端接口没有这层鉴权。

```sh
test -f .env || cp .env.example .env
docker compose up --build -d
```

打开[电商退货](http://localhost:5173/returns)，用 `demo` / `demo` 登录。网页默认使用内置数据。要查看自己构建的图谱，需要[显式共享 CLI 工作区](docs/shared-workspaces.md#browse-graph-views)。[部署与排错](docs/local-docker-setup.md)

## 从判定追到原始记录

[查看 LINE-B](http://localhost:5173/graph?ontology=retail-returns&view=trace&order_line_id=LINE-B&requested_at=2026-12-06T12%3A00%3A00Z&format=map)，沿订单 `ORD-B` 找到政策 `RET-02` 和签收事件 `EV-B-DEL`。再[查看 LINE-C](http://localhost:5173/graph?ontology=retail-returns&view=trace&order_line_id=LINE-C&requested_at=2026-12-06T12%3A00%3A00Z&format=map)，找出缺失的签收证据。

<details>
<summary>展开查看判定依据、模型、对象关系和证据缺口</summary>

![判定依据视图展示签收记录、订单和政策如何得出 LINE-B 不可退的结论](media/retail-returns/trace-zh.png)

![订单、订单明细、履约事件和政策版本的模型及字段绑定](media/retail-returns/model-zh.png)

![从订单明细展开 ORD-B 后可查看政策 RET-02 和两条履约事件](media/retail-returns/objects-zh.png)

![缺少签收记录时，图谱标明证据缺口，无法计算退货截止时间](media/retail-returns/gap-zh.png)

</details>

## Coding Agent 接入

要在 Codex CLI 里只读查询退货样例，先完成网页工作台的配置，再运行下面两条命令。

```sh
docker compose --profile mcp up --build -d
codex mcp add retail-returns --url http://127.0.0.1:8767/mcp
```

让 Agent 调用 `check_return_eligibility`，查询 `LINE-B` 在 `2026-12-06T12:00:00Z` 的退货资格，再打开返回的证据链接。[各客户端配置与验证情况](docs/retail-returns-mcp.md) · [共享已批准的业务包](docs/shared-workspaces.md)

## 参与贡献

第一次贡献可以带来一个模型答错的案例。用合成数据[提一个 Issue](https://github.com/wenhaoyu-bryan/Prompt-to-Ontology/issues/new)，写清预期结论、实际结果，以及能解释两者差异的业务条款。跟着教程做时卡在哪一步，也值得反馈。

[贡献指南](CONTRIBUTING.zh-CN.md) · [Agent 协作约定](AGENTS.md) · [补充参考资料](docs/references.md#补充参考资料) · [MIT 许可证](LICENSE)
