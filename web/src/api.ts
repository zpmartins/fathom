// The API client. The token arrives once in the URL fragment (#token=...),
// is kept in localStorage and sent as a Bearer header; the fragment is never
// sent to the server and is removed from the address bar.

const KEY = "fathom-token";

export function captureToken(): void {
  const m = window.location.hash.match(/token=([^&]+)/);
  if (m) {
    localStorage.setItem(KEY, decodeURIComponent(m[1]));
    history.replaceState(null, "", window.location.pathname);
  }
}

export function setToken(token: string): void {
  localStorage.setItem(KEY, token.trim());
}

export function hasToken(): boolean {
  return !!localStorage.getItem(KEY);
}

export function forgetToken(): void {
  localStorage.removeItem(KEY);
}

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

// A 401 means the token is wrong, but only if it answers the token in use
// now: a late 401 to a request sent with an older (mistyped) token must not
// lock out the right one typed since.
function unauthorized(sent: string): void {
  if (sent === bearer()) {
    window.dispatchEvent(new Event("fathom-unauthorized"));
  }
}

function bearer(): string {
  return localStorage.getItem(KEY) ?? "";
}

async function failure(res: Response, sent: string): Promise<ApiError> {
  let detail = res.statusText;
  try {
    const data = await res.json();
    detail = typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail);
  } catch {
    /* not JSON */
  }
  if (res.status === 401) unauthorized(sent);
  return new ApiError(res.status, detail);
}

// No answer at all: Fathom is not running on this computer.
export const UNREACHABLE =
  "Fathom isn't answering. Is `fathom serve` (or the login service) running on this computer?";

async function reach(input: string, init: RequestInit): Promise<Response> {
  try {
    return await fetch(input, init);
  } catch (e) {
    if (e instanceof DOMException && e.name === "AbortError") throw e;
    throw new ApiError(0, UNREACHABLE);
  }
}

export async function api<T>(
  path: string,
  init: { method?: string; body?: unknown } = {},
): Promise<T> {
  const sent = bearer();
  const res = await reach(`/api${path}`, {
    method: init.method ?? "GET",
    headers: {
      Authorization: `Bearer ${sent}`,
      ...(init.body !== undefined ? { "Content-Type": "application/json" } : {}),
    },
    body: init.body !== undefined ? JSON.stringify(init.body) : undefined,
  });
  if (!res.ok) throw await failure(res, sent);
  return (await res.json()) as T;
}

// Sends a file as the request body (not a form), e.g. a .zip to import.
export async function upload<T>(path: string, file: Blob): Promise<T> {
  const sent = bearer();
  const res = await fetch(`/api${path}`, {
    method: "POST",
    headers: {
      Authorization: `Bearer ${sent}`,
      "Content-Type": "application/octet-stream",
    },
    body: file,
  });
  if (!res.ok) throw await failure(res, sent);
  return (await res.json()) as T;
}

// Fetches a file with the token and hands it to the browser as a download.
export async function download(path: string, filename: string): Promise<void> {
  const sent = bearer();
  const res = await fetch(`/api${path}`, {
    headers: { Authorization: `Bearer ${sent}` },
  });
  if (!res.ok) throw await failure(res, sent);
  const url = URL.createObjectURL(await res.blob());
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 10_000);
}

// -- types ---------------------------------------------------------------------

export type ReceivedFile = {
  stem: string;
  page: string;
  raw: string;
  filename: string;
  title: string;
  size: number;
  received: string | null;
  sender: string | null;
  sender_page: string | null;
  initiatives: string[];
  platforms: string[];
  communities?: string[];
  note: string;
  has_text: boolean;
  via: string | null;
};

export type FilesData = { files: ReceivedFile[]; max_bytes: number; readable: string[] };

export type Attached = {
  stem: string;
  page: string;
  filename: string;
  existing: boolean;
  text_chars: number;
  warnings: string[];
};

export type Interrupt = {
  thread_id: string;
  id: string | null;
  kind: "approval" | "question" | "note" | "limit";
  payload: Record<string, any>;
};

export type ToolCall = { id: string | null; name: string; args: unknown };

export type Message =
  | { role: "user"; text: string }
  | { role: "assistant"; text: string; tool_calls: ToolCall[] }
  | { role: "tool"; name: string | null; tool_call_id: string | null; text: string };

export type TurnResult = {
  thread_id: string;
  reply: string | null;
  interrupt: Interrupt | null;
  commit: string | null;
  warnings: string[];
};

export type ThreadSummary = { id: string; title: string; pending: boolean };

export type PageLink = { id: string; title: string; path: string | null; type: string; kind: string };

export type Page = {
  path: string;
  text: string;
  frontmatter: Record<string, unknown>;
  etag: string;
  editable: boolean;
  redacted: boolean;
  backlinks: PageLink[];
  links: PageLink[];
};

export type ActionItem = {
  id: string;
  text: string;
  done: boolean;
  owner: string | null;
  due: string | null;
  path: string;
  line: number;
  initiatives: string[];
  platforms: string[];
  communities?: string[];
  flags: string[];
  duplicate: boolean;
  priority: "high" | "medium" | "low" | null;
  recur: string | null;
  snooze: string | null;
  snoozed: boolean;
};

export type Actions = { today: string; hand_edited: boolean; items: ActionItem[] };

export type ApprovalHint = { key: string; tool: string; source: string; approvals: number; last: string; agents: string[] };

export type TodayEvent = {
  id: string;
  title: string;
  start: string;
  end: string;
  attendees: string[];
  location: string;
  join_url: string;
  people: { name: string; page: string | null }[];
  capture: { id: string; status: "open" | "sealed"; page: string | null } | null;
};

export type TodayData = {
  date: string;
  agenda: { day: string; fetched_at: string; source: string; events: TodayEvent[] } | null;
  due: { id: string; text: string; owner: string | null; due: string | null; path: string; overdue: boolean; flags: string[]; priority?: "high" | "medium" | "low" | null; recur?: string | null }[];
  to_finish: { id: string; title: string; date: string; status: "open" | "sealed" }[];
  brief: { thread_id: string; text: string; waiting: boolean } | null;
  inbox_notes: string[];
  prep_minutes: number | null;
  waiting_on: {
    me_set: boolean;
    people: number;
    items: number;
    overdue: number;
    top: { owner: string; page: string | null; count: number; overdue: number }[];
  };
  drafts?: number;
};

export type Draft = {
  id: string;
  channel: "mail" | "chat";
  to: string[];
  cc: string[];
  subject: string;
  body: string;
  in_reply_to: string;
  about: string;
  created: string;
  updated: string;
  agent_thread: string;
  status: "draft" | "sending";
  send_thread: string;
  waiting: boolean;
};

export type OwedPerson = {
  owner: string;
  page: string | null;
  overdue: number;
  nudge: string;
  items: { id: string; text: string; due: string | null; overdue: boolean; path: string; since: string | null }[];
};

export type WaitingOnData = { me: string[]; people: OwedPerson[] };

export type MeetingPrep = {
  event: { id: string; title: string; start: string; end: string; attendees: string[] };
  people: { name: string; page: string | null; role: string; org: string }[];
  todos: { id: string; text: string; owner: string; due: string | null; overdue: boolean; path: string }[];
  meetings: { title: string; date: string; page: string; summary: string; shared: string[] }[];
  goals: { stem: string; title: string; page: string; status: string; reason: string }[];
  // the community (guild, community of practice) the event's title names (F-023)
  community?: {
    stem: string;
    title: string;
    page: string;
    purpose: string;
    cadence: string;
    last_met: string | null;
    last_meeting: string | null;
    open_todos: { id: string; text: string; owner: string; due: string | null; overdue: boolean; path: string }[];
  } | null;
};

export type MeetingLine = { time: string; text: string };

export type MeetingCapture = {
  id: string;
  title: string;
  date: string;
  started: string;
  ended: string;
  attendees: string[];
  status: "open" | "sealed";
  transcript: string | null;
  count: number;
  page: string | null;
  thread_id: string;
  event_id?: string | null;
  lines?: MeetingLine[];
};

// -- streamed turns (Server-Sent Events over a POST) ------------------------------

export type TurnEvent =
  | { type: "reply"; id: string; text: string }
  | { type: "tool_call"; id: string | null; name: string; args: unknown; depth: number }
  | { type: "tool_result"; tool_call_id: string | null; name: string | null; text: string; depth: number };

export type StreamedResult = TurnResult & { stopped: boolean };

/** POST ``path?stream=true`` and call ``onEvent`` for each step until the turn ends. */
export async function streamTurn(
  path: string,
  body: unknown,
  onEvent: (e: TurnEvent) => void,
): Promise<StreamedResult> {
  const sep = path.includes("?") ? "&" : "?";
  const sent = bearer();
  const res = await fetch(`/api${path}${sep}stream=true`, {
    method: "POST",
    headers: {
      Authorization: `Bearer ${sent}`,
      "Content-Type": "application/json",
      Accept: "text/event-stream",
    },
    body: JSON.stringify(body),
  });
  if (!res.ok || !res.body) {
    let detail = res.statusText;
    try {
      const data = await res.json();
      detail = typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail);
    } catch {
      /* not JSON */
    }
    if (res.status === 401) unauthorized(sent);
    throw new ApiError(res.status, detail);
  }
  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    let cut: number;
    while ((cut = buffer.indexOf("\n\n")) >= 0) {
      const block = buffer.slice(0, cut);
      buffer = buffer.slice(cut + 2);
      if (!block.startsWith("data: ")) continue;
      const data = JSON.parse(block.slice(6));
      if (data.type === "done") return data as StreamedResult;
      if (data.type === "error") throw new ApiError(data.status ?? 500, String(data.detail));
      onEvent(data as TurnEvent);
    }
  }
  throw new ApiError(0, "the connection closed before the turn ended; reload to see where it got to");
}

export type GraphNode = {
  id: string;
  type: string;
  title: string;
  path: string | null;
  degree: number;
  distance?: number;
};
export type GraphEdge = { source: string; target: string; kind: string; role?: string };
export type GraphData = {
  nodes: GraphNode[];
  edges: GraphEdge[];
  types: Record<string, number>;
  truncated: number;
  focus: string | null;
  index: { id: string; title: string; type: string }[]; // every node, for find
};

export type NodeRef = { id: string | null; type: string; title: string; path: string | null };
export type PageRef = { stem: string; title: string; path: string };

export type PersonSummary = PageRef & {
  id: string | null; // the node id in the graph (null: another page has the name)
  role: string | null;
  org: NodeRef | null;
  emails: string[];
  aliases: string[];
  tags: string[];
  platforms: (PageRef & { role: string })[];
  initiatives: (PageRef & { platform: string; platform_title: string })[];
  communities?: (PageRef & { role: string | null })[];
  open_task_count: number;
  meeting_count: number;
  links: number;
};

export type PersonDetail = Omit<PersonSummary, "links"> & {
  meetings: (NodeRef & { date: string | null })[];
  tasks: { id: string; text: string; done: boolean; due: string | null; path: string }[];
  related: (NodeRef & { kind: string })[];
  mentioned_in: (NodeRef & { kind: string })[];
};

// -- the worklog (F-021) ----------------------------------------------------------

export type WorklogPart = { text: string; path?: string; type?: string };
export type WorklogKind =
  | "note"
  | "edit"
  | "chat"
  | "capture"
  | "task"
  | "meeting"
  | "file"
  | "import"
  | "undo"
  | "approval"
  | "other";
export type WorklogEntry = {
  kind: WorklogKind;
  day: string;
  time: string | null;
  at: string;
  minutes: number | null;
  id: string | null;
  sha: string | null;
  thread: string | null;
  path: string | null;
  parts: WorklogPart[];
  text: string;
  people: string[];
  initiatives: string[];
  platforms: string[];
  communities?: string[];
};
export type WorklogDay = { day: string; entries: number; written: number; minutes: number };
export type WorklogData = {
  start: string;
  end: string;
  today: string;
  entries: WorklogEntry[];
  days: WorklogDay[];
};
export type WorklogPageRef = { stem: string; title: string; path: string };
export type WorklogPages = {
  people: WorklogPageRef[];
  initiatives: WorklogPageRef[];
  platforms: WorklogPageRef[];
  communities?: WorklogPageRef[];
};
export type WorklogFilter = { person?: string; initiative?: string; platform?: string; community?: string };
export type Logged = {
  id: string;
  day: string;
  time: string | null;
  minutes: number | null;
  path: string;
  commit: string | null;
  parts: WorklogPart[];
  linked: { path: string; stem: string; title: string; type: string }[];
  unknown: { kind: "person" | "initiative" | "platform" | "community"; name: string }[];
};
