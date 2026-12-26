import type { Plugin } from "vite";
import { parse } from "yaml";

// Lets the app import a .yaml file as data, read at build time: the built-in
// naming styles are the same files the server reads (src/fathom/resources/names).
export function yaml(): Plugin {
  return {
    name: "fathom-yaml",
    transform(text, id) {
      if (!id.endsWith(".yaml")) return null;
      return { code: `export default ${JSON.stringify(parse(text))};`, map: null, moduleType: "js" };
    },
  };
}
