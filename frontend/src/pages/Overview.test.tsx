import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, expect, it, vi } from "vitest";
import { parseOverview } from "../api";
import { Overview } from "./Overview";

const minutesAgo = (minutes: number) => new Date(Date.now() - minutes * 60_000).toISOString();

const PRINTER_ID = "6f1c7a52-8a1e-4c1e-9a43-0d5f1b0b1c01";

const OVERVIEW = {
  watched: 12,
  watched_up: 11,
  watched_down: 1,
  new: 2,
  not_recognized: 1,
  not_recognized_today: 1,
  down_now: [
    {
      id: PRINTER_ID,
      name: "Office printer",
      ip_address: "192.168.1.42",
      down_since: minutesAgo(14),
      outages_7d: 2,
      uptime_7d: 98,
    },
  ],
};

const EMPTY_OVERVIEW = {
  ...OVERVIEW,
  watched: 0,
  watched_up: 0,
  watched_down: 0,
  new: 0,
  not_recognized: 0,
  not_recognized_today: 0,
  down_now: [],
};

function row(overrides: Record<string, unknown>) {
  return {
    id: "00000000-0000-4000-8000-000000000000",
    name: null,
    state: "up",
    review_state: "kept",
    watched: true,
    down_after_minutes: null,
    type_id: null,
    ip_address: "192.168.1.1",
    hardware_address: "74:83:c2:10:00:01",
    maker: "Ubiquiti",
    reported_name: null,
    ssid: null,
    is_private: false,
    last_seen_at: minutesAgo(0),
    answered_last_check: true,
    uptime_7d: 100,
    ...overrides,
  };
}

const DEVICES = {
  devices: [
    row({ id: PRINTER_ID, name: "Office printer", state: "down", last_seen_at: minutesAgo(15), uptime_7d: 98 }),
    row({ id: "2", name: "Router" }),
  ],
  wifi_read_at: null, types: [], typed: false,
  counts: { all: 2, watched: 2, down: 1, away: 0, new: 0, not_recognized: 0 },
};
const NO_DEVICES = { devices: [], counts: { all: 0, watched: 0, down: 0, away: 0, new: 0, not_recognized: 0 }, wifi_read_at: null, types: [], typed: false };

function reply(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
}

function stubApi(overview: unknown = OVERVIEW, devices: unknown = DEVICES) {
  const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
    if (url.startsWith("/api/v1/network/overview")) return reply(200, overview);
    if (url.startsWith("/api/v1/network/devices") && init?.method === "GET") return reply(200, devices);
    if (url.endsWith("/mute")) return reply(200, {});
    return reply(404, { detail: "Not Found" });
  });
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

function renderPage() {
  render(
    <MemoryRouter>
      <Overview />
    </MemoryRouter>,
  );
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

it("shows the four counts", async () => {
  stubApi();
  renderPage();

  expect(await screen.findByText("watched devices are up")).toBeTruthy();
  expect(screen.getByText("11 of 12")).toBeTruthy();
  expect(screen.getByText("watched device is down now")).toBeTruthy();
  expect(screen.getByText("new devices to review")).toBeTruthy();
  expect(screen.getByText("device you did not recognize was on the network today")).toBeTruthy();
});

it("lists Down devices first, each with how long it has been down", async () => {
  stubApi();
  renderPage();

  const down = await screen.findByRole("region", { name: "Down now" });
  expect(within(down).getByRole("link", { name: "Office printer" }).getAttribute("href")).toBe(
    `/devices/${PRINTER_ID}`,
  );
  expect(down.textContent).toContain("Down for 14 minutes");
  expect(down.textContent).toContain("It has been down 2 times in the last 7 days. 7-day uptime is 98.0%.");

  const table = await screen.findByRole("table");
  const firstRow = within(table).getAllByRole("row")[1];
  expect(firstRow?.textContent).toContain("Office printer");
  expect(firstRow?.textContent).toContain("Down");
});

it("sends the browser's time zone so today starts at local midnight", async () => {
  const fetchMock = stubApi();
  renderPage();

  await screen.findByText("watched devices are up");
  const call = fetchMock.mock.calls.find(([url]) => url.startsWith("/api/v1/network/overview"));
  expect(call?.[0]).toMatch(/^\/api\/v1\/network\/overview\?tz=.+/);
});

it("points to Review when devices wait for it", async () => {
  stubApi();
  renderPage();

  const review = await screen.findByRole("region", { name: "Needs your review" });
  expect(within(review).getByRole("link", { name: "Review 3 devices" }).getAttribute("href")).toBe("/review");
});

it("mutes a down device for an hour", async () => {
  const fetchMock = stubApi();
  renderPage();

  fireEvent.click(await screen.findByRole("button", { name: "Mute alerts for 1 hour" }));

  await waitFor(() => {
    const post = fetchMock.mock.calls.find(([url]) => url.endsWith("/mute"));
    expect(post?.[0]).toBe(`/api/v1/network/devices/${PRINTER_ID}/mute`);
    expect(JSON.parse(String(post?.[1]?.body))).toEqual({ minutes: 60 });
  });
});

it("says nothing is down and lists no devices on an empty network", async () => {
  stubApi(EMPTY_OVERVIEW, NO_DEVICES);
  renderPage();

  expect(await screen.findByText("No watched device is down.")).toBeTruthy();
  expect(screen.getByText("Nothing waits for review.")).toBeTruthy();
  expect(await screen.findByText(/No devices yet/)).toBeTruthy();
  expect(screen.getByText("0 of 0")).toBeTruthy();
});

it("shows a loading state until the overview arrives", () => {
  vi.stubGlobal("fetch", vi.fn(() => new Promise<Response>(() => {})));
  renderPage();

  expect(screen.getAllByRole("status").map((s) => s.textContent)).toEqual(["Loading…", "Loading…"]);
});

it("shows an error when the overview cannot be loaded", async () => {
  vi.stubGlobal("fetch", vi.fn(async () => reply(500, { detail: "Internal Server Error" })));
  renderPage();

  const alerts = await screen.findAllByRole("alert");
  expect(alerts[0]?.textContent).toBe("The overview could not be loaded: Internal Server Error");
});

it("shows DNS only while its check is on", () => {
  const question = { milliseconds: 4, failing_since: null };
  const dns = {
    state: "working",
    failing_since: null,
    checked_at: minutesAgo(0),
    server: question,
    internet: question,
    device: null,
    page_url: null,
    muted_until: null,
  };
  expect(parseOverview({ ...OVERVIEW, dns: null }).dns).toBeNull();
  expect(parseOverview({ ...OVERVIEW, dns }).dns?.state).toBe("working");
});
