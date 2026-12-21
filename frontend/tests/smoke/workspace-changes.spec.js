import { expect, test } from "@playwright/test";

const path = "/workspace/overview?workspace=pilot&view=changes";
const at = "2026-12-06T12:00:00+00:00";
const login = page => page.getByRole("button", { name: "Sign In", exact: true }).click();
const graph = { nodes: [], links: [], schema: { object_types: [], link_types: [] } };
const params = route => new URL(route.request().url()).searchParams;

test("changes inspect a removed link only on its original snapshot and never substitute a missing comparison", async ({ page }) => {
  const history = ["new", "old"].map(snapshot_id => ({
    snapshot_id, created_at: at, previous_snapshot_id: snapshot_id === "new" ? "old" : null,
  }));
  const previous = {
    ...graph, snapshot_id: "old",
    nodes: [{ id: "Release:V1", record_id: "V1", type: "Release" }, { id: "Review:A1", record_id: "A1", type: "Review" }],
    links: [{ id: "REVIEWS:R4", record_id: "R4", type: "REVIEWS", source: "Review:A1", target: "Release:V1",
      evidence: [{ source: "baseline.md", locator: "L7", verified: true, excerpt: "Original review" }] }],
  };
  const removed = { id: "R4", type: "REVIEWS", change: "removed", fields: [{ name: "source_id", before: "A1", after: null }] };
  const result = {
    decision: "delivery-ready", subject_type: "Release", subject_id: "V1", change: "status_changed",
    changed_rules: ["accepted"], edited_records: [removed],
    before: { status: "passed", reason_code: "requirements_met" },
    after: { status: "unknown", reason_code: "rule_unknown:accepted", gaps: [{ state: "new", reason: "missing_link:REVIEWS" }] },
  };
  await page.route("**/api/runtime/workspaces", route => route.fulfill({ json: { workspaces: [] } }));
  await page.route("**/api/runtime/graph-ontologies", route => route.fulfill({ json: { ontologies: ["pilot"] } }));
  await page.route("**/api/runtime/graph?*", route => route.fulfill({
    json: params(route).get("snapshot_id") === "old" ? previous : { ...graph, snapshot_id: "new" },
  }));
  await page.route("**/api/runtime/ontology-overview?*", route => {
    const base = params(route).get("compare_to");
    if (base === "missing") return route.fulfill({ status: 410, json: { detail: "snapshot_unavailable" } });
    const summary = { total: 1, status_changed: 1, unchanged: 0, after: { with_gaps: 1 } };
    return route.fulfill({ json: {
      workspace: "pilot", snapshot_id: "new", active_snapshot: "new", history,
      delta: base === "old" && { relations: { items: [removed], removed: 1 } },
      impact: { requested_at: at, snapshot_id: "new", base_snapshot_id: base, summary, items: [result], matched: 1, next_offset: null },
    } });
  });
  await page.goto(path);
  await login(page);
  await expect(page.getByText(/Missing link REVIEWS/)).toBeVisible();
  await expect(page.getByRole("button", { name: "After evidence" })).toHaveCount(0);
  await page.getByRole("button", { name: "Before evidence" }).click();
  const drawer = page.getByRole("dialog", { name: "Evidence Inspector" });
  await expect(drawer).toContainText("Original review");
  await expect(drawer.getByRole("link", { name: "View in graph" })).toHaveAttribute("href", /snapshot_id=old/);
  await page.keyboard.press("Escape");
  await page.getByText("Reproduce comparison in the CLI").click();
  await expect(page.locator("pre")).toContainText("impact --workspace pilot --snapshot-id old --compare-to new");
  await page.goto(path + "&compare_to=missing");
  await expect(page.getByText(/The selected comparison is unavailable/)).toBeVisible();
  await expect(page.getByRole("button", { name: "Before evidence" })).toHaveCount(0);
});

test("proposal filters distinguish reason-only changes from verdicts and preserve pinned check links", async ({ page }) => {
  const entry = { workspace: "pilot", capability: "return-eligibility", subject_type: "OrderLine", reviews_enabled: true };
  const record = { question: "Q1", subject: "A", requested_at: at, before: "ineligible", after: "ineligible",
    before_reason: "outside_window", after_reason: "rule_failed:limit", missing_evidence: [] };
  const review = {
    review_id: "a".repeat(32), base: "before", base_snapshot: "exact", candidate: "after",
    status: "pending", created_at: at, tests: { status: "passed", asserted: 1 },
    after: { rules: [{ id: "limit", require: { field: "elapsed_days", op: "lte", value: 21 } }] },
    cases: [record, { ...record, subject: "B", after: "unknown", after_reason: "missing_delivery", missing_evidence: ["delivery_event"] }],
  };
  await page.route("**/api/runtime/workspaces", route => route.fulfill({ json: { workspaces: [entry] } }));
  await page.route("**/api/runtime/graph-ontologies", route => route.fulfill({ json: { ontologies: [] } }));
  await page.route("**/api/runtime/graph?*", route => route.fulfill({ json: { ...graph, ...entry, snapshot_id: "current" } }));
  await page.route("**/api/runtime/reviews?*", route => route.fulfill({ json: {
    workspace: "pilot", can_review: true, evaluation_version: "v1", reviews: [review],
  } }));
  await page.route("**/api/runtime/check?*", route => route.fulfill({ status: 410, json: { detail: "snapshot_unavailable" } }));
  await page.goto(path);
  await login(page);
  await page.getByRole("link", { name: /limit.*Pending review/ }).click();
  await page.getByRole("link", { name: "Reason only 1" }).click();
  await expect(page.getByRole("link", { name: "B ↗" })).toHaveCount(0);
  await page.getByRole("link", { name: "A ↗" }).click();
  expect(Object.fromEntries(new URL(page.url()).searchParams)).toMatchObject({
    snapshot_id: "exact", subject_id: "A", evaluation_version: "v1", requested_at: at,
  });
  await page.getByRole("link", { name: "Back to proposal" }).click();
  await expect(page.getByRole("link", { name: "Reason only 1" })).toHaveAttribute("aria-current", "true");
  await page.getByRole("link", { name: "Missing evidence 1" }).click();
  await expect(page.getByRole("link", { name: "B ↗" })).toBeVisible();
  await expect(page.getByRole("link", { name: "A ↗" })).toHaveCount(0);
});
