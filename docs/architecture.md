# Architecture and priorities

The first user journey is a coding agent checking a real business decision against local data. An operator must be able to inspect the same evidence, see what is missing and review a proposed change. Retail Returns is the first domain. Pet Food exercises graph exploration. A workspace selects a business context independently of which client opens it.

## What exists

- [Retail Returns](../backend/retail_returns/service.py) evaluates a line at an explicit request time. Python validates the relationships, selects the policy in force at purchase and checks delivery evidence. Web and MCP call that service. [SQLite](../backend/retail_returns/snapshots.py) holds immutable JSON inputs and a pointer to the active snapshot. Historical input recalculation requires a supported evaluator version.
- The [graph workbench kernel](graph/ontology-kernel.md) uses YAML definitions, typed records and Neo4j. Its [rule engine](../backend/rule_engine.py) still selects `PetFoodProduct` and emits `TRIGGERS_RISK` edges. Design drafts have their own review lifecycle. Saving a draft does not activate a runtime.
- The [local CLI](cli.md) runs both Retail Returns and [Release Readiness](../sample-data/release-readiness/) through the [execution contract](../backend/p2o/execution.py). Each named CLI workspace has a private SQLite file for either a decision package or a [user-defined ontology](ontology-cli.md).

## Target boundary

```text
Web                 CLI (local)                 MCP
  \                    |                         /
            Application operations (Python)
              /                       \
 Design and review                 Runtime
 inspect sources, map,             resolve facts, evaluate,
 validate, preview, publish        explain, recalculate
              \                       /
         Core types and execution contracts
              |                       |
    Definition and snapshot stores    Fact readers and source adapters
```

Start in one process. The CLI should be able to import an operation without starting an HTTP server, Docker, Neo4j or a model. Add interfaces at a second use or a real storage boundary. Keep the graph application usable during migration.

1. **Resolve scope once.** A request names the workspace, capability, typed subject, evaluation time and optionally a complete version pin. Resolve the active version at entry. Pass this immutable context to every read. Reject an unknown workspace, incomplete pin or incompatible capability explicitly.
2. **Separate design from execution.** A package declares types, relationships, source bindings, rules, required facts and supported capabilities. Fixtures and tests are optional resources. An agent may propose a mapping or rule from SQL, CSV and SOP evidence. Validate types, join cardinality and required coverage, show a diff, then require the authorized human review for activation. Keep the current version intact during previews.
3. **Run a deterministic evaluator.** Read typed facts through a narrow operation, then run versioned domain logic. Reuse execution, validation, provenance and result handling across domains. Extract shared rule operators only when two domains demonstrate the same semantics. Keep policy selection, time boundaries and missing-fact behavior explicit and tested.
4. **Return an inspectable decision.** Return status, reason codes, source identifiers, missing facts and the resolved input, mapping, policy and evaluator versions. An evidence link includes the subject, time and pin. An unavailable historical version must never fall through to today's facts. A result with insufficient evidence is a successful decision with status `unknown`. Missing configuration, inaccessible facts and invalid requests are operation errors.

## Local execution contract

```sh
p2o check return-eligibility --data ./shop --line LINE-C --at 2026-12-06T12:00:00Z --json
```

The [CLI](cli.md) returns a `p2o.check.v1` envelope on stdout. The web and MCP adapters preserve their existing single-decision formats. [Protocol tests](../backend/tests/test_retail_returns_mcp.py) compare the complete decision for current and pinned inputs, excluding the MCP host URL. An unknown business outcome succeeds. Operation failures return a nonzero exit code and diagnostics on stderr. The GUI remains the place to inspect sources, repair bindings, compare impact and approve a version. An agent can link to that view without gaining publication rights.

## Storage choices

SQLite exposes declared columns and keys via [table_xinfo](https://www.sqlite.org/pragma.html#pragma_table_xinfo) and [foreign_key_list](https://www.sqlite.org/pragma.html#pragma_foreign_key_list). Both the active pointer and the optional review material reference `snapshots.snapshot_id`. The line-to-order and event-to-line links are inside the payload. To infer candidate bindings from another database, inspect the **source** schema and data quality. PostgreSQL also exposes [referential constraints](https://www.postgresql.org/docs/current/infoschema-referential-constraints.html). Neither schema can establish that the return clock starts at delivery.

Keep snapshot storage, source inspection, graph traversal and document search separate. Introduce a graph reader for relationship queries and an optional search reader for candidate SOP passages only when needed. A retrieved passage needs a source revision and an approved rule before it can affect a decision. Add indexes or normalized fact tables when reproducible measurements show repeated deserialization or scans dominate. Track cold CLI time, warm p95, memory and evidence parity on fixed 1x and 100x datasets before considering a new database or native code.

## Implementation sequence for the core

**P2 establishes the execution boundary.** `ExecutionRequest` carries scope, subjects, UTC time and an optional snapshot and evaluator pair. The executor rejects a mismatched scope or unsupported evaluator before opening the source. The Retail Returns adapter resolves one snapshot and binds the decision function. Each result must match its subject, timestamp and version context. Keep the application release, policy, mapping and evaluator versions independent.

Retail Returns takes an `OrderLine` and a UTC request time. Release Readiness takes a `GitCommit` and the time of the query. Both use a named workspace or a local directory. Only explicit package commands can change the local installation. The existing web service retains its first-use initialization.

| Situation | Contract for the agent | Operator action |
| --- | --- | --- |
| No binding for delivery time | Configuration error identifying the missing field | Connect the source column and validate the mapping |
| Valid mapping, shipment only | Successful `unknown` with missing delivery evidence | Obtain the delivery record |
| Valid evidence, return window expired | Successful negative decision with policy, timestamps and evidence IDs | Inspect the deadline or preview a policy change |
| Missing snapshot or unsupported evaluator | Explicit version error | Restore the required inputs or start a separate current lookup |

**P2 optimizes a batch.** Each invocation reads, validates and indexes its inputs once. The delivery index belongs to that operation. A modified draft gets a fresh index. The snapshot hash still covers the original business inputs and mapping.

**P3 isolates data access.** The [workspace store](../backend/p2o/workspace.py) resolves an active revision or historical snapshot within a single file. The [retail adapter](../backend/retail_returns/package.py) validates the manifest, bindings and optional tests. A replacement commits the snapshot, package metadata and active pointer together. A test-only change retains the input identity. [CLI instructions](cli.md#install-a-workspace) cover installation and rollback.

The [SQLite lookup index](../backend/retail_returns/lookup.py) stores offsets into the canonical JSON on new imports of at least 65,536 characters. Reads still verify the full payload hash. Batches of up to 128 lines can decode just the order, line, delivery and policy inputs. Older snapshots, missing offsets, checksum failures and larger batches use full decoding. Existing databases gain the index on explicit reimport. This trades storage and import time for faster decisions, while preserving evidence IDs and version pins. [Regression tests](../backend/tests/test_retail_snapshot_lookup.py) compare both paths.

**P4 shares the decision logic.** Both domains supply ordered requirements to [one decision function](../backend/p2o/rules.py). Any known failure determines the negative outcome. Otherwise missing facts yield `unknown`. A complete set of satisfied requirements yields the positive outcome. Within each group the first requirement decides the primary reason. The [shared lifecycle](../backend/p2o/packages.py) validates, activates, pins and rolls back packages. Only built-in adapters can be selected by a manifest.

| Domain adapter | Facts and policy supplied by the adapter | Shared decision |
| --- | --- | --- |
| [Retail Returns](../backend/retail_returns/service.py) | Purchase policy, final-sale flag, delivery, inclusive deadline | A final-sale exclusion blocks even when delivery is missing. Without another blocker, missing delivery yields `unknown`. |
| [Release Readiness](../backend/release_readiness/service.py) | Repository, main SHA, protected checks, CI run and jobs, version files, tags and releases | A failed job blocks even when another job is missing. Without a blocker the missing job yields `unknown`. |

The [collector](../backend/release_readiness/github.py) runs explicitly. The decision reads a fixed capture. Tag ordering uses the same [pure functions](../backend/release_readiness/versions.py) as the publication script. Business packages provide data and configuration. Adapters supply specialized calculations such as the purchase deadline. Neither package can run scripts from an input directory.

**P4.5 lets agents change package requirements.** The two CLI adapters expose a vocabulary of typed facts with `p2o rules describe`. The [condition interpreter](../backend/p2o/declarative.py) evaluates [package JSON](decision-rules.md), produces an evidence trace and adds requirements to the same ordered decision as the built-in constraints. The installed revision stores the rules. A digest binds them to the mapping so a threshold edit creates a distinct input snapshot. Reopening a revision validates the binding. Without the file, existing mappings, snapshots and responses are unchanged. The original demo uses its own policy source.

**P5 shares approved package decisions.** The [CLI and server](../backend/p2o/runtime.py) resolve the same installed workspace, capability, subject, UTC time and optional pair of version pins. [HTTP](../backend/workspace_runtime_api.py) exposes explicitly shared names only. The [MCP adapter](../backend/workspace_runtime_mcp.py) calls the HTTP service, and its browser link pins the exact inputs. Read-only checks use a distinct approval history in the workspace database. The CLI stages a rule change against an approved base and its existing assertions. Optional local review records a decision without activating it. Applying the proposal rechecks the revision, activation sequence and assertions, then activates and approves the new inputs in a single transaction. See [local setup and boundaries](shared-workspaces.md).

**P5.1 and P5.2 let an agent write a new ontology.** The model proposes typed definitions, objects and explicit links. The [portable contract](../backend/p2o/ontology/model.py) validates the resulting population. The [SQLite store](../backend/p2o/ontology/store.py) reuses workspace isolation, snapshot identity and activation history. The [CLI](ontology-cli.md) handles files and stdin. These local edits do not grant publishing rights, create an evaluator or expose a workspace to HTTP or MCP.

**P5.3 binds local records to the same rule interpreter.** A [named decision](ontology-cli.md#run-a-decision) defines one subject type, field bindings and a `p2o.rules.v1` policy. [Bindings](../backend/p2o/ontology/declarations.py) are checked against the schema whenever definitions change. [Evaluation](../backend/p2o/ontology/evaluation.py) loads one verified snapshot for a batch and resolves the fields used by `RuleSet.evaluate`. The existing `decide` function combines the requirements. The result includes traversed IDs, citations and missing steps. This is a local read. Web and MCP sharing still requires a separate publication workflow.

**P5.4 lets an agent discover a workspace.** [Exploration](../backend/p2o/ontology/explore.py) reads a verified SQLite population and uses the same directed adjacency index as evaluation. It can find a shortest path without a binding. Rule inspection reports potential dependencies, including conditions that may be skipped at runtime. Only the existing evaluator can determine a decision from its declared bindings. [Follow-up commands](ontology-cli.md#explore-an-unfamiliar-workspace) carry the snapshot ID, so an intervening edit cannot silently change the evidence.

**P5.5 compares every decision in a local ontology.** [Impact analysis](../backend/p2o/ontology/impact.py) uses the same snapshot validation and candidate construction as `ontology apply`. A read transaction resolves both inputs, then the existing evaluator checks subjects in batches using one graph index per snapshot. Pairing uses decision name, subject type and stable ID across both sides, so edits that remove a subject or introduce a new path remain visible. This is an exhaustive comparison of declared decisions. [Reports](ontology-cli.md#analyze-decision-impact) distinguish observed evidence changes from definition edits. Nothing is activated.

**P5.6 recovers missing evidence for review.** The [source index](../backend/p2o/ontology/source_index.py) reads only the selected local files. [Repair](../backend/p2o/ontology/repair.py) matches observed gaps to typed records, explicit wiki references and named scalar fields. It previews the complete candidate with the P5.5 evaluator. The [review flow](evidence-repair.md) repeats source discovery and comparison before activation. It stores ordinary versioned changes through the existing SQLite writer.

**P5.7 supports individual review.** [Selection](../backend/p2o/ontology/repair_selection.py) groups repeated references to the same claim and rebuilds each candidate from the active records and accepted edits. The evaluator checks the entire workspace again. The CLI verifies the selection after human confirmation. Under the SQLite writer lock, the store checks the activation and approval history before saving the candidate and [review receipt](../backend/p2o/ontology/repair_log.py) together. A rejection alone records a decision without activating a snapshot. Rollback preserves the receipt.

**P5.8 explains evidence gaps.** [Diagnosis](../backend/p2o/ontology/diagnosis.py) verifies a saved selection, reconstructs the accepted edits in memory and compares each pending addition to that same baseline. [Field probes](../backend/p2o/ontology/diagnostic_checks.py) reuse the decision policy and report counterexamples. Source checks establish what appeared in the selected files. Rule intent and proposed bindings remain subject to review.

**P5.9 compares rule alternatives.** [Candidate generation](../backend/p2o/ontology/rule_options.py) uses observed ambiguities and corroborated binding alternatives. Each trial changes one decision on the same in-memory evidence snapshot. The shared evaluator checks all decision and subject pairs. A [human choice](../backend/p2o/ontology/rule_review.py) stores a receipt in the local workspace after rechecking the comparison. This leaves the evidence queue and active revision untouched.

**P5.10 tests ambiguous choices.** The [case generator](../backend/p2o/ontology/rule_cases.py) perturbs a temporary population, validates it against the same schema and runs the full decision policy for each option. Synthetic results stay separate from workspace impact, sources and approval records. [Acceptance scoring](../backend/p2o/ontology/rule_tests.py) rechecks a pinned comparison and accepts independent answers only.

**P5.11 versions reviewed decisions.** [Publication](../backend/p2o/ontology/rule_publish.py) atomically activates one decision, appends its local review and saves the expected verdicts with the precise test inputs. Each suite references an immutable base revision and stores the simulated differences separately from live records. [Regression checks](../backend/p2o/ontology/rule_history.py) reconstruct that population per question and evaluate the proposed bindings and policy. An incompatible case, missing decision or changed verdict blocks activation. The workspace retains previous suites across edits. Application releases and package approvals have separate lifecycles.

## Delivery order

| Priority | Change | Acceptance |
| --- | --- | --- |
| P0 | Workspace context | Opening rules, refreshing and returning keep the selected record and pin. Unsupported tools cannot expose another domain. |
| P1 | Retail input independence | Three CSVs and a policy file suffice. Questions and expected answers do not change business identity. Existing pins remain readable. |
| P2 | Local execution and minimal CLI | One offline command produces an evidence-backed decision. Verify positive, negative, unknown and invalid inputs without model credentials. |
| P3 | Packages and workspaces | Install, test, bind and replace a local package without editing platform code or changing another workspace. |
| P4 | Project release readiness | Exercise the same contract with a second decision using a repository, revision, required checks and evidence of completion. |
| P4.5 | Declarative package rules | Adjust conditions for both cases using JSON. Keep built-in checks, acceptance fixtures, evidence and historical pins intact. |
| P5 | Shared package runtime | Verify approved rules and evidence across CLI, Web and MCP. |
| P5.1 | Local schema and typed objects | Create a workspace and write validated attributes from JSON without a Python adapter. |
| P5.2 | Evidence-backed relationships | Preview a batch, check typed endpoints and citations, query in both directions and restore a previous revision. |
| P5.3 | User-defined decisions | Bind typed records and explicit link paths to shared rules, inspect evidence gaps, preview changes and recheck a pinned snapshot. |
| P5.4 | Read-only CLI exploration | Discover types, search records, inspect neighbors and rule dependencies, find cited paths and run a pinned check starting with the workspace name. |
| P5.5 | Decision impact and evidence gaps | Preview a batch across all subjects, identify new gaps and verify the results against retained snapshots. |
| P5.6 | Evidence repair | Recheck original sources, preview supported changes, surface new ambiguity and require human confirmation of the same proposal. |
| P5.7 | Item review and approval history | Select repairs, preview their combined impact, confirm only the reviewed selection and recheck deferred claims later. |
| P5.8 | Gap diagnosis | Separate missing source evidence, missing links, possible binding errors and rule assumptions. Isolate pending changes and show incomplete or conflicting evidence. |
| P5.9 | Rule comparison | [Compare proposals](rule-options.md) across all verdicts, flag hidden counterexamples and record a human preference separately from activation. |
| P5.10 | Counterexamples and rule acceptance | [Test ties](rule-options.md#test-a-tie) with valid synthetic cases, report inconclusive results and check independently answered questions. |
| P5.11 | Local rule versions | [Publish a reviewed decision](rule-options.md#publish-a-local-rule-version) with its test cases and block later regressions even when current verdicts agree. |
| P5.12 | Requirement changes | [Compare both rules against both answer sets](rule-options.md#review-a-business-requirement-change). Append reviewed amendments keyed by suite version and question ID in the same transaction as the decision. Replay only amendments effective at the requested version. |
| P5.13 | Source monitoring | [Scan approved citations](rule-options.md#monitor-source-changes), identify dependencies and draft adjustments. Keep active evidence, simulated links and policy revisions separate. Reuse the existing publication transaction for human review. |
| P5.14 | Requirement discovery | [Draft requirements](rule-options.md#discover-requirements-in-documents) from visible lines or agent-selected citations. Store reviewed revisions in the workspace's SQLite `ontology_requirements` table on first confirmation. Audit the latest registration, its context and optional rule binding without changing the active snapshot or grading a case. |
| P5.15 | Requirement triage | [Group and prioritize discovered clauses](requirement-triage.md). Rebuild proposals against the pinned corpus and workspace. Persist the queue fingerprint and optional agent interpretations separately from design registrations, rule versions and evidence. |
| P6 | Agent-assisted design | Give an agent source material. Validate the proposed changes and their impact, approve in the workspace, then verify the published version through all clients. |
