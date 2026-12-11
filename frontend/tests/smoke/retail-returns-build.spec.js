import { expect, test } from "@playwright/test";

const draftId = "retail-draft-e2e";
const draftUrl = `/returns/build?draft=${draftId}`;
const draftApi = `**/api/retail-returns/build/drafts/${draftId}`;
const preview = {
  hash: "verified-preview-hash",
  issues: [],
  cases: [{
    id: "NO-RECEIPT",
    order_line_id: "LINE-C",
    requested_at: "2026-12-06T12:00:00Z",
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
    id: "NO-RECEIPT",
    before: null,
    after: { status: "unknown", reason_code: "missing_delivery", policy_id: "RET-03", deadline_at: null },
  }],
};
const drafted = {
  id: draftId,
  goal: "Calculate returns from received delivery events",
  revision: 4,
  status: "submitted",
  preview,
};

async function signIn(page, path) {
  await page.goto(path);
  await expect(page).toHaveURL(/\/login\?to=/);
  await page.getByRole("button", { name: "Sign In", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Build returns ontology" })).toBeVisible();
}

test("the build page uploads sources and shows IDs the agent can use", async ({ page }) => {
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

test("review shows missing bindings and only publishes the exact approved preview after confirmation", async ({ page }) => {
  let current = {
    ...drafted,
    status: "draft",
    preview: { ...preview, issues: [{ code: "delivery_time_unbound", message: "Delivery time not bound" }] },
  };
  await page.route(draftApi, (route) => route.fulfill({ json: current }));
  await page.route(`${draftApi}/publish`, (route) => {
    expect(route.request().headers().authorization).toBe("Bearer local-review-token");
    expect(route.request().postDataJSON()).toEqual({ revision: 4, preview_hash: preview.hash });
    current = { ...drafted, status: "published", snapshot_id: "historical-snapshot-id", evaluation_version: "retail-returns-v1" };
    return route.fulfill({ json: current });
  });
  await signIn(page, draftUrl);
  await expect(page.getByText("Delivery time not bound")).toBeVisible();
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
  await expect(page.getByRole("link", { name: "View return decisions" })).toHaveAttribute("href", "/returns");
  const evidencePath = await page.getByRole("link", { name: "NO-RECEIPT" }).getAttribute("href");
  expect(Object.fromEntries(new URL(evidencePath, page.url()).searchParams)).toEqual({
    order_line_id: "LINE-C",
    requested_at: "2026-12-06T12:00:00Z",
    snapshot_id: "historical-snapshot-id",
    evaluation_version: "retail-returns-v1",
  });
});
