# Repository guidance

- Start with [CONTRIBUTING.md](CONTRIBUTING.md) for local setup, test commands, and PR conventions. Follow [DESIGN.md](DESIGN.md) for visible UI changes.
- Keep decision logic and persistence in the backend. Reuse existing services and API clients. Keep Web and MCP aligned when changing the Retail Returns contract.
- Preserve the behavior of existing API clients and stored data. Document migrations when a change requires one. Use the agreed isolated test stack for workflows that write or reset data.
- Update shared English and Chinese product copy together. Include relevant verification and select one release impact in the PR template. Version changes belong in the release PR.
