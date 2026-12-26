import { setNotify, useNotify } from "../../notify";
import { PALETTES, PALETTE_INFO, setPalette, usePalette } from "../../palette";
import { setTheme, THEMES, THEME_LABEL, useTheme } from "../../theme";
import { NamingStyles } from "./NamingStyles";

const NOTIFY_HINT = {
  on: "This browser shows a notification when something new waits for you while Fathom is in the background.",
  off: "Get a browser notification when an approval, a question or a note to check is waiting and this tab is in the background.",
  blocked: "This browser blocks notifications for this page. Allow them in the site settings, then turn them on here.",
  unsupported: "This browser cannot show notifications.",
} as const;

// Light or dark, the colour theme, notifications and the naming style. The choices are kept in this
// browser; naming styles of the owner's own are files in the Fathom home.
export function Appearance() {
  const theme = useTheme();
  const palette = usePalette();
  const notify = useNotify();
  return (
    <div className="page">
      <h2>Appearance</h2>
      <p className="muted">Your choices are kept in this browser. Your pages, tags and files keep their names; only the screens change.</p>

      <h4>Light or dark</h4>
      <div className="presets">
        {THEMES.map((t) => (
          <button
            key={t}
            className={theme === t ? "chip on" : "chip"}
            onClick={() => setTheme(t)}
          >
            {THEME_LABEL[t]}
          </button>
        ))}
      </div>

      <p className="muted small">The switch in the top bar flips between light and dark in one click.</p>

      <h4>Colours</h4>
      <div className="palette-cards" role="radiogroup" aria-label="Colour theme">
        {PALETTES.map((p) => {
          const info = PALETTE_INFO[p];
          return (
            <button
              key={p}
              role="radio"
              aria-checked={palette === p}
              className={palette === p ? "palette-card on" : "palette-card"}
              onClick={() => setPalette(p)}
            >
              <span className="swatches" aria-hidden="true">
                {[info.light, info.dark].map((set, i) => (
                  <span key={i} className="swatch-set" style={{ background: set[2] }}>
                    <span style={{ background: set[0] }} />
                    <span style={{ background: set[1] }} />
                  </span>
                ))}
              </span>
              <b>{info.label}</b>
              <span className="muted small">{info.hint}</span>
            </button>
          );
        })}
      </div>
      <p className="muted small">
        Each works in light and dark, and colours the dashboards, the fleet map and the graph too.
        Status colours (on track, at risk, off track) stay the same in every one.
      </p>

      <h4>Notifications</h4>
      <div className="presets">
        <button
          className={notify === "on" ? "chip on" : "chip"}
          disabled={notify === "blocked" || notify === "unsupported"}
          aria-pressed={notify === "on"}
          onClick={() => void setNotify(notify !== "on")}
        >
          {notify === "on" ? "🔔 On" : "🔕 Off"}
        </button>
      </div>
      <p className="muted small">
        {NOTIFY_HINT[notify]} For notices on your phone while the browser is closed, set{" "}
        <code>notify</code> in <code>config.yaml</code>.
      </p>

      <NamingStyles />
    </div>
  );
}
