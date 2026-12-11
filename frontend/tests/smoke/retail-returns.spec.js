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
    await expect(drawer.getByRole("link", { name: "Open this decision" })).toHaveAttribute("href", /\?order_line_id=LINE-[AB]&requested_at=/);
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
