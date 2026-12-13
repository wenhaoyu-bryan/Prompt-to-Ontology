import { readFileSync } from "node:fs";
import { test, expect } from "@playwright/test";

test("a fresh visit uses light mode and can change it from the header", async ({
  page,
}) => {
  await page.goto("/login");
  await expect(page.locator("html")).toHaveAttribute("data-theme", "light");
  await page.getByRole("button", { name: "Sign In", exact: true }).click();
  await expect(page).toHaveURL(/\/workspace$/);
  await expect(page.locator("html")).toHaveAttribute("data-theme", "light");
  const header = page.getByRole("banner");
  const theme = header.getByRole("button", { name: "Switch to dark mode" });
  await expect(theme).toBeVisible();
  await expect(header.getByRole("button", { name: "Account menu" })).toBeVisible();
  await expect(page.locator(".sidebar-footer").getByRole("button", { name: "System settings" })).toBeVisible();
  await theme.click();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
  await page.reload();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
  await expect(header.getByRole("button", { name: "Switch to light mode" })).toBeVisible();
});

test("an explicit dark preference persists across navigation and reload", async ({
  page,
}) => {
  await page.addInitScript(() => {
    localStorage.setItem(
      "pto-auth",
      JSON.stringify({ username: "demo", name: "Demo User" }),
    );
    localStorage.setItem("pto-theme-mode", "dark");
  });
  await page.goto("/dashboard");
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
  await expect(
    page.getByRole("button", { name: "Switch to light mode" }),
  ).toBeVisible();
  await page
    .getByRole("menuitem", { name: "node-index Graph Explorer", exact: true })
    .click();
  await expect(page.getByTestId("sigma-graph")).toBeVisible();
  await page.reload();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
});

test("the document has a light initial background without JavaScript", async ({
  browser,
  baseURL,
}) => {
  const context = await browser.newContext({ javaScriptEnabled: false });
  const page = await context.newPage();
  await page.goto(`${baseURL}/login`);
  await expect(page.locator("html")).toHaveAttribute("data-theme", "light");
  await expect(page.locator("html")).toHaveCSS(
    "background-color",
    "rgb(255, 255, 255)",
  );
  await context.close();
});

const version = readFileSync(new URL("../../../VERSION", import.meta.url), "utf8").trim();

test("the workspace ignores retired accents and keeps mapping help inline", async ({ page }) => {
  await page.addInitScript(() => {
    localStorage.setItem("pto-auth", JSON.stringify({ username: "demo", name: "Demo User" }));
    localStorage.setItem("pto-lang", "zh");
    localStorage.setItem("pto-theme-color", "indigo");
  });
  await page.goto("/pipeline?ontology=pet-food");
  const source = page.locator(".ab-source-layout");
  await expect(source.locator("#mapping-mode-help")).toBeVisible();
  await expect(source.locator(".ant-alert-info")).toHaveCount(0);
  await expect(source).not.toContainText(/Pet Food|宠物食品/);
  await page.getByRole("menuitem", { name: /治理与调试/ }).click();
  const menu = page.locator(".sidebar-menu");
  await expect(menu.getByText("分析智能体", { exact: true })).toBeVisible();
  await expect(menu).not.toContainText(/Pet Food|宠物食品/);
  await page.locator(".sidebar-settings-button").click();
  const settings = page.getByRole("dialog");
  await expect(settings.locator(".theme-mode-option")).toHaveCount(2);
  await expect(settings).not.toContainText("主色调");
  await settings.getByRole("tab", { name: "系统信息" }).click();
  await expect(settings.getByText(version, { exact: true })).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(settings).toBeHidden();

  await page.goto("/schema?ontology=pet-food&tab=rules");
  const rules = page.locator(".ant-tabs-tabpane-active");
  await expect(rules.locator(".severity-label").filter({ hasText: "严重" }).first()).toBeVisible();
  const activeTab = page.locator(".ant-tabs-tab-active .ant-tabs-tab-btn").first();
  for (const ink of ["rgb(55, 53, 47)", "rgb(237, 237, 235)"]) {
    await expect(activeTab).toHaveCSS("color", ink);
    await expect(rules.locator(".severity-label").first()).toHaveCSS("color", ink);
    await page.locator(".workspace-theme-button").click();
  }
  await page.goto("/rule-studio?ontology=pet-food");
  await expect(page.locator(".rule-summary .stat-item")).toHaveCount(4);
  await expect(page.locator(".rule-coverage-count").first()).toHaveAccessibleName(/.+ \d+$/);
});

test("the mobile back control keeps its visible arrow and accessible name", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/login");
  await page.getByRole("button", { name: "Sign In", exact: true }).click();
  await expect(page).toHaveURL(/\/workspace$/);
  for (const mode of ["assisted", "schema"]) {
    await page.goto("/pipeline?mode=" + mode);
    const back = page.getByRole("button", { name: "Previous", exact: true });
    await expect(back.locator("svg")).toBeVisible();
  }
});
