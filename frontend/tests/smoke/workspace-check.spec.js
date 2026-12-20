import { expect, test } from "@playwright/test";

const shared = [
  { workspace: "shop", capability: "return-eligibility", subject_type: "OrderLine", reviews_enabled: true },
  { workspace: "project", capability: "release-readiness", subject_type: "GitCommit" },
];
const query = {
  workspace: "shop", capability: "return-eligibility", subject_id: "LINE-B", requested_at: "2026-12-06T12:00:00Z",
};
const link = (params) => "/workspace/check?" + new URLSearchParams(params);
const login = async (page) => page.getByRole("button", { name: "Sign In", exact: true }).click();

test("an MCP deep link stays pinned across login and only an explicit check uses the approved version", async ({ page }) => {
  // The default test stack has no shared SQLite files. The protocol tests cover the real adapters.
  await page.route("**/api/runtime/workspaces", route => route.fulfill({ json: { workspaces: shared } }));
  const calls = [];
  await page.route("**/api/runtime/check?*", async route => {
    const params = Object.fromEntries(new URL(route.request().url()).searchParams);
    calls.push(params);
    if (params.snapshot_id === "missing") {
      return route.fulfill({ status: 410, json: { detail: "snapshot_unavailable" } });
    }
    const old = params.snapshot_id === "old";
    const pins = { snapshot_id: old ? "old" : "current", evaluation_version: "retail-returns-v1" };
    await route.fulfill({ json: {
      schema_version: "p2o.check.v1", ...shared[0], web_path: link({ ...query, ...pins }),
      decisions: [{
        ...pins, order_line_id: "LINE-B", status: old ? "ineligible" : "eligible",
        reason_code: old ? "outside_window" : "within_window", requested_at: query.requested_at,
        policy: { policy_id: "RET-02", return_window_days: old ? 14 : 21 },
        evidence: { order: { record_id: "ORD-B" }, delivery: { record_id: "EV-B-DEL" } },
        missing_evidence: [], mapping_version: "csv-v1",
      }],
    } });
  });
  const pinned = { ...query, snapshot_id: "old", evaluation_version: "retail-returns-v1" };
  await page.goto(link(pinned));
  await login(page);
  const result = page.getByRole("article");
  await expect(result).toContainText("LINE-B · Ineligible");
  await expect(result).toContainText("EV-B-DEL");
  expect(calls.every((params) => params.snapshot_id === "old")).toBeTruthy();
  expect(calls.at(-1)).toEqual(pinned);
  await result.getByText("Versions and CLI reproduction").click();
  await expect(result.locator("pre").first()).toContainText("--snapshot-id='old'");
  await page.getByRole("button", { name: "Compare with approved" }).click();
  const comparison = result.getByRole("table");
  await expect(comparison.getByRole("row", { name: /Outcome.*Ineligible.*Eligible/ })).toBeVisible();
  await expect(comparison.getByRole("row", { name: /Base window.*14 days.*21 days/ })).toBeVisible();
  expect(new URL(page.url()).searchParams.get("snapshot_id")).toBe("old");
  await page.getByRole("button", { name: "Hide comparison" }).click();
  await expect(comparison).toHaveCount(0);
  await page.getByRole("button", { name: "Check approved version" }).click();
  await expect(result).toContainText("LINE-B · Eligible");
  expect(calls.at(-1)).toEqual(query);
  await page.getByRole("link", { name: "Open pinned result" }).click();
  await expect(result).toContainText("Pinned snapshot");
  expect(calls.at(-1).snapshot_id).toBe("current");
  await page.getByText("New query", { exact: true }).click();
  await page.getByRole("combobox").click();
  await page.getByText("project · release-readiness", { exact: true }).click();
  await expect(page.getByLabel("Commit SHA")).toHaveValue("");
  await expect(result).toHaveCount(0);

  await page.goto(link({ ...pinned, snapshot_id: "missing" }));
  await expect(page.getByText(/This snapshot is unavailable/)).toBeVisible();
  await expect(result).toHaveCount(0);
  expect(calls.at(-1).snapshot_id).toBe("missing");
  await page.getByRole("menuitem", { name: "Ontology workspace" }).click();
  await page.getByRole("menuitem", { name: /\bModel$/ }).click();
  await expect(page).toHaveURL(/\/schema$/);
});

test("the workspace entry stays hidden when sharing is off", async ({ page }) => {
  await page.route("**/api/runtime/workspaces", route => route.fulfill({ json: { workspaces: [] } }));
  await page.goto("/workspace/check");
  await login(page);
  await expect(page.getByText("No shared workspaces")).toBeVisible();
  await page.getByRole("link", { name: "Back to workspace" }).click();
  await expect(page.getByRole("heading", { name: "Ontology workspace" })).toBeVisible();
  await expect(page.getByRole("link", { name: "Package checks" })).toHaveCount(0);
});

test("evidence explains an overriding rule, stays pinned on return, and separates missing facts", async ({ page }) => {
  await page.route("**/api/runtime/workspaces", route => route.fulfill({ json: { workspaces: shared } }));
  const pinned = { ...query, subject_id: "LINE-A", snapshot_id: "original", evaluation_version: "retail-returns-v1" };
  await page.route("**/api/runtime/check?*", route => {
    const missing = new URL(route.request().url()).searchParams.get("subject_id") === "LINE-C";
    return route.fulfill({ json: {
      ...shared[0], web_path: link({ ...pinned, subject_id: missing ? "LINE-C" : "LINE-A" }),
      decisions: [{
        ...pinned, order_line_id: missing ? "LINE-C" : "LINE-A", status: missing ? "unknown" : "ineligible",
        reason_code: missing ? "missing_delivery" : "rule_failed:limit", elapsed_days: missing ? null : 20,
        policy: { policy_id: "RET-01", return_window_days: 30 }, evidence: {}, mapping_version: "csv-v1",
        missing_evidence: missing ? ["delivery_event"] : [],
        rule_evaluation: missing ? null : { results: [{
          id: "limit", require: { field: "elapsed_days", op: "lte", value: 14 },
          outcome: "failed", facts: { elapsed_days: 20 },
        }] },
      }],
    } });
  });
  await page.route("**/api/runtime/reviews?*", route => route.fulfill({ json: { reviews: [], can_review: false } }));
  await page.goto(link({ ...query, subject_id: "LINE-A" }));
  await login(page);
  const main = page.getByRole("main");
  await expect(main).toContainText("6 days late");
  await expect(main).toContainText("Days since delivery ≤ 14");
  await page.getByRole("menuitem", { name: "Ontology workspace" }).click();
  await main.getByRole("link", { name: "Return to previous view" }).click();
  await expect(main).toContainText("Pinned snapshot");
  expect(new URL(page.url()).searchParams.get("snapshot_id")).toBe("original");
  await main.getByRole("link", { name: "Rule reviews" }).click();
  await expect(main).toContainText("No proposals");
  await main.getByRole("link", { name: "Evidence" }).click();
  await expect(main).toContainText("6 days late");
  expect(new URL(page.url()).searchParams.get("snapshot_id")).toBe("original");
  await page.getByRole("menuitem", { name: /Object Explorer/ }).click();
  await expect(page.getByRole("dialog", { name: "Choose ontology" })).toBeVisible();
  await page.keyboard.press("Escape");
  await main.getByRole("link", { name: "Back to workspace" }).click();
  await main.getByRole("link", { name: "Return to previous view" }).click();
  await expect(main).toContainText("6 days late");
  await page.goto(link({ ...pinned, subject_id: "LINE-C" }));
  await expect(main).toContainText("Undetermined");
  await expect(main.getByRole("button", { name: "Copy evidence request" })).toBeVisible();
  await expect(main).not.toContainText("6 days late");
});

test("a shared review requires a reason and never activates a revision", async ({ page }) => {
  const proposal = {
    review_id: "a".repeat(32), base: "before", candidate: "after", cases: [], status: "pending",
    tests: { status: "passed", asserted: 1 }, created_at: "2026-12-01T00:00:00Z",
    after: { rules: [{ id: "limit", require: { field: "elapsed_days", op: "lte", value: 21 } }] },
  };
  const posted = [];
  await page.route("**/api/runtime/workspaces", route => route.fulfill({ json: { workspaces: shared } }));
  await page.route("**/api/runtime/reviews**", route => {
    if (route.request().method() === "POST") {
      const body = route.request().postDataJSON();
      posted.push(body);
      proposal.status = body.decision;
      return route.fulfill({ json: { status: body.decision } });
    }
    return route.fulfill({ json: { workspace: "shop", can_review: true, reviews: [proposal] } });
  });
  await page.goto(link({ workspace: "shop", view: "reviews", review: proposal.review_id }));
  await login(page);
  await page.getByRole("button", { name: "Approve proposal" }).click();
  const confirm = page.getByRole("button", { name: "Confirm approval" });
  await expect(confirm).toBeDisabled();
  await page.getByLabel("Review reason").fill("Verified");
  await confirm.click();
  await expect(page.getByText("Approved · awaiting CLI")).toBeVisible();
  await expect(page.locator("pre")).toContainText("p2o package apply --workspace shop");
  expect(posted).toEqual([{ workspace: "shop", review_id: proposal.review_id, decision: "approved", reason: "Verified" }]);
});

test("revisions expose policy changes and withhold rollback instructions on a stale comparison", async ({ page }) => {
  await page.route("**/api/runtime/workspaces", route => route.fulfill({ json: { workspaces: shared } }));
  await page.route("**/api/runtime/reviews?*", route => route.fulfill({ json: {
    workspace: "shop", reviews: [], activations: [], active: "now",
    history: ["now", "old"].map(revision => ({ revision, snapshot_id: revision, version: "1.0" })),
  } }));
  const policy = days => ({ rules: null, policies: [{ policy_id: "RET-02", return_window_days: days }] });
  let stale = false;
  await page.route("**/api/runtime/comparison?*", route => route.fulfill(stale ? {
    status: 409, json: { detail: "revision_unavailable" },
  } : { json: { previous: policy(21), current: policy(14) } }));
  await page.goto(link({ workspace: "shop", view: "versions" }));
  await login(page);
  await expect(page.getByRole("row", { name: /RET-02.*21.*14/ })).toBeVisible();
  await page.getByText("Show CLI rollback command").click();
  await expect(page.locator("pre")).toContainText("--revision old");
  stale = true;
  await page.reload();
  await expect(page.getByText(/Cannot compare these revisions/)).toBeVisible();
  await expect(page.getByText("Show CLI rollback command")).toHaveCount(0);
});

test("login preserves CLI UTC offsets and escaped identifiers in pinned links", async ({ page }) => {
  const params = { ...query, requested_at: "2026-12-06T12:00:00+00:00", subject_id: "A+B&1",
    snapshot_id: "fixed", evaluation_version: "retail-returns-v1" };
  await page.route("**/api/runtime/workspaces", route => route.fulfill({ json: { workspaces: shared } }));
  await page.route("**/api/runtime/check?*", route => route.fulfill({
    status: 410, json: { detail: "snapshot_unavailable" },
  }));
  await page.goto(link(params));
  const request = page.waitForRequest("**/api/runtime/check?*");
  await login(page);
  expect(Object.fromEntries(new URL((await request).url()).searchParams)).toEqual(params);
  expect(Object.fromEntries(new URL(page.url()).searchParams)).toEqual(params);
  await expect(page.getByText(/This snapshot is unavailable/)).toBeVisible();
});

test("unapproved workspace explains the missing approval and review pages require opt-in", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.route("**/api/runtime/workspaces", route => route.fulfill({ json: { workspaces: [
    { workspace: "awaiting", error: "approval_required" }, shared[1],
  ] } }));
  const reads = [];
  page.on("request", req => { if (req.url().includes("/api/runtime/reviews")) reads.push(req.url()); });
  await page.goto("/workspace/check?workspace=awaiting");
  await login(page);
  await expect(page.getByText(/No revision has been approved/)).toBeVisible();
  await expect(page.getByRole("button", { name: "Check approved version" })).toBeDisabled();
  await page.goto("/workspace/check?workspace=project");
  await expect(page.getByLabel("Commit SHA")).toBeVisible();
  await expect(page.getByRole("link", { name: "Rule reviews" })).toHaveCount(0);
  await page.goto("/workspace/check?workspace=project&view=reviews");
  await expect(page.getByText(/Workspace unavailable/)).toBeVisible();
  expect(reads).toEqual([]);
});
