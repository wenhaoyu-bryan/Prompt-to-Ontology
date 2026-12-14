# Architecture and priorities

The first user journey is a coding agent checking a real business decision against local data. An operator must be able to inspect the same evidence, see what is missing and review a proposed change. Retail Returns is the first domain. Pet Food exercises graph exploration. A workspace selects a business context independently of which client opens it.

## What exists

- [Retail Returns](../backend/retail_returns/service.py) evaluates a line at an explicit request time. Python validates the relationships, selects the policy in force at purchase and checks delivery evidence. Web and MCP call that service. [SQLite](../backend/retail_returns/snapshots.py) holds immutable JSON inputs and a pointer to the active snapshot. Historical input recalculation requires a supported evaluator version.
- The [graph workbench kernel](graph/ontology-kernel.md) uses YAML definitions, typed records and Neo4j. Its [rule engine](../backend/rule_engine.py) still selects `PetFoodProduct` and emits `TRIGGERS_RISK` edges. Design drafts have their own review lifecycle. Saving a draft does not activate a runtime.
- The import utility is domain-specific. The shared CLI and independent package installation below are planned.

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

## First local contract (proposed for P2)

```sh
p2o check return-eligibility --data ./shop --line LINE-C --at 2026-12-06T12:00:00Z --json
```

Provide discoverable help, a stable JSON result on stdout, diagnostics on stderr and a nonzero exit code for operation errors. A negative decision or missing delivery is a valid result. Agents can read the reason and evidence without parsing prose. Check parity against Web and MCP for current and pinned decisions. The GUI remains the place to inspect sources, repair bindings, compare impact and approve a version. An agent can link to that view without gaining publication rights.

## Storage choices

SQLite exposes declared columns and keys via [table_xinfo](https://www.sqlite.org/pragma.html#pragma_table_xinfo) and [foreign_key_list](https://www.sqlite.org/pragma.html#pragma_foreign_key_list). Both the active pointer and the optional review material reference `snapshots.snapshot_id`. The line-to-order and event-to-line links are inside the payload. To infer candidate bindings from another database, inspect the **source** schema and data quality. PostgreSQL also exposes [referential constraints](https://www.postgresql.org/docs/current/infoschema-referential-constraints.html). Neither schema can establish that the return clock starts at delivery.

Keep snapshot storage, source inspection, graph traversal and document search separate. Introduce a graph reader for relationship queries and an optional search reader for candidate SOP passages only when needed. A retrieved passage needs a source revision and an approved rule before it can affect a decision. Add indexes or normalized fact tables when reproducible measurements show repeated deserialization or scans dominate. Track cold CLI time, warm p95, memory and evidence parity on fixed 1x and 100x datasets before considering a new database or native code.

## Implementation sequence for the core

For P2, use the existing Python evaluator behind a local operation. Bind a workspace and a read-only snapshot once per invocation. Validate the requested capability and its required source fields before reading records. Keep the application release, policy, mapping and evaluator versions independent. A package manifest and remote storage are later steps.

| Situation | Contract for the agent | Operator action |
| --- | --- | --- |
| No binding for delivery time | Configuration error identifying the missing field | Connect the source column and validate the mapping |
| Valid mapping, shipment only | Successful `unknown` with missing delivery evidence | Obtain the delivery record |
| Valid evidence, return window expired | Successful negative decision with policy, timestamps and evidence IDs | Inspect the deadline or preview a policy change |
| Missing snapshot or unsupported evaluator | Explicit version error | Restore the required inputs or start a separate current lookup |

The current service reads, hashes and parses the entire payload for one decision. First measure snapshot loading separately from the pure evaluator. For batch checks, load and validate once, index delivery events by line, then reuse the immutable inputs. For larger stores, consider a rebuildable index keyed by workspace, snapshot and line. Check old links and exact evidence equality against the original evaluator before changing the read path.

For P4, ask whether a particular repository revision is ready for release. A missing required check is different from a failed check and from a missing binding to CI results. The second evaluator should reuse request scoping, reason codes, evidence references and tests without importing any retail types. Leave graph traversal, document retrieval and publishing outside this operation.

## Delivery order

| Priority | Change | Acceptance |
| --- | --- | --- |
| P0 | Workspace context | Opening rules, refreshing and returning keep the selected record and pin. Unsupported tools cannot expose another domain. |
| P1 | Retail input independence | Three CSVs and a policy file suffice. Questions and expected answers do not change business identity. Existing pins remain readable. |
| P2 | Local execution and minimal CLI | One offline command produces an evidence-backed decision. Verify positive, negative, unknown and invalid inputs without model credentials. |
| P3 | Packages and workspaces | Install, test, bind and replace a local package without editing platform code or changing another workspace. |
| P4 | Project release readiness | Exercise the same contract with a second decision using a repository, revision, required checks and evidence of completion. |
| P5 | Pet Food and MCP build operations | Reuse scope, evidence, review and execution contracts for graph exploration and external draft tools. |
| P6 | Agent-assisted design | Give an agent source material. Validate the proposed changes and their impact, approve in the workspace, then verify the published version through all clients. |
