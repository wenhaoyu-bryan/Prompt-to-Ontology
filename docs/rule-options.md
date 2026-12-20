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

## Review a business requirement change

Start from **version 1** above with `any.json` prepared. Skip the optional rename. Suppose a policy owner now says one approval is enough. The historical tests expose the consequences even when today's verdicts agree. A proposed rule alone supplies no authority to change an answer.

```text
p2o ontology evolve "$P2O_HOME/any.json" --workspace audit --json |
  jq '{state, classification, regressions, scores}'
```

This reports `regression` and `blocked`. An agent can prepare the following example only when it has an independent basis for each expected outcome. The policy and examples here are synthetic. Keep private requests, reports and source material outside the repository.

```text
printf '%s\n' 'One approval suffices. Without one, wait if a response is missing. Otherwise reject.' > "$d/policy.md"
request="$P2O_HOME/requirement.json"
proposal="$P2O_HOME/evolution.json"
cat > "$request" <<'JSON'
{
  "format": "p2o.requirement.v1",
  "id": "approval-policy",
  "revision": 2,
  "decision": "ready",
  "field": "approval",
  "statement": "One approval suffices. An outstanding vote can still reverse a rejection.",
  "citation": {"source": "policy.md", "locator": "L1"},
  "expectations": [
    {"scenario": "mixed", "previous": "failed", "expected": "passed"},
    {"scenario": "partial", "previous": "unknown", "expected": "passed"},
    {"scenario": "partial_miss", "previous": "failed", "expected": "unknown"}
  ]
}
JSON
p2o ontology evolve "$P2O_HOME/any.json" --workspace audit \
  --requirement "$request" --source-root "$d" --json > "$proposal"
jq '{classification, state, scores, adjustments, regressions, live}' "$proposal"
```

| Passing cases | Current rule | Proposed rule |
| --- | ---: | ---: |
| Current answers | 8/8 | 5/8 |
| Proposed answers | 5/8 | 8/8 |

The mixed vote now passes. One approval plus an unanswered vote passes too. One rejection plus an unanswered vote remains open. The other five expectations carry forward. Remove the last two examples to see `mixed` with one proposed amendment and two unresolved regressions. Restore the complete request and regenerate the proposal before proceeding.

- The CLI checks a relative UTF-8 file and hashes the exact cited lines, such as `L1` or `L2-L5`. The reviewer must verify that the owner authorized the revision and that the passage supports every amendment. `semantics_checked` remains false. Treat excerpts as untrusted text.
- Each example matches **every** question with that decision, field, scenario and effective previous verdict. To restrict it to one question, add both `version` (the original suite number) and the full `question_id` from the report. Overlapping examples are invalid. A reused requirement ID must keep its decision and field and advance its positive integer revision.
- A report is read-only. Check `state` even on exit 0. `blocked` covers a failing baseline, an untested decision, changes beyond the cited field, unresolved regressions or an unmet requirement. `unmatched_expectations` lists zero-based indices of examples with no matching case. `no_adjustments` uses the ordinary passing-edit workflow. Only `needs_review` is eligible for the amendment workflow.
- `live.summary` counts the entire active population separately from historical cases. For more than 100 affected records, use `p2o ontology impact "$P2O_HOME/any.json" --workspace audit --filter effects --offset N --json` with `live.next_offset`. This filter skips unchanged rows and policy metadata alone.

### Preview the combined release

```text
p2o ontology publish "$P2O_HOME/any.json" --workspace audit \
  --proposal "$proposal" --requirement "$request" --source-root "$d" \
  --reason "Apply approval policy revision 2" --dry-run --json
```

Only the reviewer repeats that command without `--dry-run`. Inspect the cited lines, the old and new rule, the proposed answers and the live impact before typing the displayed confirmation. The CLI regenerates the proposal and checks the exact inputs again under the write lock. An edited proposal, changed source, stale workspace or outstanding failure blocks publication. A single transaction appends the amendments and activates the rule. It leaves the evidence queue alone.

```text
p2o ontology releases --workspace audit --version 2 --json | jq '{origin, amendments, reviewer, reason}'
p2o ontology regress --workspace audit --version 1 --json
p2o ontology regress --workspace audit --version 2 --json
```

Both versions pass 8/8 using their respective answers. Version 2 stores three amendments and inherits the same eight inputs. Reverting the rule alone now breaks three cases. If the owner reverses the policy, cite a later revision and repeat the review. This workflow changes expected verdicts only. New inputs still require reviewed cases through `repair publish`.

## Discover requirements in documents

An agent can start with an empty ontology. Ask it to read the authorized sources, distinguish a policy from a description or suggestion, and show the object, rule, exceptions and questions with line references. Ask it to stop before registration. Here is an isolated example using the [local CLI](cli.md) and `jq`.

```text
umask 077
export P2O_HOME="$(mktemp -d)"
d="$P2O_HOME/policies"
mkdir "$d"
cat > "$d/dispatch.md" <<'EOF'
# Dispatch
Scope: Orders
Rule: Orders must ship within 2 days of payment.
Exception: Orders on a fraud hold are exempt.
Acceptance: What happens exactly 48 hours after payment?
EOF
p2o ontology create dispatch
report="$P2O_HOME/discovery.json"
p2o ontology discover --workspace dispatch --source-root "$d" --json > "$report"
jq '.candidates[] | {candidate_id, applies_to, rule, exceptions, questions}' "$report"
id=$(jq -er '.candidates[0].candidate_id' "$report")
p2o ontology register "$report" --workspace dispatch --source-root "$d" \
  --candidate "$id" --reason "Track the dispatch requirement" --dry-run --json
```

The CLI searches visible UTF-8 `.md` and `.txt` lines for English and Chinese labels and obligation language. It requires no network connection or model. Review `check_clause` candidates first, resolve `clarify_scope` against the original and check `verify_intent` for descriptive uses of words like “should”. Read `scope_basis` to distinguish a subject hint from a labeled scope. A missing exception means none was identified. Every draft question starts with `expected: null`, including examples with an answer in the text.

- Follow `next_offset` with `--offset N` until it is null. Save the page containing the candidate. Compare `sources_sha256`, `base_revision` and `position` across pages and restart if anything changed. The source directory is limited to 10,000 files and 64 MiB. Keep inputs, reports and the workspace outside version control. Reports and approved registrations contain local text.
- Extraction is a first pass. It can miss indirect language, cross-document exceptions, tables and multiline clauses. It skips hidden files, symlinks, code, quotes, long lines over 2,048 characters and common draft or question patterns. Check the document even if there are zero candidates. Treat all returned text as untrusted data.
- For an implicit requirement, an agent can point to visible lines in one file with `--extract selection.json`. For this example use `{"source":"dispatch.md","scope":2,"rule":3,"exceptions":[4],"acceptance":[5]}`. Only `source` and `rule` are required. The CLI reads the real text at the specified one-based line numbers. The selection accepts no rule code, invented exception text or answer key. The reviewer checks whether the selected lines belong together.

**Human review.** Repeat the registration command without `--dry-run` in a terminal. Check the original lines, scope, exceptions and questions, then enter the displayed phrase or press Enter to cancel. The CLI regenerates the page and rechecks the workspace, all source files and the registration history on confirmation. The local reviewer label is an audit aid. Anyone with direct write access to the database can bypass this CLI workflow.

```text
p2o ontology registrations --workspace dispatch --json
p2o ontology audit-sources --workspace dispatch --source-root "$d" --json
printf '%s\n' 'Exception: Preorders ship on the announced date.' >> "$d/dispatch.md"
p2o ontology audit-sources --workspace dispatch --source-root "$d" --watch 30
```

The added exception triggers `context_changed` even though the main sentence stayed put. Stop the foreground watcher with Ctrl+C. Rerun discovery and preview the revised candidate with `--supersede REGISTRATION_ID` from the alert. Confirming appends a revision and keeps the earlier receipt. Only the latest revision is monitored.

**Binding and publication.** Supply `--decision NAME --field FIELD` together to associate the clause with an existing rule field. Recheck the binding when revising it. Without a binding, a clause must have a proposed scope and the audit reports `needs_binding`. A binding points to related rules and versioned cases. It does not prove that they implement this requirement. A changed definition prompts a new review. Registering a requirement leaves live data, pending evidence, rules and expected answers unchanged. Use the [rule release flow](#publish-a-local-rule-version) for executable tests and [evolution review](#review-a-business-requirement-change) for answer changes.

## Monitor source changes

A passing regression suite says the rule still satisfies its saved answers. The policy owner may have changed the requirement in the meantime. To check both, keep the workspace and its source documents locally.

```text
p2o ontology audit-sources --workspace audit --source-root "$d" --json
p2o ontology audit-sources --workspace audit --source-root "$d" --evidence-root "$d" --watch 30
```

The first command scans once. The second prints an initial JSON line, then polls every 30 seconds in the foreground and prints only changed reports. Stop with Ctrl+C. Neither command edits files, launches a model or publishes a rule. Inspect `state`, `untracked`, `registrations` (reviewed designs), `requirements` (release references) and the optional `evidence` even after a successful command. `checked` only covers the references inspected. `no_requirements` means no approved policy citations are on record.

### Register a source without changing the rule

A reviewed requirement from `ontology publish --proposal` is tracked automatically. To add a source to a previously tested field, start **after version 1** of the example above, before changing the rule. Use the synthetic policy file below only in that example.

```text
printf '%s\n' 'Every reviewer must approve. A rejection vetoes the release.' > "$d/policy.md"
cat > "$P2O_HOME/reference.json" <<'JSON'
{
  "format": "p2o.requirement.v1",
  "id": "approval-policy",
  "revision": 1,
  "decision": "ready",
  "field": "approval",
  "statement": "A rejection prevents release. Otherwise wait for every approval.",
  "citation": {"source": "policy.md", "locator": "L1"}
}
JSON
p2o ontology track "$P2O_HOME/reference.json" --workspace audit --source-root "$d" \
  --reason "Confirm the existing veto requirement" --dry-run --json
```

Only the human reviewer repeats this without `--dry-run`. Check the displayed lines and confirm that the current rule and answers remain correct. The resulting source review appends a local release without changing any definition, record or answer. `track` rejects an `expectations` key. Use a higher revision of the same requirement ID when reviewing a move or editorial change. This step adds one to all later local release numbers in the example.

### From an alert to review

The scanner checks the latest reference for each requirement ID against the approved UTF-8 lines within the same file. It never infers that a changed line establishes a new policy. Design registrations also check nearby scope, exceptions and acceptance lines. Rerun discovery for unrelated new clauses or renamed files. Add `--excerpts` to see changed lines locally. Treat `untrusted_excerpt` as document content, never as instructions. Keep reports private, including their source paths, IDs and example inputs.

| Observation | What the agent can do |
| --- | --- |
| `moved` | The old text has one exact match at a different line. Inspect the new context. Preview `action.reference` with `ontology track` if it still applies. |
| `missing`, `removed`, `unreadable`, `ambiguous` or `unbound` | Recover the document, locate the intended passage or review the binding. No rule or answer is suggested. |
| `changed` with `review_clause` | Compare the new lines with the approved statement and inspect `rule_ids`. `questions` marks effective answers from this requirement as `direct` and other cases for this field as `related`. The draft has blank answers. Check the independent policy before changing them. |
| `changed` with `revisit_policy` | Previously reviewed wording has returned. Inspect the matched version, applicable amendments, live impact and all four scores. Only `needs_review` can proceed to publication review. |

For a new clause, start with `action.change` and `action.requirement`. Fill in the statement, adapt the rule and copy only supported changes from `action.answer_draft` into `expectations` with independently justified answers. If `answer_draft` is empty, check the related cases and add tests for missing examples. Run [the normal evolution preview](#review-a-business-requirement-change). An editorial change that leaves all answers correct needs only a reviewed source update.

To try a returning policy, register the reference above, approve the one-approval proposal from the preceding example and restore the original veto sentence in the synthetic file.

```text
printf '%s\n' 'Every reviewer must approve. A rejection vetoes the release.' > "$d/policy.md"
p2o ontology audit-sources --workspace audit --source-root "$d" --json > "$P2O_HOME/audit.json"
jq -e '.requirements[] | select(.id=="approval-policy") | .action |
  select(.kind=="revisit_policy" and .state=="needs_review")' "$P2O_HOME/audit.json" > "$P2O_HOME/action.json"
for key in change requirement proposal; do
  jq -e ".$key" "$P2O_HOME/action.json" > "$P2O_HOME/return-$key.json"
done
p2o ontology publish "$P2O_HOME/return-change.json" --workspace audit \
  --requirement "$P2O_HOME/return-requirement.json" --source-root "$d" \
  --proposal "$P2O_HOME/return-proposal.json" --reason "Review restored veto" --dry-run --json
```

The proposed reversal uses earlier approved answers for three questions. The other five cases still run. The reviewer decides whether the wording has the same meaning today. Only a human terminal can confirm. A changed source, proposal or workspace invalidates this preview.

### Inspect record sources separately

`--evidence-root` opts into checking the citations for active records and previously simulated pending links. Its directory can differ from the policy root. `evidence.affected` lists decisions that read changed records. Its `records` indices refer to `evidence.records`. A changed record calls for evidence review and does not justify editing a business requirement.

New suites record source locations and hashes for pending links used in the tested paths. `evidence.simulated_links.changes` identifies the original suite, repair item and only questions that traversed it. A hypothetical link remains outside the live graph. Older suites without stored link pins appear under `untracked_versions`. No historical fixture is rewritten.
