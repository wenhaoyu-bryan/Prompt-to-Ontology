# Retail Returns MCP

Connect a local coding agent to the bundled Retail Returns demo. The agent can check a specific order line at a given time, then open the same decision in the web app. The app and MCP tool call the same backend rule using the saved demo records. The rule runs without a model or an API key.

## Start the local demo

Use the optional MCP profile when you start Compose from the repository directory.

```bash
docker compose --profile mcp up --build
```

- Sign in to the web app with `demo` / `demo`. [Open Retail Returns](http://localhost:5173/returns)
- The Streamable HTTP endpoint is `http://127.0.0.1:8767/mcp`.

Compose publishes MCP on the local loopback interface. If port `8767` is in use, set `RETAIL_RETURNS_MCP_PORT` in `.env` and use that port in the client URL. The MCP endpoint is intended for the bundled demo on the same machine as Docker and your client.

## Connect a client

**Codex CLI**

```bash
codex mcp add retail-returns --url http://127.0.0.1:8767/mcp
```

**Codex desktop app**

Codex CLI and the desktop app share MCP settings on the same host. To configure from the app, open **Settings → MCP servers → Add server**, name it `retail-returns`, choose **Streamable HTTP**, and enter `http://127.0.0.1:8767/mcp`. Save and restart the MCP connections. In a local Codex chat, `/mcp` shows connected servers. [Codex MCP documentation](https://learn.chatgpt.com/docs/extend/mcp?surface=cli)

**Claude Code**

Run from the project directory, then open `/mcp` in Claude Code to check the connection. [Claude Code MCP documentation](https://code.claude.com/docs/en/mcp)

```bash
claude mcp add --transport http --scope local retail-returns http://127.0.0.1:8767/mcp
```

## Compare two decisions

Try the following prompt in the connected client.

> Call `check_return_eligibility` for `LINE-A` and `LINE-B` at `2026-12-06T12:00:00Z`. Explain why the same lamp delivered at the same time can be returned on order `ORD-A` but is outside the return window on `ORD-B`. For each line, give the decision, policy ID, deadline, source record IDs, and web evidence link. Check `LINE-C` at the same time and state which evidence is missing. Use the tool results to draft regression-test assertions for a customer-support page.

| Order line | Expected decision | Applied policy | Deadline (UTC) | Delivery record |
| --- | --- | --- | --- | --- |
| `LINE-A` | `eligible` | `RET-01` (30 days) | `2026-12-16T12:00:00Z` | `EV-A-DEL` |
| `LINE-B` | `ineligible` | `RET-02` (14 days) | `2026-11-30T12:00:00Z` | `EV-B-DEL` |
| `LINE-C` | `unknown` | `RET-02` (14 days) | — | Missing |

Open the returned `web_url` to see the policy and source records the rule used. If the app asks you to sign in, it opens the same decision afterward. Set `RETAIL_RETURNS_WEB_URL` in `.env` if the web app uses a different origin. [Check `LINE-A` against current data](http://127.0.0.1:5173/returns?order_line_id=LINE-A&requested_at=2026-12-06T12%3A00%3A00Z)

## Tool contract

`check_return_eligibility(order_line_id, requested_at)` takes an order **line** ID and a UTC timestamp such as `2026-12-06T12:00:00Z`. It returns the status and reason, policy and deadline, source record IDs, missing evidence, and a versioned `web_url`. Supply the returned `snapshot_id` and `evaluation_version` together to recalculate a historical decision via MCP. A known line can return `unknown` when evidence is missing. An unrecognized line ID is a request error.

The rule selects the policy in effect when the order was placed and counts the return window from the recorded delivery time. The deadline is inclusive. The [bundled dataset](../sample-data/retail-returns/) contains the input records. `gold.json` is used only by the dataset verifier. The MCP tool delegates to `GET /api/retail-returns/eligibility`, the same endpoint the web app uses for an individual check.

## Check delivery-start requirement coverage

The **Requirement coverage** panel and the read-only `get_return_requirement_coverage()` MCP tool use the same report. It checks the order-line-to-delivery relationship and the delivery timestamp binding, then runs the `RET-Q03` acceptance case for `LINE-C` when both bindings are valid. The tool accepts the same optional snapshot and evaluation versions as the eligibility tool.

| Condition | Coverage report and eligibility |
| --- | --- |
| The delivery timestamp binding is missing | Coverage is `not_covered`, the acceptance case is `blocked`, and eligibility reports `requirement_not_covered` with `delivery_time_unbound` (HTTP 424). |
| Both bindings are present and `LINE-C` lacks a delivery record | Coverage is `covered`. Acceptance passes because eligibility returns `unknown` and `missing_delivery`. |

To exercise the two states, copy the [bundled dataset](../sample-data/retail-returns/) to a temporary directory in a disposable backend. Remove `delivery_time` from its `bindings.json`, leaving the relationship entry in place, and import the copy. Inspect the report and try `LINE-C`. Restore the entry and re-import before checking again. The import stores the bindings in the SQLite snapshot, so older evidence keeps the bindings it was evaluated with. Datasets without a manifest retain the original CSV adapter defaults.

## Build and publish a Retail Returns version

Set `ONTOLOGY_BUILD_REVIEW_TOKEN` in the backend environment for a trusted local deployment and recreate the backend. Keep the token with the human reviewer. Codex uses the same local MCP connection for the four build tools and never needs the reviewer token.

1. Open **Retail returns → Build with your data** and upload one SQL/DDL file, one Markdown policy or SOP, and CSVs for orders, order lines, and fulfillment events. Include declared primary/foreign keys in DDL. CSV columns can differ from the runtime names.
2. Give Codex the generated prompt or the uploaded source IDs and your goal. It calls `create_ontology_draft`, then `get_build_status` to inspect bounded source samples.
3. Codex calls `preview_ontology_change` with the draft revision and its proposal. The server validates table and field bindings, exact SOP excerpts, policy values, and acceptance cases by running the existing decision logic. Include two distinct lines with expected decisions at the same request time and a line that should return `unknown` with reason `missing_delivery`.
   To resume later, reopen **Recent drafts** from the build page. **Continue in Codex** copies the draft ID, revision, attached sources, and blocking issues so the agent can resume the same draft.
4. Once the preview has no blockers, ask Codex to call `request_review` with its revision and preview hash. Open the returned review link to inspect the definitions, mappings, cited policy text, acceptance results and impact against the active snapshot.
5. The reviewer enters the token and explicitly publishes. The same SQLite transaction saves the reviewed snapshot and switches the active pointer. If another version became active after the preview, create a new preview and review it. After publication, query through the page or `check_return_eligibility`. Use the returned versions to revisit an older decision.
   **Verify this release** opens a passing acceptance case pinned to the published snapshot and evaluator version. For the sample data, it opens `LINE-B` when present and provides a second link to check why `LINE-C` is undetermined.

This workflow handles the existing Retail Returns policy model. The first implementation accepts uploaded files, including CSV columns such as `event_ts` bound to delivery time. It evaluates the declared field mappings with the existing return policy evaluator. It does not create a live database connection or activate a different ontology domain. The reviewer token guards publication in the local demo. For a shared deployment, put the app behind real user and project authorization before enabling builds.

## Recalculate from historical inputs

The backend keeps immutable data snapshots and a current-snapshot pointer in SQLite under `.runtime/retail-returns/` in the `backend_runtime` volume. On first use it migrates an existing `dataset.json`, or loads the bundled sample if none exists. The original file is retained. Keep the volume when replacing containers to keep access to historical links.

An evidence link recorded before snapshot support runs against current data. New links pin the snapshot and evaluation version. Evidence shows the policy ID, source mapping and evaluation version used. Recalculation requires a readable snapshot and its supported evaluation code version. When a snapshot or evaluation version is unavailable, the page displays the reason and offers a separate current lookup.

Use **Rules and acceptance cases** to see how the bundled requirements and source fields link to `RET-Q01` through `RET-Q04`. In **Draft policy impact**, change `RET-02` from 14 to 21 days and preview. `LINE-B` becomes eligible in the preview, while `LINE-C` still has no delivery record. The comparison uses the selected snapshot and evaluates the draft in memory.

To activate a revised dataset in an isolated backend, place its CSV and JSON inputs in a directory the backend can read and run `python -m retail_returns <source_dir>` from `backend/`. In Compose, run the command in the backend container, using its path to the revised sample. For example, this command imports the bundled sample into a disposable Compose environment.

```bash
docker compose exec -T backend python -m retail_returns /sample-data/retail-returns
```
