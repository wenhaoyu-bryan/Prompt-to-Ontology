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

Use batches for larger imports. Each distinct snapshot stores a full population. Indexed lookups by ID and endpoint avoid scanning the entire workspace. Property filters scan their candidate rows. This local authoring workflow is separate from [approved Web and MCP checks](shared-workspaces.md). Creating types does not register a new `p2o check` capability or publish the data.
