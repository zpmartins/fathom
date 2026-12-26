import { defineConfig } from "@playwright/test";

// Browser checks of the built web UI against `fathom serve` on a demo vault
// (npm run build first; e2e/server.sh makes the vault). No model is called.
const port = Number(process.env.E2E_PORT ?? 8799);

export default defineConfig({
  testDir: "e2e",
  timeout: 30_000,
  workers: 1, // one server and one vault: tests that change it run in order
  reporter: process.env.CI ? [["list"], ["github"]] : "list",
  use: {
    baseURL: `http://127.0.0.1:${port}`,
    viewport: { width: 1360, height: 900 },
    trace: "off",
    // A preinstalled Chromium (cloud sandboxes) can be named here.
    launchOptions: process.env.PW_CHROMIUM ? { executablePath: process.env.PW_CHROMIUM } : {},
  },
  webServer: {
    command: "sh e2e/server.sh",
    url: `http://127.0.0.1:${port}/`,
    timeout: 180_000,
    reuseExistingServer: false,
    stdout: "ignore",
    stderr: "pipe",
  },
});
