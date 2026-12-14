# Resettable Demo Mode

## Why this exists

The project is now a mainline ontology runtime demo. Different visitors have different needs:

- **Reviewers / recruiters** want to see the completed ontology immediately (Seeded Demo Mode)
- **Developers / learners** want to build the ontology from scratch to understand the workflow (Clean Build Mode)

This feature makes the demo repeatable, resettable, and easy to explain.

---

## Seeded Demo Mode

The graph is pre-populated with the full Pet Food ontology:

- 12 products across 3 brands
- 20 ingredients with allergen and risk tagging
- 6 object types, 6 link types
- 5 risk rules with 4-state evaluation

**Demo path:**

```
Dashboard → Object Explorer → Graph Explorer → Agent Operator
```

The Review Queue is empty. The user can inspect objects, explore relationships, ask the agent questions, and see evidence-based risk evaluations.

---

## Clean Build Mode

The graph is empty. The user builds the ontology from scratch:

**Demo path:**

```
Settings → Reset to Clean Build Mode
→ Data Pipeline (select sample dataset)
→ Profile → Map to Ontology → Import Plan
→ Submit to Review Queue
→ Approve/Apply items
→ Object Explorer / Graph Explorer
```

This demonstrates the full Build Ontology path: data enters the graph only after human review.

---

## How to use

Use a disposable local stack. For Docker Compose, set `ENABLE_LEGACY_DEMO_WRITES=true` in the local `.env` and run `docker compose up -d --force-recreate backend`. Keep direct demo writes disabled in shared deployments.

### From the Settings page

1. Open **Settings** from the sidebar
2. Find the **Demo Mode** card
3. Click **Refresh** to see current state
4. Click **Reset to Seeded Demo** or **Reset to Clean Build**
5. Confirm the action in the modal

### From the Dashboard

The Dashboard shows a small Demo State card with current mode, node count, and a shortcut to Settings.

### From the API

```bash
# Check current state
curl http://localhost:8765/api/demo/state

# Reset to seeded demo
curl -X POST http://localhost:8765/api/demo/reset \
  -H "Content-Type: application/json" \
  -d '{"mode": "seeded", "confirm": true}'

# Reset to clean build
curl -X POST http://localhost:8765/api/demo/reset \
  -H "Content-Type: application/json" \
  -d '{"mode": "clean", "confirm": true}'
```

---

## Safety guard

Demo reset, seed, and clear require both `ENABLE_LEGACY_DEMO_WRITES=true` and `DEMO_ADMIN_ENABLED=true` in the backend process. If either is disabled, these writes return HTTP 403. Once enabled, each write requires `"confirm": true` in the JSON request body and returns HTTP 400 without it. `GET /api/demo/state` remains available for inspection.

A reset clears the configured Neo4j graph, review queue, and import pipeline state before applying the requested mode.

---

## Environment variables

| Variable | Default | Description |
|---|---|---|
| `ENABLE_LEGACY_DEMO_WRITES` | `false` | Opt in to direct demo writes in a local stack |
| `DEMO_ADMIN_ENABLED` | `true` | Allow demo administration when direct demo writes are enabled. Compose uses the backend default. |
| `AUTO_SEED_DEMO_DATA` | `true` | Auto-seed Pet Food data on startup if graph is empty |

Set `AUTO_SEED_DEMO_DATA=false` to start with an empty graph on first launch (Clean Build Mode by default).

---

## Demo Modes

| Mode | Description |
|---|---|
| `seeded` | Full Pet Food demo loaded (>= 40 nodes, >= 80 rels, has PetFoodProduct/Ingredient/RiskRule labels) |
| `clean` | Graph is empty (0 nodes, 0 relationships) |
| `custom_build` | Graph has data but does not match the full seeded demo (e.g. after partial Data Pipeline import) |
| `unknown` | State cannot be detected |

---

## Manual QA Checklist

### Seeded Mode QA

1. Settings → Reset to Seeded Demo
2. Verify: `/api/demo/state` returns `mode: "seeded"`
3. Verify: `/api/graph` returns nodes > 0 and links > 0
4. Verify: Object Explorer shows products, ingredients, brands
5. Verify: Graph Explorer shows network
6. Verify: Agent Operator answers questions correctly

### Clean Build Mode QA

1. Settings → Reset to Clean Build
2. Verify: `/api/demo/state` returns `mode: "clean"`
3. Verify: `/api/graph` returns 0 nodes and 0 links
4. Verify: Review Queue is empty
5. Verify: Data Pipeline still shows sample datasets
6. Run Data Pipeline → create Import Plan → submit to Review → approve → apply
7. Verify: `/api/demo/state` returns `mode: "custom_build"`

### Reset Safety QA

1. Reset requires `confirm: true` (returns 400 without it)
2. Set `DEMO_ADMIN_ENABLED=false` → reset returns 403
3. After clean reset, `/api/graph` returns empty graph (no stale NetworkX data)
4. After seeded reset, `/api/graph` returns full Pet Food graph

---

## Rebuilding After Reset

Clean Graph Build Mode can be used with either built-in sample data or custom CSV upload. After resetting:

1. Open Data Pipeline
2. Choose either "Demo Sample Data" (built-in) or "Upload Custom CSV" (your own data)
3. Follow the pipeline workflow to rebuild graph instances

See [Custom CSV Upload](../import/custom-csv-upload.md) for details on the custom CSV path.

## Known limitations

- Single-user demo (no multi-user auth)
- Graph reset deletes ALL nodes, not just Pet Food data
- No rollback for applied graph writes
- Pipeline state reset clears all import plans
- No scheduled or automatic reset
