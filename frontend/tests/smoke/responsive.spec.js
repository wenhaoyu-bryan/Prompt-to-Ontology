// @ts-check
import { test, expect } from '@playwright/test';

/**
 * Responsive smoke test for Phase 44D.
 * Verifies mobile viewport doesn't cause horizontal overflow.
 */

const MOBILE_VIEWPORT = { width: 390, height: 844 };

const MOBILE_ROUTES = [
  ['/models', 'Model configuration'],
  ['/dashboard', 'Dashboard'],
  ['/pipeline', 'Build with your data'],
  ['/graph', 'Graph Explorer'],
  ['/settings', 'Settings'],
];

test.beforeEach(async ({ page }) => {
  await page.addInitScript(() => {
    localStorage.setItem('pto-auth', JSON.stringify({
      username: 'demo',
      name: 'Demo User',
    }));
  });
});

test.describe('Responsive Smoke (390 × 844)', () => {
  for (const [route, title] of MOBILE_ROUTES) {
    test(`${route} has no horizontal overflow on mobile`, async ({ page }) => {
      await page.setViewportSize(MOBILE_VIEWPORT);

      const errors = [];
      page.on('pageerror', (err) => errors.push(err.message));

      await page.goto(route, { waitUntil: 'domcontentloaded', timeout: 20000 });
      // The shell is visible before the route bundle has loaded.
      const main = page.getByRole('main');
      await expect(main).toBeVisible();
      await expect(main).toContainText(title);

      // No uncaught errors
      expect(errors.filter(e => !e.includes('ResizeObserver'))).toEqual([]);

      // No horizontal scrollbar on body
      const scrollWidth = await page.evaluate(() => document.body.scrollWidth);
      const clientWidth = await page.evaluate(() => document.body.clientWidth);
      expect(scrollWidth).toBeLessThanOrEqual(clientWidth + 2); // 2px tolerance

      // Content is visible
      const body = await page.textContent('body');
      expect(body?.length).toBeGreaterThan(10);
    });
  }
});

for (const viewport of [{ width: 1280, height: 800 }, MOBILE_VIEWPORT]) {
  test(`pipeline keeps its heading and stepper visible while content scrolls at ${viewport.width}px`, async ({ page }) => {
    await page.setViewportSize(viewport);
    await page.goto("/pipeline?mode=manual");
    await page.locator('.pipeline-source-card').filter({ hasText: 'pet_food_products' }).click();
    await page.locator('.pipeline-step-footer button').last().click();
    await expect(page.getByText('Column Profiles')).toBeVisible();

    const header = page.locator('.pipeline-page-header');
    const stepper = page.locator('.pipeline-stepper');
    const workflow = page.locator('.pipeline-workflow');
    const before = await Promise.all([header.boundingBox(), stepper.boundingBox()]);

    await workflow.evaluate(element => { element.scrollTop = element.scrollHeight; });
    await expect.poll(() => workflow.evaluate(element => element.scrollTop)).toBeGreaterThan(0);

    const after = await Promise.all([header.boundingBox(), stepper.boundingBox()]);
    expect(after[0]?.y).toBeCloseTo(before[0]?.y ?? 0, 0);
    expect(after[1]?.y).toBeCloseTo(before[1]?.y ?? 0, 0);
    expect(await page.evaluate(() => window.scrollY)).toBe(0);
    await expect(header.getByText('Data Pipeline')).toBeVisible();
    await expect(stepper.getByText('Profile Data', { exact: true }).first()).toBeVisible();
  });
}

test("desktop reload never mounts the mobile navigation trigger", async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 800 });
  await page.addInitScript(() => {
    const selector = 'button[aria-label="Open navigation"]';
    new MutationObserver((records) => {
      for (const { addedNodes, removedNodes } of records) {
        for (const node of [...addedNodes, ...removedNodes]) {
          if (node instanceof Element && (node.matches(selector) || node.querySelector(selector))) {
            document.documentElement.setAttribute("data-mobile-nav-mounted", "true");
          }
        }
      }
    }).observe(document, { childList: true, subtree: true });
  });
  await page.goto("/workspace");
  await page.reload();
  await expect(page.locator(".app-sider")).toBeVisible();
  await expect(page.getByRole("menuitem", { name: /Ontology workspace/ })).toBeVisible();
  await expect(page.locator("html")).not.toHaveAttribute("data-mobile-nav-mounted", "true");
});

test("the tablet rail and mobile drawer stay usable across reload", async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.setViewportSize({ width: 900, height: 800 });
  await page.goto("/workspace");
  await page.reload();
  await expect(page.locator(".app-sider")).toHaveCSS("width", "64px");
  await expect(page.getByRole("menuitem", { name: /Ontology workspace/ })).toBeVisible();
  await expect(page.locator(".sidebar-footer").getByRole("button", { name: "System settings" })).toBeVisible();

  await page.setViewportSize(MOBILE_VIEWPORT);
  await page.reload();
  await expect(page.locator(".app-sider")).toHaveCount(0);
  const header = page.getByRole("banner");
  await expect(header.getByRole("button", { name: "Switch to dark mode" })).toBeInViewport();
  await expect(header.getByRole("button", { name: "Account menu" })).toBeInViewport();
  const trigger = page.getByRole("button", { name: "Open navigation" });
  await trigger.click();
  await expect(page.getByRole("menuitem", { name: /Ontology workspace/ })).toBeVisible();
  await page.locator(".sidebar-footer").getByRole("button", { name: "System settings" }).click();
  const dialog = page.getByRole("dialog", { name: "System Settings" });
  await expect(dialog).toBeVisible();
  const dialogHeight = await dialog.evaluate((element) => element.offsetHeight);
  await dialog.getByRole("tab", { name: "System", exact: true }).click();
  await expect(dialog.getByRole("tabpanel", { name: "System", exact: true })).toBeVisible();
  expect(await dialog.evaluate((element) => element.offsetHeight)).toBe(dialogHeight);
  await page.keyboard.press("Escape");
  await expect(dialog).toBeHidden();
  await expect(trigger).toBeFocused();
});
