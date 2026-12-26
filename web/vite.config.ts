import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";
import { yaml } from "./yaml-plugin.ts";

// `npm run build` writes into the Python package, which serves it.
// `npm run dev` proxies /api to a running `fathom serve`, and may read the
// built-in naming styles, which are outside web/.
export default defineConfig({
  plugins: [react(), yaml()],
  build: { outDir: "../src/fathom/web/static", emptyOutDir: true },
  server: {
    proxy: { "/api": "http://127.0.0.1:8765" },
    fs: { allow: [".", "../src/fathom/resources/names"] },
  },
});
