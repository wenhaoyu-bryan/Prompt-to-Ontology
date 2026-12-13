# <img src="frontend/public/brand/ontology-reasoning.png" width="32" height="32" alt="" /> Prompt-to-Ontology

An open-source workbench for **agent-native ontology design**. Typed business objects, explicit relationships, versioned rules, and source evidence give people and agents a shared basis for checking decisions and reviewing proposed changes.

**Start with one example.** Two orders for the same lamp arrive on the same day. Why is one eligible for return while the other is past the deadline? If the delivery record is missing, the system returns `unknown` instead of guessing.

[Run locally](#quick-start) · [Connect a coding agent](#coding-agents-via-mcp) · [Tagged release v0.4.1](https://github.com/wenhaoyu-bryan/Prompt-to-Ontology/releases/tag/v0.4.1) · [中文](README.zh-CN.md)

[![Latest release](https://img.shields.io/github/v/release/wenhaoyu-bryan/Prompt-to-Ontology?label=Latest%20release)](https://github.com/wenhaoyu-bryan/Prompt-to-Ontology/releases/latest)
[![CI](https://github.com/wenhaoyu-bryan/Prompt-to-Ontology/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/wenhaoyu-bryan/Prompt-to-Ontology/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue)](LICENSE)

## Quick start

With Git and Docker Compose v2 installed, run:

```bash
git clone https://github.com/wenhaoyu-bryan/Prompt-to-Ontology.git
cd Prompt-to-Ontology
cp .env.example .env
docker compose up --build
```

Open [Retail Returns](http://localhost:5173/returns) and sign in with `demo` / `demo`. Select **View decision evidence** on either order. Compose starts the app on port 5173, the API on 8765, and Neo4j Browser on 7474. Run it on a trusted local network. The demo login does not authenticate backend requests. [Local setup and configuration](docs/local-docker-setup.md)

## Explore the Retail Returns scenario

Order lines and delivery records are typed business objects. Purchase time selects the policy version, and the delivery record starts the return window. The rule evaluator determines the outcome, not the model.

- **Trace the decision.** Open the applied policy, deadline, and source records. A missing delivery record yields `unknown`.
- **Recalculate historical inputs.** A pinned link identifies the SQLite input snapshot and evaluator version. Replay requires that both are still available.
- **Preview a draft.** Try changing `RET-02` from 14 to 21 days on the same snapshot. The active policy continues to govern eligibility queries.

[Sample data](sample-data/retail-returns) · [Design notes](https://github.com/wenhaoyu-bryan/Prompt-to-Ontology/wiki/Retail-Returns-Ontology-Design)

## Coding agents via MCP

A coding agent can query the same return decision as the web app and open its evidence. The local, read-only MCP tool returns the result, policy version, deadline, source record IDs, and an evidence link.

| Client | Verified with this project |
| --- | --- |
| <img src="https://raw.githubusercontent.com/lobehub/lobe-icons/9a9e08440e63dceb699a86fd0334f2fc4f0e998b/packages/static-svg/icons/codex-color.svg" width="20" height="20" alt="" /> **Codex CLI** | End-to-end tool calls on all three sample lines and regression test drafts |
| <img src="https://raw.githubusercontent.com/lobehub/lobe-icons/9a9e08440e63dceb699a86fd0334f2fc4f0e998b/packages/static-svg/icons/codex-color.svg" width="20" height="20" alt="" /> **Codex desktop** | Local Streamable HTTP setup documented. End-to-end call pending. |
| <img src="https://raw.githubusercontent.com/lobehub/lobe-icons/25a96c0f3212728510360f29c8ffe3ea82a1e6b8/packages/static-svg/icons/claudecode-color.svg" width="20" height="20" alt="" /> **Claude Code** | Connection and tool discovery verified. End-to-end call pending. |

After cloning and copying the environment file in [Quick start](#quick-start), start the MCP profile and register it with Codex CLI.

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

[Assisted build and supported inputs](docs/assisted-build.md) · [Query workbench](docs/query-workbench.md) · [Evaluation and model setup](docs/question-set-evaluation.md)

## What this project is investigating

This independent project began as a hands-on study of Palantir Foundry Ontology. I first built a runnable graph and review workflow, then narrowed the question: **when are shared business objects and relationships worth modeling if agents already have typed tools and access to business records?**

This is a reference implementation with sample data, not a production platform. Retail Returns exposes a read-only MCP decision tool. Pet Food can assist with drafting definitions and mappings for review; its runtime still uses configured YAML. The next experiment is whether coding agents can reduce manual modeling by proposing objects, relationships, and mappings through constrained tools while keeping provenance, validation, diffs, and approval visible. Building or applying an ontology through MCP is not a capability of the current read-only endpoint.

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
