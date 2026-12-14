# Documentation

[Project overview](../README.md) · [项目概览](../README.zh-CN.md)

[Architecture and priorities](architecture.md) explains the current runtimes, planned local CLI and package boundaries.

## Run a scenario

- [Local Docker setup](local-docker-setup.md) covers prerequisites, model configuration, and troubleshooting.
- [Retail Returns MCP](retail-returns-mcp.md) explains how to connect a coding agent, compare decisions, and recalculate from historical inputs. See the [Retail Returns sample data](../sample-data/retail-returns/).
- [Pet Food product workflow](product-workflow.md) walks through the graph workbench. Try the [sample data](../sample-data/pet-food/) or follow the [demo walkthrough](golden-demo-script.md), [full build scenario](full-build-scenario.md), or [demo reset guide](resettable-demo-mode.md).

## Build an ontology and import data

- [Ontology kernel](ontology-kernel.md) describes the graph workbench model. The [Pet Food YAML definitions](../ontology/pet_food/) are a working example.
- [Assisted build](assisted-build.md) covers schema design drafts, field mapping, and verification. See the [data pipeline](data-pipeline.md) and [input contract](ready-data-contract.md) for the supported import workflow.
- [Object CSV upload](custom-csv-upload.md) and [relationship CSV upload](relationship-csv-upload.md) describe how to bring in your own records.
- [Review queue](review-queue-runtime.md), [rule simulation](rule-studio-simulation.md), and [graph snapshots and rollback](graph-snapshot-diff-rollback.md) cover review and governance in the graph workbench.

## Query and evaluate

- [Query workbench](query-workbench.md) covers conversations, graph paths, and feedback.
- [Agent operator](agent-operator.md), [agent traces](agent-trace-evaluation.md), and [question-set evaluation](question-set-evaluation.md) cover tool use, model setup, and evaluation.

## Develop and release

- [Contributing](../CONTRIBUTING.md) · [贡献指南](../CONTRIBUTING.zh-CN.md) · [UI design system](../DESIGN.md)
- [Release process](releasing.md) · [Release history](release-history.md) · [Historical Pet Food runtime notes](release-notes.md)
- [Recording notes and screenshots](../media/README.md)
