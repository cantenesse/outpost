import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, expect, it, vi } from "vitest";
import { Activity } from "./Activity";

const PRINTER = "11111111-1111-4111-8111-111111111111";
const THERMOSTAT = "22222222-2222-4222-8222-222222222222";
const DOWN_ALERT = "33333333-3333-4333-8333-333333333333";

function alert(overrides: Record<string, unknown>) {
  return {
    id: DOWN_ALERT,
    kind: "down",
    text: "Office printer is down. It stopped answering at 6:49 PM.",
    changed_at: "2026-12-23T18:52:00Z",
    sent_at: "2026-12-23T18:52:09Z",
    delay_seconds: 9,
    reason_not_sent: null,
    channel_posted_at: "2026-12-23T18:52:09Z",
    channel_note: null,
    combined_count: null,
    false_alarm_at: null,
    ...overrides,
  };
}

function entry(overrides: Record<string, unknown>) {
  return {
    id: crypto.randomUUID(),
    at: "2026-12-23T18:52:00Z",
    kind: "state_changed",
    device_id: PRINTER,
    device_name: "Office printer",
    detail: "",
    source: "monitor",
    before: null,
    after: null,
    alert: null,
    summary_at: null,
    no_alert: null,
    ...overrides,
  };
}

const ENTRIES = [
  entry({
    at: "2026-12-23T19:04:00Z",
    kind: "device_changed",
    device_id: THERMOSTAT,
    device_name: "Thermostat",
    detail: "Thermostat: changed down after minutes.",
    source: "web",
    no_alert: "No alert",
  }),
  entry({
    detail: "Stopped answering. Counted as down at 6:52 PM, after 3 minutes.",
    after: { state: "down", since: "2026-12-23T18:49:00Z" },
    alert: alert({}),
  }),
  entry({
    at: "2026-12-23T18:30:00Z",
    detail: "Back up. It was down for 12 minutes.",
    after: { state: "up" },
    alert: alert({
      id: "44444444-4444-4444-8444-444444444444",
      kind: "up",
      sent_at: null,
      delay_seconds: null,
      channel_posted_at: null,
      reason_not_sent: "No alert. Muted until 7:52 PM.",
    }),
  }),
  entry({
    at: "2026-12-22T00:02:00Z",
    kind: "no_data",
    device_id: null,
    device_name: null,
    detail: "No data for 22 minutes: the monitor was off.",
    summary_at: "2026-12-22T00:02:00Z",
  }),
];

const DEVICES = {
  devices: [
    {
      id: PRINTER,
      name: "Office printer",
      state: "down",
      review_state: "kept",
      watched: true,
      down_after_minutes: null,
      type_id: null,
      ip_address: "192.168.1.42",
      hardware_address: "00:80:77:42:42:42",
      maker: "Brother",
      reported_name: null,
      ssid: null,
      is_private: false,
      last_seen_at: "2026-12-23T18:48:00Z",
      answered_last_check: true,
      uptime_7d: 99,
    },
  ],
  wifi_read_at: null, types: [], typed: false,
  counts: { all: 1, watched: 1, down: 1, away: 0, new: 0, not_recognized: 0 },
};

function reply(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
}

type Page = { entries: unknown[]; total: number; has_more: boolean };

function stub(page: Page = { entries: ENTRIES, total: ENTRIES.length, has_more: false }) {
  const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
    if (url.startsWith("/api/v1/network/devices")) return reply(200, DEVICES);
    if (url.includes("/false-alarm") && init?.method === "POST") {
      return reply(200, alert({ false_alarm_at: "2026-12-23T19:10:00Z" }));
    }
    return reply(200, page);
  });
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

function renderPage() {
  render(
    <MemoryRouter>
      <Activity />
    </MemoryRouter>,
  );
}

function activityCalls(fetchMock: ReturnType<typeof stub>): string[] {
  return fetchMock.mock.calls.map(([url]) => url).filter((url) => url.startsWith("/api/v1/network/activity"));
}

function rowWith(text: string): HTMLElement {
  const cell = screen.getByText(text);
  const tr = cell.closest("tr");
  if (tr === null) throw new Error(`no row for ${text}`);
  return tr;
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

it("lists entries in the order the API gives them, newest first", async () => {
  stub();
  renderPage();

  await screen.findByRole("table");
  const rows = within(screen.getByRole("table")).getAllByRole("row").slice(1);
  expect(rows.map((row) => within(row).getAllByRole("cell")[3].textContent)).toEqual([
    "Thermostat: changed down after minutes.",
    "Stopped answering. Counted as down at 6:52 PM, after 3 minutes.",
    "Back up. It was down for 12 minutes.",
    "No data for 22 minutes: the monitor was off.",
  ]);
  expect(screen.getByText("Showing 4 of 4.")).toBeTruthy();
});

it("shows whether a change came from the web or from chat", async () => {
  stub();
  renderPage();

  await screen.findByRole("table");
  const row = rowWith("Thermostat: changed down after minutes.");
  expect(within(row).getByText("Changed in web")).toBeTruthy();
  expect(within(row).getByRole("link", { name: "Thermostat" }).getAttribute("href")).toBe(`/devices/${THERMOSTAT}`);
});

it("tags a change made in Discord Changed from Discord and offers its Undo", async () => {
  const change = entry({
    at: "2026-12-23T19:05:00Z",
    kind: "alert_false_alarm",
    detail: "Office printer: marked the 6:52 PM alert a false alarm.",
    source: "discord",
    no_alert: "No alert",
    undo: { available: true, reason: null },
  });
  stub({ entries: [change], total: 1, has_more: false });
  renderPage();

  await screen.findByRole("table");
  const row = rowWith("Office printer: marked the 6:52 PM alert a false alarm.");
  expect(within(row).getByText("Changed from Discord")).toBeTruthy();
  expect(within(row).getByRole("button", { name: "Undo" })).toBeTruthy();
});

it("offers Undo on a change and sends it from the web", async () => {
  const change = entry({
    kind: "device_changed",
    device_id: THERMOSTAT,
    device_name: "Thermostat",
    detail: "Thermostat: changed down after minutes.",
    source: "chat",
    undo: { available: true, reason: null },
  });
  const fetchMock = stub({ entries: [change], total: 1, has_more: false });
  renderPage();

  await screen.findByRole("table");
  fireEvent.click(within(rowWith("Thermostat: changed down after minutes.")).getByRole("button", { name: "Undo" }));

  await waitFor(() => {
    const call = fetchMock.mock.calls.find(([url]) => url === `/api/v1/network/activity/${change.id}/undo`);
    expect(JSON.parse(String(call?.[1]?.body))).toEqual({ source: "web" });
  });
  // The list is read again, so the entries show the Undo and its effect.
  await waitFor(() => expect(activityCalls(fetchMock).length).toBe(2));
});

it("says why Undo is no longer available", async () => {
  const reason = "Undo is no longer available: the device was removed.";
  stub({
    entries: [entry({ kind: "device_changed", source: "web", detail: "Changed.", undo: { available: false, reason } })],
    total: 1,
    has_more: false,
  });
  renderPage();

  await screen.findByRole("table");
  expect(within(rowWith("Changed.")).getByText(reason)).toBeTruthy();
  expect(screen.queryByRole("button", { name: "Undo" })).toBeNull();
});

it("opens filtered by the kind in the address, as chat's links do", async () => {
  const fetchMock = stub();
  render(
    <MemoryRouter initialEntries={["/activity?kind=new"]}>
      <Activity />
    </MemoryRouter>,
  );

  await screen.findByRole("table");
  expect(activityCalls(fetchMock)[0]).toContain("kind=new");
  expect(screen.getByRole("button", { name: "New devices" }).getAttribute("aria-pressed")).toBe("true");
});

it("shows when each alert was sent and how long after the change, or why none was sent", async () => {
  stub();
  renderPage();

  await screen.findByRole("table");
  const down = rowWith("Stopped answering. Counted as down at 6:52 PM, after 3 minutes.");
  expect(within(down).getAllByRole("cell")[1].textContent).toBe("▼ Down");
  expect(down.textContent).toMatch(/Sent \d{1,2}:52 [AP]M, 9 seconds after it counted as down\./);
  const up = rowWith("Back up. It was down for 12 minutes.");
  expect(within(up).getByText("No alert. Muted until 7:52 PM.")).toBeTruthy();
  const off = rowWith("No data for 22 minutes: the monitor was off.");
  expect(off.textContent).toMatch(/One summary in chat at /);
  expect(within(off).getByText("Monitor")).toBeTruthy();
});

it("filters by kind", async () => {
  const fetchMock = stub();
  renderPage();

  const group = await screen.findByRole("group", { name: "Filter activity" });
  expect(within(group).getAllByRole("button").map((b) => b.textContent)).toEqual([
    "All",
    "Down and up",
    "New devices",
    "Your changes",
    "Monitor",
    "Discord",
  ]);
  const changes = within(group).getByRole("button", { name: "Your changes" });
  fireEvent.click(changes);

  await waitFor(() => expect(activityCalls(fetchMock).at(-1)).toBe("/api/v1/network/activity?kind=changes&limit=50"));
  expect(changes.getAttribute("aria-pressed")).toBe("true");
});

const POSTED = {
  status: "posted",
  due_at: "2026-12-23T08:00:00Z",
  posted_at: "2026-12-23T08:00:02Z",
  silent: false,
  mentioned: false,
  note: null,
};

function summaryEntry(detail: string, outcome: Record<string, unknown>) {
  return entry({
    at: "2026-12-23T08:00:00Z",
    kind: "daily_summary",
    device_id: null,
    device_name: null,
    detail,
    no_alert: "No alert",
    daily_summary: { ...POSTED, ...outcome },
  });
}

const SUMMARY = summaryEntry("Summary for Tuesday December 22.", {});

const UNREACHABLE_DETAIL = "Discord could not be reached for 2 hours 35 minutes, until 3:40 PM. 2 alerts were held.";
const UNREACHABLE = entry({
  at: "2026-12-18T13:05:00Z",
  kind: "discord_unreachable",
  device_id: null,
  device_name: null,
  detail: UNREACHABLE_DETAIL,
  no_alert: "No alert",
});

it("filters to Discord: daily summaries and the times Discord could not be reached", async () => {
  const fetchMock = stub({ entries: [SUMMARY, UNREACHABLE], total: 2, has_more: false });
  renderPage();

  const group = await screen.findByRole("group", { name: "Filter activity" });
  fireEvent.click(within(group).getByRole("button", { name: "Discord" }));

  await waitFor(() => expect(activityCalls(fetchMock).at(-1)).toBe("/api/v1/network/activity?kind=discord&limit=50"));
  await screen.findByRole("table");
  const summary = rowWith("Summary for Tuesday December 22.");
  expect(within(summary).getByText("Daily summary")).toBeTruthy();
  expect(summary.textContent).toMatch(/Posted to Discord \d{1,2}:00 [AP]M\. No mention\./);
  const unreachable = rowWith(UNREACHABLE_DETAIL);
  expect(within(unreachable).getAllByRole("cell")[1].textContent).toBe("Discord");
});

it("says when a daily summary was posted late, or not posted", async () => {
  const late = summaryEntry("Summary for Monday December 21.", {
    status: "posted_late",
    posted_at: "2026-12-22T10:00:00Z",
  });
  const skipped = summaryEntry("Summary for Sunday December 20.", {
    status: "not_posted",
    posted_at: null,
    note: "Not posted: Discord could still not be reached when the next summary was due.",
  });
  stub({ entries: [late, skipped], total: 2, has_more: false });
  renderPage();

  await screen.findByRole("table");
  expect(rowWith("Summary for Monday December 21.").textContent).toMatch(
    /Posted late to Discord, at \d{1,2}:00 [AP]M, after Discord could not be reached at \d{1,2}:00 [AP]M\./,
  );
  expect(rowWith("Summary for Sunday December 20.").textContent).toContain(
    "Not posted to Discord: Discord could still not be reached when the next summary was due.",
  );
});

it("filters by device", async () => {
  const fetchMock = stub();
  renderPage();

  const select = await screen.findByRole("combobox", { name: "Device" });
  await screen.findByRole("option", { name: "Office printer, 192.168.1.42" });
  fireEvent.change(select, { target: { value: PRINTER } });

  await waitFor(() =>
    expect(activityCalls(fetchMock).at(-1)).toBe(`/api/v1/network/activity?device=${PRINTER}&limit=50`),
  );
});

it("marks a sent alert a false alarm", async () => {
  const fetchMock = stub();
  renderPage();

  await screen.findByRole("table");
  const down = rowWith("Stopped answering. Counted as down at 6:52 PM, after 3 minutes.");
  fireEvent.click(within(down).getByRole("button", { name: "False alarm" }));

  expect(await within(down).findByText("Marked a false alarm.")).toBeTruthy();
  expect(fetchMock).toHaveBeenCalledWith(
    `/api/v1/network/alerts/${DOWN_ALERT}/false-alarm`,
    expect.objectContaining({ method: "POST" }),
  );
  expect(within(rowWith("Back up. It was down for 12 minutes.")).queryByRole("button", { name: "False alarm" })).toBeNull();
});

it("loads older entries", async () => {
  const fetchMock = vi.fn(async (url: string) => {
    if (url.startsWith("/api/v1/network/devices")) return reply(200, DEVICES);
    const older = url.includes("offset=2");
    return reply(200, {
      entries: older ? ENTRIES.slice(2) : ENTRIES.slice(0, 2),
      total: 4,
      has_more: !older,
    });
  });
  vi.stubGlobal("fetch", fetchMock);
  renderPage();

  fireEvent.click(await screen.findByRole("button", { name: "Older" }));

  expect(await screen.findByText("Showing 4 of 4.")).toBeTruthy();
  expect(screen.getByText("No data for 22 minutes: the monitor was off.")).toBeTruthy();
  expect(screen.queryByRole("button", { name: "Older" })).toBeNull();
  expect(fetchMock.mock.calls.map(([url]) => url)).toContain("/api/v1/network/activity?limit=50&offset=2");
});

it("says when nothing has been recorded", async () => {
  stub({ entries: [], total: 0, has_more: false });
  renderPage();

  expect(await screen.findByText("Nothing recorded here yet.")).toBeTruthy();
});

it("shows a loading state until the entries arrive", () => {
  vi.stubGlobal("fetch", vi.fn(() => new Promise<Response>(() => {})));
  renderPage();

  expect(screen.getByRole("status").textContent).toBe("Loading…");
});

it("shows an error when Activity cannot be loaded", async () => {
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string) =>
      url.startsWith("/api/v1/network/devices") ? reply(200, DEVICES) : reply(500, { detail: "Internal Server Error" }),
    ),
  );
  renderPage();

  expect(await screen.findByText("Activity could not be loaded: Internal Server Error")).toBeTruthy();
});

it("shows how well Outpost itself did, below the list", async () => {
  const measures = {
    window_days: 30,
    since: "2026-11-20T12:00:00Z",
    down_alert: { median_seconds: 200, alerts: 16 },
    new_device_alert: { median_seconds: 41, alerts: 1 },
    false_alarms: 1,
    alerts_sent: 17,
    no_data: { minutes: 26, periods: 2 },
    review: { waiting: 2, oldest_since: null },
  };
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string) =>
      url.endsWith("/measures")
        ? new Response(JSON.stringify(measures), { status: 200 })
        : new Response("{}", { status: 500 }),
    ),
  );
  render(
    <MemoryRouter>
      <Activity />
    </MemoryRouter>,
  );
  const card = await screen.findByRole("region", { name: "Outpost performance, last 30 days" });
  expect(await within(card).findByText("26 min")).toBeTruthy();
});
