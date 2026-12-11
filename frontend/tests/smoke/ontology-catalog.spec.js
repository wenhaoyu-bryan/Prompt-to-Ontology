import { test, expect } from "@playwright/test";
import { randomUUID } from "node:crypto";

async function signIn(page) {
  await page.goto("/login");
  await page.getByRole("button", { name: "Sign In", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Ontology workspace" })).toBeVisible();
}

test("the workspace opens real ontologies and their stored records", async ({ page }) => {
  await signIn(page);
  const main = page.getByRole("main");
  await expect(main.getByRole("link", { name: "Pet Food", exact: true })).toBeVisible();
  await expect(main.getByText(/Demo Center|View decision demo|Reference ontologies/i)).toHaveCount(0);
  await main.getByRole("link", { name: "Return policies", exact: true }).click();
  await expect(page).toHaveURL(/\/objects\?ontology=retail-returns$/);
  await expect(main.getByRole("button", { name: "EV-C-SHIP", exact: true })).toBeVisible();

  await page.getByRole("menuitem", { name: /\bModel$/ }).click();
  await expect(main.getByRole("cell", { name: "Policy version", exact: true })).toBeVisible();
  await expect(main.getByRole("cell", { name: "Fulfillment event", exact: true })).toBeVisible();

  await page.getByRole("menuitem", { name: /Ontology workspace$/ }).click();
  await main.getByRole("link", { name: "Pet Food", exact: true }).click();
  await expect(main.getByRole("heading", { name: "Ontology Manager", exact: true })).toBeVisible();
  await expect(main.getByText("PetFoodProduct", { exact: true }).first()).toBeVisible();
});

test("creating a different domain saves its own blank model and definitions", async ({ page, request }) => {
  await signIn(page);
  const name = "Facilities " + randomUUID().slice(0, 8);
  await page.getByRole("button", { name: "New ontology", exact: true }).click();
  const form = page.getByRole("dialog", { name: "New ontology" });
  await form.getByRole("textbox", { name: "Ontology name" }).fill(name);
  await form.getByRole("textbox", { name: "Description (optional)" }).fill("Equipment and service records");
  await form.getByRole("button", { name: "Create", exact: true }).click();
  await expect(page.getByRole("heading", { name, exact: true })).toBeVisible();
  const id = new URL(page.url()).searchParams.get("ontology");
  expect(id).toMatch(/^ont_[a-f0-9]{32}$/);
  await expect(page.getByRole("menuitem", { name: /Object Explorer$/ })).toHaveAttribute("aria-disabled", "true");

  await page.getByRole("button", { name: "New object type", exact: true }).click();
  const object = page.getByRole("dialog", { name: "New object type" });
  await object.getByRole("textbox", { name: "Technical name", exact: true }).fill("Machine");
  await object.getByRole("textbox", { name: "Display label", exact: true }).fill("Machine");
  await object.getByRole("button", { name: "Save definition", exact: true }).click();
  await expect(page.getByRole("dialog", { name: "Machine", exact: true })).toBeVisible();
  await page.reload();
  await expect(page.getByRole("heading", { name, exact: true })).toBeVisible();
  const design = await request.get(`/api/ontology/${id}/design`);
  await expect(design).toBeOK();
  expect(Object.keys((await design.json()).object_types)).toEqual(["Machine"]);
  const saved = page.getByRole("dialog", { name: "Machine", exact: true });
  await saved.getByRole("button", { name: "Close", exact: true }).last().click();
  await expect(saved).toBeHidden();

  await page.getByRole("menuitem", { name: /Ontology workspace$/ }).click();
  await expect(page.getByRole("row", { name: new RegExp(name) })).toContainText("In design");
  await page.goto(`/objects?ontology=${id}`);
  await expect(page.getByText("This view does not support this ontology or its snapshot.")).toBeVisible();
});
