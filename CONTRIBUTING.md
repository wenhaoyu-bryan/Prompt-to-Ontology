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

Retail Returns stores versioned inputs in SQLite. Its MCP server is a separate Compose process from the same backend image and calls the FastAPI eligibility endpoint. The Pet Food workbench reads its YAML definitions from `ontology/pet_food/` and uses Neo4j for graph instances. See the [MCP contract](docs/retail-returns-mcp.md#tool-contract) and [ontology kernel](docs/graph/ontology-kernel.md).

## Run locally

For the [standalone CLI](docs/cli.md), install the checkout with `python -m pip install .` inside a Python 3.11+ virtual environment. The `p2o` entry point and [execution contract](backend/p2o/execution.py) live under `backend/p2o/`. The CLI package has an explicit file list in `pyproject.toml`. CI checks the installed command outside the source tree.

With Git and Docker Compose v2, run these commands from the repository root.

```bash
cp .env.example .env
docker compose up --build --wait -d
```

Open <http://localhost:5173> and sign in with `demo` / `demo`. The API runs at <http://localhost:8765>. Pet Food seeds on first startup by default, and the bundled flows are available without an LLM key. Run `docker compose down` to stop the stack and retain local data. [Docker setup](docs/local-docker-setup.md)

For frontend hot reload, start only the dependencies with `docker compose up --build --wait -d neo4j backend`. If the Compose frontend is already running, stop it with `docker compose stop frontend`. Then run `npm ci` and `npm run dev` in `frontend/` with Node.js 20. The Vite proxy defaults to the local API port 8765. For a custom backend port, set `VITE_API_TARGET` when starting Vite.

## Plan a change

Start from the latest `origin/main`. Keep a PR small enough to review and revert independently. Use a descriptive branch such as `codex/refactor-rule-studio-router` and a commit subject such as `refactor(backend): extract Rule Studio router`. These are conventions. CI checks the release impact selection in the PR body. Reviewers decide whether it fits the change.

For an API refactor, move one route group per PR. Keep handlers in the capability's `api.py` and register its router in `main.py` before the server starts. Keep business logic in the service. If you discover a bug, reproduce it in a test and fix it in a separate PR.

## Verify changes

| Change | Check |
| --- | --- |
| Backend logic or API | Add focused coverage in `backend/tests/` when behavior changes. With Compose running, use `docker compose exec -T backend python -m unittest discover -s tests`. CI uses Python 3.11 and also runs scenario checks in `backend/scripts/`. |
| Router extraction | Compare OpenAPI and actual HTTP responses on the full app. Check paths, match order, parameter defaults, status codes, response bodies and errors. Confirm `python main.py` and `uvicorn main:app` from `backend/` register the same routes. Check Web and MCP against the full app for current and pinned Retail Returns inputs. |
| Graph writes, mappings, or rules | Run the relevant Neo4j integration check on disposable data. Report the source records, expected objects or relationships, and actual result. |
| Retail Returns, evidence, or MCP | Verify the bundled dataset with `python3 sample-data/retail-returns/verify.py`. When the contract changes, check that Web and MCP agree on decision, evidence, snapshot ID, and evaluation version. Cover missing evidence and historical inputs where relevant. |
| Frontend | In `frontend/`, use Node.js 20, then run `npm ci`, `npm run build`, `npx playwright install chromium`, and `npm run test:smoke -- --workers=1`. Keep the app running for Playwright. Set `PLAYWRIGHT_BASE_URL` if the frontend port differs from 5173. |

Use public or synthetic fixtures. Keep keys, private material, and local runtime state out of Git. New public files in `docs/` may need an explicit exception in `.gitignore`. [CI configuration](.github/workflows/ci.yml)

## Open a pull request

1. Describe the user impact, your verification and any migration for existing clients or stored data. For changes to accepted inputs or error responses, cite the released contract and give a before-and-after example.
2. For UI changes, follow the [design system](DESIGN.md), update shared English and Chinese copy together, and attach a screenshot or short recording of the affected flow.
3. Keep all three [release impact](docs/releasing.md#version-policy) checkboxes and select exactly one. Choose **None** for unchanged behavior, **Patch** for a compatible fix, or **Minor** for new capabilities, significant workflow changes or changes to supported contracts in `0.x`.
4. Before merging, bring the branch up to date with `main` and verify all four checks on the latest PR revision (Backend module checks, Neo4j integration checks, Frontend build and Playwright UI smoke).

Only the release PR updates the version files. Maintainers can combine several changes in one release by reviewing and merging `codex/release-next` when the scope is ready. [Release process](docs/releasing.md)
