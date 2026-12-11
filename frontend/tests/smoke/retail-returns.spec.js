import { expect, test } from "@playwright/test";

test("the default demo compares imported orders and opens decision evidence", async ({ page }) => {
  await page.goto("/login");
  await page.getByRole("button", { name: "Sign In", exact: true }).click();
  await expect(page).toHaveURL(/\/returns$/);

  const cases = [
    { order: "ORD-A", outcome: "Eligible", policy: "RET-01", event: "EV-A-DEL", deadline: "2026-12-16T12:00:00Z" },
    { order: "ORD-B", outcome: "Expired", policy: "RET-02", event: "EV-B-DEL", deadline: "2026-11-30T12:00:00Z" },
  ];
  for (const { order, outcome, policy, event, deadline } of cases) {
    const card = page.getByRole("article", { name: order });
    await expect(card.getByText(outcome, { exact: true })).toBeVisible();
    await card.getByRole("button", { name: `View decision evidence for ${order}` }).click();

    const drawer = page.getByRole("dialog");
    await expect(drawer.getByText(`Order ${order}`, { exact: true })).toBeVisible();
    await expect(drawer.getByText(policy, { exact: true })).toBeVisible();
    await expect(drawer.getByText(event, { exact: true })).toBeVisible();
    await expect(drawer.locator(`time[datetime="${deadline}"]`)).toBeVisible();
    const evidenceLink = drawer.getByRole("link", { name: "Open this decision" });
    await expect(evidenceLink).toHaveAttribute("href", /\?order_line_id=LINE-[AB]&requested_at=/);
    await expect(evidenceLink).toHaveAttribute("href", /[?&]snapshot_id=[^&]+/);
    await expect(evidenceLink).toHaveAttribute("href", /[?&]evaluation_version=[^&]+/);
    await drawer.getByRole("button", { name: "Close", exact: true }).click();
    await expect(drawer).toBeHidden();
  }
});

test("a decision link preserves request time and opens the same source records", async ({ page }) => {
  await page.goto("/returns?order_line_id=LINE-B&requested_at=2026-12-06T12%3A00%3A00Z");
  await expect(page).toHaveURL(/\/login\?to=/);
  await page.getByRole("button", { name: "Sign In", exact: true }).click();

  const drawer = page.getByRole("dialog");
  await expect(page).toHaveURL(/\/returns\?.*order_line_id=LINE-B/);
  await expect(drawer.getByText("Order ORD-B", { exact: true })).toBeVisible();
  await expect(drawer.getByText("Expired", { exact: true })).toBeVisible();
  await expect(drawer.getByText("Result from current data", { exact: true })).toBeVisible();
  await expect(drawer.getByText("RET-02", { exact: true })).toBeVisible();
  await expect(drawer.getByText("EV-B-DEL", { exact: true })).toBeVisible();
  await expect(drawer.locator('time[datetime="2026-12-06T12:00:00Z"]')).toBeVisible();
  await drawer.getByRole("button", { name: "Close", exact: true }).click();

  await page.getByRole("textbox", { name: "Order line ID" }).fill("LINE-C");
  await page.getByRole("button", { name: "Check eligibility" }).click();
  await expect(drawer.getByText("Order ORD-C", { exact: true })).toBeVisible();
  await expect(drawer.getByText("Undetermined", { exact: true })).toBeVisible();
  await expect(drawer.getByText("Delivery record missing")).toBeVisible();
});

test("a pinned decision forwards both versions and keeps unavailable evidence separate from a fresh lookup", async ({ page, request }) => {
  const response = await request.get("/api/retail-returns/eligibility", {
    params: { order_line_id: "LINE-B", requested_at: "2026-12-06T12:00:00Z" },
  });
  await expect(response).toBeOK();
  const decision = await response.json();

  await page.goto(decision.web_path);
  await expect(page).toHaveURL(/\/login\?to=/);
  const replayRequest = page.waitForRequest((outgoing) => {
    return new URL(outgoing.url()).pathname === "/api/retail-returns/eligibility";
  });
  await page.getByRole("button", { name: "Sign In", exact: true }).click();

  const sent = new URL((await replayRequest).url()).searchParams;
  expect(sent.get("snapshot_id")).toBe(decision.snapshot_id);
  expect(sent.get("evaluation_version")).toBe(decision.evaluation_version);
  const drawer = page.getByRole("dialog");
  await expect(drawer.getByText("Recalculated from historical inputs", { exact: true })).toBeVisible();
  await expect(drawer.getByText(decision.snapshot_id, { exact: true })).toBeVisible();
  await expect(drawer.getByText(decision.mapping_version, { exact: true })).toBeVisible();
  await expect(drawer.getByText(decision.evaluation_version, { exact: true })).toBeVisible();
  await expect(drawer.getByText("EV-B-DEL", { exact: true })).toBeVisible();

  const unavailable = new URL(decision.web_path, page.url());
  unavailable.searchParams.set("evaluation_version", `${decision.evaluation_version}-unavailable`);
  await page.goto(unavailable.href);
  await expect(page.getByText("This decision logic version is no longer available for replay.")).toBeVisible();
  await expect(drawer).toBeHidden();

  unavailable.searchParams.set("evaluation_version", decision.evaluation_version);
  const last = decision.snapshot_id.at(-1);
  const missingSnapshot = `${decision.snapshot_id.slice(0, -1)}${last === "0" ? "1" : "0"}`;
  unavailable.searchParams.set("snapshot_id", missingSnapshot);
  await page.goto(unavailable.href);
  await expect(page.getByText("This decision’s data snapshot is no longer available.")).toBeVisible();
  await expect(drawer).toBeHidden();

  await page.getByRole("button", { name: "Check current data", exact: true }).click();
  await expect(drawer.getByText("Result from current data", { exact: true })).toBeVisible();
  expect(new URL(page.url()).searchParams.has("snapshot_id")).toBe(false);
  expect(new URL(page.url()).searchParams.has("evaluation_version")).toBe(false);
});

test("a draft window changes LINE-B in the acceptance preview without changing its stored decision", async ({ page, request }) => {
  const lookup = { order_line_id: "LINE-B", requested_at: "2026-12-06T12:00:00Z" };
  const current = await request.get("/api/retail-returns/eligibility", { params: lookup });
  await expect(current).toBeOK();
  const original = await current.json();
  expect(original.policy.return_window_days).toBe(14);

  await page.goto("/login");
  await page.getByRole("button", { name: "Sign In", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Rules and acceptance cases" })).toBeVisible();
  await page.getByRole("spinbutton", { name: "Draft return window (days)" }).fill("21");
  await page.getByRole("button", { name: "Preview draft", exact: true }).click();

  const results = page.getByRole("table", { name: "Draft acceptance results" });
  const lineB = results.getByRole("row").filter({ hasText: "LINE-B" });
  await expect(lineB.getByRole("cell").nth(0)).toContainText("Expired");
  await expect(lineB.getByRole("cell").nth(1)).toContainText("Eligible");
  const lineC = results.getByRole("row").filter({ hasText: "LINE-C" });
  await expect(lineC.getByRole("cell").nth(0)).toContainText("Missing delivery record");
  await expect(lineC.getByRole("cell").nth(1)).toContainText("Missing delivery record");

  await page.goto(original.web_path);
  const drawer = page.getByRole("dialog");
  await expect(drawer.getByText("Expired", { exact: true })).toBeVisible();
  await expect(drawer.getByText("EV-B-DEL", { exact: true })).toBeVisible();
  expect((await (await request.get("/api/retail-returns/eligibility", { params: lookup })).json()).snapshot_id)
    .toBe(original.snapshot_id);
});

test("requirement coverage distinguishes a binding block from LINE-C missing a delivery record", async ({ page, request }) => {
  const response = await request.get("/api/retail-returns/requirement-coverage");
  await expect(response).toBeOK();
  const report = await response.json();
  expect(report.status).toBe("covered");
  expect(report.acceptance.actual_status).toBe("unknown");

  const issue = {
    id: "delivery_time",
    code: "delivery_time_unbound",
    message_en: "Delivery time is not bound",
    message_zh: "签收时间未绑定",
  };
  await page.route(/\/api\/retail-returns\/(comparison|eligibility)(\?|$)/, (route) => route.fulfill({
    status: 424,
    json: { detail: { code: "requirement_not_covered", requirement_id: report.requirement_id, issues: [issue] } },
  }));
  await page.route("**/api/retail-returns/requirement-coverage*", (route) => route.fulfill({
    json: {
      ...report,
      status: "not_covered",
      checks: report.checks.map((check) => check.id === issue.id
        ? { ...check, ...issue, status: "missing" }
        : check),
      acceptance: { ...report.acceptance, status: "blocked", actual_status: null, reason_code: null, web_path: null },
    },
  }));

  await page.goto("/login");
  await page.getByRole("button", { name: "Sign In", exact: true }).click();
  const coverage = page.getByRole("region", { name: "Requirement coverage" });
  await expect(coverage.getByText("Not covered", { exact: true })).toBeVisible();
  await expect(coverage.getByText(issue.message_en, { exact: true })).toBeVisible();
  await expect(coverage.getByText("Not run", { exact: true })).toBeVisible();
  await expect(coverage.getByRole("link", { name: "Check LINE-C" })).toHaveCount(0);

  await page.goto(report.acceptance.web_path);
  await expect(page.getByRole("alert").getByText(issue.message_en, { exact: true })).toBeVisible();
  const drawer = page.getByRole("dialog");
  await expect(drawer).toHaveCount(0);
  await expect(page.getByText("Undetermined", { exact: true })).toHaveCount(0);

  await page.unrouteAll({ behavior: "wait" });
  await page.goto("/returns");
  await expect(coverage.getByText("Covered", { exact: true })).toBeVisible();
  await expect(coverage.getByText("Passed", { exact: true })).toBeVisible();
  await coverage.getByRole("link", { name: "Check LINE-C" }).click();
  await expect(drawer.getByText("Order ORD-C", { exact: true })).toBeVisible();
  await expect(drawer.getByText("Undetermined", { exact: true })).toBeVisible();
  const deliveryEvidence = drawer.getByRole("listitem").filter({
    has: page.getByRole("heading", { name: "Delivery record", exact: true }),
  });
  await expect(deliveryEvidence).toContainText("Delivery record missing");
});
