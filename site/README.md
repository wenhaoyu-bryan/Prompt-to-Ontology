# Project website

The English homepage and Chinese edition at `zh/` use the same read-only examples. No account, Docker, model key or backend is required to try them.

- [Project delivery](../sample-data/project-records/) opens at `#playground`. The **pilot** menu switches examples. Use **Overview** to inspect verified citations, **Graph** to follow a decision, and **Changes** to compare any pair of sample snapshots. **Ask your agent** prepares a local reproduction prompt. **Copy for agent** exports the selected record, result, versions, source and a pinned link as JSON.
- [Retail Returns](../sample-data/retail-returns/) opens at `#demo`. Select an order and follow **View in graph** to the retail model, source files and rules at `#workbench`. The [Pet Food tour](../media/README.md) uses archived screenshots.
- The quick start offers a temporary local pilot workspace, the current policy check for the selected order, and setup for the web app and Retail Returns MCP. Only the local tools create workspaces. The page never contacts an agent or changes a policy.

## Preview locally

From the repository root, use Python 3.11 or newer with the site dependencies installed in a virtual environment.

```sh
python3 -m pip install -r site/requirements.txt
python3 site/build.py
python3 -m http.server 4173 --bind 127.0.0.1 --directory site/dist
```

Open <http://127.0.0.1:4173/>. The Chinese edition is at <http://127.0.0.1:4173/zh/>. Switching languages preserves the workspace view, selected order line, graph scope, policy and setup tab. The pilot graph starts with the decision path. Choose **All objects** to see the unassigned attendee.

A build pins source links to its Git revision. For a branch-only preview with unchanged sample records and evaluator, use `python3 site/build.py --source-ref origin/main` so the evidence URLs resolve on GitHub. The build checks the cited source and evaluator files against that revision.

## Verify the example

```sh
node --check site/assets/pilot.js
node --check site/assets/site.js
node --check site/assets/workspace.js
python3 -m unittest discover -s site -p 'test_*.py'
```

The builder runs [pilot.py](pilot.py) in a child process with a temporary `P2O_HOME`. It creates a disposable SQLite workspace with the CLI engine, verifies the cited Markdown lines, and computes comparisons in both directions at a fixed time. Both changes start from the same approved project. Only public sample records and calculated results are included in the build. Local databases are never published.

Check the following after changing the workspace UI.

1. Switch between **Approved**, **Rejected** and **Missing link**. The results should be passed, failed and unknown. The last case keeps A1 and removes R4.
2. In **Changes**, compare Approved to Missing link. Only the earlier version has R4 evidence. Its source should open `brief.md` line 7. **View in graph** should show the earlier version. The rejected version cites `reassessment.md` line 3.
3. Open a copied link in the other language and verify the two snapshot IDs. Unavailable IDs must surface an error. Confirm that **Copy for agent** uses the inspected side.
4. Check the graph and evidence panel on a phone and desktop. Verify that the **Pilot CLI** example reproduces both changes in a clean checkout.

The builder runs the [Retail Returns evaluator](../backend/retail_returns/service.py) against the effective policy and a 21-day draft for `RET-02`. It reads the sample inputs and question timestamps from [sample-data/retail-returns](../sample-data/retail-returns/). Tests use the published answers as expectations. The graph uses the policy selected by the evaluator. Orders, order lines and events are linked by their source IDs. Rule-to-case links come from `rules.json` and `questions.json`. The browser displays precomputed results and cited records without changing the underlying policy. A visitor can use the example without Docker, a login or a model key.

For a manual check, select `LINE-B`. Switching from the 14-day policy to the 21-day draft should change the decision from expired to eligible and keep the `EV-B-DEL` delivery reference. The impact summary above the results identifies the changed decision, and the mode switch is labeled as preview-only. Select `LINE-C` to check that the evidence path identifies the missing delivery in both scenarios. Its shipment is visible in the overview.

## Publish to GitHub Pages

1. In the repository's **Settings → Pages**, select **GitHub Actions** as the build and deployment source. [GitHub Pages publishing sources](https://docs.github.com/en/pages/getting-started-with-github-pages/configuring-a-publishing-source-for-your-github-pages-site)
2. Once this branch is accepted and merged, use the [Project website workflow](../.github/workflows/pages.yml) on `main`. A push that changes website inputs builds and deploys the site. You can also run the workflow manually on `main`. Pull requests build and validate the site.
3. Confirm that the [English homepage](https://wenhaoyu-bryan.github.io/Prompt-to-Ontology/) and [Chinese homepage](https://wenhaoyu-bryan.github.io/Prompt-to-Ontology/zh/) open, then set that homepage URL in the repository's **About → Website** field. Keep both README demo links pointed at the Retail Returns example.

The deploy job publishes `site/dist` with its two pages and selected static assets. The application and local MCP service are started separately with Docker Compose. The website is deployed independently of the application's release tags.
