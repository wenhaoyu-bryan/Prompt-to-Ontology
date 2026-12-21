# Documentation

[Project overview](../README.md) · [项目概览](../README.zh-CN.md) · [References and design notes / 参考项目](references.md)

## Start with a question · 从一个问题开始

**Building an Ontology System with Coding Agents** · [Follow the exercises](../README.md#building-an-ontology-system-with-coding-agents) · [中文学习路线](../README.zh-CN.md#building-an-ontology-system-with-coding-agents)

| Goal / 目标 | First step / 第一步 | Check / 验收 |
| --- | --- | --- |
| Ask an agent / 让 Agent 查一笔退货 | [Copy a prompt](../README.md#ask-your-coding-agent) · [中文提示词](../README.zh-CN.md#让-coding-agent-跑第一道题) | Only LINE-B changes. 只有 B 的结论改变。 |
| Model team records / 用团队资料建模 | [Project brief](../sample-data/project-records/brief.md) → [CLI model](../README.md#build-a-local-ontology) · [中文步骤](../README.zh-CN.md#用-coding-agent-创建本地本体) | One owner. 原文只指定一位负责人。 |
| Follow the evidence / 复核依据 | [Decision trace](../README.md#trace-a-decision-to-its-sources) · [图谱视图](../README.zh-CN.md#从判定追到原始记录) | No delivery date, no deadline. 缺签收就无法计算期限。 |
| Help improve a case / 贡献一个反例 | [Contributor guide](../CONTRIBUTING.md) · [贡献指南](../CONTRIBUTING.zh-CN.md) | Include inputs and expected results. 给出输入和预期答案。 |

## Run a scenario

- [Local CLI](cli.md) installs, tests, replaces and rolls back Retail Returns and Release Readiness in separate workspaces.
- [Shared package checks](shared-workspaces.md) let the browser and MCP verify the same approved revision as the CLI.
- [Graph Explorer screenshots](../media/README.md#retail-returns-in-graph-explorer) follow a decision from a rule to the model, source records and missing evidence.
- [JSON decision rules](decision-rules.md) show a coding agent how to discover fields, change package conditions and review decisions with evidence.
- [Release Readiness](../sample-data/release-readiness/) explains why a specific GitHub commit passed CI and still had no new version to publish.
- [Local Docker setup](local-docker-setup.md) covers prerequisites, model configuration, and troubleshooting.
- [Retail Returns MCP](retail-returns-mcp.md) explains how to connect a coding agent, compare decisions, and recalculate from historical inputs. See the [Retail Returns sample data](../sample-data/retail-returns/).
- [Pet Food product workflow](product-workflow.md) walks through the graph workbench. Try the [sample data](../sample-data/pet-food/) or follow the [full build scenario](graph/full-build-scenario.md) or [demo reset guide](graph/resettable-demo-mode.md).

## Build an ontology and import data

- [Create a local ontology with the CLI](ontology-cli.md) covers typed JSON, citation checks, SQLite queries and rollback with a synthetic project brief.
- [Explore an unfamiliar workspace](ontology-cli.md#explore-an-unfamiliar-workspace) starts with the workspace name, discovers objects and rules and finds a cited path between two records.
- [Analyze decision impact](ontology-cli.md#analyze-decision-impact) checks all subjects, locates missing evidence and compares proposed changes or retained snapshots.
- [Check a project against a JSON policy](ontology-cli.md#run-a-decision) follows delivery and acceptance links, compares two proposed changes and rechecks the original snapshot.

### Review evidence and rules

- [Repair missing evidence](evidence-repair.md) searches local sources, previews a selection of individual repairs and records human approvals. Recheck deferred items as evidence changes.
- [Diagnose a gap](evidence-repair.md#diagnose-the-cause) distinguishes missing sources or links from suspected binding and rule issues. Trial each pending choice independently.
- [Compare rule alternatives](rule-options.md) explains why two reviewers can produce different verdicts, how to find counterexamples and how a human records a preference.
- [Test a tie](rule-options.md#test-a-tie) generates synthetic boundary cases and checks the options against independent answers.
- [Publish a local rule version](rule-options.md#publish-a-local-rule-version) saves reviewed rules with their acceptance cases and checks later edits for regressions.
- [Review a business requirement change](rule-options.md#review-a-business-requirement-change) checks which failed cases a new policy explains and which still block publication.
- [Discover requirements in documents](rule-options.md#discover-requirements-in-documents) extracts cited drafts from text and SOPs, then registers individual requirements after review.
- [Triage requirements](requirement-triage.md) groups equivalent clauses, checks possible conflicts and submits a local queue for human review.
- [Monitor source changes](rule-options.md#monitor-source-changes) follows cited text to the affected rules, historical questions and simulated links.

### Import data in the web workbench

- [Ontology kernel](graph/ontology-kernel.md) describes the graph workbench model. The [Pet Food YAML definitions](../ontology/pet_food/) are a working example.
- [Assisted build](assisted-build.md) covers schema design drafts, field mapping, and verification. See the [data pipeline](import/data-pipeline.md) and [graph payload reference](ready-data-contract.md) for the Pet Food workbench.
- [Object CSV upload](import/custom-csv-upload.md) and [relationship CSV upload](import/relationship-csv-upload.md) describe how to bring in your own records.
- [Review queue](graph/review-queue-runtime.md), [rule simulation](graph/rule-studio-simulation.md), and [graph snapshots and rollback](graph/graph-snapshot-diff-rollback.md) cover review and governance in the graph workbench.

## Query and evaluate

- [Query workbench](agents/query-workbench.md) covers conversations, graph paths, and feedback.
- [Agent operator](agents/agent-operator.md), [agent traces](agents/agent-trace-evaluation.md), and [question-set evaluation](agents/question-set-evaluation.md) cover tool use, model setup, and evaluation.

## Develop and release

- [Architecture and priorities](architecture.md) explains the current runtimes, local CLI and package boundaries.
- [Working with a coding agent](../AGENTS.md) · [Contributing](../CONTRIBUTING.md) · [贡献指南](../CONTRIBUTING.zh-CN.md) · [UI design system](../DESIGN.md)
- [Release process](releasing.md) · [Release history](release-history.md)
- [Recording notes and screenshots](../media/README.md)

## Historical material

The [early Pet Food walkthrough](archive/golden-demo-script.md), [runtime notes](archive/release-notes.md) and [supply chain schema](archive/neo4j_schema.cypher) describe retired prototypes. Use the setup and import guides above for the current application. Keep local project plans, private data and raw recordings outside the repository.
