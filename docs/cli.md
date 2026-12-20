# Local checks with p2o

To model local documents, follow [Create an ontology with a coding agent](ontology-cli.md). Start with [`p2o explore overview`](ontology-cli.md#explore-an-unfamiliar-workspace) to discover an existing ontology, then use [`p2o check ontology`](ontology-cli.md#run-a-decision) to evaluate its policies. The package examples below use the same condition interpreter.

Use [`p2o ontology impact`](ontology-cli.md#analyze-decision-impact) to audit evidence gaps or preview the effects of object, link and policy changes across a local ontology.

Use [`p2o repair diagnose`](evidence-repair.md#diagnose-the-cause) with a local source directory to explain observed gaps. Pass a saved selection to test each pending item against just the accepted changes.

Use [`p2o repair compare`](rule-options.md) on the same selection to preview alternative rules. Review the data impact, disagreements and risks before a human records a preference via `repair choose`. Read rule receipts with `repair history --rules`.

Run [`p2o repair test`](rule-options.md#test-a-tie) with the comparison and its selection to generate a blank question sheet. Supply `--answers` to score each option. A specific `--option` requires a complete answer set and fails on any mismatch.

Use [`repair publish --dry-run`](rule-options.md#publish-a-local-rule-version) to preview a local release of one decision with its answered questions. `ontology releases` lists its history. `ontology regress FILE` tests a proposal against frozen examples. `ontology publish --dry-run` previews a later edit using inherited suites. Only the reviewer confirms publication in a terminal.

Use [`ontology triage`](requirement-triage.md) across documents, optionally with `--analysis FILE`. Submit the saved result with `ontology submit-review FILE` and inspect it with `ontology review-queue --priority P0`. All three commands take `--workspace NAME --source-root DIR`. Only a reviewer confirms the original clause for monitoring.

For new requirements, run [`p2o ontology discover --workspace NAME --source-root DIR --json`](rule-options.md#discover-requirements-in-documents). Save the local report and preview one candidate with `ontology register FILE --candidate ID --source-root DIR --workspace NAME --reason TEXT --dry-run`. Inspect the review history with `ontology registrations --workspace NAME --json`.

Start with [`p2o ontology audit-sources --workspace NAME --source-root DIR --json`](rule-options.md#monitor-source-changes) when source material changes. For continuous checks, add `--watch 30`. The foreground process prints one JSON line per changed report. Check `untracked` for coverage gaps. An owner can register a citation for an existing tested field with `ontology track`.

If a policy changed, use [`ontology evolve FILE`](rule-options.md#review-a-business-requirement-change) to explain the differences. Add `--requirement REQUEST --source-root DIR` to propose new answers from a cited revision. Check `state` even on exit 0. An agent may preview a complete report with `ontology publish FILE --proposal REPORT --requirement REQUEST --source-root DIR --reason TEXT --dry-run` in the same workspace.

Use [`p2o repair propose`](evidence-repair.md) to look up missing links or properties in local sources. [`p2o repair select`](evidence-repair.md#review-individual-items) previews the combined effect of individual choices. Hand the saved selection to a human for confirmation. Use `p2o repair history` to inspect the receipt and `p2o repair resume` to revisit pending items.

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

## Check a GitHub release

The [release package](../sample-data/release-readiness/) checks the standard publication path for this project using recorded inputs. No network or GitHub token is needed for that check.

```sh
p2o check release-readiness --data sample-data/release-readiness \
  --commit a0f4aa7d964f4c8195c251311f4697fe2756782e --at 2026-12-14T06:00:00Z --json
```

Inspect `decisions[0].status` and `reason_code`. The included commit returns `blocked` because `v0.4.1` was already published. A missing required check with no known blocker yields `unknown`. A new version that passes the modeled conditions yields `ready`. The command never publishes. [Collect fresh evidence](../sample-data/release-readiness/#collect-fresh-evidence) separately using GitHub CLI.

All package commands below work for both domains. Use a different workspace for each package type. For GitHub, use `check release-readiness --workspace NAME --commit SHA` and the same optional snapshot and evaluator pair. `--db` is specific to the Retail Returns runtime.

## Configure business rules

Run `p2o rules describe return-eligibility --json` or `p2o rules describe release-readiness --json` to discover typed facts and operators offline. Add `decision-rules.json` in a package directory. Both adapters evaluate these extra requirements together with the built-in checks. [Try both examples and inspect the trace](decision-rules.md).

```sh
p2o rules validate return-eligibility sample-data/rule-examples/retail-returns.json --json
p2o rules preview sample-data/retail-returns --rules sample-data/rule-examples/retail-returns.json --json
```

For a coding agent, inspect `cases[].changes` and compare `before` and `after`. The preview runs the full proposed rule file against the same business records and leaves the current package untouched. Use `package test` to check independent expectations before installing a reviewed change.

## Install a workspace

Install the CLI once as shown above. For a temporary experiment, set `P2O_HOME` to an empty absolute directory first. Each command starts a new process. After installation, the workspace keeps its own copy of the inputs and tests.

```sh
p2o package test sample-data/retail-returns --json
p2o package install sample-data/retail-returns --workspace shop-a
p2o package install sample-data/retail-returns --workspace shop-b
p2o package test --workspace shop-a --json
p2o check return-eligibility --workspace shop-a --line LINE-B --line LINE-C \
  --at 2026-12-06T12:00:00Z --json
```

The sample asserts five decisions across four questions. At the time above, `LINE-B` is outside the 14-day window and `LINE-C` has no delivery record. Use `package test DIR` to validate a candidate before installation. Use `package test --workspace NAME` to check what is actually installed.

### Make a Retail Returns package

Copy the [sample manifest](../sample-data/retail-returns/p2o.json) and supply the [business files](retail-returns-mcp.md#use-your-own-orders) in the same directory. The local CLI reads ordinary data files only. It does not run code from the package.

| File | Purpose |
| --- | --- |
| `p2o.json` | Identifies the package, its own `X.Y.Z` version, capability, CSV mapping and supported evaluator. For this example the package type is `retail-returns`. |
| `orders.csv`, `order_lines.csv`, `fulfillment_events.csv` | Order facts, purchase attributes and delivery evidence. |
| `policies.json` | Policy effective dates, window lengths and final-sale exclusions. The installed evaluator implements the decision logic. |
| `decision-rules.json` | Optional CLI conditions. Their digest contributes to the snapshot ID. |
| `questions.json` | Optional line IDs and UTC times to exercise. |
| `rules.json` | Optional documentation linking rules to source fields and questions. Requires `questions.json`. |
| `gold.json` | Optional expected results for every question and line in order. Only used for testing. The sample fixture spells the missing event `delivered_event`. The runtime returns `delivery_event`. |

Without expected answers, `tests.status` is `validation_only` and `tests.asserted` is zero. Supplied questions still run. A passing set of expected answers returns `passed`. The CLI checks the selected policy, deadline, source IDs, missing evidence and decision for each case. Keep only tests applicable to your records.

### Replace or roll back

Prepare a second directory, here called `./next-shop`. If you change the return window for `RET-02` to 21 days, review the affected expectations for `LINE-B` and both `LINE-D` lines before replacing the package. Rerun the two-line check above in both workspaces. Only shop A should allow the return of `LINE-B`. Both shops should still return `unknown` for `LINE-C`.

```sh
p2o package test ./next-shop --json
p2o package replace ./next-shop --workspace shop-a --json
p2o package show --workspace shop-a --json
```

`install` requires a new name. `replace` requires an existing workspace. Both validate the inputs and run the package tests before activation. Failure leaves the previous revision active. `show` lists retained revisions, newest installation first. To restore an earlier one, set `REVISION` to its full `revision` value from `history` and run `p2o package rollback --workspace shop-a --revision "$REVISION"`. Rollback retests that revision and changes only the active pointer.

- A package `revision` covers the input snapshot, manifest and test material. A test-only change gives a new revision while preserving the business `snapshot_id`. Use the revision for rollback and the snapshot plus evaluator for historical checks.
- Each name has one SQLite file in `$P2O_HOME/workspaces`. The default home is `~/.p2o`. Names start with a lowercase ASCII letter or digit and allow up to 63 lowercase letters, digits, hyphens and underscores. Historical lookups stay within the selected file. This isolates local projects. Use operating system permissions for access control between users.
- Use `package approve --workspace NAME --revision SHA` to share an exact revision after inspecting `package test --workspace NAME`. Local installs, replacements and rollbacks leave the shared inputs unchanged. See [shared package checks and rule review](shared-workspaces.md) for setup and access boundaries. The default retail demo keeps its own database.
- Use `check … --workspace NAME --approved` for approved inputs. `--open` implies `--approved` and verifies a single decision against the local web proxy before opening it. Use `package propose DIR --workspace NAME` to review a replacement rule set in the browser. Only `package apply --workspace NAME --review REVIEW_ID` can activate that proposal. The CLI retests the reviewed material before activation.

## Choose one Retail Returns source

| Flag | What is read | Version behavior |
| --- | --- | --- |
| `--data DIR` | [Three CSV files and policies.json](retail-returns-mcp.md#use-your-own-orders), plus optional decision rules | Computes the snapshot ID in memory. A supplied pin must match these exact mapped inputs. |
| `--workspace NAME` | Installed CLI package | Checks the active or pinned inputs in one workspace. |
| `--db FILE` | Existing Retail Returns runtime SQLite database | Uses the active snapshot or an explicitly pinned snapshot. An absent database or version is an error. |

The `check` command is read-only. Use `--workspace` to access installed packages. The `--db` flag rejects those files. An unrelated SQLite file cannot be used as a shop. A local backend normally stores its data in `backend/.runtime/retail-returns/dataset.sqlite3`. Compose keeps its database inside a volume. The two paths refer to separate installations.

Use `--line` once per subject, in the order you want the results. Supply a single UTC request time using `Z` or `+00:00` with up to six fractional digits. Each invocation resolves the source once. To recalculate against stored inputs, copy both version fields from the earlier decision.

```sh
p2o check return-eligibility --db "$SHOP_DB" --line LINE-B \
  --at 2026-12-06T12:00:00Z --snapshot-id "$SNAPSHOT_ID" \
  --evaluation-version "$EVALUATION_VERSION" --json
```

Set `SHOP_DB` to the database file. Set `SNAPSHOT_ID` and `EVALUATION_VERSION` to the recorded values. If the requested snapshot or evaluator is unavailable the command fails. A separate unpinned lookup explicitly requests the current data. A file-only check stores no history. Keep the original files or install a named workspace to retain the decision rules for future recalculation.

## Read a Retail Returns result

Without `--json`, the CLI prints a short summary. With `--json`, stdout contains one object with `schema_version` set to `p2o.check.v1`, `workspace` set to the selected name (or `retail-returns` for `--data` and `--db`), `capability` set to `return-eligibility`, `subject_type` set to `OrderLine` and a `decisions` array even for one line. Without package rules each item matches the [web decision](retail-returns-mcp.md#tool-contract), including the policy, UTC timestamps, missing evidence, source record IDs and input, mapping and evaluation versions. `web_path` is `null` for a named workspace or a configured rule set. Otherwise the relative path works on an application with the same snapshot and evaluator. The MCP adapter adds a host-specific `web_url`.

| Sample | Status | Reason | Evidence to show |
| --- | --- | --- | --- |
| `LINE-A` | `eligible` | `within_window` | Policy `RET-01`, delivery `EV-A-DEL`, deadline Dec 16 |
| `LINE-B` | `ineligible` | `outside_window` | Policy `RET-02`, delivery `EV-B-DEL`, deadline Nov 30 |
| `LINE-C` | `unknown` | `missing_delivery` | Missing `delivery_event`. No deadline can be calculated. |

Use `reason_code` and `missing_evidence` to decide what to ask for next. An order with no delivery event is a valid unknown. An input file missing the `event_at` column must be repaired before the check can run.

## Shared exit codes

| Exit | Meaning | JSON mode |
| --- | --- | --- |
| 0 | Successful command, including negative and unknown decisions | Read `decisions` for checks, `p2o.rule-preview.v1` for a rule preview or `p2o.package-result.v1` for package commands |
| 2 | Bad arguments, partial version pin or request before the order or capture | `invalid_request` |
| 3 | Missing subject, unreadable or invalid input, missing snapshot or unsupported evaluator | `subject_not_found`, `source_unavailable`, `invalid_data`, `snapshot_unavailable`, `evaluator_unavailable`, `approval_required` or `workspace_error` |
| 4 | Package or rule acceptance mismatch | `acceptance_failed` with `error.failures` for each affected subject or question |

On failure stdout stays empty. Read `error.code` and `error.message` from the JSON object on stderr. No partial batch is returned. For a script that parses stderr, invoke the installed `p2o` directly so the package manager cannot add installation logs.

## Try it with a coding agent

> Run the local CLI on LINE-A, LINE-B and LINE-C at 2026-12-06T12:00:00Z using the bundled Retail Returns data. Compare the purchase policies and deadlines. Cite the source IDs. Identify the missing fact, then draft a regression test for the inclusive deadline. Leave all input files and active versions unchanged.
