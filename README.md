# <img src="frontend/public/brand/ontology-reasoning.png" width="32" height="32" alt="" /> Prompt-to-Ontology

**[CLI quick start](#quick-start)** · [Live demo](https://wenhaoyu-bryan.github.io/Prompt-to-Ontology/#demo) · [Graph screenshots](#trace-a-decision-to-its-sources) · [Web app](#web-app) · [MCP](#coding-agents-via-mcp) · [中文](README.zh-CN.md)

**Build a local ontology and trace a business decision back to its rules and records.** Coding agents use `p2o` to turn files into typed objects and links, preview rule changes and flag missing evidence or conflicting requirements for human review.

[![Latest release](https://img.shields.io/github/v/release/wenhaoyu-bryan/Prompt-to-Ontology?label=Latest%20release)](https://github.com/wenhaoyu-bryan/Prompt-to-Ontology/releases/latest)
[![CI](https://github.com/wenhaoyu-bryan/Prompt-to-Ontology/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/wenhaoyu-bryan/Prompt-to-Ontology/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue)](LICENSE)

## From one prompt to a working ontology

**85-second walkthrough** · Watch a coding agent model four files, build the graph with `p2o` and trace why a shipment alone can’t prove delivery.

https://github.com/user-attachments/assets/749f8fec-b160-4c6a-aa73-3a7224707815

[English captions](media/prompt-to-ontology.en.srt) · [Chapters and recording notes](media/README.md#building-an-ontology-with-the-cli)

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

## Trace a decision to its sources

[Start the web app](#web-app) and [open the LINE-B trace](http://localhost:5173/graph?ontology=retail-returns&view=trace&order_line_id=LINE-B&requested_at=2026-12-06T12%3A00%3A00Z&format=map). Order `ORD-B` selects policy `RET-02`. Delivery `EV-B-DEL` starts the clock. The request arrived on day 20, six days past the 14-day limit.

![The decision trace connects a delivery, order and policy to the failed return window for LINE-B](media/retail-returns/trace-en.png)

<details>
<summary>See the model, related objects and a case with missing evidence</summary>

**Model** · Select `policy` to see how the order date selects a policy by its effective date.

![Order, order line, fulfillment event and policy types with the policy binding selected](media/retail-returns/model-en.png)

**Objects** · Expand `ORD-B` to find its policy and inspect the shipment and delivery events on the same snapshot.

![The expanded order links LINE-B to RET-02 and two fulfillment events](media/retail-returns/objects-en.png)

**Evidence gap** · [Open LINE-C](http://localhost:5173/graph?ontology=retail-returns&view=trace&order_line_id=LINE-C&requested_at=2026-12-06T12%3A00%3A00Z&format=map). The shipment alone cannot establish when the customer received the item. The UI shows “Undetermined” and the CLI returns `unknown`.

![A missing delivery leaves the deadline and LINE-C eligibility undetermined](media/retail-returns/gap-en.png)

</details>

These views use the [public sample](sample-data/retail-returns/). The web demo has its own data by default. [Configure workspace sharing](docs/shared-workspaces.md#browse-graph-views) to browse a specific CLI workspace.

## Build a local ontology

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

### Let an agent propose changes for review

| Question | What the agent can check | What a person decides |
| --- | --- | --- |
| Why is a review missing? | [Diagnose the gap](docs/evidence-repair.md), check sources, links, bindings and rule assumptions, then preview a selection of repairs. | Check citations, accept, reject or defer each change and confirm the write. |
| What if reviewers disagree? | [Compare rule options](docs/rule-options.md) and generate boundary cases when the records produce a tie. | Supply independent expected answers and publish a rule with its acceptance cases. |
| Why did an old test fail? | [Replay the cases and compare old and revised policies](docs/rule-options.md#review-a-business-requirement-change). Identify unexplained changes. | Confirm the business requirement or treat the difference as a regression. |
| Did an SOP change? | [Discover requirements](docs/rule-options.md#discover-requirements-in-documents), group duplicates and [track changed sources](docs/rule-options.md#monitor-source-changes). | Separate current policy from history and opinion. Register individual clauses for monitoring. |

**Try requirement triage.** Run this with the CLI installed. The workspace, example SOP and report stay in a temporary directory.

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

Three clauses form two groups. “2 days” and “48 hours” share a group with both citations. The opposing prohibition stays separate. Both groups get priority review. `--dry-run` previews submission. Even after submission, a reviewer still has to register a clause. [Inspect the review queue and sources](docs/requirement-triage.md) · [Try a missing review](docs/evidence-repair.md#try-it-offline)

## Run a business package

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
