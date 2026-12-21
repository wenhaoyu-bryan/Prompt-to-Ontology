import { expect, test } from "@playwright/test";

const home = "/workspace/overview?workspace=docs";
const snapshot = "captured-01";
const review = {
  id: "Review:R2", record_id: "R2", type: "Review", properties: { approved: false },
  evidence: [{ source: "decision.md", locator: "L2", excerpt: "The council objected.", verified: true }],
};
const graph = {
  snapshot_id: snapshot, mapping_version: "m1", nodes: [review], links: [],
  schema: { object_types: [{ name: "Review", properties: [{ name: "approved", type: "boolean" }] }], link_types: [] },
};
const summary = {
  workspace: "docs", snapshot_id: snapshot, active_snapshot: snapshot, revision: "r1",
  definitions: [{ name: "publish", subject_type: "Review", rules: [{ id: "approved", require: { field: "ok", op: "eq", value: true } }] }],
  validation: { verified: 1, citations: 1 },
  impact: { summary: { total: 1, after: { passed: 0, failed: 1, unknown: 0 } }, items: [{
    subject_type: "Review", subject_id: "R2", decision: "publish", after: { status: "failed", rule_outcomes: { approved: "failed" } },
    inputs: { rules: { approved: ["ok"] }, fields: { ok: { property: "approved", total: 1, paths: [
      { record: { type: "Review", id: "R2" }, links: [], value: false },
    ] } } },
  }] },
};

test.beforeEach(async ({ page }) => {
  await page.route("**/api/ontology/catalog", r => r.fulfill({ json: { ontologies: [
    { id: "draft1", name: "Facilities", kind: "draft" },
  ] } }));
  await page.route("**/api/runtime/workspaces", r => r.fulfill({ json: { workspaces: [
    { workspace: "office", error: "approval_required" },
    { workspace: "deploy", capability: "release-readiness", subject_type: "GitCommit", reviews_enabled: false },
  ] } }));
  await page.route("**/api/runtime/graph-ontologies", r => r.fulfill({ json: { ontologies: ["docs"] } }));
  await page.route("**/api/runtime/ontology-overview?*", r => {
    const pin = new URL(r.request().url()).searchParams.get("snapshot_id");
    return pin && pin !== snapshot ? r.fulfill({ status: 410, json: { detail: "snapshot_unavailable" } })
      : r.fulfill({ json: summary });
  });
  await page.route("**/api/runtime/graph?*", r => {
    const p = new URL(r.request().url()).searchParams;
    return p.get("workspace") === "deploy"
      ? r.fulfill({ json: { ...graph, evaluation_version: "v1", capability: "release-readiness" } })
      : p.get("snapshot_id") === snapshot ? r.fulfill({ json: graph }) : r.fulfill({ status: 410 });
  });
});

const login = page => page.getByRole("button", { name: "Sign In", exact: true }).click();

test("one directory keeps native, unapproved, approved and draft destinations separate", async ({ page }) => {
  await page.goto("/workspace");
  await login(page);
  const list = page.locator(".ontology-directory");
  await expect(list.getByRole("rowheader")).toHaveCount(4);
  await expect(list.getByRole("link", { name: "Facilities", exact: true })).toHaveAttribute("href", "/schema?ontology=draft1");
  await expect(list.getByRole("row").filter({ hasText: "Awaiting CLI approval" }).getByRole("link")).toHaveCount(0);
  await list.getByLabel("Search ontologies").fill("Release");
  await expect(list.getByRole("rowheader")).toHaveCount(1);
  await list.getByRole("link", { name: "deploy", exact: true }).click();
  await expect(page.locator(".ov-tabs").getByText("Changes")).toHaveCount(0);
  await expect(page.getByRole("link", { name: "Open graph" })).toHaveAttribute("href", /snapshot_id=captured-01&evaluation_version=v1/);
  await expect(page.getByRole("link", { name: "New query" })).toHaveAttribute("href", "/workspace/check?workspace=deploy");
});

test("a failed rule reaches its verified source and the same typed object in a pinned graph", async ({ page }) => {
  await page.goto(home);
  await login(page);
  const rule = page.locator("details.ov-rule-details[open]");
  await expect(rule).toContainText("approved = false");
  await rule.getByRole("button", { name: "Inspect evidence" }).click();
  const panel = page.getByRole("dialog", { name: "Evidence Inspector" });
  await expect(panel).toContainText("The council objected.");
  await panel.getByRole("link", { name: "View in graph" }).click();
  await expect(page.locator(".graph-inspector-title")).toHaveText("R2");
  expect(Object.fromEntries(new URL(page.url()).searchParams)).toMatchObject({
    workspace: "docs", node: "R2", node_type: "Review", snapshot_id: snapshot, view: "objects",
  });
  await page.getByRole("link", { name: "docs", exact: true }).click();
  await expect(page.locator(".ov-tabs")).toBeVisible();
  await page.getByRole("menuitem", { name: /Ontology workspace/ }).click();
  await page.getByRole("link", { name: "Return to previous view" }).click();
  await expect(page).toHaveURL(home + "&snapshot_id=" + snapshot);
  await expect(rule).toContainText("approved = false");
});

test("invalid, mixed and unavailable version links never load another graph", async ({ page }) => {
  const graphs = [];
  page.on("request", r => { if (r.url().includes("/runtime/graph?")) graphs.push(r.url()); });
  await page.goto(home + "&snapshot_id=gone");
  await login(page);
  await expect(page.getByText(/No other version was loaded/)).toBeVisible();
  for (const extra of ["&workspace=deploy", "&evaluation_version=bad", "&snapshot_id=x&snapshot_id=y"]) {
    await page.goto(home + extra);
    await expect(page.getByText(/link incomplete/)).toBeVisible();
  }
  expect(graphs).toHaveLength(0);
});
