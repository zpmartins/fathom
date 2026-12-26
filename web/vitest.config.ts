import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";
import { yaml } from "./yaml-plugin.ts";

// Unit and component tests (npm test). The browser end-to-end checks are in
// e2e/ and run with npm run e2e against a `fathom demo` vault.
export default defineConfig({
  plugins: [react(), yaml()],
  test: {
    environment: "jsdom",
    include: ["src/**/*.test.{ts,tsx}"],
    restoreMocks: true,
  },
});
