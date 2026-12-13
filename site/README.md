# Project website

The GitHub Pages site has an English homepage and a Chinese edition at `zh/`. The interactive Retail Returns example shows decisions computed at build time from the bundled sample. The Pet Food walkthrough uses the [archived product captures](../media/README.md).

## Preview locally

From the repository root, use Python 3.11 or newer with the site dependencies installed in a virtual environment.

```sh
python3 -m pip install -r site/requirements.txt
python3 site/build.py
python3 -m http.server 4173 --bind 127.0.0.1 --directory site/dist
```

Open <http://127.0.0.1:4173/>. The Chinese edition is at <http://127.0.0.1:4173/zh/>. The demo preserves the selected order and policy when you switch languages.

A build pins source links to its Git revision. For a branch-only preview with unchanged sample records and evaluator, use `python3 site/build.py --source-ref origin/main` so the evidence URLs resolve on GitHub. The build checks the cited source and evaluator files against that revision.

## Verify the example

```sh
node --check site/assets/site.js
python3 -m unittest discover -s site -p 'test_*.py'
```

The builder runs the [Retail Returns evaluator](../backend/retail_returns/service.py) against the effective policy and a 21-day draft for `RET-02`. It reads the sample inputs and question timestamps from [sample-data/retail-returns](../sample-data/retail-returns/). Tests use the published answers as expectations. The browser displays those results and the cited records. A visitor can use the example without Docker, a login or a model key.

## Publish to GitHub Pages

1. In the repository's **Settings → Pages**, select **GitHub Actions** as the build and deployment source. [GitHub Pages publishing sources](https://docs.github.com/en/pages/getting-started-with-github-pages/configuring-a-publishing-source-for-your-github-pages-site)
2. Once this branch is accepted and merged, use the [Project website workflow](../.github/workflows/pages.yml) on `main`. A push that changes website inputs builds and deploys the site. You can also run the workflow manually on `main`. Pull requests build and validate the site.
3. Confirm that the [English homepage](https://wenhaoyu-bryan.github.io/Prompt-to-Ontology/) and [Chinese homepage](https://wenhaoyu-bryan.github.io/Prompt-to-Ontology/zh/) open, then set that homepage URL in the repository's **About → Website** field. Both READMEs link to their matching edition.

The deploy job publishes `site/dist` with its two pages and selected static assets. The application and local MCP service are started separately with Docker Compose. The website is deployed independently of the application's release tags.

## Artwork

The [arc desk lamp](assets/arc-desk-lamp.webp) illustrates a synthetic sample item. It was created with the built-in ImageGen tool and exported to WebP. The product screenshots are the recorded views in `media/`.

<details>
<summary>Image prompt</summary>

A single deep cobalt-blue arc desk lamp for an open-source ontology website's synthetic retail returns case. Isolated on a genuinely transparent background, square-ish 4:5 editorial product photo with the entire lamp fully visible including a thin circular blue base at lower right, slender deeply curved stem arcing to the left, and a wide domed blue enamel shade facing down-left. Three-quarter front-side view, roughly level with the midpoint of the stem. Soft daylight delineates subtle steel texture and a dim warm cream interior to the shade. Grounded believable real materials, industrial design catalogue photography with clean contours. The lamp visually occupies the central 80%, with a little transparent breathing room, thread no longer than the base footprint. One object only. No other objects, people, text, logos, writing, graphic connectors or diagrams, floating shadows, hard floor, backdrop, edge decoration, or colored panel.

</details>
