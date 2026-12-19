import { expect, test } from "@playwright/test";

const open = async (page, params) => {
  await page.goto("/graph?" + new URLSearchParams({ ontology: "retail-returns", ...params }));
  await page.getByRole("button", { name: "Sign In", exact: true }).click();
  await expect(page.getByRole("navigation", { name: "Graph views" })).toBeVisible();
};

test("trace stays pinned through model, one hop, expansion, back and reload", async ({ page }) => {
  await open(page, { view: "trace", order_line_id: "LINE-B", requested_at: "2026-12-06T12:00:00Z" });
  const main = page.getByRole("main");
  const tabs = main.getByRole("navigation", { name: "Graph views" });
  await expect(main.locator(".gv-result header")).toContainText("6 days late");
  await expect(main.locator(".gv-aside")).toContainText("EV-B-DEL");
  await main.getByText("Paths", { exact: true }).click();
  await expect(main.locator(".gv-step").filter({ hasText: "EV-B-DEL" })).toBeVisible();
  const fixed = new URL(page.url()).searchParams;
  expect(fixed.get("snapshot_id")).toMatch(/^[0-9a-f]{64}$/);
  await tabs.getByRole("button", { name: "Objects" }).click();
  await expect(main.locator(".gv-object")).toHaveCount(4);
  await main.getByRole("button", { name: "Expand ORD-B", exact: true }).click();
  await expect(main.locator(".gv-object").filter({ hasText: "RET-02" })).toBeVisible();
  await page.reload();
  await expect(main.locator(".gv-object").filter({ hasText: "RET-02" })).toBeVisible();
  await main.locator(".gv-object .gv-face").filter({ hasText: "EV-B-SHIP" }).click();
  await expect(main.locator(".gv-aside")).toContainText("Not cited by this decision");
  await tabs.getByRole("button", { name: "Model", exact: true }).click();
  await expect(main.locator(".gv-model")).toHaveCount(4);
  await main.locator(".gv-tag").filter({ hasText: "policy" }).click();
  await expect(main.locator(".gv-aside")).toContainText("effective_from");
  await tabs.getByRole("button", { name: "Decision trace" }).click();
  await expect(main.locator(".gv-step").filter({ hasText: "EV-B-DEL" })).toBeVisible();
  for (const key of ["snapshot_id", "evaluation_version", "order_line_id", "requested_at"]) {
    expect(new URL(page.url()).searchParams.get(key)).toBe(fixed.get(key));
  }
});

test("missing evidence and unavailable historical inputs never become rejection or live data", async ({
  page,
}) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await open(page, { view: "trace", order_line_id: "LINE-C", requested_at: "2026-12-06T12:00:00Z" });
  const main = page.getByRole("main");
  await expect(main.locator(".gv-result header")).toContainText("Undetermined");
  await main.getByText("Paths", { exact: true }).click();
  await expect(main.locator(".gv-stack .gap")).toContainText("Delivery record");
  await expect(main.locator(".gv-stack")).not.toContainText("EV-C-SHIP");
  await main.getByRole("button", { name: "Objects", exact: true }).click();
  await expect(main.locator(".gv-stack")).toContainText("EV-C-SHIP");
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
  const url = new URL(page.url());
  url.searchParams.set("snapshot_id", "0".repeat(64));
  await page.goto(url.toString());
  await expect(main.getByRole("alert")).toHaveText("Snapshot unavailable");
  await expect(main.locator(".gv-card")).toHaveCount(0);
});
