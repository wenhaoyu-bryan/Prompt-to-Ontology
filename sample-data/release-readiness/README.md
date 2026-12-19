# Can this project publish another release?

[Commit a0f4aa7](https://github.com/wenhaoyu-bryan/Prompt-to-Ontology/commit/a0f4aa7d964f4c8195c251311f4697fe2756782e) passed [all four CI jobs](https://github.com/wenhaoyu-bryan/Prompt-to-Ontology/actions/runs/49062331475). All version files still said `0.4.1` and [v0.4.1](https://github.com/wenhaoyu-bryan/Prompt-to-Ontology/releases/tag/v0.4.1) had already shipped. The expected result is **blocked** with reason `version_already_released`. A documentation merge can legitimately leave the published version unchanged.

## Check the recorded evidence offline

Run from the project root with the [CLI installed](../../docs/cli.md). Use a new workspace name on first install. You can also check the directory directly with `--data sample-data/release-readiness` in place of `--workspace project`.

```sh
p2o package install sample-data/release-readiness --workspace project
p2o package test --workspace project
p2o check release-readiness --workspace project \
  --commit a0f4aa7d964f4c8195c251311f4697fe2756782e \
  --at 2026-12-14T06:00:00Z --json
```

The [manifest](p2o.json) selects the adapter. The [policy](policy.json) binds this repository, `main`, `ci.yml` and the four required check names. The [capture](evidence.json) records public inputs observed on December 14, 2026. The [expected result](expected.json) is optional and only compared during acceptance testing. A passing package test means the decision matched that expectation, even when the decision is `blocked`.

[Try an extra requirement](../../docs/decision-rules.md#check-an-additional-release-condition) in a disposable copy. The CLI reads optional `decision-rules.json` and reports rule outcomes alongside the protected checks. Collection carries these rules into the new package.

## Collect fresh evidence

This optional step needs network access and GitHub CLI (`gh`) with read access to the repository and its Actions runs. It uses GET requests to GitHub.com. Run it from a trusted checkout. Choose a new directory for each capture.

```sh
capture="$(mktemp -d)/release"
p2o collect github-release --package sample-data/release-readiness --output "$capture"
p2o package test "$capture"
sha=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["commit"])' "$capture/evidence.json")
p2o check release-readiness --data "$capture" --commit "$sha" --json
```

Inspect the result before running `p2o package replace "$capture" --workspace project`. A fresh capture omits the previous expected answer, so it reports `validation_only` until you supply a reviewed expectation. Collection leaves installed workspaces and GitHub unchanged. The capture is a local record of the observation. It has no GitHub signature. Recollect before acting.

The collector reads version files at the full SHA, checks the latest matching push run and its jobs for that attempt, reads tags and published releases, then checks the branch tip again. A changed tip, incomplete job page or failed API call aborts collection. The CLI does not collect workflow logs, secrets or release bodies.

## Interpret the outcome

| Outcome | Example | What to do |
| --- | --- | --- |
| `ready` | New stable version, version files agree, the captured head matches and required checks pass | Review the [release checklist](../../docs/releasing.md#maintainer-checklist) and use the normal release workflow |
| `blocked` | A failed job, changed branch head, inconsistent versions or an occupied tag | Inspect `failed_requirements`, fix the underlying problem or leave a released version alone |
| `unknown` | No matching main push run, a pending job or missing check result, with no known blocker | Inspect `missing_evidence` and collect again |
| Command error | Wrong repository binding, empty required-check configuration, missing commit or unavailable snapshot | Fix the input or select the correct workspace and pin |

A failed condition takes priority over missing evidence. The CLI retains both lists. `p2o check` exits zero for all three business outcomes. Automation must inspect `decisions[0].status`. The evidence includes the captured head, file versions, run URL and attempt, job IDs, tag object and published release URL where available.

The request time defaults to the current UTC time. It must be at or after capture. The answer describes that capture, even if the repository has since changed. For historical checks pass the original `--commit`, `--at`, `--snapshot-id` and `--evaluation-version` in the same workspace. A full commit SHA alone cannot identify a CI rerun.

## Scope

This package checks the standard automatic publication path for Prompt-to-Ontology. It reuses the [version and archive policy](../../backend/release_readiness/versions.py) from the release script. It also requires the policy's check names to match branch protection and each named job to succeed in the captured run. This conservative check can flag drift even when the workflow as a whole succeeded. Manual resets and prereleases require maintainer review.

This command has no publish action. Release intent, scope, upgrade tests, reviewer approval, write permissions and the final live checks in [Release](../../.github/workflows/release.yml) remain with maintainers and GitHub Actions.
