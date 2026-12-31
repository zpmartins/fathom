import { expect, test, type Page } from "@playwright/test";

import { open, settle } from "./helpers";

// One check per screen (C6): each screen shows the demo's own content and its
// main control works. The sweep in smoke.spec.ts only proves every screen
// opens without errors. Nothing here changes the vault or calls a model:
// Chat only reads a finished conversation.

const nav = async (page: Page, name: string) => {
  await page.locator("header nav button", { hasText: name }).first().click();
  await settle(page);
};

const settingsTab = async (page: Page, name: string) => {
  await page.locator(".settings-nav button").filter({ hasText: new RegExp(`^${name}`) }).click();
  await settle(page);
};

test("Chat reopens a finished conversation with its steps and answer", async ({ page }) => {
  const errors = await open(page);
  await nav(page, "Chat");
  await page.locator("aside.threads").getByText("What's the status of Project Atlas?").click();
  await settle(page);
  const talk = page.locator("section.conversation");
  await expect(talk.locator("details.steps").first()).toContainText("read_file");
  await expect(talk).toContainText("Project Atlas is amber");
  expect(errors).toEqual([]);
});

test("Meetings shows a past meeting's timeline and opens its notes", async ({ page }) => {
  const errors = await open(page);
  await nav(page, "Meetings");
  await page.locator("main").getByText(/^Atlas steering \d{4}-\d{2}-\d{2}$/).click();
  await settle(page);
  await expect(page.locator("main")).toContainText("decision: dual-run tide gauges 7 days before cutover");
  await page.getByRole("button", { name: "Open the notes" }).click();
  await settle(page);
  await expect(page.locator("main")).toContainText(/wiki\/meetings\/\d{4}-\d{2}-\d{2}-atlas-steering\.md/);
  expect(errors).toEqual([]);
});

test("Notes opens a page from the tree", async ({ page }) => {
  const errors = await open(page);
  await nav(page, "Notes");
  await page.locator("main").getByText("atlas", { exact: true }).first().click();
  await settle(page);
  const main = page.locator("main");
  await expect(main).toContainText("wiki/initiatives/atlas.md");
  await expect(main.getByRole("heading", { name: "Project Atlas" })).toBeVisible();
  await expect(main.getByRole("heading", { name: "Scope" })).toBeVisible();
  expect(errors).toEqual([]);
});

test("People narrows to the 1:1 people and shows a 1:1 agenda", async ({ page }) => {
  const errors = await open(page);
  await nav(page, "People");
  const main = page.locator("main");
  await expect(main.getByText("Jonas Berg").first()).toBeVisible();
  await main.getByLabel("Only people I meet often (1:1)").check();
  await expect(main.getByText("Jonas Berg")).toHaveCount(0); // a supplier, not a 1:1
  await main.getByText("Lena Fischer").first().click();
  await settle(page);
  await expect(main.getByText("1:1 with Lena")).toBeVisible();
  await expect(main.getByRole("button", { name: "Copy as Markdown" })).toBeVisible();
  expect(errors).toEqual([]);
});

test("Connections draws the graph and its themes", async ({ page }) => {
  const errors = await open(page);
  await nav(page, "Connections");
  const main = page.locator("main");
  await expect(main).toContainText(/\d+ pages · \d+ links/);
  expect(await main.locator("svg circle").count()).toBeGreaterThan(20);
  await expect(main).toContainText("Project Atlas and Tidepool");
  // finding a page ignores case, also in names with capitals inside
  await main.getByLabel("Find a page to focus on").fill("customer sso");
  await expect(main.getByText("Compass (customer SSO)").first()).toBeVisible();
  expect(errors).toEqual([]);
});

test("Progress opens one goal's dashboard", async ({ page }) => {
  const errors = await open(page);
  await nav(page, "Progress");
  const main = page.locator("main");
  await expect(main).toContainText("Active goals");
  await main.locator("select").first().selectOption("initiative:atlas");
  await settle(page);
  await expect(main).toContainText("Next key date");
  await expect(main).toContainText("Tide-gauge cutover");
  await expect(main.getByRole("row", { name: /Sign off firmware 4\.2 schema/ })).toBeVisible();
  expect(errors).toEqual([]);
});

test("Worklog filters by person", async ({ page }) => {
  const errors = await open(page);
  await nav(page, "Worklog");
  const main = page.locator("main");
  const count = async () => Number((await main.getByText(/^\d+ entr(y|ies)/).first().innerText()).split(" ")[0]);
  const all = await count();
  expect(all).toBeGreaterThan(1);
  await main.getByLabel("Person").selectOption({ label: "Lena Fischer" });
  await settle(page);
  const hers = await count();
  expect(hers).toBeLessThan(all);
  expect(errors).toEqual([]);
});

test("History steps back a week", async ({ page }) => {
  const errors = await open(page);
  await nav(page, "History");
  const main = page.locator("main");
  await expect(main).toContainText(/\d+ changes/);
  const range = async () => (await main.innerText()).split("\n").find((l) => / – /.test(l)) ?? "";
  const thisWeek = await range();
  await main.getByRole("button", { name: "Previous week" }).click();
  await settle(page);
  expect(await range()).not.toEqual(thisWeek);
  expect(errors).toEqual([]);
});

test("Settings → Tool decisions lists tools and filters to those that ask", async ({ page }) => {
  const errors = await open(page);
  await nav(page, "Settings");
  await settingsTab(page, "Tool decisions");
  const body = page.locator(".settings-body");
  await expect(body).toContainText(/\d+ run/);
  await expect(body).toContainText("add_note");
  await body.getByRole("radio", { name: "Asks", exact: true }).click();
  await settle(page);
  await expect(body.getByText("add_note", { exact: true })).toHaveCount(0); // it runs
  expect(errors).toEqual([]);
});

test("Settings → Usage lists every agent and opens its limits", async ({ page }) => {
  const errors = await open(page);
  await nav(page, "Settings");
  await settingsTab(page, "Usage");
  const body = page.locator(".settings-body");
  await expect(body).toContainText("orchestrator");
  await body.getByRole("button", { name: "Limits of librarian" }).click();
  await expect(body.getByRole("group", { name: "Limits of librarian" })).toBeVisible();
  await expect(body.getByRole("button", { name: "Save limits" }).first()).toBeDisabled();
  expect(errors).toEqual([]);
});

test("Settings → Workflows starts empty and offers a new one", async ({ page }) => {
  const errors = await open(page);
  await nav(page, "Settings");
  await settingsTab(page, "Workflows");
  const body = page.locator(".settings-body");
  await expect(body).toContainText("No workflows yet");
  await body.getByRole("button", { name: "New workflow" }).click();
  await expect(body.getByLabel("Describe the workflow")).toBeVisible();
  await expect(body.getByRole("button", { name: "Send" })).toBeDisabled();
  await body.getByRole("button", { name: "Cancel" }).click();
  await expect(body).toContainText("No workflows yet");
  expect(errors).toEqual([]);
});

test("a naming style of your own: made, used on every screen's words, shared and deleted", async ({ page }) => {
  const errors = await open(page);
  await nav(page, "Settings");
  await settingsTab(page, "Appearance");
  const body = page.locator(".settings-body");
  await body.getByRole("button", { name: "New style" }).click();
  await body.getByLabel("Style name").fill("Space");
  await body.getByLabel("Picture").selectOption("fleet-map");
  await body.getByLabel("Initiative", { exact: true }).fill("Mission");
  await body.getByLabel("Initiatives", { exact: true }).fill("Missions");
  await body.getByText("Screens and buttons").click();
  await body.getByLabel("Dashboards", { exact: true }).fill("Mission control");
  await body.getByRole("button", { name: "Save and use" }).click();
  await settle(page);
  await expect(page.locator("header nav")).toContainText("Mission control");

  // still there after a reload, before and after the server answers
  await page.reload();
  await settle(page);
  await nav(page, "Mission control");
  await expect(page.locator("main")).toContainText("Active missions");

  await nav(page, "Settings");
  await settingsTab(page, "Appearance");
  const [file] = await Promise.all([
    page.waitForEvent("download"),
    body.getByRole("button", { name: "Export Space" }).click(),
  ]);
  expect(file.suggestedFilename()).toBe("space.yaml");
  await body.getByLabel("Naming style file (.yaml)").setInputFiles(await file.path());
  await expect(body.getByRole("button", { name: "Edit Space" })).toHaveCount(2);
  page.on("dialog", (d) => void d.accept());
  for (const left of [1, 0]) {
    await body.getByRole("button", { name: "Delete Space" }).first().click();
    await expect(body.getByRole("button", { name: "Edit Space" })).toHaveCount(left);
  }
  await expect(page.locator("header nav")).toContainText("Progress");
  expect(errors).toEqual([]);
});

for (const [naming, tab, heading] of [
  ["nautical", "Charts", "Fleet map"],
  ["galaxy", "War room", "Star map"],
  ["epic-quest", "Watchtower", "Quest map"],
  ["pirates", "Spyglass", "Treasure map"],
] as const) {
  test(`the ${heading.toLowerCase()} on a goal's page opens a project (${naming})`, async ({ page }) => {
    const errors = await open(page, { naming });
    await nav(page, tab);
    await page.locator("main").getByRole("button", { name: /Atlas/ }).first().click();
    await expect(page.getByRole("heading", { name: heading })).toBeVisible();
    const map = page.getByRole("img", { name: `Project Atlas: ${heading.toLowerCase()}` });
    await map.getByRole("button", { name: /Tidepool/ }).focus();
    await page.keyboard.press("Enter");
    await expect(page.getByRole("heading", { name: heading })).toHaveCount(0);
    await expect(page.locator("main")).toContainText("Tidepool");
    expect(errors).toEqual([]);
  });
}

test("Settings → Monitoring is off and says what would be sent", async ({ page }) => {
  const errors = await open(page);
  await nav(page, "Settings");
  await settingsTab(page, "Monitoring");
  const body = page.locator(".settings-body");
  await expect(body.getByLabel("Send agent runs to LangSmith")).not.toBeChecked();
  await expect(body.getByRole("note", { name: "What is sent" })).toContainText("text from your vault");
  expect(errors).toEqual([]);
});
