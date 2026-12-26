import { useCallback, useEffect, useRef, useState } from "react";
import { api, forgetToken, hasToken, setToken, type Interrupt } from "./api";
import { Actions } from "./screens/Actions";
import { Activity } from "./screens/Activity";
import { Approvals } from "./screens/Approvals";
import { Chat } from "./screens/Chat";
import { Dashboard } from "./screens/Dashboard";
import { Graph } from "./screens/Graph";
import { Knowledge } from "./screens/Knowledge";
import { Meetings } from "./screens/Meetings";
import { People } from "./screens/People";
import { Settings, type Tab } from "./screens/Settings";
import { MODELS_CHANGED } from "./screens/settings/Models";
import { Today } from "./screens/Today";
import { Worklog } from "./screens/Worklog";
import type { WorklogFilter } from "./api";
import { SearchPalette } from "./components/SearchPalette";
import { CaptureBox } from "./components/CaptureBox";
import { setOwnStyles, useNames, type NamesData } from "./naming";
import { announce, pendingKey } from "./notify";
import { toggleDark, useDark } from "./theme";

// The quick light/dark switch, always in the top bar. The colour theme and
// "follow the system" are in Settings → Appearance.
function DarkSwitch() {
  const dark = useDark();
  return (
    <button
      className="mode-switch"
      role="switch"
      aria-checked={dark}
      aria-label="Dark mode"
      title={dark ? "Switch to light mode" : "Switch to dark mode"}
      onClick={toggleDark}
    >
      <span className="mode-icon" aria-hidden="true">
        {dark ? (
          <svg viewBox="0 0 24 24" width="18" height="18">
            <path d="M20 14.5A8 8 0 0 1 9.5 4a8 8 0 1 0 10.5 10.5Z" fill="currentColor" />
          </svg>
        ) : (
          <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round">
            <circle cx="12" cy="12" r="4.2" fill="currentColor" stroke="none" />
            <path d="M12 2.5v2.2M12 19.3v2.2M2.5 12h2.2M19.3 12h2.2M5.3 5.3l1.6 1.6M17.1 17.1l1.6 1.6M5.3 18.7l1.6-1.6M17.1 6.9l1.6-1.6" />
          </svg>
        )}
      </span>
      <span className="mode-label">{dark ? "Dark" : "Light"}</span>
    </button>
  );
}

const SCREENS = ["Today", "Chat", "Meetings", "Actions", "Knowledge", "People", "Graph", "Dashboard", "Worklog", "Activity", "Settings"] as const;
const LABEL_KEY = {
  Today: "today",
  Chat: "chat",
  Meetings: "meetings",
  Actions: "tasks",
  Knowledge: "knowledge",
  People: "people",
  Graph: "graph",
  Dashboard: "dashboard",
  Worklog: "worklog",
  Activity: "activity",
  Settings: "settings",
} as const;
type Screen = (typeof SCREENS)[number] | "Approvals";

export function App() {
  const names = useNames();
  const [screen, setScreen] = useState<Screen>("Today");
  const [authed, setAuthed] = useState(hasToken());
  const [pending, setPending] = useState<Interrupt[]>([]);
  const [mcpWaiting, setMcpWaiting] = useState(0); // write calls from MCP clients (F-028)
  const [captureWaiting, setCaptureWaiting] = useState(0); // captures from email to review (F-039)
  const [issuesWaiting, setIssuesWaiting] = useState(0); // issues to move to done (F-048)
  const [flowWaiting, setFlowWaiting] = useState(0); // workflow runs at an approval stop (F-043)
  const [gardenWaiting, setGardenWaiting] = useState(0); // the gardener's change set (F-029)
  const [dummy, setDummy] = useState(false); // dummy mode: no model, no MCP servers
  const [noModel, setNoModel] = useState(false); // no chat model can answer yet
  const [settings, setSettings] = useState<{ tab?: Tab; visit: number }>({ visit: 0 });
  const [openThread, setOpenThread] = useState<string | null>(null);
  const [openPage, setOpenPage] = useState<string | null>(null);
  const [typedToken, setTypedToken] = useState("");
  const [searching, setSearching] = useState(false);
  // The installed app's "Capture" shortcut opens /?capture=1.
  const [capturing, setCapturing] = useState(() => new URLSearchParams(window.location.search).has("capture"));
  const [captureCount, setCaptureCount] = useState(0); // a capture refreshes Today
  const [pageVisit, setPageVisit] = useState(0); // a new visit reopens the same page
  const [graphFocus, setGraphFocus] = useState<string | null>(null);
  const [graphVisit, setGraphVisit] = useState(0);
  const [openMeeting, setOpenMeeting] = useState<string | null>(null);
  const [tasksView, setTasksView] = useState<{ view: "open" | "waiting"; visit: number }>({ view: "open", visit: 0 });
  const [meetingVisit, setMeetingVisit] = useState(0);
  const [worklog, setWorklog] = useState<{ filter: WorklogFilter; visit: number }>({ filter: {}, visit: 0 });
  const showWorklog = useCallback((filter: WorklogFilter) => {
    setWorklog((w) => ({ filter, visit: w.visit + 1 }));
    setScreen("Worklog");
  }, []);
  const showMeeting = useCallback((id: string) => {
    setOpenMeeting(id);
    setMeetingVisit((n) => n + 1);
    setScreen("Meetings");
  }, []);
  const showThread = useCallback((id: string) => {
    setOpenThread(id);
    setScreen("Chat");
  }, []);
  const showInGraph = useCallback((id: string) => {
    setGraphFocus(id);
    setGraphVisit((n) => n + 1);
    setScreen("Graph");
  }, []);
  const showPage = useCallback((p: string) => {
    setOpenPage(p);
    setPageVisit((n) => n + 1);
    setScreen("Knowledge");
  }, []);

  // Keys of the items already seen, so a notification names only new ones.
  // null until the first load: what waits when the page opens is not news.
  const seen = useRef<Set<string> | null>(null);
  const refreshPending = useCallback(async () => {
    try {
      api<{ pending: unknown[] }>("/mcp/pending")
        .then((m) => setMcpWaiting(Array.isArray(m?.pending) ? m.pending.length : 0))
        .catch(() => setMcpWaiting(0));
      api<{ pending: unknown[] }>("/capture/review")
        .then((c) => setCaptureWaiting(Array.isArray(c?.pending) ? c.pending.length : 0))
        .catch(() => setCaptureWaiting(0));
      api<{ offers: unknown[] }>("/issue-todos/offers")
        .then((j) => setIssuesWaiting(Array.isArray(j?.offers) ? j.offers.length : 0))
        .catch(() => setIssuesWaiting(0));
      api<{ runs: unknown[] }>("/workflow-runs/waiting")
        .then((w) => setFlowWaiting(Array.isArray(w?.runs) ? w.runs.length : 0))
        .catch(() => setFlowWaiting(0));
      api<{ current: { changes?: unknown[] } | null }>("/gardener")
        .then((g) => setGardenWaiting(g?.current?.changes?.length ? 1 : 0))
        .catch(() => setGardenWaiting(0));
      const now = (await api<{ pending: Interrupt[] }>("/approvals")).pending;
      const known = seen.current;
      seen.current = new Set(now.map(pendingKey));
      setPending(now);
      if (known !== null) {
        announce(
          now.filter((p) => !known.has(pendingKey(p))),
          () => setScreen("Approvals"),
        );
      }
    } catch {
      /* shown on the screens that need it */
    }
  }, []);

  useEffect(() => {
    const onUnauthorized = () => {
      forgetToken();
      setAuthed(false);
    };
    window.addEventListener("fathom-unauthorized", onUnauthorized);
    return () => window.removeEventListener("fathom-unauthorized", onUnauthorized);
  }, []);

  useEffect(() => {
    if (!authed) return;
    refreshPending();
    const t = window.setInterval(refreshPending, 10_000);
    return () => window.clearInterval(t);
  }, [authed, refreshPending]);

  useEffect(() => {
    if (!authed) return;
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setSearching((s) => !s);
        return;
      }
      const t = e.target as HTMLElement | null;
      const typing = !!t && (t.tagName === "INPUT" || t.tagName === "TEXTAREA" || t.tagName === "SELECT" || t.isContentEditable);
      if (!typing && !e.metaKey && !e.ctrlKey && !e.altKey && e.key.toLowerCase() === "c") {
        e.preventDefault();
        setCapturing(true);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [authed]);

  // The owner's own naming styles (F-050); the copy in this browser shows until then.
  useEffect(() => {
    if (!authed) return;
    api<NamesData>("/names")
      .then((d) => {
        if (Array.isArray(d?.styles)) setOwnStyles(d.styles);
      })
      .catch(() => {});
  }, [authed]);

  useEffect(() => {
    if (!authed) return;
    const load = () =>
      api<{ dummy?: boolean; model_ready?: boolean }>("/health")
        .then((h) => {
          setDummy(Boolean(h?.dummy));
          setNoModel(h?.model_ready === false);
        })
        .catch(() => setDummy(false));
    load();
    window.addEventListener(MODELS_CHANGED, load);
    return () => window.removeEventListener(MODELS_CHANGED, load);
  }, [authed]);

  if (!authed) {
    return (
      <div className="locked">
        <h1>Fathom</h1>
        <p>
          Open the address that <code>fathom serve</code> printed. It ends with{" "}
          <code>#token=…</code>. Or paste the token from <code>web_token</code> in
          the Fathom home:
        </p>
        <form
          onSubmit={(e) => {
            e.preventDefault();
            if (typedToken.trim()) {
              setToken(typedToken);
              setTypedToken("");
              setAuthed(true);
            }
          }}
        >
          <input
            type="password"
            autoComplete="off"
            aria-label="Token"
            value={typedToken}
            onChange={(e) => setTypedToken(e.target.value)}
          />{" "}
          <button className="primary" type="submit">
            Open
          </button>
        </form>
      </div>
    );
  }

  return (
    <div className="shell">
      <header className="topbar">
        <span className="brand">Fathom</span>
        <nav>
          {SCREENS.map((s) => (
            <button
              key={s}
              className={screen === s ? "tab active" : "tab"}
              onClick={() => {
                if (s === "Graph") setGraphFocus(null); // the tab opens on the whole graph
                if (s === "Meetings") setOpenMeeting(null);
                if (s === "Settings" && screen !== "Settings") setSettings((v) => ({ visit: v.visit + 1 }));
                if (s === "Worklog" && screen !== "Worklog") setWorklog((w) => ({ filter: {}, visit: w.visit + 1 }));
                setScreen(s);
              }}
            >
              {names[LABEL_KEY[s]]}
            </button>
          ))}
        </nav>
        <button className="capturebtn" onClick={() => setCapturing(true)} title="Capture a to-do, a note or a worklog line (C)">
          + Capture
        </button>
        <button className="searchbtn" onClick={() => setSearching(true)} title="Search (Ctrl+K or ⌘K)">
          Search<kbd>{navigator.platform.includes("Mac") ? "⌘K" : "Ctrl K"}</kbd>
        </button>
        <button
          className={screen === "Approvals" ? "bell active" : "bell"}
          onClick={() => setScreen("Approvals")}
          title="Approvals and questions"
        >
          {names.waiting}
          {pending.length + mcpWaiting + gardenWaiting + captureWaiting + issuesWaiting + flowWaiting > 0 && (
            <span className="badge">{pending.length + mcpWaiting + gardenWaiting + captureWaiting + issuesWaiting + flowWaiting}</span>
          )}
        </button>
        <DarkSwitch />
      </header>
      {dummy && (
        <div className="dummy-banner" role="status">
          <b>Dummy mode.</b> No model is called and no MCP server is started: replies are placeholders. To try a tool and
          its approval, send <code>call &lt;tool&gt; {"{…}"}</code> in Chat.
        </div>
      )}
      {noModel && !dummy && (
        <div className="dummy-banner no-model" role="status">
          <b>No model can answer yet.</b> Everything else works.{" "}
          <button
            className="small"
            onClick={() => {
              setSettings((v) => ({ tab: "keys", visit: v.visit + 1 }));
              setScreen("Settings");
            }}
          >
            Set up a model
          </button>
        </div>
      )}
      {capturing && (
        <CaptureBox
          onClose={() => {
            setCapturing(false);
            if (window.location.search) history.replaceState(null, "", window.location.pathname);
          }}
          onSaved={() => setCaptureCount((n) => n + 1)}
        />
      )}
      {searching && (
        <SearchPalette
          onClose={() => setSearching(false)}
          onOpenPage={showPage}
        />
      )}
      <main>
        {screen === "Today" && (
          <Today
            key={captureCount}
            pending={pending}
            onOpenPage={showPage}
            onOpenMeeting={showMeeting}
            onOpenThread={showThread}
            onOpenWaiting={() => setScreen("Approvals")}
            onOpenTasks={() => {
              setTasksView((t) => ({ view: "open", visit: t.visit + 1 }));
              setScreen("Actions");
            }}
            onOpenWaitingOn={() => {
              setTasksView((t) => ({ view: "waiting", visit: t.visit + 1 }));
              setScreen("Actions");
            }}
            onChanged={refreshPending}
          />
        )}
        {screen === "Chat" && (
          <Chat
            initialThread={openThread}
            onChanged={refreshPending}
            onOpenPage={showPage}
          />
        )}
        {screen === "Approvals" && (
          <Approvals
            pending={pending}
            mcpWaiting={mcpWaiting + gardenWaiting + captureWaiting + issuesWaiting + flowWaiting}
            onChanged={refreshPending}
            onOpenThread={(id) => {
              setOpenThread(id);
              setScreen("Chat");
            }}
          />
        )}
        {screen === "Meetings" && (
          <Meetings
            key={meetingVisit}
            initialMeeting={openMeeting}
            onChanged={refreshPending}
            onOpenPage={showPage}
            onOpenThread={(id) => {
              setOpenThread(id);
              setScreen("Chat");
            }}
          />
        )}
        {screen === "Actions" && (
          <Actions
            key={tasksView.visit}
            initialView={tasksView.view}
            onOpenPage={showPage}
          />
        )}
        {screen === "Knowledge" && <Knowledge initialPath={openPage} visit={pageVisit} />}
        {screen === "Dashboard" && (
          <Dashboard
            onOpenPage={showPage}
            onOpenWorklog={showWorklog}
          />
        )}
        {screen === "People" && <People onOpenPage={showPage} onShowInGraph={showInGraph} onOpenWorklog={showWorklog} />}
        {screen === "Worklog" && (
          <Worklog key={worklog.visit} initialFilter={worklog.filter} onOpenPage={showPage} onOpenThread={showThread} />
        )}
        {screen === "Graph" && <Graph onOpenPage={showPage} initialFocus={graphFocus} visit={graphVisit} />}
        {screen === "Activity" && <Activity onOpenPage={showPage} />}
        {screen === "Settings" && (
          <Settings
            key={settings.visit}
            initial={settings.tab}
            onOpenThread={(id) => {
              setOpenThread(id);
              setScreen("Chat");
            }}
          />
        )}
      </main>
    </div>
  );
}
