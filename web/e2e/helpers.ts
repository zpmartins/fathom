import { expect, type Page } from "@playwright/test";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

// The token `fathom serve` wrote for the demo home (FATHOM_HOME in e2e/server.sh).
export const token = (): string =>
  readFileSync(fileURLToPath(new URL("./.home/.fathom/web_token", import.meta.url)), "utf8").trim();

const inFlight = new WeakMap<Page, number>();

// Wait until the screen's API calls have answered (a tab click is not a
// navigation, so the page's own load state says nothing about them).
export async function settle(page: Page): Promise<void> {
  await page.waitForTimeout(50); // let the click's effects start their requests
  await expect.poll(() => inFlight.get(page) ?? 0, { timeout: 10_000 }).toBe(0);
  await page.waitForTimeout(50); // and render what came back
}

// Open the app signed in, with a theme, naming style and colour theme, and collect errors.
export async function open(
  page: Page,
  opts: { theme?: string; naming?: string; palette?: string } = {},
): Promise<string[]> {
  const errors: string[] = [];
  inFlight.set(page, 0);
  const isApi = (url: string) => new URL(url).pathname.startsWith("/api/");
  const done = (url: string) => {
    if (isApi(url)) inFlight.set(page, Math.max(0, (inFlight.get(page) ?? 0) - 1));
  };
  page.on("request", (r) => {
    if (isApi(r.url())) inFlight.set(page, (inFlight.get(page) ?? 0) + 1);
  });
  // A reload drops the old page's requests without always reporting them.
  page.on("framenavigated", (f) => {
    if (f === page.mainFrame()) inFlight.set(page, 0);
  });
  page.on("requestfinished", (r) => done(r.url()));
  page.on("requestfailed", (r) => done(r.url()));
  page.on("pageerror", (e) => errors.push(`pageerror: ${e.message}`));
  page.on("console", (m) => {
    if (m.type() === "error") errors.push(m.text());
  });
  page.on("response", (r) => {
    if (isApi(r.url()) && r.status() >= 500) errors.push(`${r.status()} ${r.url()}`);
  });
  await page.goto("/");
  await page.evaluate(
    ([t, theme, naming, palette]) => {
      localStorage.setItem("fathom-token", t);
      localStorage.setItem("fathom-theme", theme);
      if (naming) localStorage.setItem("fathom-naming", naming);
      else localStorage.removeItem("fathom-naming");
      if (palette) localStorage.setItem("fathom-palette", palette);
      else localStorage.removeItem("fathom-palette");
    },
    [token(), opts.theme ?? "light", opts.naming ?? "", opts.palette ?? ""],
  );
  await page.reload();
  await expect(page.locator("header.topbar")).toBeVisible();
  await settle(page);
  return errors;
}
