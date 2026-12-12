# Release process

GitHub Releases are versioned snapshots of the application and its bundled demos, including Retail Returns and Pet Food. They do not certify production readiness or cross-domain behavior.

## Version policy

- `VERSION`, `frontend/package.json`, and both root version fields in `frontend/package-lock.json` carry the same version without the `v` prefix. The frontend settings screen and FastAPI metadata read these values.
- The active release series restarts with the Retail Returns preview at `v0.4.0`. [Release history](release-history.md) records the original series. While the public contracts are evolving, use Minor for new capabilities or compatibility changes and Patch for compatible fixes. Record migrations for breaking changes. Use `1.0.0` only after the supported API, schema, and file contracts are documented, tested, and stable.
- Use an unprefixed `vX.Y.Z` tag for each active release and an `archive/vX.Y.Z` tag for historical source. Keep published tags fixed. **Protect version release tags** prevents updating or deleting release tags.

## Decide the version for every feature PR

Every PR must select exactly one release impact in the [PR template](../.github/pull_request_template.md). CI checks the selection on PR creation, updates, and body edits. The version covers the whole repository, including the UI, API, runtime schemas, and sample-data contracts.

| Impact | Use when | Next version after `v0.4.0` |
| --- | --- | --- |
| None | Documentation, tests, release metadata, or internal maintenance with no user-visible change | No version change |
| Patch | Compatible fix to released behavior | `0.4.1` |
| Minor | New capability, meaningful UI/workflow change, or a compatibility change in `0.x` | `0.5.0` |

A `0.x` breaking change is Minor and must explain the migration. The highest impact among merged PRs since the latest tag determines the next version. Several PRs can share one release. A PR marked None is included in the eventual snapshot but does not cause a release on its own.

## Automated release path

1. Merge a feature PR through the protected `main` branch after its four required checks pass.
2. When the `main` **push** CI run succeeds, **Prepare Release** checks that the tested commit is still current, finds merged PRs since the latest tag, and creates or updates one `codex/release-next` PR. It updates `VERSION` and both frontend package files together. If there is no Patch or Minor impact, it does nothing.
3. GitHub puts the PR-triggered CI run for a `GITHUB_TOKEN`-created PR in an approval-required state. A maintainer must approve that run, review the release contents, wait for the four required checks, and merge the version PR through normal branch protection. A branch-only CI run does not satisfy this PR gate.
4. When the version PR's `main` **push** CI run succeeds, **Release** verifies that the commit is still current `main`, all version files match, the tag is vacant and newer than the active series, and CI passed on that exact commit. It creates the protected `vX.Y.Z` tag and a GitHub Release with generated notes. A normal release becomes Latest.
5. Read back the Release and tag target. If publication fails after tag creation, inspect the partial state before retrying; never retarget an existing tag.

The version PR remains a deliberate merge gate. Feature PR merges do not push version commits directly to protected `main`. This also avoids version-file conflicts between parallel feature branches. To retry preparation after a transient failure, run **Prepare Release** manually on `main`. The existing **Release** manual workflow is a fallback and accepts a version without `v`; a suffix such as `-alpha.1` requires its prerelease checkbox.

## Historical numbering and recording links

The current series began with the [Retail Returns v0.4.0 preview](https://github.com/wenhaoyu-bryan/Prompt-to-Ontology/releases/tag/v0.4.0). The [historical tag manifest](../scripts/legacy-release-tags.json) records each original tag object. The release scripts use those objects to distinguish historical tags from the active series.

The original Pet Food release and source for `v0.4.0` are at `archive/v0.4.0`. The historical workflow recording is attached to [`archive/v0.6.0`](https://github.com/wenhaoyu-bryan/Prompt-to-Ontology/releases/tag/archive/v0.6.0). The two earlier videos and English subtitles are attached to [`archive/v0.3.1`](https://github.com/wenhaoyu-bryan/Prompt-to-Ontology/releases/tag/archive/v0.3.1).

Prepare Release skips a proposal if the planned number is occupied by a historical tag. The [release history](release-history.md) explains the milestones and links to the original recordings.

## Scope

The workflows create version-file changes, a Git tag, and a GitHub Release. They do not deploy a hosted app, publish npm/PyPI packages, or push a container registry image. GitHub provides source archives on the Release page.
