import { expect, test } from "@playwright/test";

test("a data-only snapshot supports direct checks and a selected shipment without sample questions", async ({ page }) => {
  // Keep the shared CI dataset intact. Only suppress optional review material.
  await page.route("**/api/retail-returns/rule-coverage*", route =>
    route.fulfill({ json: { requirements_version: null, rules: [] } }));
  await page.route("**/api/retail-returns/comparison*", async route => {
    if (new URL(route.request().url()).searchParams.has("requested_at")) return route.continue();
    const response = await route.fetch();
    await route.fulfill({ response, json: { ...await response.json(), cases: [], requested_at: null } });
  });
  await page.goto("/returns");
  await page.getByRole("button", { name: "Sign In", exact: true }).click();
  const main = page.getByRole("main");
  await main.getByLabel("Order line ID").fill("LINE-B");
  await main.getByLabel("Requested at (UTC)").fill("2026-12-06T12:00:00Z");
  await expect(main.getByRole("button", { name: "Simulate policy change" })).toHaveCount(0);
  await main.getByRole("button", { name: "Check eligibility" }).click();
  await expect(page.getByRole("dialog")).toContainText("EV-B-DEL");

  await page.goto("/rule-studio?ontology=retail-returns&node_type=FulfillmentEvent&node=EV-C-SHIP");
  await expect(main.getByText(/No acceptance cases are configured/)).toBeVisible();
  await expect(main.getByRole("tab", { name: "Preview policy draft" })).toBeDisabled();
  await main.getByLabel("Requested at (UTC)").fill("2026-12-06T12:00:00Z");
  await main.getByRole("button", { name: "Check eligibility" }).click();
  await expect(main.getByRole("row", { name: /LINE-C/ })).toContainText("Undetermined");
  await page.reload();
  await expect(main.getByRole("row", { name: /LINE-C/ })).toContainText("Undetermined");
});

test("the returns ontology compares imported orders and opens decision evidence", async ({ page }) => {
  await page.goto("/login");
  await page.getByRole("button", { name: "Sign In", exact: true }).click();
  await expect(page).toHaveURL(/\/workspace$/);
  await expect(page.getByRole("menuitem", { name: /Retail returns/i })).toHaveCount(0);
  await page.getByRole("link", { name: "Return policies", exact: true }).click();
  await page.getByRole("menuitem", { name: /Rules & validation/ }).click();
  await page.getByRole("link", { name: "Compare decisions", exact: true }).click();
  await expect(page).toHaveURL(/\/returns$/);
  await expect(page.getByRole("menuitem", { name: /pet food/i })).toHaveCount(0);
  await expect(page.getByRole("menuitem", { name: /Ontology workspace/ })).toBeVisible();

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
  await drawer.getByText("Decision versions", { exact: true }).click();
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

  await page.goto("/returns");
  await page.getByRole("button", { name: "Sign In", exact: true }).click();
  const simulation = page.getByRole("button", { name: "Simulate policy change" });
  await expect(simulation).toBeInViewport();
  await expect(page.getByRole("article", { name: "ORD-B" })).toContainText("Expired");
  await simulation.click();
  await page.getByRole("spinbutton", { name: "Draft return window (days)" }).fill("21");
  await page.getByRole("button", { name: "Preview draft", exact: true }).click();

  const results = page.getByRole("table", { name: "Draft acceptance results" });
  await expect(results.getByRole("columnheader", { name: "Active policy" })).toBeVisible();
  await expect(results.getByRole("columnheader", { name: "Draft · preview only", exact: true })).toBeVisible();
  await expect(page.getByRole("article", { name: "ORD-B" })).toContainText("Expired");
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


test("returns evidence opens the same decision in the ontology workspace", async ({ page }) => {
  const legacyCalls = [];
  page.on("request", (request) => {
    const pathname = new URL(request.url()).pathname;
    if (["/api/graph", "/api/rule-studio/rules", "/api/ontology/pet_food/schema"].includes(pathname)) {
      legacyCalls.push(pathname);
    }
  });

  await page.goto("/returns");
  await page.getByRole("button", { name: "Sign In", exact: true }).click();
  await page.getByRole("button", { name: "View decision evidence for ORD-B" }).click();

  const drawer = page.getByRole("dialog");
  const evidenceUrl = new URL(await drawer.getByRole("link", { name: "Open this decision" }).getAttribute("href"), page.url());
  await drawer.getByRole("link", { name: "View in graph" }).click();
  await expect(page).toHaveURL(/\/graph\?/);

  const graphUrl = new URL(page.url());
  expect(graphUrl.searchParams.get("ontology")).toBe("retail-returns");
  for (const field of ["order_line_id", "requested_at", "snapshot_id", "evaluation_version"]) {
    expect(graphUrl.searchParams.get(field)).toBe(evidenceUrl.searchParams.get(field));
  }
  await expect(page.getByTestId("sigma-graph")).toBeVisible();

  await page.getByRole("menuitem", { name: /Rules and validation|Rules & validation/ }).click();
  await expect(page).toHaveURL(/\/rule-studio\?/);
  await expect(page.getByRole("row", { name: /LINE-B.*RET-02.*Expired/ })).toBeVisible();
  expect(new URL(page.url()).searchParams.get("snapshot_id")).toBe(evidenceUrl.searchParams.get("snapshot_id"));
  expect(legacyCalls).toEqual([]);
});

test("system settings keeps the current decision and draft state in place", async ({ page }) => {
  await page.goto("/returns");
  await page.getByRole("button", { name: "Sign In", exact: true }).click();
  await page.getByRole("button", { name: "Simulate policy change" }).click();
  const draft = page.getByRole("spinbutton", { name: "Draft return window (days)" });
  await draft.fill("21");
  const url = page.url();

  await page.locator(".sidebar-footer").getByRole("button", { name: "System settings" }).click();
  const dialog = page.getByRole("dialog", { name: "System Settings" });
  await expect(dialog.getByRole("tab", { name: "Preferences" })).toHaveAttribute("aria-selected", "true");
  const dialogHeight = await dialog.evaluate((element) => element.offsetHeight);
  await dialog.getByRole("tab", { name: "System", exact: true }).click();
  await expect(dialog.getByText("API Configuration", { exact: true })).toBeVisible();
  expect(await dialog.evaluate((element) => element.offsetHeight)).toBe(dialogHeight);
  await dialog.getByRole("tab", { name: "Maintenance", exact: true }).click();
  await expect(dialog.getByRole("tabpanel", { name: "Maintenance" })).toBeVisible();
  expect(await dialog.evaluate((element) => element.offsetHeight)).toBe(dialogHeight);
  await expect(page).toHaveURL(url);
  await page.keyboard.press("Escape");
  await expect(dialog).toBeHidden();
  await expect(draft).toHaveValue("21");
  await expect(page).toHaveURL(url);

  await page.getByRole("button", { name: "Account menu" }).click();
  await expect(page.getByText("Local account", { exact: true })).toBeVisible();
  await expect(page.getByRole("menuitem", { name: /Sign Out|Logout/i })).toBeVisible();
});

test("returns graph keeps relationship filters when the language changes", async ({ page }) => {
  await page.goto("/login");
  await page.getByRole("button", { name: "Sign In", exact: true }).click();
  await page.getByRole("link", { name: "Return policies", exact: true }).click();
  await page.getByRole("menuitem", { name: /Graph Explorer/ }).click();
  await expect(page.getByTestId("sigma-graph")).toBeVisible();

  await page.getByRole("button", { name: "Relationships" }).click();
  await page.getByRole("checkbox", { name: "Delivery event" }).uncheck();
  await expect(page.locator(".graph-heading")).toContainText("14 relationships");
  await page.locator(".sidebar-footer").getByRole("button", { name: "System settings" }).click();
  const settings = page.getByRole("dialog", { name: "System Settings" });
  await settings.getByText("Chinese", { exact: true }).click();
  await page.keyboard.press("Escape");
  await expect(settings).toBeHidden();

  await expect(page.locator(".graph-heading")).toContainText("14 条关系");
  await page.getByRole("button", { name: "关系筛选" }).click();
  await expect(page.getByRole("checkbox", { name: "签收事件" })).not.toBeChecked();
  await expect(page.getByRole("checkbox", { name: "包含明细" })).toBeChecked();
});

test("the ontology list keeps the same navigation and can reopen the pinned work page", async ({ page, request }) => {
  const lookup = await request.get("/api/retail-returns/eligibility", {
    params: { order_line_id: "LINE-B", requested_at: "2026-12-06T12:00:00Z" },
  });
  await expect(lookup).toBeOK();
  const decision = await lookup.json();
  const workUrl = new URL(decision.web_path, "http://localhost");
  workUrl.pathname = "/graph";
  workUrl.searchParams.set("ontology", "retail-returns");
  workUrl.searchParams.set("node", "LINE-B");

  await page.goto(workUrl.pathname + workUrl.search);
  await page.getByRole("button", { name: "Sign In", exact: true }).click();
  await expect(page.getByTestId("sigma-graph")).toBeVisible();

  const workNav = page.locator(".app-sider .sidebar-menu");
  const visibleItems = () => workNav.getByRole("menuitem").allTextContents();
  const before = await visibleItems();

  await workNav.getByRole("menuitem", { name: /Ontology workspace/ }).click();
  await expect(page).toHaveURL(/\/workspace$/);
  await expect.poll(visibleItems).toEqual(before);
  await page.reload();
  await expect.poll(visibleItems).toEqual(before);

  await page.getByRole("link", { name: "Return to previous view" }).click();
  const back = new URL(page.url());
  expect(back.pathname).toBe(workUrl.pathname);
  expect(Object.fromEntries(back.searchParams)).toEqual(Object.fromEntries(workUrl.searchParams));
  await expect(page.getByTestId("sigma-graph")).toBeVisible();
  await expect(page.getByRole("button", { name: /Delivery event EV-B-DEL/ })).toBeVisible();
});


test("reference tools stay disabled through global settings while navigation retains the retail pin", async ({ page, request }) => {
  const response = await request.get("/api/retail-returns/eligibility", {
    params: { order_line_id: "LINE-B", requested_at: "2026-12-06T12:00:00Z" },
  });
  await expect(response).toBeOK();
  const { web_path } = await response.json();
  const workUrl = new URL(web_path, "http://localhost");
  workUrl.pathname = "/graph";
  workUrl.searchParams.set("ontology", "retail-returns");

  await page.goto(workUrl.pathname + workUrl.search);
  await page.getByRole("button", { name: "Sign In", exact: true }).click();
  await expect(page.getByTestId("sigma-graph")).toBeVisible();

  await page.getByRole("menuitem", { name: /Agents & models/ }).click();
  await expect(page).toHaveURL(/\/models$/);
  const governance = page.getByRole("menuitem", { name: /Governance & tools/ });
  await governance.click();
  await expect(governance).toHaveAttribute("aria-expanded", "true");
  for (const name of [/Review Queue/, /Graph Governance/, /Dashboard/, /Agent Traces/]) {
    await expect(page.getByRole("menuitem", { name })).toHaveAttribute("aria-disabled", "true");
  }
  await expect(page).toHaveURL(/\/models$/);

  await page.getByRole("menuitem", { name: /Graph Explorer/ }).click();
  await expect(page).toHaveURL(/\/graph\?/);
  const back = new URL(page.url());
  expect(back.pathname).toBe(workUrl.pathname);
  expect(Object.fromEntries(back.searchParams)).toEqual(Object.fromEntries(workUrl.searchParams));
  await expect(page.getByRole("button", { name: /Delivery event EV-B-DEL/ })).toBeVisible();
});
