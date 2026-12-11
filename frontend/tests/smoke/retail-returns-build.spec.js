import { expect, test } from "@playwright/test";

const draftId = "retail-draft-e2e";
const draftUrl = `/returns/build?draft=${draftId}`;
const draftApi = `**/api/retail-returns/build/drafts/${draftId}`;
const draftsApi = /\/api\/retail-returns\/build\/drafts\?/;
const requestedAt = "2026-12-06T12:00:00Z";
const missingBinding = { code: "delivery_time_unbound", message: "Delivery time not bound", path: "mappings.fulfillment_events.event_at" };
const sourceFiles = [
  { id: "source-schema", name: "returns.sql", kind: "ddl" },
  { id: "source-policy", name: "policy.md", kind: "sop" },
  { id: "source-tracking", name: "tracking.csv", kind: "csv" },
];
const preview = {
  hash: "verified-preview-hash",
  issues: [],
  cases: [{
    id: "EXTENDED-WINDOW",
    order_line_id: "LINE-B",
    requested_at: requestedAt,
    expected_status: "eligible",
    actual_status: "eligible",
    actual_reason_code: "within_window",
    passed: true,
  }, {
    id: "NO-RECEIPT",
    order_line_id: "LINE-C",
    requested_at: requestedAt,
    expected_status: "unknown",
    actual_status: "unknown",
    actual_reason_code: "missing_delivery",
    passed: true,
  }],
  definitions: {
    objects: [{ name: "FulfillmentEvent", table: "delivery_events", fields: { event_at: "event_ts" } }],
    relationships: [{
      source: "FulfillmentEvent",
      source_column: "line_id",
      target: "OrderLine",
      target_column: "id",
    }],
  },
  policy_sources: {
    "RET-03": { file: "policy.md", start_line: 3, end_line: 4, excerpt: "Returns are accepted within 21 days of delivery." },
  },
  impact: [{
    id: "EXTENDED-WINDOW",
    before: { status: "ineligible", reason_code: "outside_window", policy_id: "RET-02", deadline_at: "2026-11-30T12:00:00Z" },
    after: { status: "eligible", reason_code: "within_window", policy_id: "RET-03", deadline_at: "2026-12-07T12:00:00Z" },
  }, {
    id: "NO-RECEIPT",
    before: { status: "unknown", reason_code: "missing_delivery", policy_id: "RET-02", deadline_at: null },
    after: { status: "unknown", reason_code: "missing_delivery", policy_id: "RET-03", deadline_at: null },
  }],
};
const drafted = {
  id: draftId,
  goal: "Calculate returns from received delivery events",
  revision: 4,
  status: "submitted",
  sources: sourceFiles,
  preview,
};
const publishedVersion = { snapshot_id: "historical-snapshot-id", evaluation_version: "retail-returns-v1" };

function pinnedLookup(orderLineId) {
  return { order_line_id: orderLineId, requested_at: requestedAt, ...publishedVersion };
}

function publishedDecision(orderLineId) {
  const item = preview.cases.find((entry) => entry.order_line_id === orderLineId);
  const result = preview.impact.find((entry) => entry.id === item.id).after;
  const isDelivered = result.reason_code !== "missing_delivery";
  const orderId = orderLineId.replace("LINE-", "ORD-");
  return {
    ...pinnedLookup(orderLineId),
    ...result,
    order_id: orderId,
    product_name: "Desk lamp",
    mapping_version: "published-source-mapping",
    ordered_at: "2026-11-11T12:00:00Z",
    delivered_at: isDelivered ? "2026-11-16T12:00:00Z" : null,
    elapsed_days: isDelivered ? 20 : null,
    policy: { policy_id: result.policy_id, return_window_days: 21, effective_from: "2026-11-01T12:00:00Z" },
    evidence: {
      order: { file: "orders.csv", record_id: orderId },
      order_line: { file: "order_lines.csv", record_id: orderLineId },
      delivery: isDelivered ? { file: "tracking.csv", record_id: "EV-B-DEL" } : null,
      policy: { file: "policy.md", record_id: result.policy_id },
    },
  };
}

async function signIn(page, path) {
  await page.goto(path);
  await expect(page).toHaveURL(/\/login\?to=/);
  await page.getByRole("button", { name: "Sign In", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Build returns ontology" })).toBeVisible();
}

test("the build page uploads sources and shows IDs the agent can use", async ({ page }) => {
  await page.route(draftsApi, (route) => route.fulfill({ json: { drafts: [] } }));
  await page.route("**/api/retail-returns/build/sources", (route) => route.fulfill({
    json: { sources: [
      { id: "source-schema", name: "returns.sql", kind: "ddl" },
      { id: "source-policy", name: "policy.md", kind: "sop" },
    ] },
  }));
  await signIn(page, "/returns/build");
  await page.getByLabel("Choose source files").setInputFiles([
    { name: "returns.sql", mimeType: "text/plain", buffer: Buffer.from("CREATE TABLE orders (id INT PRIMARY KEY);") },
    { name: "policy.md", mimeType: "text/markdown", buffer: Buffer.from("Returns within 21 days of delivery.") },
  ]);
  const [uploaded] = await Promise.all([
    page.waitForRequest((request) => new URL(request.url()).pathname === "/api/retail-returns/build/sources"),
    page.getByRole("button", { name: "Upload", exact: true }).click(),
  ]);
  expect(uploaded.headers()["content-type"]).toContain("multipart/form-data;");
  expect(uploaded.postData()).toContain('name="files"; filename="returns.sql"');
  expect(uploaded.postData()).toContain('name="files"; filename="policy.md"');
  await expect(page.getByText(/returns\.sql \(ddl\): source-schema/)).toBeVisible();
  await expect(page.getByText(/policy\.md \(sop\): source-policy/)).toBeVisible();
});

test("recent drafts survive reload and give Codex the current draft and blocker", async ({ page, context }) => {
  const blocked = {
    ...drafted,
    status: "draft",
    revision: 3,
    updated_at: "2026-12-11T08:45:00Z",
    sources: sourceFiles.map((source) => ({ ...source, text_preview: "RAW_SOURCE_SENTINEL" })),
    proposal: { files: { fulfillment_events: "source-tracking" } },
    preview: { ...preview, issues: [missingBinding] },
  };
  await context.grantPermissions(["clipboard-read", "clipboard-write"]);
  await page.route(draftsApi, (route) => route.fulfill({ json: { drafts: [{
    id: blocked.id,
    goal: blocked.goal,
    revision: blocked.revision,
    status: blocked.status,
    updated_at: blocked.updated_at,
    sources: sourceFiles,
    has_preview: true,
    blocking_issues: [missingBinding],
    snapshot_id: null,
  }] } }));
  await page.route(draftApi, (route) => route.fulfill({ json: blocked }));

  await signIn(page, "/returns/build");
  await expect(page.getByRole("heading", { name: "Recent drafts" })).toBeVisible();
  await page.reload();
  await expect(page.getByText(blocked.goal, { exact: true })).toBeVisible();
  await expect(page.getByText(missingBinding.message, { exact: true })).toBeVisible();
  await expect(page.getByText(/Revision 3/)).toBeVisible();
  await page.getByRole("link", { name: "Resume draft" }).click();
  await expect(page).toHaveURL(new RegExp(`${draftId}$`));
  await page.getByRole("button", { name: "Continue in Codex" }).click();

  const copiedPrompt = await page.evaluate(() => navigator.clipboard.readText());
  expect(copiedPrompt).toContain(blocked.id);
  expect(copiedPrompt).toMatch(/revision[^\d\n]*3/i);
  expect(copiedPrompt).toContain("tracking.csv");
  expect(copiedPrompt).toContain("source-tracking");
  expect(copiedPrompt).toContain(missingBinding.message);
  expect(copiedPrompt).toContain("get_build_status");
  expect(copiedPrompt).toContain("preview_ontology_change");
  expect(copiedPrompt).toContain("request_review");
  expect(copiedPrompt).not.toContain("RAW_SOURCE_SENTINEL");
});

test("review publishes the approved preview and verifies both cases on the new snapshot", async ({ page }) => {
  let current = {
    ...drafted,
    status: "draft",
    preview: { ...preview, issues: [missingBinding] },
  };
  await page.route(draftApi, (route) => route.fulfill({ json: current }));
  await page.route(`${draftApi}/publish`, (route) => {
    expect(route.request().headers().authorization).toBe("Bearer local-review-token");
    expect(route.request().postDataJSON()).toEqual({ revision: 4, preview_hash: preview.hash });
    current = { ...drafted, status: "published", ...publishedVersion };
    return route.fulfill({ json: current });
  });
  await page.route(/\/api\/retail-returns\/eligibility\?/, (route) => {
    const query = Object.fromEntries(new URL(route.request().url()).searchParams);
    expect(query).toEqual(pinnedLookup(query.order_line_id));
    return route.fulfill({ json: publishedDecision(query.order_line_id) });
  });
  await signIn(page, draftUrl);
  const blockerList = page.getByRole("region", { name: "Blocking issues" });
  await expect(blockerList.getByText("Delivery time not bound", { exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "Publish", exact: true })).toHaveCount(0);

  current = drafted;
  await page.getByRole("button", { name: "Refresh status" }).click();
  await expect(page.getByText("event_ts", { exact: true })).toBeVisible();
  await expect(page.getByText("policy.md:3–4", { exact: true })).toBeVisible();
  await expect(page.getByRole("row", { name: /NO-RECEIPT/ })).toContainText("Undetermined");
  await page.getByRole("button", { name: "Publish", exact: true }).click();
  const dialog = page.getByRole("dialog", { name: "Publish revision 4?" });
  await dialog.getByLabel("Review token").fill("local-review-token");
  await dialog.getByRole("button", { name: "Cancel" }).click();
  await page.getByRole("button", { name: "Publish", exact: true }).click();
  await expect(dialog.getByLabel("Review token")).toHaveValue("");
  await dialog.getByLabel("Review token").fill("local-review-token");
  await dialog.getByRole("button", { name: "Confirm publication" }).click();
  await expect(page.getByText("Returns ontology published", { exact: true })).toBeVisible();
  await expect(page.getByText("historical-snapshot-id")).toBeVisible();
  await expect(page.getByText("LINE-B · Expired → Eligible", { exact: true })).toBeVisible();
  const primary = page.getByRole("link", { name: "Verify this release" });
  const followUp = page.getByRole("link", { name: "Check missing delivery (LINE-C)" });

  for (const [orderLineId, link, caseId] of [
    ["LINE-B", primary, "EXTENDED-WINDOW"],
    ["LINE-C", followUp, "NO-RECEIPT"],
  ]) {
    const evidencePath = await page.getByRole("link", { name: caseId, exact: true }).getAttribute("href");
    expect(Object.fromEntries(new URL(evidencePath, page.url()).searchParams)).toEqual(pinnedLookup(orderLineId));
    await expect(link).toHaveAttribute("href", evidencePath);
  }

  await primary.click();
  const drawer = page.getByRole("dialog");
  await expect(drawer.getByText("Order ORD-B", { exact: true })).toBeVisible();
  await expect(drawer.getByText("Eligible", { exact: true })).toBeVisible();
  await expect(drawer.getByText(publishedVersion.snapshot_id, { exact: true })).toBeVisible();
  await expect(drawer.getByText("EV-B-DEL", { exact: true })).toBeVisible();

  await page.goBack();
  await followUp.click();
  await expect(drawer.getByText("Order ORD-C", { exact: true })).toBeVisible();
  await expect(drawer.getByText("Undetermined", { exact: true })).toBeVisible();
  await expect(drawer.getByText(publishedVersion.snapshot_id, { exact: true })).toBeVisible();
  const deliveryEvidence = drawer.getByRole("listitem").filter({
    has: page.getByRole("heading", { name: "Delivery record", exact: true }),
  });
  await expect(deliveryEvidence).toContainText("Delivery record missing");
});
