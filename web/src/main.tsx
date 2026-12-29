import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { App } from "./App";
import { captureToken } from "./api";
import "./style.css";
import "./palettes.css";
import "./pictures.css";
import { applyPalette } from "./palette";
import { applyTheme } from "./theme";

captureToken();
applyTheme();
applyPalette();
// Fathom serves this computer only, so the app keeps nothing offline. A
// service worker left by 0.1.0 (offline phone capture, withdrawn) is removed.
if ("serviceWorker" in navigator) {
  navigator.serviceWorker
    .getRegistrations()
    .then((all) => Promise.all(all.map((r) => r.unregister())))
    .catch(() => undefined);
}
createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
