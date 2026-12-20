# <img src="frontend/public/brand/ontology-reasoning.png" width="32" height="32" alt="" /> Prompt-to-Ontology

**[CLI quick start](#quick-start)** · [Live demo](https://wenhaoyu-bryan.github.io/Prompt-to-Ontology/) · [Web app](#web-app) · [Connect via MCP](#coding-agents-via-mcp) · [中文](README.zh-CN.md)

Prompt-to-Ontology is an open-source ontology workbench. Coding agents can use `p2o` to [build a local ontology](docs/ontology-cli.md), [explore unfamiliar records and rules](docs/ontology-cli.md#explore-an-unfamiliar-workspace) and trace a decision to its sources.

[![Latest release](https://img.shields.io/github/v/release/wenhaoyu-bryan/Prompt-to-Ontology?label=Latest%20release)](https://github.com/wenhaoyu-bryan/Prompt-to-Ontology/releases/latest)
[![CI](https://github.com/wenhaoyu-bryan/Prompt-to-Ontology/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/wenhaoyu-bryan/Prompt-to-Ontology/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue)](LICENSE)

## Quick start

**Local CLI** · Use Git and Python 3.11+ on macOS or Linux. Once installed, checks run offline without Docker, a model key or a server.

```sh
git clone --depth 1 https://github.com/wenhaoyu-bryan/Prompt-to-Ontology.git p2o-cli
cd p2o-cli
python3 -m venv .venv
. .venv/bin/activate
python -m pip install .
p2o check return-eligibility --data sample-data/retail-returns \
  --line LINE-A --line LINE-B --line LINE-C --at 2026-12-06T12:00:00Z
```

Two customers received the same lamp on the same day. On day 20, `LINE-A` is `eligible` under a 30-day policy. `LINE-B` is `ineligible` under a 14-day policy. `LINE-C` is `unknown` because delivery evidence is missing. [Try a 21-day policy in the browser](https://wenhaoyu-bryan.github.io/Prompt-to-Ontology/#demo).

For coding agents, add `--json` and read each decision’s `status`, `reason_code` and `evidence` in `decisions`. Exit code 0 means the check ran successfully. [Test packages, pin snapshots or check GitHub release readiness](docs/cli.md).

### Build a local ontology

Ask a coding agent to identify the projects, people, deliverables, releases and acceptance records in a folder. Keep only relationships supported by the source. The [sample brief](sample-data/project-records/brief.md) names two people. Only one is identified as the owner.

```sh
d=sample-data/project-records
p2o ontology create pilot --schema "$d/schema.json"
p2o facts import "$d/facts.jsonl" --workspace pilot --source-root "$d"
p2o relations import "$d/relations.jsonl" --workspace pilot --source-root "$d"
p2o validate --workspace pilot --source-root "$d" --json
p2o relations list --workspace pilot --source-id P1 --type OWNED_BY --json
```

Expect six objects, four links and one owner (`U1`). Now use [a JSON policy](sample-data/project-records/decisions.json) to check whether the project has an owner, a release and approval for every linked version.

```sh
p2o ontology apply "$d/decisions.json" --workspace pilot
p2o check ontology --workspace pilot --decision delivery-ready --id P1
```

`P1` passes. A rejected review yields `failed`. A missing review yields `unknown` with the ID of the release that lacks evidence. [Try both changes without writing, then recheck a pinned snapshot](docs/ontology-cli.md#run-a-decision). To build a different ontology, start with `p2o ontology describe --json`. Bind your own object and link properties without writing a Python adapter.

### Explore an unfamiliar workspace

Give an agent the workspace name. With the `pilot` data above, it can discover the vocabulary and look up a project by a word in its name.

```sh
p2o explore overview --workspace pilot --json
p2o explore search Harbor --workspace pilot --json
p2o explore neighbors --workspace pilot --type Project --id P1 --json
p2o explore path --workspace pilot --type Project --id P1 --to-type Acceptance --to-id A1 --json
p2o explore rules --workspace pilot --type Acceptance --json
```

With just the endpoints, the CLI finds `P1 → D1 → V1 ← A1`. Each step identifies the original link and its citation. A review can still reject the release. Follow the snapshot-pinned `next_commands` to inspect the policy and run `check ontology` for the verdict. [See the agent workflow](docs/ontology-cli.md#explore-an-unfamiliar-workspace).

### Preview what a change would affect

Which decisions would lose evidence if the review link were removed? Give the agent the proposed JSON. It can find all affected subjects without knowing their IDs or rule names.

```sh
p2o ontology impact --workspace pilot --json
p2o ontology impact "$d/missing-review.json" --workspace pilot --filter new-gaps --json
```

The second command finds `Project/P1`. Its delivery check goes from `passed` to `unknown` because `Release/V1` would lose its incoming `REVIEWS` link. Both commands leave the workspace untouched. [Preview object and rule edits or compare saved snapshots](docs/ontology-cli.md#analyze-decision-impact).

### Recover missing evidence from the original files

Give the agent a local source directory. [`p2o repair propose`](docs/evidence-repair.md) finds gaps on the active snapshot and cites explicit records or Markdown links. A mention in prose stays a lead.

[`p2o repair diagnose`](docs/evidence-repair.md#diagnose-the-cause) explains what to check next. Is the source missing? Is a documented link absent from the graph? Does the binding point to the wrong field, or does the decision expect a single path where several exist? The agent can test each pending edit separately and show where the outcomes disagree.

With [`p2o repair select`](docs/evidence-repair.md#review-individual-items), the agent can recommend accepting, rejecting or deferring each item. Every selection previews the combined effect on all decisions. A human checks the sources and confirms that exact selection in a terminal. `repair history` shows the saved choices and reasons. `repair resume` rechecks pending items against current evidence.

What if one reviewer approves and another rejects? [`p2o repair compare`](docs/rule-options.md) tests alternative rules on the same evidence across the whole workspace. It flags a pass that hides a counterexample. A reviewer can record a choice with `repair choose` while the active rules and pending evidence stay unchanged.

When the records cannot distinguish two policies, the CLI tries synthetic boundary cases in memory. [`p2o repair test`](docs/rule-options.md#test-a-tie) exports the questions without predictions and checks the alternatives against answers supplied by the rule owner.

A reviewer can [publish the rule and its acceptance cases together](docs/rule-options.md#publish-a-local-rule-version) in the local workspace. Later edits automatically replay those cases. An agent can run `p2o ontology regress change.json --workspace pilot --json` before proposing an edit. A regression identifies the original version, question and unexpected verdict, and blocks the write.

**Did the business policy change?** [`p2o ontology evolve`](docs/rule-options.md#review-a-business-requirement-change) compares both rules against both sets of answers. It proposes specific amendments from a cited requirement. Unexplained failures still block publication. Only a reviewer can activate the revised rule and answers together.

**Start from a document or SOP.** [`p2o ontology discover`](docs/rule-options.md#discover-requirements-in-documents) drafts a scope, rule, exceptions and unanswered acceptance questions from local Markdown or text. A reviewer can register one clause for monitoring before a rule exists.

[`p2o ontology triage`](docs/requirement-triage.md) groups repeated clauses, flags possible conflicts and separates current policy candidates from historical notes and opinions. An agent can submit a prioritized queue to a local reviewer. Every source remains available for inspection.

**When a source changes**, [`p2o ontology audit-sources`](docs/rule-options.md#monitor-source-changes) traces tracked clauses to the rules and test cases that need review. Use `--watch 30` for local monitoring. The agent can prepare an amendment and preview its impact while the current decision stays active.

[Try the missing review example](docs/evidence-repair.md#try-it-offline) in an isolated workspace. Recovering a review can reveal a rejection.

### Run a business package

| Package | Subject | Positive / negative / missing evidence |
| --- | --- | --- |
| [Retail Returns](sample-data/retail-returns/) | An order line at a UTC request time | `eligible` / `ineligible` / `unknown` |
| [Release Readiness](sample-data/release-readiness/) | A Git commit and captured GitHub evidence | `ready` / `blocked` / `unknown` |

### Change a rule with a coding agent

Ask an agent to try a 14-day return limit for desk lamps. It can discover the available fields, validate a JSON proposal and compare each decision with the current policy. The preview leaves the package and installed workspaces unchanged.

```sh
p2o rules describe return-eligibility --json
p2o rules validate return-eligibility sample-data/rule-examples/retail-returns.json --json
p2o rules preview sample-data/retail-returns --rules sample-data/rule-examples/retail-returns.json
```

Only `LINE-A` changes status. A 21-day limit would let it pass. `LINE-B` still has a 14-day purchase policy and `LINE-C` still lacks delivery evidence. Add `--json` to inspect both decisions and the facts each rule used. [Try both packages and review the proposed changes](docs/decision-rules.md), including the actual capture just before the v0.5.0 release.

### Keep a versioned workspace

Test a directory before installing it. Each workspace stores its own data, policy and history in SQLite under `~/.p2o/workspaces`. Set `P2O_HOME` to an absolute directory to change the storage root.

```sh
p2o package test sample-data/retail-returns
p2o package install sample-data/retail-returns --workspace shop-a
p2o check return-eligibility --workspace shop-a \
  --line LINE-B --at 2026-12-06T12:00:00Z --json
p2o package show --workspace shop-a
```

The sample checks five decisions. `package replace` runs the incoming tests before switching revisions. Use `package rollback` to restore a revision or pass `--snapshot-id` and `--evaluation-version` to recheck historical inputs without switching. [Replace, pin and roll back](docs/cli.md#install-a-workspace) · [Use your own CSV files](docs/retail-returns-mcp.md#use-your-own-orders)

**Share a reviewed decision.** The CLI keeps local changes private by default. [Enable package checks](docs/shared-workspaces.md) to inspect an approved revision in the browser, compare historical results and give an MCP client a pinned evidence link. The original Retail Returns demo keeps its own database.

### Check a GitHub release

Why did [four passing CI jobs](https://github.com/wenhaoyu-bryan/Prompt-to-Ontology/actions/runs/49062331475) produce no new release? Query this project's recorded evidence.

```sh
p2o check release-readiness --data sample-data/release-readiness \
  --commit a0f4aa7d964f4c8195c251311f4697fe2756782e --at 2026-12-14T06:00:00Z --json
```

The result is `blocked` with `version_already_released`. The version files still specified the published `v0.4.1`. [Collect a fresh snapshot](sample-data/release-readiness/#collect-fresh-evidence) with GitHub CLI. Collection uses read-only requests. Publishing stays with maintainers and GitHub Actions.

## Web app

Use a separate terminal with Git and Docker Compose v2. These commands fetch the latest commit on `main`. Omit `--depth 1` for full history and other branches.

```bash
git clone --depth 1 https://github.com/wenhaoyu-bryan/Prompt-to-Ontology.git
cd Prompt-to-Ontology
cp .env.example .env
docker compose up --build
```

Open [Retail Returns](http://localhost:5173/returns) and sign in with `demo` / `demo`. Select **View decision evidence** on either order. Compose starts the app on port 5173, the API on 8765, and Neo4j Browser on 7474. Run it on a trusted local network. The demo login does not authenticate backend requests. [Local setup and configuration](docs/local-docker-setup.md)

## Explore the Retail Returns scenario

The order time determines which policy applies. The return window starts at delivery. Both return requests came 20 days after delivery. `LINE-A` qualifies under the 30-day policy. `LINE-B` misses the 14-day deadline.

- **Trace the decision.** Open the applied policy, deadline, and source records. A missing delivery record yields `unknown`.
- **Recalculate historical inputs.** A pinned link identifies the SQLite input snapshot and evaluator version. Replay requires that both are still available.
- **Preview a draft.** Try changing `RET-02` from 14 to 21 days on the same snapshot. The active policy continues to govern eligibility queries.

**Use your own orders.** [Import three CSVs and a policy file](docs/retail-returns-mcp.md#use-your-own-orders). The web app and MCP can check any imported line by ID and UTC request time. Sample questions and expected answers are optional.

[Sample data](sample-data/retail-returns) · [Design notes](https://github.com/wenhaoyu-bryan/Prompt-to-Ontology/wiki/Retail-Returns-Ontology-Design)

## Coding agents via MCP

**Named workspaces.** [Opt in locally](docs/shared-workspaces.md) to expose `list_workspaces` and `check_workspace` for both returns and release readiness. Compare the evidence with `p2o check … --workspace NAME --approved --json`. An agent can [propose a rule file](docs/shared-workspaces.md#review-a-rule-proposal) through the CLI. A reviewer checks the impact in the browser and a local operator applies the approved proposal. MCP has no write tools.

**Retail demo.** The following setup exposes the original `check_return_eligibility` tool.

Run the app locally to let a coding agent query the same return rules as the web app. The read-only MCP tool returns the decision, policy version, deadline, source record IDs, and an evidence link. The online demo shows precomputed sample results.

| Client | Verified with this project |
| --- | --- |
| <img src="https://raw.githubusercontent.com/lobehub/lobe-icons/9a9e08440e63dceb699a86fd0334f2fc4f0e998b/packages/static-svg/icons/codex-color.svg" width="20" height="20" alt="" /> **Codex CLI** | End-to-end tool calls on three sample order lines and regression test drafts |
| <img src="https://raw.githubusercontent.com/lobehub/lobe-icons/9a9e08440e63dceb699a86fd0334f2fc4f0e998b/packages/static-svg/icons/codex-color.svg" width="20" height="20" alt="" /> **Codex desktop** | Local Streamable HTTP setup documented. End-to-end call pending. |
| <img src="https://raw.githubusercontent.com/lobehub/lobe-icons/25a96c0f3212728510360f29c8ffe3ea82a1e6b8/packages/static-svg/icons/claudecode-color.svg" width="20" height="20" alt="" /> **Claude Code** | Connection and tool discovery verified. End-to-end call pending. |

After cloning and copying the environment file in [Web app](#web-app), start the MCP profile and register it with Codex CLI.

```bash
docker compose --profile mcp up --build -d
codex mcp add retail-returns --url http://127.0.0.1:8767/mcp
```

> Use `check_return_eligibility` to compare `LINE-A` and `LINE-B` at `2026-12-06T12:00:00Z`. Explain the two results, link to the evidence, and check what delivery evidence is missing for `LINE-C`.

The evaluator runs locally without a model API key. [Setup for each client and expected results](docs/retail-returns-mcp.md)

## Explore the Pet Food workbench

Select **Pet Food** in the [ontology workspace](http://localhost:5173/workspace). This reference workflow uses Neo4j for graph queries and shows how to review a proposed change before applying it.

| What to try | Available inputs and result |
| --- | --- |
| **Import records** | CSV, flat JSON, NDJSON, or a selected Excel worksheet. Review mappings and candidate changes, then approve and apply through Review Queue. |
| **Draft an ontology** | CSV, flat JSON, NDJSON, or supported PostgreSQL/MySQL DDL. Optional Markdown alongside DDL adds context for the Build Agent. Save, export, or edit definitions in Ontology Manager. The runtime continues to use the configured YAML schema. |
| **Query and evaluate** | Explore objects and paths, run fixed reference questions, or inspect the tools and graph paths used by the Analyst Agent. Evaluations cover the configured checks on the sample data. |

[Assisted build and supported inputs](docs/assisted-build.md) · [Query workbench](docs/agents/query-workbench.md) · [Evaluation and model setup](docs/agents/question-set-evaluation.md)

## What this project is investigating

This project began as a hands-on study of Palantir Foundry Ontology. After building the graph and review workflow, I wondered how much the modeling helped. **If agents can already use typed tools and read business records, which objects and relationships are worth modeling explicitly?**

This reference implementation uses sample data for local evaluation. The Retail Returns MCP tool is read-only. The Pet Food Build Agent can draft definitions and field mappings for human review. Next, I want to test whether coding agents can propose objects, relationships, and mappings via MCP while reviewers can still inspect sources, validation results, and differences before applying a change.

## Project history

<details>
<summary>Early exploration · Pet Food workflow recording</summary>

Recorded on 2026-11-02 from the historical Pet Food build. The 103-second recording follows a small import into a seeded graph, human review, Neo4j verification, and a DeepSeek query. It captures the interface and workflow from that period.

https://github.com/user-attachments/assets/0e0b9ad5-71e1-483a-8989-9ebf2512f713

[Download archived MP4](https://github.com/wenhaoyu-bryan/Prompt-to-Ontology/releases/download/archive/v0.6.0/prompt-to-ontology-v0.6.0-demo.mp4) · [Historical source (`archive/v0.6.0`)](https://github.com/wenhaoyu-bryan/Prompt-to-Ontology/tree/refs/tags/archive/v0.6.0) · [Capture notes and screenshots](media/README.md)

Earlier recordings and English subtitles are available in the [`archive/v0.3.1` release](https://github.com/wenhaoyu-bryan/Prompt-to-Ontology/releases/tag/archive/v0.3.1).

</details>

[Release history](docs/release-history.md) traces the supply-chain prototype, Pet Food workbench, and Retail Returns preview.

## Development and documentation

The [shared execution core](backend/p2o/) evaluates both CLI packages against versioned inputs. [Architecture](docs/architecture.md)

`frontend/` contains the React and Vite app. `backend/` contains FastAPI, the ontology workflows, and the MCP adapter. `ontology/` holds the Pet Food YAML definitions, and `sample-data/` holds the reference inputs and evaluation cases.

Retail Returns uses SQLite for versioned inputs. The Pet Food workbench uses Neo4j for graph instances.

[Documentation index](docs/README.md) · [Local development and contributing](CONTRIBUTING.md) · [UI design system](DESIGN.md) · [Release process](docs/releasing.md)

Design references include [Palantir Foundry Ontology](https://www.palantir.com/docs/foundry/ontologies/ontologies-overview) and [Semantica](https://github.com/semantica-agi/semantica). The graph view uses Sigma.js and Graphology, and the answer paths use React Flow.

[MIT license](LICENSE) · [Recording and music credits](media/README.md#music-credit) · [Client icon source](https://github.com/lobehub/lobe-icons)
