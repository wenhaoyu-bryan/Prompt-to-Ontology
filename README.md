# <img src="frontend/public/brand/ontology-reasoning.png" width="32" height="32" alt="" /> Prompt-to-Ontology

An open-source learning lab and toolkit for building business ontologies with coding agents.

## [Try the ontology workspace online →](https://wenhaoyu-bryan.github.io/Prompt-to-Ontology/#playground)

Explore the sample graph, compare snapshots and trace a decision back to its source. No installation or API key needed.

[Website](https://wenhaoyu-bryan.github.io/Prompt-to-Ontology/) · [Ask your agent](#ask-your-coding-agent) · [Install the CLI](#quick-start) · [Follow the series](#building-an-ontology-system-with-coding-agents) · [Contribute](#contribute) · [中文](README.zh-CN.md)

[![Latest release](https://img.shields.io/github/v/release/wenhaoyu-bryan/Prompt-to-Ontology?label=Latest%20release)](https://github.com/wenhaoyu-bryan/Prompt-to-Ontology/releases/latest)
[![CI](https://github.com/wenhaoyu-bryan/Prompt-to-Ontology/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/wenhaoyu-bryan/Prompt-to-Ontology/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue)](LICENSE)

**When coding agents can already read documents, query databases and write code, why do we still need an ontology?**

Two customers bought the same lamp, received it on the same day and asked to return it 20 days later. Only one qualifies. A third order has a shipment record. Can you start its return clock?

A single SQL query can answer the first question. Modeling earns its keep when support, engineers and their agents need the same answer next week, after the policy changes. The purchase date selects the policy. Delivery starts the clock. A shipment alone leaves the deadline unknown.

## From one prompt to a working ontology

**85-second walkthrough** · See how a coding agent models four files. The video shows a custom graph. The quick start runs a bundled decision on the same data. The [browser demo](https://wenhaoyu-bryan.github.io/Prompt-to-Ontology/#demo) shows precomputed results for two policies.

https://github.com/user-attachments/assets/749f8fec-b160-4c6a-aa73-3a7224707815

[English captions](media/prompt-to-ontology.en.srt) · [Chapters and recording notes](media/README.md#building-an-ontology-with-the-cli)

## Ask your coding agent

Open a checkout in Codex or another agent with shell access. Paste this prompt. Your agent handles the conversation and runs `p2o` locally.

```text
Use the README Quick start to install p2o if needed. Skip cloning.
Run the Retail Returns example at 2026-12-06T12:00:00Z with --json.
Why do LINE-A and LINE-B get different answers? What's missing for LINE-C?
Check the source files and cite policy and event IDs. In a temporary copy, change
only RET-02 from 14 to 21 days. Compare all three, then recheck the original.
Leave the original sample and existing workspaces unchanged.
```

| Order line | Original | 21-day trial | Check the source |
| --- | --- | --- | --- |
| `LINE-A` | `eligible` | `eligible` | `RET-01` allows 30 days from `EV-A-DEL`. |
| `LINE-B` | `ineligible` | `eligible` | `RET-02` applies. Delivery `EV-B-DEL` stays the same. |
| `LINE-C` | `unknown` | `unknown` | `EV-C-SHIP` records shipment. Delivery is missing. |

Verify the answer against the [orders](sample-data/retail-returns/orders.csv), [order lines](sample-data/retail-returns/order_lines.csv), [events](sample-data/retail-returns/fulfillment_events.csv) and [policies](sample-data/retail-returns/policies.json).

## Quick start

Use Git and Python 3.11+ on macOS or Linux. In an existing checkout, skip the first two lines. After installation, the CLI runs offline without Docker or a model key.

```sh
git clone --depth 1 https://github.com/wenhaoyu-bryan/Prompt-to-Ontology.git p2o-cli
cd p2o-cli
python3 -m venv .venv
. .venv/bin/activate
python -m pip install .
p2o check return-eligibility --data sample-data/retail-returns \
  --line LINE-A --line LINE-B --line LINE-C --at 2026-12-06T12:00:00Z
```

Add `--json` to inspect `status`, `reason_code` and `evidence` for each item in `decisions`. Exit code 0 means the check ran successfully, even when the answer is `unknown`. [CLI guide](docs/cli.md) · [Test a package](docs/cli.md#install-a-workspace) · [Check a GitHub release](docs/cli.md#check-a-github-release)

## Building an Ontology System with Coding Agents

I started this project to learn how the [Foundry Ontology](docs/references.md#design-influences) connects a business concept to a record. I tried a supply chain first, then built a [Pet Food workbench](docs/product-workflow.md). I could save a new definition and still be querying the old model. That gap made me ask which version had actually produced an answer.

I used **vibe coding** to build the UI, CLI and tests with Codex. The most useful prompt I learned to write was a challenge to the last result. If a shipment exists but the delivery is missing, can you prove this return is late? I chose the examples and checked the records. The agent helped turn those examples into repeatable tests.

Follow these exercises in this repository. Each starts with a question you can ask your own team.

| Lesson | Try it | What to check |
| --- | --- | --- |
| 1. What counts as a fact? | [Build a model from a project brief](#build-a-local-ontology) | Can a meeting attendee become an owner? |
| 2. What could change the decision? | [Preview two changes](docs/ontology-cli.md#run-a-decision) | Does a missing review differ from a rejection? |
| 3. What would prove a rule wrong? | [Test competing rules](docs/rule-options.md#test-a-tie) | Find a case where two plausible rules disagree. |
| 4. Who approves a change? | [Review a proposal](docs/shared-workspaces.md#review-a-rule-proposal) | Check the affected decisions before activating a package. |

I also studied [Semantica](docs/references.md#design-influences) while designing the evidence views. The [reference notes](docs/references.md) separate design ideas, libraries we use and an experiment to try with txtai.

[Project history](docs/release-history.md#english) · [Documentation](docs/README.md)

## Build a local ontology

For a first design exercise, give your agent [one short brief](sample-data/project-records/brief.md) and the [authoring guide](docs/ontology-cli.md#give-this-to-an-agent).

> Model projects, people, deliverables, releases and acceptance records from the brief. Cite a line for every relationship. Show me uncertain claims separately and preview the change with `--dry-run`. Wait for my review.

Compare the proposal with the supplied [schema](sample-data/project-records/schema.json) and [links](sample-data/project-records/relations.jsonl). To run the reference model, use the same shell as Quick start. These commands write to a fresh temporary SQLite workspace.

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

Expect six objects, four links and one owner, `U1`. Morgan (`U2`) attended the kickoff. The brief assigns ownership only to Alex. The [delivery rule](sample-data/project-records/decisions.json) passes for `P1`. [Remove the review link in a preview](docs/ontology-cli.md#run-a-decision) and the answer becomes `unknown`. An explicit rejection gives `failed`.

**Try your own team’s workflow.** Pick one recurring decision, a short policy and three anonymized cases with known outcomes. Include one gap. Ask a colleague to set the expected answers before the agent writes rules. Keep private files, drafts and exports outside Git. [Author a model](docs/ontology-cli.md) · [Review requirements](docs/requirement-triage.md) · [Repair evidence](docs/evidence-repair.md)

[Explore an existing workspace](docs/ontology-cli.md#explore-an-unfamiliar-workspace) · [View graph screenshots](#trace-a-decision-to-its-sources) · [Connect via MCP](#coding-agents-via-mcp)

## Web app

From the checkout, use Docker Compose v2 on a trusted local machine. The demo login covers the UI only. Keep the API private.

```sh
test -f .env || cp .env.example .env
docker compose up --build -d
```

Open [Retail Returns](http://localhost:5173/returns) and sign in with `demo` / `demo`. The web app starts with bundled data. [Share a CLI workspace explicitly](docs/shared-workspaces.md#browse-graph-views) to inspect your own graph. [Setup and troubleshooting](docs/local-docker-setup.md)

## Trace a decision to its sources

[Open LINE-B](http://localhost:5173/graph?ontology=retail-returns&view=trace&order_line_id=LINE-B&requested_at=2026-12-06T12%3A00%3A00Z&format=map) and follow `ORD-B` to `RET-02` and `EV-B-DEL`. Then [open LINE-C](http://localhost:5173/graph?ontology=retail-returns&view=trace&order_line_id=LINE-C&requested_at=2026-12-06T12%3A00%3A00Z&format=map) and look for the missing delivery.

<details>
<summary>View the decision trace, model, linked records and evidence gap</summary>

![The decision trace connects a delivery, order and policy to the failed return window for LINE-B](media/retail-returns/trace-en.png)

![Order, order line, fulfillment event and policy types with the policy binding selected](media/retail-returns/model-en.png)

![The expanded order links LINE-B to RET-02 and two fulfillment events](media/retail-returns/objects-en.png)

![A missing delivery leaves the deadline and LINE-C eligibility undetermined](media/retail-returns/gap-en.png)

</details>

## Coding agents via MCP

For read-only access from Codex CLI, run these commands after the web setup.

```sh
docker compose --profile mcp up --build -d
codex mcp add retail-returns --url http://127.0.0.1:8767/mcp
```

Ask the agent to call `check_return_eligibility` for `LINE-B` at `2026-12-06T12:00:00Z` and open the evidence link. [Client setup and verification](docs/retail-returns-mcp.md) · [Share approved packages](docs/shared-workspaces.md)

## Contribute

A useful first contribution is a case where the model gets the answer wrong. [Open an issue](https://github.com/wenhaoyu-bryan/Prompt-to-Ontology/issues/new) with a synthetic example, the expected outcome, the actual result and the clause that explains the difference. A confusing step in a lesson is worth reporting too.

[Contributor guide](CONTRIBUTING.md) · [Agent instructions](AGENTS.md) · [Suggest a reference](docs/references.md#suggest-a-reference) · [MIT license](LICENSE)
