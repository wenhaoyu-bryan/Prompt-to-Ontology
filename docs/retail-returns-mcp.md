# Retail Returns MCP

Connect a local coding agent to the bundled Retail Returns demo. The agent can check a specific order line at a given time, then open the same decision in the web app. The app and MCP tool call the same backend rule using the saved demo records. The rule runs without a model or an API key.

To check local files without starting the server, use the [p2o CLI](cli.md). The MCP tool queries the snapshot available on its configured API server. To inspect a named package or release check, use the [opt-in workspace tools](shared-workspaces.md).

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

## Use your own orders

Make a directory with [orders.csv](../sample-data/retail-returns/orders.csv), [order_lines.csv](../sample-data/retail-returns/order_lines.csv), [fulfillment_events.csv](../sample-data/retail-returns/fulfillment_events.csv) and [policies.json](../sample-data/retail-returns/policies.json). Keep the field names and UTC timestamps. Use your own IDs. An event file containing only the header is valid. A missing delivery can produce an `unknown` decision. A missing required column or broken reference prevents activation.

From `backend/` in an isolated installation with its Python dependencies, run `python -m retail_returns /path/to/orders`. This **activates** the imported snapshot locally. It keeps prior snapshots. The import command works without a running web server, Neo4j or model credentials. The full web app still uses the graph service. To check a line without activating an import, install the [local CLI](cli.md) and use the same directory with your line ID and request time.

```sh
p2o check return-eligibility --data /path/to/orders \
  --line LINE-B --at 2026-12-06T12:00:00Z --json
```

Open [Retail Returns](http://localhost:5173/returns) and enter a line ID and UTC request time. From the workspace, select a line, order, event or policy and open **View rules**. Enter the request time when no example is provided. In MCP, call `check_return_eligibility` with the same inputs. Activating a snapshot does not publish a schema design draft.

### Optional review material

[View the workspace without sample questions](../media/retail-returns-without-examples.png). The selected shipment on `LINE-C` has no delivery record, so the result is `unknown` even though the policy is available.

- The sample comparison reads the two single-line requests `RET-Q01` and `RET-Q02` from `questions.json`. They must share a timestamp and reference different valid lines. With no usable pair, `GET /api/retail-returns/comparison` returns an empty `cases` list and a null `requested_at`. An explicit selection can supply `node_type`, `node` and `requested_at`.
- A matching `rules.json` links the questions to requirements for coverage and draft previews. Without it, coverage is empty and draft simulation is disabled. `policies.json` still governs eligibility. `gold.json` is never imported.
- The optional review files are stored separately in SQLite. Reimporting identical business data replaces or clears the review material for that snapshot. A decision pin fixes the business inputs and evaluator version. It does not freeze the review questions.

## Recalculate from historical inputs

The backend keeps immutable data snapshots and a current-snapshot pointer in SQLite under `.runtime/retail-returns/` in the `backend_runtime` volume. On first use it migrates an existing `dataset.json`, or loads the bundled sample if none exists. The original file is retained. Keep the volume when replacing containers to keep access to historical links.

Older snapshots that included comparison requests keep their original IDs. The first reimport under the new format creates a business-only snapshot, even if the four files are unchanged. Later question edits leave that new ID unchanged. Back up the database before upgrading. Older builds require embedded comparison requests and cannot read newly imported snapshots.

An evidence link recorded before snapshot support runs against current data. New links pin the snapshot and evaluation version. Evidence shows the policy ID, source mapping and evaluation version used. Recalculation requires a readable snapshot and its supported evaluation code version. When a snapshot or evaluation version is unavailable, the page displays the reason and offers a separate current lookup.

Use **Rules and acceptance cases** to see how the bundled requirements and source fields link to `RET-Q01` through `RET-Q04`. In **Draft policy impact**, change `RET-02` from 14 to 21 days and preview. `LINE-B` becomes eligible in the preview, while `LINE-C` still has no delivery record. The comparison uses the selected snapshot and evaluates the draft in memory.

To activate a revised dataset in an isolated backend, place its CSV and JSON inputs in a directory the backend can read and run `python -m retail_returns <source_dir>` from `backend/`. In Compose, run the command in the backend container, using its path to the revised sample. For example, this command imports the bundled sample into a disposable Compose environment.

```bash
docker compose exec -T backend python -m retail_returns /sample-data/retail-returns
```
