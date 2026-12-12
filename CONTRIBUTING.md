# Contribute to Prompt-to-Ontology

[中文指南](CONTRIBUTING.zh-CN.md)

Start with an [issue](https://github.com/wenhaoyu-bryan/Prompt-to-Ontology/issues) for a larger feature or an unclear behavior. For a small fix, open a focused pull request (PR).

## Repository map

| Path | Responsibility |
| --- | --- |
| `frontend/` | React and Vite app. Compose routes in `src/pages/`, put feature UI in `src/components/`, and use the existing API clients and providers. Shared product copy lives in `src/i18n/locales/`. |
| `backend/` | FastAPI, ontology workflows, storage, and MCP. Use a capability module for new business logic and register its router in `main.py`. |
| `ontology/` and `sample-data/` | Runtime ontology definitions and public inputs or acceptance cases. Keep SQLite files, Neo4j data, and generated state in the local runtime. |
| `docs/`, `media/`, and `scripts/` | Product and developer documentation, public recording assets, and repository-wide automation. |

Retail Returns stores versioned inputs in SQLite. Its MCP server is a separate Compose process from the same backend image and calls the FastAPI eligibility endpoint. The Pet Food workbench reads its YAML definitions from `ontology/pet_food/` and uses Neo4j for graph instances. See the [MCP contract](docs/retail-returns-mcp.md#tool-contract) and [ontology kernel](docs/ontology-kernel.md).

## Run locally

With Git and Docker Compose v2, run the following from the repository root:

```bash
cp .env.example .env
docker compose up --build --wait -d
```

Open <http://localhost:5173> and sign in with `demo` / `demo`. The API runs at <http://localhost:8765>. Pet Food seeds on first startup by default, and the bundled flows are available without an LLM key. Run `docker compose down` to stop the stack and retain local data. [Docker setup](docs/local-docker-setup.md)

For frontend hot reload, start only the dependencies with `docker compose up --build --wait -d neo4j backend`. If the Compose frontend is already running, stop it with `docker compose stop frontend`. Then run `npm ci` and `npm run dev` in `frontend/` with Node.js 20. The Vite proxy defaults to the local API port 8765. For a custom backend port, set `VITE_API_TARGET` when starting Vite.

## Verify changes

| Change | Check |
| --- | --- |
| Backend logic or API | Add focused coverage in `backend/tests/` when behavior changes. With Compose running, use `docker compose exec -T backend python -m unittest discover -s tests`. CI uses Python 3.11 and also runs scenario checks in `backend/scripts/`. |
| Graph writes, mappings, or rules | Run the relevant Neo4j integration check on disposable data. Report the source records, expected objects or relationships, and actual result. |
| Retail Returns, evidence, or MCP | Verify the bundled dataset with `python3 sample-data/retail-returns/verify.py`. When the contract changes, check that Web and MCP agree on decision, evidence, snapshot ID, and evaluation version. Cover missing evidence and historical inputs where relevant. |
| Frontend | In `frontend/`, use Node.js 20, then run `npm ci`, `npm run build`, `npx playwright install chromium`, and `npm run test:smoke -- --workers=1`. Keep the app running for Playwright. Set `PLAYWRIGHT_BASE_URL` if the frontend port differs from 5173. |

Use public or synthetic fixtures. Keep keys, private material, and local runtime state out of Git. New public files in `docs/` may need an explicit exception in `.gitignore`. [CI configuration](.github/workflows/ci.yml)

## Open a pull request

1. Branch from the latest `main` and keep the PR focused on one change. State what changes for users, how you verified it, and any migration required for existing API clients or saved data.
2. For UI changes, follow the [design system](DESIGN.md), update shared English and Chinese copy together, and attach a screenshot or short recording of the affected flow.
3. Select exactly one release impact in the PR template. Use **None** for docs, tests, or internal maintenance, **Patch** for compatible fixes, and **Minor** for new capabilities or contract changes in the `0.x` series.
4. Merge once the branch is up to date with `main` and all four checks pass on the current PR revision: Backend module checks, Neo4j integration checks, Frontend build, and Playwright UI smoke.

Version files are updated in the separate release PR. Multiple feature PRs can contribute to the same release. [Release process](docs/releasing.md)
