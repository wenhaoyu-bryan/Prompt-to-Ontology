# Project website

The GitHub Pages site has an English homepage and a Chinese edition at `zh/`. The read-only workspace lets visitors explore the Retail Returns model, source files, objects, graph and rules. The graph links a policy version to an order, an order line and fulfillment events. An evidence path highlights the records cited by one decision. The Pet Food tour opens the [archived product captures](../media/README.md) separately.

The default setup tab uses the public `codex/release-readiness-p4` CLI preview. Changing the selected order updates its command, time and expected result under the current policy. The browser-only 21-day draft stays separate. Compare decision fields and evidence IDs. The CLI preview excludes demo questions from its snapshot identity, so the IDs differ. The web and MCP tabs use `main`. Before deleting the preview branch, change the two README quick starts, the setup template and the CLI guide link to the released source.

## Preview locally

From the repository root, use Python 3.11 or newer with the site dependencies installed in a virtual environment.

```sh
python3 -m pip install -r site/requirements.txt
python3 site/build.py
python3 -m http.server 4173 --bind 127.0.0.1 --directory site/dist
```

Open <http://127.0.0.1:4173/>. The Chinese edition is at <http://127.0.0.1:4173/zh/>. Switching languages preserves the workspace view, selected order line, graph scope, policy and setup tab. The graph opens in overview on desktop and focuses on one decision on small screens.

A build pins source links to its Git revision. For a branch-only preview with unchanged sample records and evaluator, use `python3 site/build.py --source-ref origin/main` so the evidence URLs resolve on GitHub. The build checks the cited source and evaluator files against that revision.

## Verify the example

```sh
node --check site/assets/site.js
node --check site/assets/workspace.js
python3 -m unittest discover -s site -p 'test_*.py'
```

The builder runs the [Retail Returns evaluator](../backend/retail_returns/service.py) against the effective policy and a 21-day draft for `RET-02`. It reads the sample inputs and question timestamps from [sample-data/retail-returns](../sample-data/retail-returns/). Tests use the published answers as expectations. The graph uses the policy selected by the evaluator. Orders, order lines and events are linked by their source IDs. Rule-to-case links come from `rules.json` and `questions.json`. The browser displays precomputed results and cited records without changing the underlying policy. A visitor can use the example without Docker, a login or a model key.

For a manual check, select `LINE-B`. Switching from the 14-day policy to the 21-day draft should change the decision from expired to eligible and keep the `EV-B-DEL` delivery reference. The impact summary above the results identifies the changed decision, and the mode switch is labeled as preview-only. Select `LINE-C` to check that the evidence path identifies the missing delivery in both scenarios. Its shipment is visible in the overview.

## Publish to GitHub Pages

1. In the repository's **Settings → Pages**, select **GitHub Actions** as the build and deployment source. [GitHub Pages publishing sources](https://docs.github.com/en/pages/getting-started-with-github-pages/configuring-a-publishing-source-for-your-github-pages-site)
2. Once this branch is accepted and merged, use the [Project website workflow](../.github/workflows/pages.yml) on `main`. A push that changes website inputs builds and deploys the site. You can also run the workflow manually on `main`. Pull requests build and validate the site.
3. Confirm that the [English homepage](https://wenhaoyu-bryan.github.io/Prompt-to-Ontology/) and [Chinese homepage](https://wenhaoyu-bryan.github.io/Prompt-to-Ontology/zh/) open, then set that homepage URL in the repository's **About → Website** field. Add links to the two READMEs only after confirming both published URLs.

The deploy job publishes `site/dist` with its two pages and selected static assets. The application and local MCP service are started separately with Docker Compose. The website is deployed independently of the application's release tags.
