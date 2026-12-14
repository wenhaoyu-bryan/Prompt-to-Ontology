# <img src="frontend/public/brand/ontology-reasoning.png" width="32" height="32" alt="" /> Prompt-to-Ontology

**[CLI quick start](#quick-start)** · [Live demo](https://wenhaoyu-bryan.github.io/Prompt-to-Ontology/) · [Web app](#web-app) · [Connect via MCP](#coding-agents-via-mcp) · [中文](README.zh-CN.md)

Prompt-to-Ontology is an open-source ontology workbench. Run business rules from a terminal with `p2o`. Give a coding agent the decision, the policy that applied and the IDs of the records behind it.

[![Latest release](https://img.shields.io/github/v/release/wenhaoyu-bryan/Prompt-to-Ontology?label=Latest%20release)](https://github.com/wenhaoyu-bryan/Prompt-to-Ontology/releases/latest)
[![CI](https://github.com/wenhaoyu-bryan/Prompt-to-Ontology/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/wenhaoyu-bryan/Prompt-to-Ontology/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue)](LICENSE)

## Quick start

**CLI developer preview** · Use Git and Python 3.11+ on macOS or Linux. These commands install the preview branch in its own directory. After installation, checks run offline without Docker, an API key or a server.

```sh
git clone --depth 1 --branch codex/release-readiness-p4 \
  https://github.com/wenhaoyu-bryan/Prompt-to-Ontology.git p2o-cli
cd p2o-cli
python3 -m venv .venv
. .venv/bin/activate
python -m pip install .
p2o check return-eligibility --data sample-data/retail-returns \
  --line LINE-A --line LINE-B --line LINE-C --at 2026-12-06T12:00:00Z
```

Two customers received the same lamp on the same day. On day 20, `LINE-A` is `eligible` under a 30-day policy. `LINE-B` is `ineligible` under a 14-day policy. `LINE-C` is `unknown` because delivery evidence is missing. [Try a 21-day policy in the browser](https://wenhaoyu-bryan.github.io/Prompt-to-Ontology/#demo).

For coding agents, add `--json` and read each decision’s `status`, `reason_code` and `evidence` in `decisions`. Exit code 0 means the check ran successfully. [Test packages, pin snapshots or check GitHub release readiness](https://github.com/wenhaoyu-bryan/Prompt-to-Ontology/blob/62a14ea00d729f563eaaab6f7e151942bf704488/docs/cli.md).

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

Open **Pet Food workspace** in the sidebar. This reference workflow uses Neo4j for graph queries and shows how to review a proposed change before applying it.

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

`frontend/` contains the React and Vite app. `backend/` contains FastAPI, the ontology workflows, and the MCP adapter. `ontology/` holds the Pet Food YAML definitions, and `sample-data/` holds the reference inputs and evaluation cases.

Retail Returns uses SQLite for versioned inputs. The Pet Food workbench uses Neo4j for graph instances.

[Documentation index](docs/README.md) · [Local development and contributing](CONTRIBUTING.md) · [UI design system](DESIGN.md) · [Release process](docs/releasing.md)

Design references include [Palantir Foundry Ontology](https://www.palantir.com/docs/foundry/ontologies/ontologies-overview) and [Semantica](https://github.com/semantica-agi/semantica). The graph view uses Sigma.js and Graphology, and the answer paths use React Flow.

[MIT license](LICENSE) · [Recording and music credits](media/README.md#music-credit) · [Client icon source](https://github.com/lobehub/lobe-icons)
