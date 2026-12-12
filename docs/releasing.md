# Release process

Merge small, focused PRs as they are ready. Publish a version when there is a user-visible fix or capability worth announcing. Maintainers decide when to ship by merging the separate `codex/release-next` PR. A release covers the app and its bundled demos, including Retail Returns and Pet Food.

## Version policy

The current series began with the Retail Returns preview at `v0.4.0`. The project uses [Semantic Versioning](https://semver.org/) with the following conventions during initial development. Reserve `1.0.0` for documented, tested and stable API, schema and file contracts.

| PR impact | Decision | Example after `v0.4.0` |
| --- | --- | --- |
| None | Documentation, tests, version metadata or internal refactoring with unchanged external behavior | Keep `v0.4.0` |
| Patch | A fix that clients following the published contract can adopt without changes | `v0.4.1` |
| Minor | New capabilities, significant workflow changes or changes to supported APIs, data formats or runtime schemas in `0.x` | `v0.5.0` |

Use `vX.Y.Z` for active releases and `archive/vX.Y.Z` for historical source. Keep published tags fixed under the **Protect version release tags** rule. The release PR synchronizes `VERSION`, `frontend/package.json` and both root version fields in `frontend/package-lock.json` without the `v` prefix. The frontend settings and FastAPI metadata read the application version.

Track the application version separately from the evaluation code, policy and mapping versions. A packaging change alone leaves the versions recorded in historical evidence unchanged.

## Decide the version for every feature PR

Keep all three options in the [PR template](../.github/pull_request_template.md) and select one, including **None** for a version-only release PR. [CI](../.github/workflows/ci.yml) checks the selection. Reviewers verify the impact against the last active release. Branch names and commit subjects do not determine the version.

For stricter input validation or a changed error response, compare the released documentation, schema, examples and supported clients. Record a before-and-after case. Enforcing a documented requirement can be a Patch. Removing a supported input or changing a promised response requires Minor in `0.x` and migration instructions. Document any affected callers even if they relied on undocumented behavior.

The [planner](../scripts/release_automation.py) takes the highest impact across PRs merged since the active tag for `VERSION`. Two patches still produce a single patch increment. A Minor in the same batch takes precedence. A batch containing only None produces no new version.

## Automated release path

1. After an ordinary PR merges, successful push CI on the current `main` commit triggers [Prepare Release](../.github/workflows/prepare-release.yml). It looks for the active tag, calculates the next version and creates or updates one `codex/release-next` PR when a bump is due.
2. For a bot-created or updated PR, approve the [workflow run](https://docs.github.com/en/actions/how-tos/write-workflows/choose-when-workflows-run/trigger-a-workflow) when GitHub prompts. This starts CI. Merging the version PR remains a separate decision. Further merges can change the proposal, so recheck its scope and checks on the latest revision.
3. Once the version PR merges, [Release](../.github/workflows/release.yml) verifies successful push CI on the exact commit still at the tip of `main`, matching version files and an available, newer tag. It publishes the tag and GitHub Release. Stable releases become Latest. Keep `main` steady until publication finishes. If it advances, recheck the actual release commit and included changes.

## Maintainer checklist

1. **Scope and notes.** Compare the release candidate with the previous active tag on GitHub. If the local clone predates the reset, use `git ls-remote --tags origin` to check the remote tag and compare by commit ID. Review each included PR and its impact. Summarize what changed for users, any upgrade steps and the scenarios verified. The normal workflow generates a change list from GitHub history. Review the published notes and add the summary if needed.
2. **Upgrade.** Start the candidate. For storage, rule or MCP changes, test with an isolated copy of data from the previous release. Reopen an existing evidence link. Compare current and pinned Web/MCP decisions, policy, deadline, evidence IDs, snapshot ID and evaluation version. Check missing evidence and any documented limits on historical recalculation. [Retail Returns checks](retail-returns-mcp.md#recalculate-from-historical-inputs)
3. **Publication.** Require the [four PR checks](../CONTRIBUTING.md#open-a-pull-request) on the current version PR before merging. After publication, compare the remote tag's commit with the successful `main` push CI commit. Verify the Release page, Latest for a stable release, source downloads and any promised attachments.
4. **Recovery.** For a transient preparation failure, retry **Prepare Release** on `main`. If publication failed before tag creation, verify the current commit, version files and CI before retrying **Release**. If the tag exists but the Release is missing, verify the tag target and successful CI, then publish only the missing Release against that tag with [`gh release create --verify-tag`](https://cli.github.com/manual/gh_release_create). Stop on a mismatch. For a defect in published code, document the impact and ship a corrected version under a new tag.

The manual **Release** workflow takes a version without `v`. A suffix such as `-alpha.1` requires the prerelease checkbox. The one-time numbering reset option belongs only to the original migration.

## Historical numbering and recording links

The current series began with the [Retail Returns v0.4.0 preview](https://github.com/wenhaoyu-bryan/Prompt-to-Ontology/releases/tag/v0.4.0). The [historical tag manifest](../scripts/legacy-release-tags.json) records each original tag object. The release scripts use those objects to distinguish historical tags from the active series.

The original Pet Food release and source for `v0.4.0` are at `archive/v0.4.0`. The historical workflow recording is attached to [`archive/v0.6.0`](https://github.com/wenhaoyu-bryan/Prompt-to-Ontology/releases/tag/archive/v0.6.0). The two earlier videos and English subtitles are attached to [`archive/v0.3.1`](https://github.com/wenhaoyu-bryan/Prompt-to-Ontology/releases/tag/archive/v0.3.1).

Prepare Release skips a proposal if the planned number is occupied by a historical tag. The [release history](release-history.md) explains the milestones and links to the original recordings.

## Scope

The workflows update version files and publish a Git tag and GitHub Release with source archives. Hosting, package publication, container distribution and extra file uploads are separate tasks.
