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
| `ontology export` | Return an apply document. Import it into an empty workspace to reproduce the snapshot. Importing into an existing one keeps unrelated rows. |

Pass `--workspace NAME` except on `create` and `describe`. Workspaces use lowercase letters, digits, hyphens and underscores, start with a letter or digit and have at most 63 characters. Use `--json` for compact output. Failures have a nonzero exit code and an `error` object on stderr. Lists default to 50 items. Continue with `--offset` set to `next_offset` and pin the returned `--snapshot-id` until the offset is null. Change page size with `--limit` from 1 to 1000.

### What the CLI enforces

- Type and property names match `[A-Za-z][A-Za-z0-9_]{0,63}`. Use `label` and `description` for user-facing type names. IDs can contain Unicode. Reuse each `(type, id)` across edits. Objects and links have separate identities.
- Properties are `string`, `integer`, `number`, `boolean`, `date`, `datetime` or `enum`. Declare allowed enum strings in `enum_values`. Dates use `YYYY-MM-DD`. Timestamps require an offset. Omit missing optional values. Nulls, unknown fields and implicit type conversions are rejected.
- Link endpoints must exist under the declared types. The default `MANY_TO_MANY` allows parallel edges with different IDs. `MANY_TO_ONE` limits each source to one edge of that type. `ONE_TO_MANY` limits each target. `ONE_TO_ONE` limits both. Remove existing links before changing the types at their endpoints.
- Every relationship requires at least one nonblank `source` and `locator`. Without `--source-root`, the CLI records references without opening files. With it, all submitted objects and links require evidence. Use relative UTF-8 paths under the root and one-based `L3` or `L3-L5` ranges. The CLI stores a SHA-256 digest of the selected text with LF separators. It excludes the final newline and does not store excerpts automatically. Check all stored citations later with `validate --source-root DIR`. `checked` counts readable locations. `pinned` counts those with a stored digest.
- A real line can still be cited for a false claim. `semantics_checked` is false. The agent and reviewer decide what the passage supports. Keep uncertain relationships out of the change.

### Edit and recover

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

- A step follows an explicitly named link. The default direction is `out`. The CLI validates every step, property and condition against the resulting schema, including previously installed decisions. Each path allows up to eight steps. A binding that expands beyond 1,024 paths raises an error instead of returning a partial result.
- The default `select` is `one`. Multiple paths yield `unknown` with `ambiguous: true`. For boolean properties, `all` fails on a known false and `any` passes on a known true. Missing branches remain unknown until the available values decide the outcome. A missing property and an explicit false have different meanings.
- Write a [`p2o.rules.v1` policy](decision-rules.md#write-and-review-a-rule) using binding names as fields. Numeric comparisons accept integers and numbers. Dates, timestamps and enum values support exact string comparison and membership. All skipped rules produce `unknown` with `no_applicable_rules`. Known failures take priority over missing evidence.
- Repeat `--id` to check several subjects in one snapshot. Read `decisions[].status` for the business outcome. All three outcomes exit successfully. Malformed definitions, a missing subject or an invalid pin return a nonzero exit code. The evidence lists the paths and citations used by evaluated fields. A stored value can have no citation. The check does not judge whether a passage supports a claim.
- Each batch loads and verifies the complete snapshot once, then indexes its relationships in memory. Only the declared paths are traversed. The local check neither calls a model nor publishes any workspace data.
