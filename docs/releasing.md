# Release process

GitHub Releases are versioned snapshots of the application and its bundled demos, including Retail Returns and Pet Food. They do not certify production readiness or cross-domain behavior.

## Version policy

- `VERSION`, `frontend/package.json`, and both root version fields in `frontend/package-lock.json` carry the same version without the `v` prefix. The frontend settings screen and FastAPI metadata read these values.
- The active release series restarts with the Retail Returns preview at `v0.4.0`. [Release history](release-history.md) records the original series. While the public contracts are evolving, use Minor for new capabilities or compatibility changes and Patch for compatible fixes. Record migrations for breaking changes. Use `1.0.0` only after the supported API, schema, and file contracts are documented, tested, and stable.
- Published tags in the active series are fixed. **Protect version release tags** prevents updating or deleting `v*` tags. The reviewed migration below defines exactly which original tags can be archived and their numbers reclaimed.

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

## One-time v0.4.0 cutover

The [historical tag manifest](../scripts/legacy-release-tags.json) records the original tag objects. Validation distinguishes the original refs from the active series by their exact Git object IDs. The first active release requires all corresponding `archive/v*` refs to match the manifest.

1. Review this migration and the [new release notes](releases/v0.4.0.md). Verify the backup of the historical releases, attached media, and Git bundle. Wait for the migration PR and the resulting `main` commit to pass CI.
2. Move the original GitHub Release for `v0.4.0` to `archive/v0.4.0`. Verify it resolves to the original Pet Food commit and retains its notes. The releases and download links for `v0.3.1` and `v0.6.0` stay on their original tags.
3. Confirm the original `v0.4.0` ref still matches the manifest. Temporarily exclude only that ref from **Protect version release tags**, remove the original ref, and restore the protection. Tag creation is permitted with protection active. Verify the workflow sees the exact tag as vacant and the archived tag as unchanged.
4. Dispatch **Release** from `main` with version `0.4.0` and **Approve the one-time v0.4.0 release** checked. Verify that the new tag points to the CI-tested commit, that Latest is the new Release, that the archived Release and historical downloads still work, and that tag protection is active. Existing CI runs remain attached to their original commits.

Prepare Release skips a proposal if the planned number is occupied by an original label such as `v0.5.0`. After separately approving and archiving that original Release, rerun Prepare Release. Move and verify any linked media before reclaiming its number. An archived alias alone does not free an occupied label.

## Scope

The workflows create version-file changes, a Git tag, and a GitHub Release. They do not deploy a hosted app, publish npm/PyPI packages, or push a container registry image. GitHub provides source archives on the Release page.
