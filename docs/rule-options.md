# Compare rule alternatives

A delivery references two reviews. One approved it and one rejected it. The current rule expects exactly one review. Should the rule require agreement, unanimous approval or just one approval?

Ask a coding agent to investigate before answering.

> Recheck the saved repair selection. Show the effects of adding the pending claims together, then hold those facts fixed and compare the original rule with each supported alternative. List changes outside the triggering cases, remaining unknowns and any passes that hide a counterexample. Tell me what business assumption I need to confirm. Leave both the selection and the active rules untouched.

## Try the conflicting reviews

Run the commands in one shell with the [local CLI](cli.md) and `jq`. This uses a fresh SQLite workspace with three synthetic records. The two incoming review links are initially missing. Each record has a direct citation. A missing link leaves the check unknown.

```sh
umask 077
export P2O_HOME="$(mktemp -d)"
d="$P2O_HOME/sources"
mkdir "$d"
cat > "$d/reviews.jsonl" <<'EOF'
{"type":"Review","id":"A","properties":{"approved":true}}
{"type":"Review","id":"B","properties":{"approved":false}}
{"type":"REVIEWS","id":"RA","source_id":"A","target_id":"P"}
{"type":"REVIEWS","id":"RB","source_id":"B","target_id":"P"}
EOF
p2o ontology create audit
p2o ontology apply - --workspace audit --source-root "$d" <<'EOF'
{
  "schema":{
    "object_types":[{"name":"Project"},{"name":"Review","properties":[{"name":"approved","type":"boolean"}]}],
    "link_types":[{"name":"REVIEWS","source_type":"Review","target_type":"Project"}]
  },
  "facts":[
    {"type":"Project","id":"P","evidence":[{"source":"reviews.jsonl","locator":"L3"}]},
    {"type":"Review","id":"A","properties":{"approved":true},"evidence":[{"source":"reviews.jsonl","locator":"L1"}]},
    {"type":"Review","id":"B","properties":{"approved":false},"evidence":[{"source":"reviews.jsonl","locator":"L2"}]}
  ],
  "decisions":[
    {"name":"has-project","subject_type":"Review",
     "bindings":{"linked":{"path":[{"link":"REVIEWS"}],"select":"exists"}},
     "policy":{"format":"p2o.rules.v1","rules":[
       {"id":"linked","require":{"field":"linked","op":"eq","value":true}}]}},
    {"name":"ready","subject_type":"Project",
     "bindings":{"approval":{"path":[{"link":"REVIEWS","direction":"in"}],"property":"approved"}},
     "policy":{"format":"p2o.rules.v1","rules":[
       {"id":"approval","require":{"field":"approval","op":"eq","value":true}}]}}
  ]
}
EOF
```

Prepare a [selection](evidence-repair.md#review-individual-items). Put the approval in the accepted preview and leave the rejection pending. Neither change is active.

```sh
proposal="$P2O_HOME/proposal.json"
selection="$P2O_HOME/selection.json"
comparison="$P2O_HOME/comparison.json"
p2o repair propose --workspace audit --source-root "$d" --records reviews.jsonl --json > "$proposal"
p2o repair select "$proposal" --workspace audit --source-root "$d" --json > "$P2O_HOME/draft.json"
first=$(jq -er '.items[] | select(.record.id == "RA") | .item_id' "$P2O_HOME/draft.json")
p2o repair select "$proposal" --workspace audit --source-root "$d" --accept "$first" --json > "$selection"
p2o repair compare "$selection" --workspace audit --source-root "$d" --all-pending --json > "$comparison"
jq '{counts, pending_effect:.pending_effect.summary, baseline,
     groups:[.groups[] | {decision,field,disagreements,
       choices:[.options[] | {kind,option_id,risks,tradeoff}]}]}' "$comparison"
```

The first review alone passes `ready`. Adding the second fixes the missing link for B but makes the single-path check ambiguous. All four options now see **both reviews**. Each option evaluates all three checks, including `has-project` for A and B.

| Option | Result for P | Assumption to review |
| --- | --- | --- |
| `keep` | `unknown` | One path is required. Should the model identify a designated reviewer? |
| `consensus` | `unknown` | Several paths are allowed if every value is present and identical. |
| `all_match` | `failed` | Every review must satisfy the original comparison. A veto is decisive. |
| `any_match` | `passed` | Any one approval suffices. Here the report flags `passing_with_counterexample`. |

## Read the comparison

- The default baseline uses only the accepted preview. Repeat `--item ID` to simulate specific pending edits together, or use `--all-pending`. Rejected items stay out. Separate `accepted_effect` and `pending_effect` from each option's rule-only `summary`. The time, source digest, revision and evidence snapshot are pinned.
- Generation starts with [diagnosed gaps](evidence-repair.md#diagnose-the-cause). Complete paths need verified link citations. A single direct requirement on a field can be moved into a typed per-path comparison. A nested or reused field gets no such rewrite. Incomplete paths remain subject to [three-valued evaluation](ontology-cli.md#run-a-decision). If a missing property has a compatible, source-backed alternative named like the logical field, `rebind` can be proposed. No threshold, source record or relationship is invented.
- Each group proposes changes to one binding in one decision. `focus_scope` identifies gaps introduced by the pending simulation or, if there are none for that binding, all triggering cases. `disagreements` compares verdicts by subject. `affected` lists verdict changes, new or removed gaps and warnings. `summary` and `decisions` include all checks, even unchanged ones. Compare known verdicts lost or reversed, passes with gaps, counterexamples, and changes outside the focus. Fewer unknowns alone do not establish correctness.
- Check `all_vs_any` when both modes are available. If they agree on every current verdict, `next_test` points to a synthetic witness or a need for more coverage. Identical results on a sample do not prove that the two policies are equivalent.
- Review `skipped` and `omitted_groups`. Up to eight binding groups are compared per call. Narrow proposal generation with `--decision NAME` and optionally `--field FIELD`. Every alternative still checks the entire workspace. `no_proposal` means no supported rewrite was identified in scope. Check `pending_effect.summary.total` for actual coverage. No model or network access is needed.

## Test a tie

In the example above, `keep` and `consensus` both return `unknown`. Would two identical approvals be enough? The CLI tries that case in memory. `keep` still requires a single path. `consensus` now passes. Conversely, if every observed review approves, `all_match` and `any_match` can agree until the CLI tests a mixed result.

Run these commands in the same shell. The sheet intentionally leaves `expected` blank and omits the options' verdicts.

```sh
questions="$P2O_HOME/questions.json"
p2o repair test "$comparison" --workspace audit --source-root "$d" \
  --selection "$selection" --json > "$questions"
jq '.items[] | {question, expected}' "$questions"
jq '.groups[].acceptance.pairs[] | select(.status != "observed")' "$comparison"
```

Each group in `p2o.rule-comparison.v2` includes `acceptance`. Read each pair's `status`.

| Status | Meaning |
| --- | --- |
| `observed` | At least one subject has different verdicts on the selected evidence, including any simulated pending records. |
| `counterexample` | The observed verdicts agree. Look up `witness_id` in `questions` to see a hypothetical case that separates them. |
| `unresolved` | Neither the observed subjects nor the generated cases distinguish this pair. Inspect `limitations` before drawing conclusions. |

The generator tests up to eight focused subjects per group in stable ID order and reports `omitted_subjects`. The original comparison still covers all subjects. Each test evaluates the whole decision for that subject. An unrelated veto can mask the difference between two conditions. The CLI never counts synthetic results as observed evidence.

Tests can remove paths, vary endpoint or edge properties, or exercise a competing field binding. For path cases, `inputs.values` gives the value on the first distinct owner and, where present, the value on all other owners. Null represents an omitted optional property. Numeric cases probe either side of a threshold and the exact value when representable. A closed enum cannot acquire an unlisted value. Two links to one object cannot assign conflicting values to its property. A schema-valid input is still hypothetical.

### Score independent expectations

Suppose the owner specifies that a rejection vetoes release, approval requires every review to approve, and absent or incomplete evidence otherwise leaves the answer unknown. This answer key implements **only that example requirement**. Use your own independent source of truth in a real workspace.

```sh
answers="$P2O_HOME/answers.json"
jq '(.items[]) |= (.expected = (
  if (.inputs.values | index(false)) != null then "failed"
  elif .inputs.paths == 0 or (.inputs.values | index(null)) != null then "unknown"
  else "passed" end))' "$questions" > "$answers"
p2o repair test "$comparison" --selection "$selection" --workspace audit \
  --source-root "$d" --answers "$answers" --json | jq '.results[] | {kind,status,checked,failures}'
```

Only `all_match` satisfies this example. Edit only `expected` in your own sheet. Use `passed`, `failed` or `unknown` for a business expectation. Leave `null` for an unanswered question. A partial sheet cannot pass. The comparison mode reports each option's failures without picking a winner. Add `--option FULL_OPTION_ID` to require complete answers for that group and exit with code 4 on a mismatch.

The CLI regenerates all cases and verifies the exact comparison, source digest, selection, revision and questions before scoring. Regenerate a sheet after any change. Older v1 comparisons remain reviewable but require a new comparison for tests. Keep answer sheets local alongside the selection. Neither preview nor testing records a preference, activates rules or writes synthetic records.

## Record a human choice

Keep the comparison and its selection outside Git and the source directory. Read the full option and its source examples. Only the reviewer should run the following commands, using the complete option ID and their own reason.

```text
p2o repair choose "$comparison" --selection "$selection" --workspace audit \
  --source-root "$d" --option FULL_OPTION_ID --reason "Reason for this choice"
p2o repair history --workspace audit --rules --json
p2o repair history --workspace audit --rules --id 1 --json
```

The terminal asks for a phrase tied to both IDs. Enter cancels. The CLI regenerates the comparison before and after confirmation and checks workspace history under the SQLite write lock. The local receipt records one choice per comparison and binding. It includes the rule edit, preview results and reviewer label. The label defaults to the local account and provides no identity verification.

A choice has **no activation effect**. Publication has its own confirmation. Review proposed evidence separately. A release changes the active revision or its review history, so regenerate stale selections before applying evidence.

## Publish a local rule version

Continue the conflicting reviews example above. A reviewer wants a rejection to veto approval. The two links are still under review. The test cases can describe both links while the active workspace contains neither. Publishing the decision leaves all proposed data edits pending separate review.

### Preview the decision and answers

An agent can prepare this preview. The option ID, comparison, selection and complete answer sheet must match. Every question for the selected binding needs an answer. Read the proposed definition and the independent expectations together.

```sh
option=$(jq -er '.groups[0].options[] | select(.kind == "all_match") | .option_id' "$comparison")
reason="Every review must approve. A rejection vetoes release."
p2o repair publish "$comparison" --selection "$selection" --answers "$answers" \
  --option "$option" --source-root "$d" --workspace audit --reason "$reason" \
  --dry-run --json > "$P2O_HOME/release-preview.json"
jq '{version, decision, added_questions, regression, active_impact, evidence_approved}' \
  "$P2O_HOME/release-preview.json"
```

Expect eight passing cases for `ready`, zero changes to live verdicts and `evidence_approved: false`. `has-project` still has no published questions. Review `questions`, `original` and `definition` in the preview. The current data can agree with several policies even when a mixed case would give different answers.

### Confirm in a terminal

Only the reviewer runs the following command. The CLI displays the exact release and asks for a phrase tied to its ID. Press Enter to cancel. It rereads the files, rechecks the comparison and tests, and verifies the reviewed state under the SQLite write lock. A different review, changed inputs or a failed write leaves the previous release active. The reviewer name is a local label. This workflow assumes a trusted local account.

```text
p2o repair publish "$comparison" --selection "$selection" --answers "$answers" \
  --option "$option" --source-root "$d" --workspace audit --reason "$reason"
p2o ontology releases --workspace audit --json
p2o ontology releases --workspace audit --version 1 --json
p2o ontology regress --workspace audit --version 1 --json
```

Each workspace numbers its own releases from 1. `release_id` covers the decision, original revision, tests, reason, reviewer and previous release ID. Even `keep` can publish new tests without changing the data snapshot. `ontology show` includes the latest rule release. A release detail shows newly added questions. Read `regression.suites` for the earlier versions it inherits.

### Catch a regression

After that first publication, try the competing “one approval suffices” rule. Run these commands in the same shell.

```text
jq '.groups[0].options[] | select(.kind == "any_match") | .changes' \
  "$comparison" > "$P2O_HOME/any.json"
p2o ontology impact "$P2O_HOME/any.json" --workspace audit --json | \
  jq '{live_changes: .summary.status_changed, regression}'
p2o ontology regress "$P2O_HOME/any.json" --workspace audit --json
```

The mixed case changes from `failed` to `passed`. The explicit regression command exits 4. Read `error.failures` on stderr for the original version, decision, question ID, scenario, subject and expected and actual verdicts. Removing the tested decision also fails. Previews such as `ontology impact`, `ontology apply --dry-run` and `repair compare` return their reports even on a mismatch. Check `regression.status` and `uncovered_decisions`. `no_tests` means the workspace has no published questions.

### Publish a passing follow-up

An edit to an already tested decision can inherit all earlier suites. Give `ontology publish` exactly one complete definition in `decisions`. This example only renames the rule.

```text
jq '{decisions: [.definition]} | .decisions[0].policy.rules[0].id = "approval_veto"' \
  "$P2O_HOME/release-preview.json" > "$P2O_HOME/rename.json"
p2o ontology publish "$P2O_HOME/rename.json" --workspace audit \
  --reason "Clarify the veto rule name" --dry-run --json
```

After inspection, the reviewer repeats that command without `--dry-run` to confirm. A direct `ontology apply` or rollback cannot replace a published decision. To restore an earlier definition, submit it as a new version and run the complete history. New answered comparisons can add suites. The CLI has no automatic exception for a changed business requirement.

Tests replay the original input snapshot with saved, isolated changes for each hypothetical question. They use the installed evaluator and report both its version and the one used at publication. The original source folder, answer files and generator are unnecessary for replay. Keep the workspace database private. Its test records may contain private IDs and field values. Application tags, external package approvals and evidence approvals have independent histories.
