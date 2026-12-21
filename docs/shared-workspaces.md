# Check the same package in the CLI, browser and MCP

Use an installed package to reproduce one decision in three clients. The CLI owns the SQLite workspace. A local operator selects an exact revision for sharing. The browser and MCP read that approved version, even if the operator replaces the local inputs. A link fixes the workspace, subject, UTC request time, snapshot and evaluator.

| Intent | Operation | Visible to checks over HTTP and MCP |
| --- | --- | --- |
| Work locally | `package install`, `replace` or `rollback` | No change |
| Check the candidate | `check … --workspace NAME` | No change |
| Share a full revision | `package approve --workspace NAME --revision SHA` | Retests the installed revision and records approval if its ID still matches |
| Read the shared decision | `check … --workspace NAME --approved` | Same decision as the browser and `check_workspace` |
| Change only additional rules | `package propose`, browser review, then `package apply` | Only the final CLI step activates and shares the reviewed proposal |

A revision covers the package metadata and acceptance material as well as the input snapshot. Decision links pin business inputs and evaluator, so editing only the tests does not change a decision link. This supports recalculation with an available evaluator. No arbitrary historical executable is stored.

## Try two packages

Use a local checkout with Python 3.11+, Node.js 20 and npm. The following commands use three terminals in the repository root. Pick free ports or stop an existing demo first. No model key or GitHub token is needed.

In terminal 1, create a fresh home outside the checkout and install two sample packages. Keep the printed path for later CLI commands.

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r backend/requirements.txt .
export P2O_HOME="$(mktemp -d)"
echo "$P2O_HOME"
p2o package install sample-data/retail-returns --workspace shop
p2o package install sample-data/release-readiness --workspace project
p2o package test --workspace shop
p2o package test --workspace project
```

Review the sample inputs and test results. Use the full `revision` for each workspace from the preceding output. For an existing installation, use `p2o package show --workspace NAME` and skip installation. There is no automatic approval on upgrade.

```sh
p2o package approve --workspace shop --revision SHOP_REVISION
p2o package approve --workspace project --revision PROJECT_REVISION
p2o check return-eligibility --workspace shop --approved --line LINE-B --line LINE-C \
  --at 2026-12-06T12:00:00Z --json
export P2O_SHARED_WORKSPACES=shop,project
# Optional on a trusted local test machine, for the rule proposal walkthrough.
# export P2O_WORKSPACE_REVIEWS=1
cd backend
python -m uvicorn main:app --host 127.0.0.1 --port 8765 --lifespan off
```

This focused preview skips Neo4j startup. It can still read graph views backed by the CLI's SQLite workspaces. Use the regular Compose setup for the full graph application. Compose does not mount your CLI home.

In terminal 2, start the local browser app. Its development server proxies API requests to the loopback backend.

```sh
cd frontend
npm ci
VITE_API_TARGET=http://127.0.0.1:8765 npm run dev -- --host 127.0.0.1 --port 5173 --strictPort
```

Open the [ontology workspace](http://127.0.0.1:5173/workspace) with `demo` / `demo`. Choose **shop → Overview → New query** or go directly to [Package checks](http://127.0.0.1:5173/workspace/check?workspace=shop). Enter `LINE-B` and `2026-12-06T12:00:00Z`, and choose **Check approved version**. Copy the evidence link to keep this result's inputs.

In terminal 3, enable the extra read-only tools for this process.

```sh
. .venv/bin/activate
cd backend
P2O_WORKSPACE_TOOLS=1 python -m uvicorn retail_returns.mcp_server:create_app \
  --factory --host 127.0.0.1 --port 8767
```

Connect a local MCP client to `http://127.0.0.1:8767/mcp` using [these instructions](retail-returns-mcp.md#connect-a-client). The default tool `check_return_eligibility` still reads the separate retail demo. Ask your agent to use the named workspace explicitly.

> Call list_workspaces. In shop, use check_workspace with capability return-eligibility and requested_at 2026-12-06T12:00:00Z for LINE-B and LINE-C separately. Show the reason, supporting or missing delivery evidence and web_url for each. In project, check release-readiness for a0f4aa7d964f4c8195c251311f4697fe2756782e at 2026-12-14T06:00:00Z. Which captured fact prevents publication?

| Subject | Expected result with the original sample files |
| --- | --- |
| LINE-B | `ineligible` under RET-02. Delivery EV-B-DEL starts the 14-day clock. |
| LINE-C | `unknown` with missing `delivery_event`. |
| Captured commit | `blocked` because version 0.4.1 was already released. The check uses saved GitHub evidence. |

## Hand a decision to a reviewer

In a shell with the same `P2O_HOME`, open one installed record after starting the web app.

```sh
p2o check return-eligibility --workspace shop --line LINE-B \
  --at 2026-12-06T12:00:00Z --open
```

`--open` selects approved inputs and checks the browser origin's API against the CLI result before opening a pinned URL. It accepts one subject and a local HTTP origin. Set `P2O_WEB_URL` if your web server uses a different port from `http://127.0.0.1:5173`. Without this flag the CLI check stays offline.

Read the outcome, source records and any missing evidence first. **Copy CLI command** reproduces the same inputs in a POSIX shell with access to that workspace. **Compare with approved** queries the same subject at the same requested time against the latest approved revision. It keeps the original link pinned. Recently viewed decisions are kept in memory in this tab.

## Review a rule proposal

To inspect proposals, compare local revisions and record a review, set `P2O_WORKSPACE_REVIEWS=1` in terminal 1 before starting the backend. Use this only on a trusted local machine. This enables a separate review area that includes proposal details, reasons and local revision history. The default setup keeps these routes closed. A reason is required. There is no identity verification or separation of duties. A process with local CLI access can administer the database. Keep untrusted clients on read-only MCP.

From the repository root, use the original `shop` sample with its acceptance assertions, before the data-only replacement below. The local and approved base must match. The proposal reads only `decision-rules.json`. It supplies the complete additional rule set and uses the installed inputs, questions and expected answers.

```sh
proposal="$(mktemp -d)"
cp sample-data/rule-examples/retail-returns.json "$proposal/decision-rules.json"
p2o package propose "$proposal" --workspace shop --json
```

Open the returned `web_path` on the local web server, or open [shop → Changes](http://127.0.0.1:5173/workspace/overview?workspace=shop&view=changes). This is an additional limit, so it cannot extend the base policy. The 14-day rule changes LINE-A and fails the original test. Review the changed cases and use a record link to inspect its baseline. The report covers the acceptance cases only. Failed or missing assertions prevent approval.

```sh
sed 's/"value": 14/"value": 21/' sample-data/rule-examples/retail-returns.json > "$proposal/decision-rules.json"
p2o package propose "$proposal" --workspace shop --json
```

Review the second proposal. An approval records a decision and leaves the active revision unchanged. To activate, copy the exact command from the approved proposal, shown here with a placeholder.

```sh
p2o package apply --workspace shop --review REVIEW_ID
```

Application verifies the reviewed revision, reruns the tests and activates and shares the approved inputs atomically. The review stores the proposed rules and ignores later edits to the source file. A replacement, application or rollback invalidates pending and approved proposals, even if a previous revision becomes active again. A local operator still has independent access to `package replace` and `package rollback`. The web interface and MCP cannot activate packages.

In **Revisions**, compare policy fields and extra rules with a previous revision. Expand the rollback command to inspect it before running it in the CLI. A rollback restores the entire revision. Activation history starts when this version of the CLI first records a transition. Older snapshots keep their original content.

## Verify replacement and history

In another terminal at the repository root, activate the same virtual environment and export `P2O_HOME` with the absolute path printed in terminal 1. This experiment creates a new data-only package in a temporary directory. It preserves the original questions and expected answers in the original package. The new package reports `validation_only`, so check the two outcomes explicitly.

```sh
. .venv/bin/activate
next="$(mktemp -d)"
cp sample-data/retail-returns/*.csv sample-data/retail-returns/p2o.json "$next/"
sed 's/"return_window_days": 14/"return_window_days": 21/' \
  sample-data/retail-returns/policies.json > "$next/policies.json"
p2o package test "$next" --json
p2o package replace "$next" --workspace shop --json
p2o check return-eligibility --workspace shop --line LINE-B --line LINE-C \
  --at 2026-12-06T12:00:00Z --json
p2o package show --workspace shop
```

The local decision now uses 21 days. The browser still uses 14. Check the evidence and use the new `revision` from `show` in place of `NEW_REVISION`. Approving a full package is an explicit operator decision, including for data-only packages without test assertions. A rule proposal always needs passing assertions. This example changes policy data and replaces the entire package, including any previous additional rules.

```sh
p2o package approve --workspace shop --revision NEW_REVISION
p2o check return-eligibility --workspace shop --approved --line LINE-B --line LINE-C \
  --at 2026-12-06T12:00:00Z --json
```

Reopen the copied link. It still shows the earlier 14-day decision. **Compare with approved** shows both results. **Check approved version** switches to the approved inputs. LINE-B now qualifies, LINE-C still lacks delivery evidence, and both interfaces report the same evidence IDs as the CLI. A [configured rule](decision-rules.md) adds its evaluation trace to the result.

## Browse graph views

Open [the model](http://127.0.0.1:5173/graph?workspace=shop&view=model) to inspect field mappings and relationship definitions. In [object relationships](http://127.0.0.1:5173/graph?workspace=shop&view=objects&node=LINE-B&node_type=OrderLine), expand a neighbor or select an edge to see its evidence. The global graph shows the full set of instances.

For a [decision trace](graph/graph-views.md), open the trace from a package check, or choose an object and UTC time in the graph. The checklist shows executed checks. The path highlights the evidence for a selected check. Compare approved snapshots at the same time for the same subject. A comparison does not select a new approval. Use the rule proposal workflow above to try an unpublished draft. Copy the graph link to keep the pinned inputs, view and comparison.

To inspect an ontology authored through the CLI, [apply the project records](ontology-cli.md#try-the-complete-workflow). Start the backend with that same absolute `P2O_HOME`. Set the following variables from the repository root before changing into `backend`.

```sh
export P2O_GRAPH_ONTOLOGIES=pilot
# Optional. Permit excerpts from the local documents used by this workspace.
export P2O_GRAPH_SOURCE_ROOTS="$(jq -cn --arg dir "$PWD/sample-data/project-records" '{pilot:$dir}')"
```

In [pilot → Overview](http://127.0.0.1:5173/workspace/overview?workspace=pilot), open a rule to see which records supplied its inputs. **Inspect evidence** opens the original source location, the snapshot fields and a link back to the pinned graph. Only matching, verified lines appear as excerpts. **Copy for agent** copies the selected record and its context to the clipboard. Review that data before sharing it.

[Changes](http://127.0.0.1:5173/workspace/overview?workspace=pilot&view=changes) compares two retained snapshots, evaluating both at the same instant. The left selector is the baseline. The right is the target. Swap the snapshots to reverse the comparison, or copy the CLI command to reproduce it. This view never activates a revision. The selector includes up to 100 recent activations. The preview lists up to 50 edits per group and 20 fields per edit. Decision impact is paginated. For a shared package, **Changes** shows proposals and revision history when local reviews are enabled.

Open [project P1](http://127.0.0.1:5173/graph?workspace=pilot&view=objects&node=P1&node_type=Project) and select its ownership link. Excerpts require a matching source digest. An ontology without a configured evaluator still has model and relationship views. It cannot produce a decision trace.

`GET /api/runtime/graph-ontologies` lists the explicitly enabled CLI ontologies. Use distinct names for package and ontology workspaces. `GET /api/runtime/graph` reads a complete snapshot, including object properties and evidence, for each requested workspace. Package views use approved history. Authored ontologies use applied snapshots and require the separate opt-in above. Only share workspaces you trust local clients to read in full. This local viewer loads the graph in memory.

## Interface and limits

- `GET /api/runtime/workspaces` lists names, capabilities and subject types. `list_workspaces` uses that endpoint. An empty configuration shares nothing. Skip entries with an error. A workspace with no approval reports `approval_required` (409 on a check). A missing or unapproved snapshot never falls back to another revision.
- `GET /api/runtime/check` and `check_workspace` take `workspace`, `capability`, `subject_id` and `requested_at`. Supply one ID and a UTC timestamp such as `2026-12-06T12:00:00Z`. Pass both `snapshot_id` and `evaluation_version` to recalculate historical inputs. An unavailable snapshot (410) or evaluator (409) stops the request. An unknown business outcome succeeds.
- Compare `decisions` in the `p2o.check.v1` response with the CLI. HTTP adds a top-level `web_path`. MCP also adds `web_url`. For custom ports, configure `RETAIL_RETURNS_API_URL` and `RETAIL_RETURNS_WEB_URL` in the MCP process.
- Use trusted, non-sensitive data on a single machine. The demo has no per-user authorization. Keep all services and the web proxy on loopback. Anyone who can reach that local API can read the shared evidence, including approved historical snapshots. Names appear in discovery and subject IDs appear in URLs. Paths, package writes and publication are outside the tools' scope.
- To stop sharing, remove the names from `P2O_SHARED_WORKSPACES` and restart the backend. Remove `P2O_WORKSPACE_TOOLS` and restart MCP to hide the tools. This leaves CLI workspaces intact.
