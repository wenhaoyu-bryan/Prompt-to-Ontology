// @ts-check
import { test, expect } from '@playwright/test';

/**
 * Route and lazy loading smoke tests.
 * Verifies each main route loads without white-screen or uncaught errors.
 *
 * Auth: sets localStorage 'pto-auth' before navigating.
 * Run against the dev server or a production preview with an isolated API.
 */

const ROUTES = [
  { path: '/models', titleKey: null, fallback: 'Model configuration' },
  { path: '/dashboard',          titleKey: 'title',         fallback: 'Dashboard' },
  { path: '/workspace',         titleKey: null,            fallback: 'Ontology workspace' },
  { path: '/pipeline',           titleKey: null,            fallback: 'Build with your data' },
  { path: '/schema',             titleKey: null,            fallback: 'Ontology Manager' },
  { path: '/review',             titleKey: null,            fallback: 'Review Queue' },
  { path: '/objects',            titleKey: null,            fallback: 'Objects' },
  { path: '/graph',              titleKey: null,            fallback: 'Graph Explorer' },
  { path: '/rule-studio',        titleKey: null,            fallback: 'Rule Studio' },
  { path: '/agent',              titleKey: null,            fallback: 'Agent' },
  { path: '/agent-traces',       titleKey: null,            fallback: 'Agent Traces' },
  { path: '/verified-qa',        titleKey: null,            fallback: 'Evaluation & feedback' },
  { path: '/graph-governance',   titleKey: null,            fallback: 'Graph Governance' },
  { path: '/settings',           titleKey: null,            fallback: 'Settings' },
];

// Set mock auth before each test
test.beforeEach(async ({ page }) => {
  await page.addInitScript(() => {
    localStorage.setItem('pto-auth', JSON.stringify({
      username: 'demo',
      name: 'Demo User',
    }));
  });
});

test.describe('Route Smoke Tests', () => {
  test('legacy demo route opens the ontology workspace', async ({ page }) => {
    await page.goto('/demo-center');
    await expect(page).toHaveURL(/\/workspace$/);
    await expect(page.getByRole('heading', { name: 'Ontology workspace' })).toBeVisible();
  });

  for (const route of ROUTES) {
    test(`${route.path} loads without crash`, async ({ page }) => {
      const errors = [];
      page.on('pageerror', (err) => errors.push(err.message));

      const response = await page.goto(route.path, { waitUntil: 'domcontentloaded', timeout: 20000 });

      // No HTTP error
      expect(response?.status()).toBeLessThan(500);

      // Check the route content rather than a matching sidebar label.
      const main = page.locator('main');
      await expect(main).toBeVisible();
      await expect(main).toContainText(route.fallback);
      expect(errors.filter(e => !e.includes('ResizeObserver'))).toEqual([]);
    });
  }
});

// Vite serves source modules in development and hashed chunks in preview.
const graphModule = /\/(?:src\/pages\/graph\.jsx|assets\/graph-[\w-]+\.js)(?:\?.*)?$/;

test('the graph loads on first use and the workspace stays navigable while it loads', async ({ page }) => {
  await page.goto('/returns');
  const order = page.getByRole('article', { name: 'ORD-B' });
  await expect(order).toBeVisible();

  let release;
  const waiting = new Promise(resolve => { release = resolve; });
  await page.route(graphModule, async route => {
    await waiting;
    await route.continue();
  });

  const graph = page.getByRole('menuitem', { name: /Graph Explorer/ });
  try {
    await graph.click();
    await expect(page.getByRole('main').getByRole('status')).toHaveText('Loading...');
    await page.getByRole('menuitem', { name: /Ontology workspace/ }).click();
    await expect(page.getByRole('heading', { name: 'Ontology workspace' })).toBeVisible();
  } finally {
    release();
  }

  await page.goBack();
  await expect(page.getByTestId('sigma-graph').locator('canvas').first()).toBeVisible();
  await page.goForward();
  await expect(page.getByRole('heading', { name: 'Ontology workspace' })).toBeVisible();
});

test('a failed graph download can be reloaded at the original evidence link', async ({ page }) => {
  await page.route(graphModule, route => route.abort(), { times: 1 });
  await page.goto('/graph?question=Q03');
  await expect(page.getByRole('main')).toContainText('This page could not be loaded.');
  await expect(page.getByRole('menuitem', { name: /Ontology workspace/ })).toBeVisible();
  await page.getByRole('button', { name: 'Reload page' }).click();
  await expect(page.getByTestId('graph-evidence-panel')).toContainText('WhiskerPro Adult Chicken Formula');
  await expect(page).toHaveURL(/\/graph\?question=Q03/);
});
