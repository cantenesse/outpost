import { vi } from "vitest";

/** Replies and messages for chat tests, which stub only `fetch`. */

export const PRINTER = "11111111-1111-4111-8111-111111111111";
export const DOWN_ALERT = "33333333-3333-4333-8333-333333333333";
export const KEEP_ENTRY = "55555555-5555-4555-8555-555555555555";
export const ESP = "66666666-6666-4666-8666-666666666666";

export function reply(status: number, body: unknown): Response {
  return new Response(body === null ? null : JSON.stringify(body), { status });
}

export const CHAT_OFF = reply(409, { detail: "Chat is off. Turn it on in Settings." });

export function message(overrides: Record<string, unknown>) {
  return {
    id: crypto.randomUUID(),
    at: new Date().toISOString(),
    author: "outpost",
    kind: "answer",
    origin: "web",
    text: "",
    sources: [],
    changes: [],
    matches: null,
    alert: null,
    ...overrides,
  };
}

export const DOWN = message({
  kind: "alert",
  text: "Office printer is down. It stopped answering at 6:49 PM.",
  alert: { id: DOWN_ALERT, kind: "down", device_id: PRINTER, false_alarm_at: null },
});

export const FIRST_SCAN = message({
  kind: "first_scan",
  text: "The first scan found 14 devices. None of them raised an alert. Name the ones you know in Review and choose which to watch.",
});

export function keptChange(undo: { available: boolean; reason: string | null }) {
  return {
    activity_id: KEEP_ENTRY,
    device_id: ESP,
    device_name: "Garage sensor",
    values: [
      { field: "name", before: null, after: "Garage sensor" },
      { field: "review_state", before: "new", after: "kept" },
      { field: "watched", before: false, after: true },
    ],
    undo,
  };
}

export const KEPT = message({
  text: "Done. I changed Garage sensor:",
  changes: [keptChange({ available: true, reason: null })],
});

/** The device page the mute route answers with. */
export function devicePage(id: string, mutedUntil: string | null) {
  const now = new Date().toISOString();
  return {
    id,
    name: "Office printer",
    notes: null,
    review_state: "kept",
    watched: true,
    state: "down",
    state_since: now,
    down_after_minutes: null,
    down_after_default: 3,
    type_id: null,
    types: [],
    muted_until: mutedUntil,
    first_seen_at: now,
    last_seen_at: now,
    addresses: [],
    uptime: null,
    timeline_start: now,
    timeline_end: now,
    timeline: [],
    outages: [],
  };
}

type Route =(url: string, init?: RequestInit) => Response | undefined;

/** A `fetch` stub: the first route that answers wins; anything else is a 404. */
export function stubFetch(...routes: Route[]) {
  const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
    for (const route of routes) {
      const found = route(url, init);
      if (found) return found.clone();
    }
    return reply(404, { detail: "Not found" });
  });
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

export function history(messages: unknown[]): Route {
  return (url, init) =>
    url === "/api/v1/chat/messages" && (init?.method ?? "GET") === "GET" ? reply(200, { messages }) : undefined;
}

export function bodyOf(fetchMock: ReturnType<typeof stubFetch>, url: string): unknown {
  const call = fetchMock.mock.calls.find(([called, init]) => called === url && init?.method === "POST");
  return call?.[1]?.body === undefined ? undefined : JSON.parse(String(call[1].body));
}
