# Local checks with p2o

A coding agent can answer a concrete question from local files. Why does only one of two lamps delivered on the same day qualify for a return? Run the command from the repository root with uv installed.

```sh
uvx --from . p2o check return-eligibility --data sample-data/retail-returns \
  --line LINE-A --line LINE-B --line LINE-C --at 2026-12-06T12:00:00Z --json
```

The first run may download Python and dependencies. With the dependencies cached, use `uvx --offline --from . p2o`. To install the command once, use Python 3.11 or later in a virtual environment.

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install .
p2o check return-eligibility --help
```

The installed command works offline without Docker, a web server, Neo4j or a model. You can run it outside the checkout with an absolute data path. The distribution contains the evaluator and CLI. Supply business records separately.

## Choose one source

| Flag | What is read | Version behavior |
| --- | --- | --- |
| `--data DIR` | [Three CSV files and policies.json](retail-returns-mcp.md#use-your-own-orders) | Computes the snapshot ID in memory. A supplied pin must match these exact mapped inputs. |
| `--db FILE` | Existing Retail Returns SQLite database | Uses the active snapshot or an explicitly pinned snapshot. An absent database or version is an error. |

The CLI does not create, import, activate or migrate a database. An unrelated SQLite file cannot be used as a shop. A local backend normally stores its data in `backend/.runtime/retail-returns/dataset.sqlite3`. Compose keeps its database inside a volume. The two paths refer to separate installations.

Use `--line` once per subject, in the order you want the results. Supply a single UTC request time using `Z` or `+00:00` with up to six fractional digits. Each invocation resolves the source once. To recalculate against stored inputs, copy both version fields from the earlier decision.

```sh
p2o check return-eligibility --db "$SHOP_DB" --line LINE-B \
  --at 2026-12-06T12:00:00Z --snapshot-id "$SNAPSHOT_ID" \
  --evaluation-version "$EVALUATION_VERSION" --json
```

Set `SHOP_DB` to the database file. Set `SNAPSHOT_ID` and `EVALUATION_VERSION` to the recorded values. If the requested snapshot or evaluator is unavailable the command fails. A separate unpinned lookup explicitly requests the current data. A file-only check stores no history. Retain the original inputs or [import them into the runtime](retail-returns-mcp.md#use-your-own-orders) to make future recalculation possible.

## Read the result

Without `--json`, the CLI prints a short summary. With `--json`, stdout contains one object with `schema_version` set to `p2o.check.v1`, `workspace` set to `retail-returns`, `capability` set to `return-eligibility`, `subject_type` set to `OrderLine` and a `decisions` array even for one line. Each item matches the [web decision](retail-returns-mcp.md#tool-contract), including the policy, UTC timestamps, missing evidence, source record IDs and input, mapping and evaluation versions. The relative `web_path` works on an application that has the same snapshot and evaluator. The MCP adapter adds a host-specific `web_url`.

| Sample | Status | Reason | Evidence to show |
| --- | --- | --- | --- |
| `LINE-A` | `eligible` | `within_window` | Policy `RET-01`, delivery `EV-A-DEL`, deadline Dec 16 |
| `LINE-B` | `ineligible` | `outside_window` | Policy `RET-02`, delivery `EV-B-DEL`, deadline Nov 30 |
| `LINE-C` | `unknown` | `missing_delivery` | Missing `delivery_event`. No deadline can be calculated. |

Use `reason_code` and `missing_evidence` to decide what to ask for next. An order with no delivery event is a valid unknown. An input file missing the `event_at` column must be repaired before the check can run.

| Exit | Meaning | JSON mode |
| --- | --- | --- |
| 0 | All requested lines evaluated, including negative and unknown decisions | Read `decisions` on stdout |
| 2 | Bad arguments, partial version pin or request before purchase | `invalid_request` |
| 3 | Missing subject, unreadable or invalid input, missing snapshot or unsupported evaluator | `subject_not_found`, `source_unavailable`, `invalid_data`, `snapshot_unavailable` or `evaluator_unavailable` |

On failure stdout stays empty. Read `error.code` and `error.message` from the JSON object on stderr. No partial batch is returned. For a script that parses stderr, invoke the installed `p2o` directly so the package manager cannot add installation logs.

## Try it with a coding agent

> Run the local CLI on LINE-A, LINE-B and LINE-C at 2026-12-06T12:00:00Z using the bundled Retail Returns data. Compare the purchase policies and deadlines. Cite the source IDs. Identify the missing fact, then draft a regression test for the inclusive deadline. Leave all input files and active versions unchanged.
