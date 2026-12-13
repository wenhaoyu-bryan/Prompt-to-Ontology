# Repository guidance

- Start each task from the latest `main` guidance. Read [CONTRIBUTING.md](CONTRIBUTING.md) for setup, tests and PRs and [docs/releasing.md](docs/releasing.md) for version decisions. Follow [DESIGN.md](DESIGN.md) for visible UI changes.
- Keep each PR independently reviewable. Extract one router group at a time. Submit behavior fixes separately with regression tests, even if you find them during a refactor.
- Keep decision logic and persistence in the backend. Reuse existing services and API clients. Keep Web and MCP aligned when changing the Retail Returns contract.
- Preserve existing API clients and stored data. Document any required migration. Use an isolated test stack for writes or resets.
- Update shared English and Chinese product copy together. Report what you verified and any gaps. Select one release impact with a reason. Leave version files and tags to the [release process](docs/releasing.md).
