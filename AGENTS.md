# Working on Prompt-to-Ontology

Start from the user's goal, the current code and the behavior that will prove the change. Check the target branch against current `main` and preserve unrelated local work. Choose tools, skills, models and verification to suit the task. Examples, old walkthroughs and prompts describe particular scenarios. They do not define platform-wide requirements.

- For [local ontology authoring](docs/ontology-cli.md), read `p2o ontology describe --json` and the current schema. Reuse stable IDs. Keep private inputs and exports outside the checkout. Cite explicit relationships and leave ambiguous ones out. Preview a batch with `--dry-run`, review the claims against the sources, then pin both the base revision and the candidate snapshot when applying.
- For [package rules](docs/decision-rules.md), start with `p2o rules describe <capability> --json`. Validate a proposed JSON file and preview it on the same inputs. Keep expected answers independent and report changed decisions, evidence gaps and acceptance failures before replacing a workspace.
- Keep a change independently reviewable. Separate behavior fixes from structural moves and add a regression for the failure. Migrate one route group at a time when extracting routers.
- Put decisions, validation, approvals and persistence in the backend. Reuse the same operations across the interfaces that expose them. Keep example records, question sets and provider-specific instructions out of shared contracts. See [architecture and priorities](docs/architecture.md).
- Preserve workspace, record identity, versions, existing links and stored data. Explain any migration. Use isolated data for writes and resets. Keep keys, local agent configuration and real customer data out of Git.
- For visible UI changes follow [DESIGN.md](DESIGN.md) and update shared English and Chinese copy together. Check the affected flow, including relevant empty and failure states.
- Use [CONTRIBUTING.md](CONTRIBUTING.md) for setup, checks and PRs. Report what ran and any gaps. Select one release impact with a reason per PR. Leave version files and tags to the [release process](docs/releasing.md).
