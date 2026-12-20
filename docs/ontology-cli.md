# Create an ontology with a coding agent

A coding agent reads the documents you choose, identifies entities and proposes JSON. The local `p2o` CLI checks the definitions, writes typed records to SQLite and keeps earlier versions available. Any agent that can write files or pipe JSON to stdin can use the same commands. The CLI does not call a model or infer relationships from filenames or mentions.

[Install the CLI](cli.md) with Python 3.11+. The [quick start](../README.md#build-a-local-ontology) uses separate schema, object and relation imports. Use a single `ontology apply` for all-or-nothing changes.

## Give this to an agent

> Read the selected Markdown folder locally. Create or reuse the workspace `pilot`. Read `p2o ontology describe --json` and inspect any existing schema and records before editing. Extract projects, people, deliverables, releases and acceptance records with stable IDs. Cite relative paths and line numbers. A meeting attendee is only an attendee unless the text explicitly assigns ownership. List ambiguous claims separately and omit them from the write. Preview one JSON change, show the affected links and their sources, and wait for my review. Apply the exact reviewed snapshot and validate it against the folder.

Keep sensitive inputs, drafts, output and exports in a private directory outside version control. Choose an agent that meets your data handling requirements. Stored properties, identifiers and citation paths can themselves contain sensitive information.

## Try the complete workflow

Start from the checkout root. This shell example uses `jq` to combine the supplied files and read IDs. An agent can use JSON directly. The temporary `P2O_HOME` keeps the exercise separate from your usual workspaces.

```sh
export P2O_HOME="$(mktemp -d)"
d=sample-data/project-records
p2o ontology describe --json
p2o ontology create pilot
jq -n --slurpfile definitions "$d/schema.json" \
      --slurpfile objects "$d/facts.jsonl" --slurpfile links "$d/relations.jsonl" \
      '{schema:$definitions[0], facts:$objects, relations:$links}' > "$P2O_HOME/change.json"
p2o ontology apply "$P2O_HOME/change.json" --workspace pilot --source-root "$d" \
  --dry-run --json > "$P2O_HOME/preview.json"
jq '{changes,relation_review,sources}' "$P2O_HOME/preview.json"
```

Read [the brief](../sample-data/project-records/brief.md). Line 4 assigns `P1` to `U1`. Line 8 only mentions `U2` attending kickoff. Check the proposed `OWNED_BY` link and follow the evidence for the delivery, release and acceptance. The preview contains no writes. It shows the first 20 changed links with `before` and `after`. If `relation_review.truncated` is true, rerun with `--review-limit` set to its `total`.

```sh
base=$(jq -r .base_revision "$P2O_HOME/preview.json")
candidate=$(jq -r .snapshot_id "$P2O_HOME/preview.json")
p2o ontology apply "$P2O_HOME/change.json" --workspace pilot --source-root "$d" \
  --expect-revision "$base" --expect-snapshot "$candidate" --json
p2o validate --workspace pilot --source-root "$d" --json
p2o facts get --type Project --id P1 --workspace pilot --json
p2o relations list --workspace pilot --source-type Project --source-id P1 --json
p2o relations list --workspace pilot --target-type Release --target-id V1 --json
p2o facts list --workspace pilot --type Acceptance --where '{"approved":true}' --json
```

Expect six objects, four relationships and ten verified line references. The two incoming edges to `V1` identify the deliverable and the acceptance record. The snapshot stays readable after you close the shell. Set `P2O_HOME` back to that same absolute path to reopen it. With the variable unset, workspaces live in `$HOME/.p2o/workspaces/<name>.sqlite3`.

## Change format

The full [schema](../sample-data/project-records/schema.json), [objects](../sample-data/project-records/facts.jsonl) and [links](../sample-data/project-records/relations.jsonl) are synthetic. Here is a smaller independent change for a fresh workspace.

```json
{
  "schema": {
    "object_types": [
      {"name":"Project","properties":[{"name":"name","type":"string","required":true}]},
      {"name":"Person"}
    ],
    "link_types": [
      {"name":"OWNED_BY","source_type":"Project","target_type":"Person","cardinality":"MANY_TO_ONE"}
    ]
  },
  "facts": [
    {"type":"Project","id":"P1","properties":{"name":"Harbor inventory pilot"},"evidence":[{"source":"brief.md","locator":"L3"}]},
    {"type":"Person","id":"U1","evidence":[{"source":"brief.md","locator":"L4"}]}
  ],
  "relations": [
    {"type":"OWNED_BY","id":"R1","source_id":"P1","target_id":"U1","evidence":[{"source":"brief.md","locator":"L4"}]}
  ]
}
```

| Command | Input or result |
| --- | --- |
| `ontology create NAME [--schema FILE]` | New workspace, optionally with definitions. Existing names are protected. |
| `ontology describe --json` | JSON Schema for the input to `ontology apply`. |
| `schema show`, `schema apply FILE` | Inspect or replace the complete schema. All retained records must validate. |
| `facts import FILE`, `relations import FILE` | One JSON record, an array or JSON Lines. Use `-` for stdin. Link properties use the same types as object properties. |
| `ontology apply FILE` | One JSON object on disk or stdin. Omit parts to preserve existing data. Use `remove_facts` and `remove_relations` with arrays of `{"type":"…","id":"…"}` for explicit removals. |
| `facts get`, `relations get` | Supply `--type` and `--id`. A missing record is an error. |
| `facts list`, `relations list` | Read `items` in type and ID order. Use a type and `--where` for exact property matches. Combine endpoint type and ID filters when different types share an ID. |
| `ontology show`, `validate` | Read counts and version IDs, or recheck the entire snapshot including its digest. |
| `ontology history`, `ontology rollback` | List revisions and the last 100 activations, or activate a retained revision. |
| `ontology releases`, `ontology regress` | Inspect [local rule versions](rule-options.md#publish-a-local-rule-version) or rerun their frozen cases. Use `--version N` for a historical version. |
| `ontology discover`, `ontology register FILE`, `ontology registrations` | [Discover and review requirements](rule-options.md#discover-requirements-in-documents) in local documents. Keep questions unanswered and register only a human-reviewed candidate. Rule activation is separate. |
| `ontology triage`, `ontology submit-review FILE`, `ontology review-queue` | [Consolidate discovery results](requirement-triage.md), explain potential conflicts and inspect a local submission. Export one candidate back to the registration workflow. |
| `ontology audit-sources`, `ontology track FILE` | [Inspect source changes](rule-options.md#monitor-source-changes) or review a reference for an existing tested field. Supply `--source-root DIR`. Use `--evidence-root DIR` on the audit to check active records and simulated links too. |
| `ontology evolve FILE` | [Compare a policy revision](rule-options.md#review-a-business-requirement-change) against existing cases. Read `state`, `scores`, `adjustments`, `regressions` and `live` before requesting review. |
| `ontology export` | Return an apply document. Import it into an empty workspace to reproduce the snapshot. Importing into an existing one keeps unrelated rows. |

Pass `--workspace NAME` except on `create` and `describe`. Workspaces use lowercase letters, digits, hyphens and underscores, start with a letter or digit and have at most 63 characters. Use `--json` for compact output. Failures have a nonzero exit code and an `error` object on stderr. Lists default to 50 items. Continue with `--offset` set to `next_offset` and pin the returned `--snapshot-id` until the offset is null. Change page size with `--limit` from 1 to 1000.

### What the CLI enforces

- Type and property names match `[A-Za-z][A-Za-z0-9_]{0,63}`. Use `label` and `description` for user-facing type names. IDs can contain Unicode. Reuse each `(type, id)` across edits. Objects and links have separate identities.
- Properties are `string`, `integer`, `number`, `boolean`, `date`, `datetime` or `enum`. Declare allowed enum strings in `enum_values`. Dates use `YYYY-MM-DD`. Timestamps require an offset. Omit missing optional values. Nulls, unknown fields and implicit type conversions are rejected.
- Link endpoints must exist under the declared types. The default `MANY_TO_MANY` allows parallel edges with different IDs. `MANY_TO_ONE` limits each source to one edge of that type. `ONE_TO_MANY` limits each target. `ONE_TO_ONE` limits both. Remove existing links before changing the types at their endpoints.
- Every relationship requires at least one nonblank `source` and `locator`. Without `--source-root`, the CLI records references without opening files. With it, all submitted objects and links require evidence. Use relative UTF-8 paths under the root and one-based `L3` or `L3-L5` ranges. The CLI stores a SHA-256 digest of the selected text with LF separators. It excludes the final newline and does not store excerpts automatically. Check all stored citations later with `validate --source-root DIR`. `checked` counts readable locations. `pinned` counts those with a stored digest.
- A real line can still be cited for a false claim. `semantics_checked` is false. The agent and reviewer decide what the passage supports. Keep uncertain relationships out of the change.

### Edit and recover

For a decision with a published suite, read `regression` on rule previews. The CLI checks every retained suite on a decision or schema edit and before rollback. A changed verdict blocks the write. A passing edit to a published decision still needs [human publication](rule-options.md#publish-a-local-rule-version). Restoring data with unchanged protected definitions remains available. An export contains definitions and records only. Keep the original workspace database to retain tests and approvals.

A [reviewed requirement change](rule-options.md#review-a-business-requirement-change) can append a new expected verdict for a specific retained question. Later regressions include `expected_since` when an amendment supplies that answer. Use `ontology releases --version N` to read the source reference, reviewer, reason and approved amendments. The recorded test inputs and earlier versions remain unchanged.

Each supplied row replaces its complete previous value, including evidence and optional properties. Use `get` first to preserve existing fields. Changes to existing records or a nonempty schema and explicit removals require `--expect-revision`. Supply both preview pins for any reviewed write. The first guards against a concurrent edit, the second against a change to the proposed records or cited lines. If either fails, read the current state and preview again. Reapplying identical rows on the current base adds no revision.

```sh
p2o ontology export --workspace pilot --snapshot-id "$candidate" --json > "$P2O_HOME/export.json"
p2o ontology history --workspace pilot --json
active=$(p2o ontology show --workspace pilot --json | jq -r .revision)
p2o ontology rollback --workspace pilot --revision "$base" --expect-revision "$active" --json
p2o validate --workspace pilot --snapshot-id "$candidate" --source-root "$d" --json
```

The last command checks the retained populated snapshot after returning to the empty revision. Rollback does not change source files. Historical records store citations and hashes. Rechecking a citation against an edited file may fail.

Use batches for larger imports. Each distinct snapshot stores a full population. Indexed lookups by ID and endpoint avoid scanning the entire workspace. Property filters scan their candidate rows. Generic decisions run locally. The [approved Web and MCP checks](shared-workspaces.md) use separate decision packages.

## Run a decision

Can a project be marked as delivered? The [example declaration](../sample-data/project-records/decisions.json) requires an owner, a release and positive acceptance for every delivery branch. It follows `Project → Deliverable → Release ← Acceptance`. The final step reads incoming `REVIEWS` links. An unlinked approval for a different release cannot satisfy the requirement.

Run these blocks in one shell from the checkout root. The first block starts a fresh workspace. The comparisons below use `jq` to read the JSON.

```sh
export P2O_HOME="$(mktemp -d)"
d=sample-data/project-records
p2o ontology create pilot --schema "$d/schema.json"
p2o facts import "$d/facts.jsonl" --workspace pilot --source-root "$d"
p2o relations import "$d/relations.jsonl" --workspace pilot --source-root "$d"
p2o ontology apply "$d/decisions.json" --workspace pilot
at=2026-03-20T00:00:00Z
p2o check ontology --workspace pilot --decision delivery-ready --id P1 --at "$at" --json > "$P2O_HOME/original.json"
jq '.decisions[0] | {status,rule_evaluation,review:.evidence.bindings.accepted.paths}' "$P2O_HOME/original.json"
```

Preview two independent changes. [Removing a review link](../sample-data/project-records/missing-review.json) leaves the acceptance record in the database. [Correcting the approval](../sample-data/project-records/rejected.json) records a rejection with a [new citation](../sample-data/project-records/reassessment.md).

```sh
for change in missing-review rejected; do
  p2o ontology apply "$d/$change.json" --workspace pilot --source-root "$d" \
    --dry-run --decision delivery-ready --id P1 --at "$at" --json > "$P2O_HOME/$change.json"
  jq '.decision_preview | {before:.before.decisions[0].status, after:(.after.decisions[0] |
      {status,reason_code,missing_evidence,paths:.evidence.bindings.accepted.paths})}' "$P2O_HOME/$change.json"
done
```

| Input | Status | Evidence |
| --- | --- | --- |
| Original | `passed` | `R2 → R3 ← R4` reaches `A1` with `approved=true`. |
| Review unlinked | `unknown` | The path stops at `V1` with `missing_link:REVIEWS`. |
| Review rejected | `failed` | `A1` has `approved=false`. The primary reason is `rule_failed:acceptance`. |

Both previews leave the original decision active. Previewing a new decision or subject returns `before: null`. The candidate snapshot becomes available for historical checks once applied. After reviewing the rejection, apply exactly that change and compare the current result to the original.

```sh
preview="$P2O_HOME/rejected.json"
p2o ontology apply "$d/rejected.json" --workspace pilot --source-root "$d" \
  --expect-revision "$(jq -r .base_revision "$preview")" --expect-snapshot "$(jq -r .snapshot_id "$preview")"
p2o check ontology --workspace pilot --decision delivery-ready --id P1 --at "$at"
original="$P2O_HOME/original.json"
p2o check ontology --workspace pilot --decision delivery-ready --id P1 --at "$at" \
  --snapshot-id "$(jq -r .decisions[0].snapshot_id "$original")" \
  --evaluation-version "$(jq -r .decisions[0].evaluation_version "$original")"
```

The current check fails and the original passes. The CLI only reads the stored snapshot during a check. `--at` records the UTC evaluation time. Use `--snapshot-id` and `--evaluation-version` together to select historical inputs. A missing snapshot or unsupported evaluator fails explicitly. Use `validate --source-root` separately to check the live text against pinned citations.

### Bind your own fields

Read `p2o ontology describe --json` for the change contract and `p2o schema show --workspace pilot --json` for installed definitions. Each entry in `decisions` has a unique `name`, `subject_type`, `bindings` and `policy`. Supply a complete declaration to replace one name. Omitted decisions remain active. Use `{"remove_decisions":["delivery-ready"]}` to remove a decision. Updates and removals require the current `--expect-revision`. Changes to bindings and rules are part of the snapshot, even when all records stay identical.

| Binding | Meaning |
| --- | --- |
| `{"property":"name"}` | Read the subject's own property. |
| `{"path":[{"link":"OWNED_BY"}],"edge_property":"since"}` | Read a property of the last relationship. |
| `{"path":[{"link":"OWNED_BY"}],"select":"exists"}` | True if at least one path completes. Missing links leave the result unknown. |
| `{"path":[{"link":"REVIEWS","direction":"in"}],"property":"approved","select":"all"}` | From a release, read the approval on every linked acceptance. |
| `{"path":[{"link":"REVIEWS","direction":"in"}],"property":"on","select":"consensus"}` | Read the date only when all paths are complete and agree on one date. |
| `{"path":[{"link":"HAS_RELEASE"}],"property":"version","select":{"mode":"any","op":"eq","value":"0.2.0"}}` | Test each release version, then combine the results into a boolean. |

- A step follows an explicitly named link. The default direction is `out`. The CLI validates every step, property and condition against the resulting schema, including previously installed decisions. Each path allows up to eight steps. A binding that expands beyond 1,024 paths raises an error instead of returning a partial result.
- The default `select` is `one`. Multiple paths yield `unknown` with `ambiguous: true`. For boolean properties, `all` fails on a known false and `any` passes on a known true. Missing branches remain unknown until the available values decide the outcome. A missing property and an explicit false have different meanings.
- `consensus` preserves the property's type and flags disagreement. For a scalar comparison per path, pass an object with `mode` (`any` or `all`), `op` and `value`. Its output is boolean. The comparison follows the original property's type and literal restrictions. Both forms require a nonempty path. [Compare these alternatives](rule-options.md) before changing an existing decision.
- Write a [`p2o.rules.v1` policy](decision-rules.md#write-and-review-a-rule) using binding names as fields. Numeric comparisons accept integers and numbers. Dates, timestamps and enum values support exact string comparison and membership. All skipped rules produce `unknown` with `no_applicable_rules`. Known failures take priority over missing evidence.
- Repeat `--id` to check several subjects in one snapshot. Read `decisions[].status` for the business outcome. All three outcomes exit successfully. Malformed definitions, a missing subject or an invalid pin return a nonzero exit code. The evidence lists the paths and citations used by evaluated fields. A stored value can have no citation. The check does not judge whether a passage supports a claim.
- Each batch loads and verifies the complete snapshot once, then indexes its relationships in memory. Only the declared paths are traversed. The local check neither calls a model nor publishes any workspace data.

## Explore an unfamiliar workspace

One question and a workspace name are enough to start.

> Explore `pilot` locally. Which record documents the review of the Harbor project? Find how it connects to the project, cite the source for each link and identify the policy that uses it. Run the applicable check on the same snapshot. Report any gaps. Leave the data unchanged.

Use the `pilot` workspace from [Run a decision](#run-a-decision) or the [quick start](../README.md#build-a-local-ontology). Start with the catalog. It includes empty types and up to three sample IDs per object type. The following calls use identifiers found in the catalog and search results. Only the endpoints are needed for the path.

```sh
catalog=$(p2o explore overview --workspace pilot --json)
echo "$catalog" | jq '{object_types,link_types,decisions,next_commands}'
sid=$(echo "$catalog" | jq -r .snapshot_id)
p2o explore search Harbor --kind object --workspace pilot --snapshot-id "$sid" --json
p2o explore neighbors --type Project --id P1 --workspace pilot --snapshot-id "$sid" --json
p2o explore path --type Project --id P1 --to-type Acceptance --to-id A1 \
  --workspace pilot --snapshot-id "$sid" --json | jq '{status,hops,steps}'
p2o explore rules --type Acceptance --workspace pilot --snapshot-id "$sid" --json
p2o check ontology --decision delivery-ready --id P1 --workspace pilot \
  --snapshot-id "$sid" --evaluation-version "$(echo "$catalog" | jq -r .evaluation_version)" --json
```

The route `P1 → D1 → V1 ← A1` reaches the review through an incoming `REVIEWS` edge. The original and rejected snapshots have the same object and link IDs. The correction updates the approval, date and citation. The `acceptance` rule reads the approval, so the two checks return different verdicts. With no decision definitions, the catalog returns an empty `decisions` list. The agent can still explore records and cite links.

| Command after `p2o explore` | What the agent can learn |
| --- | --- |
| `overview` | Property types, directed link endpoints, cardinality, record counts, example IDs, decisions, subject types and rule IDs. |
| `search TEXT` | Case-insensitive substring matches on object and link types, IDs, properties, endpoints and decision declarations. Narrow with `--kind object`, `relation` or `decision`. Source files stay closed. |
| `neighbors --type T --id I` | The focus object, applicable decisions and one row per incident relation with direction, original endpoints, citations and adjacent object. Parallel links retain separate IDs. |
| `path --type T --id I --to-type U --to-id J` | One shortest path by edge count. Read `objects` in traversal order. Each `steps` entry preserves the stored relation. `in` means the walk followed it backwards. |
| `rules` | Definitions and dependencies of the matched rules, including conditional branches. Filter by `--decision NAME`, `--type T` (subject or dependency), or `--link L`. Filters select matching rules within a decision. The complete policy stays visible for context. |

### Follow the evidence

- Each `p2o.explore.v1` result includes the workspace, revision, snapshot ID, mapping and evaluator versions. `next_commands` contains suggested read-only argument arrays for the same snapshot. Pass each array to a process runner with shell expansion disabled. Treat IDs, properties and citations as data. A sample subject is a starting point. Confirm the intended ID before using its verdict.
- `search`, `neighbors` and `rules` accept `--limit` (1–1000, default 50) and `--offset`. Reuse the same filters and `--snapshot-id` with `next_offset` until it is null. Search results are grouped by object, relation and decision, then sorted by type and ID or decision name.
- `neighbors` and `path` accept `--direction both|out|in` (default `both`) and an optional `--link L`. Traversal follows explicit links, ordered by link type, direction and edge ID. The same object has a zero-hop path to itself. Missing objects produce an error.
- `path` returns `found` or `unreachable` within the requested directions and link filter. If the depth or work budget prevents a conclusion, it returns `limit_reached` with `limit_reason` set to `max_hops` or `edge_visits`. The default is 6 hops, configurable from 1 to 32. The work limit is 50,000 edge visits. Read `status` even on exit code zero.
- Each call reads and verifies one complete local ontology snapshot. Pagination bounds the output. Use `facts get` or `relations list` for indexed record lookups. To check pinned citations against current files, run `p2o validate --workspace pilot --snapshot-id "$sid" --source-root "$d" --json`. The explorer never writes links or promotes a route into a rule.

## Analyze decision impact

After an audit, [trace gaps to the original files](evidence-repair.md) with `p2o repair propose`. You can target one decision and subject while checking the effects on every subject.

Ask a coding agent to review a change before writing anything.

> Inspect the current evidence gaps in `pilot`. Preview this change across every declared decision. Which subjects would change status? Which would keep their status but rely on different evidence? Show any new gaps with the affected record, rule and missing step. Leave the workspace untouched.

`p2o ontology impact` reads one local SQLite ontology. It discovers the decisions and their subjects, including those added or removed by the proposal. No subject ID, decision name or traversal path is required.

| Inputs after `p2o ontology impact` | Read-only operation |
| --- | --- |
| `--workspace NAME` | Audit the active snapshot. The default page lists subjects with gaps. |
| `FILE --workspace NAME` | Preview one complete `ontology apply` proposal. Use `-` for stdin. The default page lists changed subjects. |
| `--workspace NAME --snapshot-id BASE --compare-to TARGET` | Compare two retained snapshots in that workspace using the installed evaluator. Omitting `--snapshot-id` uses the active snapshot as the base. |

### Try a review

Continue in the shell from [Run a decision](#run-a-decision). The original approved snapshot is the base, even after the rejection was applied. The first proposal removes a relationship. The second changes the acceptance record and its citation. The last proposal adds a rule requiring the review date to match the planned date.

```sh
base=$(jq -r .decisions[0].snapshot_id "$P2O_HOME/original.json")
current=$(p2o ontology show --workspace pilot --json | jq -r .snapshot_id)
p2o ontology impact --workspace pilot --snapshot-id "$base" --json
p2o ontology impact "$d/missing-review.json" --workspace pilot --snapshot-id "$base" \
  --filter new-gaps --json | jq '.items[] | {decision,subject_id,change,gaps:.after.gaps}'
p2o ontology impact "$d/rejected.json" --workspace pilot --snapshot-id "$base" \
  --source-root "$d" --details --json | jq '.items[] | {edited_records,changed_fields,after:.after.status}'
p2o ontology impact --workspace pilot --snapshot-id "$base" --compare-to "$current" --json
jq '.decisions[0] |= (
      .bindings.reviewed_on = {path:.bindings.accepted.path,property:"on"} |
      .policy.rules += [{id:"review_date",require:{field:"reviewed_on",op:"eq",value:"2026-03-18"}}]
    )' "$d/decisions.json" | p2o ontology impact - --workspace pilot --snapshot-id "$base" --json
```

| Change | What to look for |
| --- | --- |
| Remove `R4` | `P1` becomes `unknown`. `after.gaps` identifies `accepted`, the `acceptance` rule and the missing incoming `REVIEWS` link at `Release/V1`. |
| Reject `A1` | `P1` becomes `failed`. The comparison of saved snapshots confirms the same change. |
| Check the review date | `P1` still passes. The new rule reads another field, so the result is `basis_changed`. |

### Read the report

The `p2o.impact.v1` response pairs results by decision name, subject type and ID. A missing side is null. Each pair falls into one category, in priority order.

| `change` | Meaning |
| --- | --- |
| `added` / `removed` | A new or retired subject or decision. Retargeting a decision to another type produces separate entries even if IDs match. |
| `status_changed` | The verdict changed between `passed`, `failed` and `unknown`. |
| `basis_changed` | Same verdict, different observed rule outcomes, inputs, paths, references, gaps or primary reason. |
| `policy_only` | The definition changed but this subject's observed results and evidence stayed the same. |
| `unchanged` | No observed differences. Changes to unrelated properties or snapshot IDs alone do not count. |

Read `summary` for totals and `decisions` for each policy's definition changes and coverage. A total of zero means no subjects were checked. `items[].changed_rules` describes differences in evaluated rule outcomes or values. `changed_references` describes records that entered or left the trace or whose citations or endpoints changed. `edited_records` lists edits to records appearing on either side. Use `--details` for both full traces and source references. When several inputs change together, preview them separately to isolate a cause.

`--filter status` selects verdict changes. `changed` also includes changes to coverage, evidence and policy. `gaps` selects subjects with gaps on the target side. `new-gaps` selects subjects with at least one newly observed gap. Within each result, look for `state` equal to `new`, `retained` or `removed`. A removed gap can also mean the rule or subject no longer applies. Use `all` to include unchanged pairs.

The report distinguishes missing links and properties, multiple candidates for a single binding, a property read from an uncited object and a policy with no applicable rule. A gap can coexist with a known verdict. For example, a known rejection still blocks delivery when another field is missing. Citation warnings do not change a verdict. The evaluator inspects only branches it reads. Use `explore rules` for potential dependencies and `validate --source-root DIR` to verify current files.

### Keep the comparison reproducible

- Every call reads and verifies the full inputs. Subjects are evaluated in batches. The page is ordered by decision, subject type and ID. `--limit` (1–1000, default 50) and `--offset` control returned rows. `summary` covers all pairs and `matched` counts rows selected by the filter. Continue with `next_offset` until it is null.
- Pin `base_snapshot_id` with `--snapshot-id` across calls. For proposals, reuse the same file, `--source-root` setting and returned `snapshot_id` as `--expect-snapshot`. Pass `--at` to hold the UTC time fixed. Missing pins, invalid input or traversal limits fail the whole comparison.
- A proposal's `snapshot_id` identifies the candidate. Previewing it does not save or activate it. After review, `ontology apply` can use the same input and source root with `--expect-revision` set to `base_revision` and `--expect-snapshot` set to the candidate. A stale base blocks the write. Historical comparisons use retained inputs and the current evaluator version.
