import { expect, test, type Page } from "@playwright/test";
import { execFileSync } from "node:child_process";

import { open, settle, token } from "./helpers";

test("asks for the token and refuses a wrong one", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByLabel("Token")).toBeVisible();
  await page.getByLabel("Token").fill("not-the-token");
  await page.getByRole("button", { name: "Open" }).click();
  // the first API call fails with 401 and the app asks again
  await expect(page.getByLabel("Token")).toBeVisible();
  await page.getByLabel("Token").fill(token());
  await page.getByRole("button", { name: "Open" }).click();
  await expect(page.locator("header.topbar")).toBeVisible();
});

for (const [theme, naming, palette] of [
  ["light", "plain", "ocean"],
  ["dark", "formal", "forest"],
  ["dark", "nautical", "sunset"],
  ["light", "nautical", "twilight"],
  ["dark", "galaxy", "starfield"],
  ["light", "epic-quest", "old-map"],
  ["dark", "pirates", "black-flag"],
] as const) {
  test(`every screen and Settings tab opens without errors (${theme}, ${naming}, ${palette})`, async ({ page }) => {
    const errors = await open(page, { theme, naming, palette });
    const tabs = page.locator("header nav button");
    const count = await tabs.count();
    expect(count).toBeGreaterThanOrEqual(9);
    for (let i = 0; i < count; i++) {
      const name = (await tabs.nth(i).innerText()).trim();
      await tabs.nth(i).click();
      await expect(tabs.nth(i)).toHaveClass(/active/);
      await settle(page);
      await expect(page.locator("main div.error"), `error box on ${name}`).toHaveCount(0);
      expect(errors, `on ${name}`).toEqual([]);
    }
    // The last screen is Settings: open each of its tabs.
    const settings = page.locator(".settings-nav button");
    const n = await settings.count();
    expect(n).toBeGreaterThanOrEqual(6);
    for (let i = 0; i < n; i++) {
      const name = (await settings.nth(i).innerText()).trim().split("\n")[0];
      await settings.nth(i).click();
      await settle(page);
      await expect(page.locator("main div.error"), `error box on Settings: ${name}`).toHaveCount(0);
      expect(errors, `on Settings: ${name}`).toEqual([]);
    }
  });
}

const accent = (page: Page) =>
  page.evaluate(() => getComputedStyle(document.querySelector("header.topbar")!).backgroundColor);

test("the top bar switch flips light and dark, and a colour theme applies in both", async ({ page }) => {
  const errors = await open(page, { theme: "light" });
  const sw = page.getByRole("switch", { name: "Dark mode" });
  await expect(sw).toHaveAttribute("aria-checked", "false");
  const lightOcean = await accent(page);
  await sw.click();
  await expect(sw).toHaveAttribute("aria-checked", "true");
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
  const darkOcean = await accent(page);
  expect(darkOcean).not.toBe(lightOcean);

  await page.locator("header nav button").last().click(); // Settings
  await page.locator(".settings-nav button", { hasText: "Appearance" }).click();
  await page.getByRole("radio", { name: /Graphite/ }).click();
  await expect(page.getByRole("radio", { name: /Graphite/ })).toHaveAttribute("aria-checked", "true");
  await expect(page.locator("html")).toHaveAttribute("data-palette", "graphite");
  expect(await accent(page)).toBe("rgb(11, 12, 14)"); // graphite, dark
  await sw.click();
  expect(await accent(page)).toBe("rgb(37, 41, 46)"); // graphite, light

  await page.reload(); // both choices are kept
  await expect(page.locator("html")).toHaveAttribute("data-palette", "graphite");
  await expect(page.getByRole("switch", { name: "Dark mode" })).toHaveAttribute("aria-checked", "false");
  expect(errors).toEqual([]);
});

test("search opens a page", async ({ page }) => {
  const errors = await open(page);
  await page.keyboard.press("Control+k");
  const box = page.getByRole("dialog").locator("input");
  await box.fill("Atlas");
  await expect(page.getByRole("dialog").getByText(/Atlas/).first()).toBeVisible();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await expect(page.locator(".markdown h1").first()).toContainText(/Atlas/);
  expect(errors).toEqual([]);
});

test("a to-do can be ticked done and reopened", async ({ page }) => {
  const errors = await open(page);
  await page.locator("header nav button", { hasText: "To-dos" }).click();
  const rows = page.locator("ul.todo > li");
  const first = rows.filter({ has: page.locator("input:not([disabled])") }).first();
  await expect(first).toBeVisible();
  const text = (await first.locator(".todo-text").innerText()).trim();
  const exact = new RegExp(`^${text.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}$`);
  const row = () => rows.filter({ has: page.locator(".todo-text", { hasText: exact }) });
  await first.getByRole("checkbox").click(); // the box ticks once the server saved it
  await expect(row()).toHaveCount(0);
  await page.locator(".chips button", { hasText: /^Done/ }).click();
  await expect(row().first()).toBeVisible();
  await expect(row().first().getByRole("checkbox")).toBeChecked();
  await row().first().getByRole("checkbox").click();
  await expect(row()).toHaveCount(0);
  expect(errors).toEqual([]);
});

test("a worklog line links its names and shows on the person's page", async ({ page }) => {
  const errors = await open(page);
  await page.locator("header nav button", { hasText: "Worklog" }).click();
  await settle(page);
  const box = page.getByLabel("What did you work on?");
  await box.fill("Went through the e2e checklist with Jonas of the project Harbor for 25m");
  await expect(page.locator(".wl-preview .wl-chip", { hasText: "Jonas Berg" })).toBeVisible();
  await box.press("Enter");
  await settle(page);
  const entry = page.locator(".wl-entry", { hasText: "e2e checklist" });
  await expect(entry).toBeVisible();
  await expect(entry.locator("button.wl-link", { hasText: "Harbor" })).toBeVisible();
  await page.getByLabel("Person").selectOption({ label: "Jonas Berg" });
  await settle(page);
  await expect(entry).toBeVisible();
  await page.locator("header nav button", { hasText: "People" }).click();
  await page.locator(".person-row", { hasText: "Jonas Berg" }).click();
  await settle(page);
  await expect(page.locator(".wl-card", { hasText: "e2e checklist" })).toBeVisible();
  await page.locator(".wl-card button", { hasText: "Open worklog" }).click();
  await settle(page);
  await expect(page.getByLabel("Person")).toHaveValue("jonas-berg");
  await page.locator(".wl-entry", { hasText: "e2e checklist" }).getByRole("button", { name: "remove" }).click();
  await page.getByRole("button", { name: "remove it" }).click();
  await expect(page.locator(".wl-entry", { hasText: "e2e checklist" })).toHaveCount(0);
  expect(errors).toEqual([]);
});

test("an approval rule change is saved and kept", async ({ page }) => {
  const errors = await open(page);
  await page.locator("header nav button", { hasText: "Settings" }).click();
  await page.locator(".settings-nav button", { hasText: "Approvals" }).click();
  await settle(page);
  const row = page.locator("table.rules tbody tr").filter({ has: page.locator('input[aria-label="Tool"][value="delete"]') });
  await expect(row).toHaveCount(1);
  await row.getByLabel("Decision").selectOption("deny");
  await page.locator(".sticky-actions button", { hasText: "Save" }).click();
  await expect(page.getByText("Saved. The next tool call uses these rules.")).toBeVisible();
  await page.reload();
  await page.locator("header nav button", { hasText: "Settings" }).click();
  await page.locator(".settings-nav button", { hasText: "Approvals" }).click();
  await settle(page);
  await expect(row.getByLabel("Decision")).toHaveValue("deny");
  expect(errors).toEqual([]);
});

test("the setup check shows what a real run still needs, without a model", async ({ page }) => {
  const errors = await open(page);
  await page.locator("header nav button", { hasText: "Settings" }).click();
  await page.locator(".settings-nav button", { hasText: "Setup check" }).click();
  await settle(page);
  // the demo home has no model: choosing one is the one thing to fix
  await expect(page.locator(".doctor-verdict")).toContainText("Not ready");
  await expect(page.locator(".doctor-check.fail")).toContainText("no model chosen yet");
  await expect(page.locator(".doctor-check.fail")).toContainText("fathom setup");
  await expect(page.locator(".doctor-group .card-title")).toHaveText(["Setup", "Models", "Tools", "Running"]);
  expect(errors).toEqual([]);
});

test("with no model set up, a bar leads to the setup wizard", async ({ page }) => {
  const errors = await open(page);
  const bar = page.locator(".no-model");
  await expect(bar).toContainText("No model can answer yet");
  await bar.getByRole("button", { name: "Set up a model" }).click();
  await settle(page);
  const form = page.getByRole("form", { name: "Set up a model" });
  await expect(form.locator(".choice")).toHaveCount(6);
  await form.locator(".choice", { hasText: "Anthropic" }).click();
  await expect(form.locator("input[type=password]")).toBeVisible();
  await expect(form.getByLabel("Server address")).toHaveCount(0);
  await form.locator(".choice", { hasText: "Any OpenAI-compatible server" }).click();
  await expect(form.getByLabel("Server address")).toBeVisible();
  await expect(form.getByRole("button", { name: "Save and use it" })).toBeDisabled();
  expect(errors).toEqual([]);
});

test("the search model is set up on its own, and turned off again", async ({ page }) => {
  const errors = await open(page);
  await page.locator("header nav button", { hasText: "Settings" }).click();
  await page.locator(".settings-nav button", { hasText: "Keys & models" }).click();
  await settle(page);
  const section = page.getByRole("region", { name: "Search model" });
  const select = section.getByLabel("Search with");
  await expect(select).toHaveValue(""); // words only (server.sh)
  await section.getByRole("button", { name: "Set up the search model" }).click();
  const form = page.getByRole("form", { name: "Set up the search model" });
  await expect(form.locator(".choice")).toHaveCount(4);
  await form.locator(".choice", { hasText: "Ollama" }).click();
  await form.getByLabel("Model", { exact: false }).last().fill("bge-m3");
  await form.getByRole("button", { name: "Save and use it" }).click(); // asks no server
  await expect(section.getByText("The search model (embedding) is now bge-m3.")).toBeVisible();
  await expect(select).toHaveValue("embedding");
  await expect(section.getByRole("button", { name: "Build the index now" })).toBeVisible();
  await settle(page);
  await select.selectOption("");
  await expect(section.getByText("Search matches words only.").first()).toBeVisible();
  await settle(page);
  await expect(page.locator(".no-model")).toContainText("No model can answer yet"); // chat is as it was
  expect(errors).toEqual([]);
});

test("a new agent is drafted from plain words, reviewed and created", async ({ page }) => {
  const errors = await open(page);
  await page.locator("header nav button", { hasText: "Settings" }).click();
  await settle(page);
  await page.getByRole("button", { name: "New agent" }).click();
  await page.getByLabel("What should the agent do?").fill("Weekdays at 8:30, list overdue to-dos about project budgets");
  await page.locator(".agent-start button", { hasText: "Draft it" }).click();
  const review = page.locator(".agent-review");
  await expect(review.getByText("Review the new agent")).toBeVisible();
  await expect(review.locator(".chip.on", { hasText: "actions" })).toBeVisible();
  await expect(review.getByText("weekdays at 08:30", { exact: true })).toBeVisible();
  await review.locator("input.mono").first().fill("budget-watch");
  await review.locator("button", { hasText: "Create agent" }).click();
  await expect(page.locator(".agent-review")).toHaveCount(0);
  await expect(page.locator(".item-head .name", { hasText: "budget-watch" })).toBeVisible();
  // duplicate it from its editor
  await page.locator(".item.open button", { hasText: "Duplicate" }).click();
  await page.getByLabel("New agent name").fill("budget-watch-two");
  await page.locator(".item.open button", { hasText: "Make the copy" }).click();
  await expect(page.locator(".item-head .name", { hasText: "budget-watch-two" })).toBeVisible();
  expect(errors).toEqual([]);
});

test("a notes archive is uploaded and imported", async ({ page }) => {
  // A two-note zip, built with Python's zipfile (the e2e server needs Python anyway).
  const zip = execFileSync("python3", [
    "-c",
    "import io,sys,zipfile\nb=io.BytesIO()\nz=zipfile.ZipFile(b,'w')\n" +
      "z.writestr('Team wiki/Onboarding.md','# Onboarding\\n')\nz.writestr('Team wiki/Runbook.txt','restart it\\n')\n" +
      "z.close()\nsys.stdout.buffer.write(b.getvalue())",
  ]);
  const errors = await open(page);
  await page.locator("header nav button", { hasText: "Settings" }).click();
  await page.locator(".settings-nav button", { hasText: "Import notes" }).click();
  await settle(page);
  await page.getByLabel("Notes archive (.zip)").setInputFiles({ name: "Team wiki.zip", mimeType: "application/zip", buffer: zip });
  await expect(page.locator(".import .item-head .sub", { hasText: "2 notes, 0 attachments" })).toBeVisible();
  await page.getByRole("button", { name: "Import 2 notes" }).click();
  await expect(page.getByText(/Imported 2 notes into raw\/imports\/team-wiki/)).toBeVisible();
  await expect(page.locator(".import .item-head", { hasText: "0 of 2 ingested" }).first()).toBeVisible();
  // the same file again: Fathom asks, and merging it adds nothing
  await page.getByLabel("Notes archive (.zip)").setInputFiles({ name: "Team wiki.zip", mimeType: "application/zip", buffer: zip });
  await expect(page.getByText("You imported this before.")).toBeVisible();
  await expect(page.getByRole("button", { name: "Import 2 notes" })).toBeDisabled();
  await page.locator(".again .choice", { hasText: "Merge" }).click();
  await page.getByRole("button", { name: "Merge 2 notes" }).click();
  await expect(page.getByText("Nothing to change: raw/imports/team-wiki is up to date.")).toBeVisible();
  await expect(page.locator(".import .item-head", { hasText: "ingested" })).toHaveCount(1);
  expect(errors).toEqual([]);
});

test("Today starts meeting notes from a calendar event", async ({ page }) => {
  const errors = await open(page);
  await expect(page.locator("header nav button.active")).toHaveText("Today");
  const kelp = page.locator("ul.agenda li", { hasText: "Kelp invoice check-in" });
  await expect(kelp).toBeVisible();
  await expect(page.locator("ul.agenda li", { hasText: "Kittiwake firmware sync" }).getByRole("button", { name: "Finish notes" })).toBeVisible();
  await kelp.getByRole("button", { name: "Start notes" }).click();
  await expect(page.locator("header nav button.active")).toHaveText("Meetings");
  await expect(page.getByText("Kelp invoice check-in").first()).toBeVisible();
  await page.locator("header nav button", { hasText: "Today" }).click();
  await expect(kelp.getByRole("button", { name: "Continue notes" })).toBeVisible();
  expect(errors).toEqual([]);
});

test("Today shows the prep for a meeting", async ({ page }) => {
  const errors = await open(page);
  const atlas = page.locator("ul.agenda li", { hasText: "Atlas dual-run planning" });
  const prep = atlas.getByRole("button", { name: "Prep" });
  // it opens by itself when the meeting is minutes away
  if ((await prep.getAttribute("aria-expanded")) !== "true") await prep.click();
  const panel = atlas.getByLabel("Meeting prep");
  await expect(panel.getByText("Atlas steering")).toBeVisible();
  await expect(panel.getByText("Project Atlas")).toBeVisible();
  await expect(panel.getByText("Marta Oliveira")).toBeVisible();
  expect(errors).toEqual([]);
});

test("Today opens what others owe you", async ({ page }) => {
  const errors = await open(page);
  const card = page.locator("section.card", { hasText: "Waiting on others" });
  await expect(card.getByText(/overdue/).first()).toBeVisible();
  await card.getByRole("button", { name: "Open" }).click();
  await expect(page.locator("header nav button.active")).toHaveText("To-dos");
  const priya = page.locator(".card.owed", { hasText: "Priya Raman" });
  await expect(priya.getByRole("button", { name: "Copy a nudge" })).toBeVisible();
  await expect(page.locator(".card.owed", { hasText: "Alex Moreno" })).toHaveCount(0);
  expect(errors).toEqual([]);
});

test("a to-do can be snoozed and given a priority", async ({ page }) => {
  const errors = await open(page);
  await page.locator("header nav button", { hasText: "To-dos" }).click();
  const row = page.locator("ul.todo li", { hasText: "Add ingest-lag alert for tide gauges" });
  await expect(row.getByText("🔁 every week")).toBeVisible();
  await row.getByRole("button", { name: "Snooze, priority, repeat" }).click();
  await row.getByLabel("Priority").selectOption("high");
  await expect(row.getByTitle("high priority")).toBeVisible();
  await row.getByLabel("Snooze").selectOption({ index: 1 });
  await expect(row).toHaveCount(0);
  await page.getByRole("button", { name: /^Snoozed/ }).click();
  await expect(page.locator("ul.todo li", { hasText: "Add ingest-lag alert for tide gauges" })).toBeVisible();
  expect(errors).toEqual([]);
});

test("an integration plugin is turned on and off", async ({ page }) => {
  const errors = await open(page);
  await page.locator("header nav button", { hasText: "Settings" }).click();
  await page.locator(".settings-nav button", { hasText: "Integrations" }).click();
  const card = page.locator(".card.plugin", { hasText: "Issues and team wiki" });
  await card.getByRole("button", { name: "Set up" }).click();
  await card.getByLabel("issues").selectOption("tracker");
  await card.getByRole("button", { name: "Turn on" }).click();
  await expect(page.locator(".card.plugin.on", { hasText: "Issues and team wiki" })).toBeVisible();
  await page.locator(".settings-nav button", { hasText: "who does the work" }).click();
  await expect(page.getByText("work-tracker", { exact: true }).first()).toBeVisible();
  await page.locator(".settings-nav button", { hasText: "Integrations" }).click();
  const on = page.locator(".card.plugin.on", { hasText: "Issues and team wiki" });
  await on.getByRole("button", { name: "Settings" }).click();
  await on.getByRole("button", { name: "Turn off" }).click();
  await expect(page.locator(".card.plugin.on")).toHaveCount(0);
  expect(errors).toEqual([]);
});

test("each MCP tool is set to run, ask or block", async ({ page }) => {
  const errors = await open(page);
  await page.locator("header nav button", { hasText: "Settings" }).click();
  await expect(page.getByText("Only you can change anything on this screen.")).toBeVisible();
  await page.locator(".settings-nav button", { hasText: "MCP servers" }).click();
  const head = page.locator(".item-head", { hasText: "tracker" });
  await expect(head.getByText(/tools not set/)).toBeVisible();
  await head.click();
  await expect(page.getByText("Tools this server offers")).toBeVisible();
  const changed = page.locator(".tool-table tr", { hasText: "transition_issue" });
  await expect(changed.getByText("changed, asks")).toBeVisible();
  const row = page.locator(".tool-table tr", { hasText: "create_issue" });
  await expect(row.getByText("not set, asks")).toBeVisible();
  await page.getByRole("radiogroup", { name: "Setting for create_issue" }).getByRole("radio", { name: "Ask me" }).click();
  await expect(page.getByText("create_issue: Ask me.")).toBeVisible();
  await expect(row.getByText("not set, asks")).toHaveCount(0);
  await page.getByRole("radiogroup", { name: "Setting for transition_issue" }).getByRole("radio", { name: "Ask me" }).click();
  await expect(changed.getByText("changed, asks")).toHaveCount(0);
  expect(errors).toEqual([]);
});

test("a drafted reply is edited and discarded", async ({ page }) => {
  const errors = await open(page);
  await expect(page.getByText("1 drafted reply to review")).toBeVisible();
  await page.locator("header button.bell").click();
  const card = page.locator(".card.draft", { hasText: "Ravi Menon sent the November invoice" });
  await expect(card).toBeVisible();
  await card.getByLabel("Message").fill("Hi Ravi, the storage line looks high. Can you check it?");
  await card.getByRole("button", { name: "Save" }).click();
  await expect(page.getByText("Saved.")).toBeVisible();
  await page.reload();
  await page.locator("header button.bell").click();
  await expect(page.locator(".card.draft").getByLabel("Message")).toHaveValue("Hi Ravi, the storage line looks high. Can you check it?");
  await page.locator(".card.draft").getByRole("button", { name: "Discard" }).click();
  await expect(page.locator(".card.draft")).toHaveCount(0);
  expect(errors).toEqual([]);
});

test("Waiting for you offers an always-allow rule and saves it", async ({ page }) => {
  const errors = await open(page);
  await page.locator("header button.bell").click();
  const hint = page.locator(".card.hint", { hasText: "add_comment" });
  await expect(hint).toBeVisible();
  await hint.getByRole("button", { name: "Always allow" }).click();
  await expect(page.getByText("Saved: add_comment (mcp:tracker) now runs without asking.")).toBeVisible();
  await expect(hint).toHaveCount(0);
  expect(errors).toEqual([]);
});

test("quick capture adds a to-do that Today shows", async ({ page, request }) => {
  const errors = await open(page);
  const manifest = await request.get("/manifest.webmanifest");
  expect(manifest.headers()["content-type"]).toContain("application/manifest+json");
  expect((await manifest.json()).shortcuts[0].url).toBe("/?capture=1");
  await page.keyboard.press("c");
  const box = page.getByRole("dialog", { name: "Capture" });
  await expect(box).toBeVisible();
  await box.getByLabel("What to capture").fill("Check the buoy batteries @Tomás today");
  await box.getByLabel("What to capture").press("Enter");
  await expect(box.getByText(/Check the buoy batteries/)).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(box).toHaveCount(0);
  await expect(page.locator(".today-due .todo-text", { hasText: "Check the buoy batteries" })).toBeVisible();
  expect(errors).toEqual([]);
});

test("a page's diagram is drawn, and a new one is added in the block editor", async ({ page }) => {
  const errors = await open(page);
  await page.keyboard.press("Control+k");
  await page.getByRole("dialog").locator("input").fill("Atlas");
  await expect(page.getByRole("dialog").getByText(/Atlas/).first()).toBeVisible();
  await page.keyboard.press("Enter");
  // The status diagram is drawn (the bundled Mermaid runs under the CSP).
  await expect(page.locator(".pageview .diagram svg").first()).toBeVisible({ timeout: 15_000 });

  await page.getByRole("button", { name: "Edit", exact: true }).click();
  await expect(page.getByTestId("block-editor")).toBeVisible();
  await page.locator(".cell-insert.always").getByRole("button", { name: "+ Diagram" }).click();
  await page.getByLabel("Diagram source").fill("flowchart LR\n  Idea --> Plan");
  await expect(page.getByTestId("diagram-editor").locator("svg")).toBeVisible({ timeout: 15_000 });
  await page.getByTestId("diagram-editor").getByRole("button", { name: "Done" }).click();
  await page.getByRole("button", { name: "Source" }).click();
  await expect(page.getByLabel("Page markdown")).toHaveValue(/```mermaid\nflowchart LR\n  Idea --> Plan\n```\n$/);
  await page.getByRole("button", { name: "Save" }).click();
  await expect(page.locator(".notice")).toContainText("Saved");
  await expect(page.locator(".pageview .diagram svg")).toHaveCount(2, { timeout: 15_000 });
  expect(errors).toEqual([]);
});
