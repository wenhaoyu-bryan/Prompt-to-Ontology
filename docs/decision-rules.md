# Change a decision with JSON

For a user-defined SQLite ontology, [declare a named decision](ontology-cli.md#run-a-decision). Its `policy` uses the same `p2o.rules.v1` format below. The ontology supplies its own field bindings through JSON.

A package can add requirements to the built-in checks. Use a copy of the package to preview edits, keep the acceptance tests independent and compare two decisions at the same time. The examples below use the [local CLI](cli.md). Run them from the project root in one shell.

## Give a coding agent a task

> Compare a 14-day and a 21-day extra return limit on SKU LT-001. Discover the fields from the installed CLI and prepare a separate JSON file for each limit. Validate both proposals and preview them on the bundled shop. Show me which lines changed status and cite the delivery record or missing evidence. Test each package copy against the original expectations. Leave the source files, approved answers and installed workspaces unchanged.

## Discover the available facts

```sh
p2o rules describe return-eligibility --json
p2o rules describe release-readiness --json
```

Look at `file`, `format`, `groups` and `fields`. Each field includes its type, meaning and operators. The `syntax` entry describes the document structure and the effect of a requirement. Check that the installed command reports `p2o.rules.v1` before using a configured directory. The published v0.5.0 CLI ignores the new file. Install from a checkout containing these commands.

| Capability | Facts available to rules |
| --- | --- |
| `return-eligibility` | `sku`, `policy_id`, `final_sale_at_purchase`, `return_window_days`, `elapsed_days` |
| `release-readiness` | `repository`, `version`, `required_check_count`, `ci_attempt`, `capture_age_minutes` |

`elapsed_days` and `capture_age_minutes` retain fractions. The GitHub adapter exposes the attempt only for a matching main push run. An absent delivery or matching run leaves the corresponding value unknown. The two built-in packages require an adapter change to expose additional derived facts.

## Compare two rule sets before installing

A coding agent can validate a proposed file without access to the business records. Ask it to report the affected subjects, old and new reasons, missing evidence and the rule digest. Review the changes before replacing a workspace.

```sh
p2o rules validate return-eligibility sample-data/rule-examples/retail-returns.json --json
p2o rules preview sample-data/retail-returns \
  --rules sample-data/rule-examples/retail-returns.json --json
```

`validate` checks the JSON against the named capability. It reports a SHA-256 digest of the normalized rules. `preview` uses the same validation and compares the package's current rules to the **complete proposed file**. If the package already has rules, copy any you want to keep into the proposal. Use a separate path for the proposal until review. Both commands run offline and leave the source directory, installed workspaces and acceptance answers untouched.

In `p2o.rule-preview.v1`, compare `rules_sha256` with the validated digest. Read `compared`, `status_changed` and each entry in `cases`. The `before` and `after` decisions use the same records and request time. `changes` identifies differences in status, primary reason, missing evidence or failed package rules. A newly failed rule can matter even if a different condition already blocked the decision. Look at `after.rule_evaluation.results` for the values, operands and outcomes. A preview can finish successfully even when the proposed policy would fail acceptance.

Retail previews use the packaged questions by default. For a package without questions or for a new order, supply one or more line IDs and a UTC time.

```sh
p2o rules preview sample-data/retail-returns \
  --rules sample-data/rule-examples/retail-returns.json \
  --line LINE-A --line LINE-C --at 2026-12-06T12:00:00Z
```

Release previews use the captured commit and capture time. Use `--at` for a later time, for example to test a freshness requirement.

## Try a product-specific return limit

The [lamp rule](../sample-data/rule-examples/retail-returns.json) applies an additional limit to one SKU. Put it in `decision-rules.json` alongside the orders. The older `rules.json` links documentation to acceptance questions and has no effect on decisions.

```json
{
  "format": "p2o.rules.v1",
  "rules": [
    {
      "id": "lamp_limit",
      "when": { "field": "sku", "op": "eq", "value": "LT-001" },
      "require": { "field": "elapsed_days", "op": "lte", "value": 14 }
    }
  ]
}
```

```sh
scratch=$(mktemp -d)
cp -R sample-data/retail-returns "$scratch/shop"
cp sample-data/rule-examples/retail-returns.json "$scratch/shop/decision-rules.json"
p2o check return-eligibility --data "$scratch/shop" \
  --line LINE-A --line LINE-B --line LINE-C --at 2026-12-06T12:00:00Z --json
```

At day 20, A passes the original 30-day window but fails the new 14-day limit. Its reason is `rule_failed:lamp_limit`. Inspect `rule_evaluation.results[0]` for the threshold, the values read and the outcome. The source record remains `EV-A-DEL`. The base policy and `deadline_at` continue to describe the purchase contract. The extra limit is recorded separately.

Change only the rule threshold to 21 days and run the same check.

```sh
sed 's/"value": 14/"value": 21/' sample-data/rule-examples/retail-returns.json > "$scratch/shop/decision-rules.json"
p2o check return-eligibility --data "$scratch/shop" \
  --line LINE-A --line LINE-B --line LINE-C --at 2026-12-06T12:00:00Z --json
p2o package test "$scratch/shop" --json
```

| Line | Extra limit of 14 days | Extra limit of 21 days | Why |
| --- | --- | --- | --- |
| A | `ineligible` | `eligible` | Day 20 is within the second limit and the original policy. |
| B | `ineligible` | `ineligible` | The base RET-02 policy still caps returns at 14 days. |
| C | `unknown` | `unknown` | The delivery event is missing. |

To extend B's contractual window, change RET-02's `return_window_days` in `policies.json` to 21. That edit recalculates the actual deadline. The [regression tests](../backend/tests/test_declarative_rules.py) check B's revised deadline and C's missing evidence.

## Check an additional release condition

The [release rule](../sample-data/rule-examples/release-readiness.json) requires a policy with at least five mandatory checks. The project required four at the time of the [v0.5.0 CI run](https://github.com/wenhaoyu-bryan/Prompt-to-Ontology/actions/runs/49340935671). The [saved capture](../sample-data/rule-examples/evidence-before-v0.5.0.json) records the interval after CI passed and before GitHub published the tag. This local observation allows an offline comparison against an eligible commit. It has no GitHub signature.

```sh
project=$(mktemp -d)
cp sample-data/release-readiness/p2o.json sample-data/release-readiness/policy.json "$project/"
cp sample-data/rule-examples/evidence-before-v0.5.0.json "$project/evidence.json"
p2o rules preview "$project" --rules sample-data/rule-examples/release-readiness.json
sed 's/"value": 5/"value": 4/' sample-data/rule-examples/release-readiness.json > "$project/four.json"
p2o rules preview "$project" --rules "$project/four.json" --json
```

The five-check proposal changes `ready` to `blocked`. The four-check proposal leaves the same commit `ready`. The policy counts required checks. The built-in checks independently verify branch protection, the matching run, individual jobs, version files and tag history.

Now try the older commit in the original package.

```sh
p2o rules preview sample-data/release-readiness --rules "$project/four.json" --json
```

The version was already published, so the decision stays `blocked`. No command changes branch protection or publishes a release.

The [collector](../sample-data/release-readiness/#collect-fresh-evidence) carries valid package rules into the new capture and omits previous test answers. Release package tests run at capture time.

## Write and review a rule

- The UTF-8 file has format `p2o.rules.v1` and an ordered array of 1–64 rules. Give each a unique ID matching `^[a-z][a-z0-9_-]{0,62}$`. The CLI rejects duplicate JSON keys, extra properties, invalid types and files over 64 KiB.
- A rule has an optional `when` and a required `require`. Omit `when` to apply it to all subjects. An explicit null is invalid. A false condition skips the rule. An unknown condition yields an unknown result. A missing value stays unknown under `not`.
- A comparison has exactly `field`, `op` and `value`. Use `eq` or `ne` for matching types. Numbers support `lt`, `lte`, `gt`, `gte`. Numbers and strings support `in` with 1–64 matching values. A string containing digits cannot stand in for a number.
- Combine conditions with `{"all": [...]}`, `{"any": [...]}` or `{"not": {...}}`. Groups have up to 32 children and expressions have at most 8 levels. A false operand settles `all`, a true operand settles `any`. Otherwise a missing operand keeps the group unknown. The trace includes only facts evaluated before the result was known.
- Built-in and package requirements enter [one ordered decision](../backend/p2o/rules.py). A known failure wins over missing evidence. Built-in requirements come first within each category. The first failure supplies the primary reason. A positive result requires every applicable requirement to pass. A package cannot execute scripts or override an existing failure.

## Keep changes reviewable

After inspecting the preview, save the proposed file as `decision-rules.json` in a copy of the package. Run `p2o package test DIR --json` against the original expectations. For the 14-day example this correctly exits 4 and reports the affected line. Inspect `error.failures` on stderr. Review each changed expectation before editing it. Never derive acceptance answers automatically from the proposed output.

After review, use [install, replace and rollback](cli.md#install-a-workspace). The CLI validates rules and runs tests before switching. `validation_only` means no expectations were asserted. `package show --workspace NAME --json` includes the installed rules. The canonical rule digest is part of the mapping and snapshot identity. Keep the subject, request time, snapshot ID and evaluator version to recheck old inputs. Changing only tests preserves the snapshot ID.

A [shared workspace](shared-workspaces.md) exposes approved revisions to Web and MCP. To stage only additional rules, use [the proposal workflow](shared-workspaces.md#review-a-rule-proposal) against the original assertions. The original retail demo and raw runtime databases keep their own policies. The CLI keeps the nested `web_path` null for installed returns. The workspace API puts its pinned link at the top level. No check performs a refund or a release.
