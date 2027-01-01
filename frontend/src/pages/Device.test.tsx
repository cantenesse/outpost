import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, expect, it, vi } from "vitest";
import { Device } from "./Device";

const ID = "6f1c7a52-8a1e-4c1e-9a43-0d5f1b0b1c01";
const URL = `/api/v1/network/devices/${ID}`;
const minutesAgo = (minutes: number) => new Date(Date.now() - minutes * 60_000).toISOString();
const daysAgo = (days: number) => minutesAgo(days * 24 * 60);

const PRINTER = {
  id: ID,
  name: "Office printer",
  notes: null,
  review_state: "kept",
  watched: true,
  state: "down",
  state_since: minutesAgo(14),
  down_after_minutes: null,
  down_after_default: 3,
  type_id: null,
  types: [],
  muted_until: null,
  first_seen_at: daysAgo(50),
  last_seen_at: minutesAgo(15),
  addresses: [
    {
      hardware_address: "da:31:7b:02:c4:6e",
      is_private: true,
      maker: null,
      reported_name: null,
      ssid: null,
      ip_address: "192.168.1.42",
      first_seen_at: daysAgo(50),
      last_seen_at: minutesAgo(15),
      ip_history: [{ ip_address: "192.168.1.42", first_seen_at: daysAgo(50), last_seen_at: minutesAgo(15) }],
    },
  ],
  uptime: [
    { window: "24h", percent: 99, minutes_down: 14, outages: 1, minutes_no_data: 0 },
    { window: "7d", percent: 98, minutes_down: 206, outages: 2, minutes_no_data: 22 },
    { window: "30d", percent: 99.4, minutes_down: 253, outages: 3, minutes_no_data: 26 },
  ],
  timeline_start: daysAgo(7),
  timeline_end: minutesAgo(0),
  timeline: [
    { state: "up", start: daysAgo(7), end: daysAgo(3) },
    { state: "no_data", start: daysAgo(3), end: minutesAgo(3 * 24 * 60 - 22) },
    { state: "up", start: minutesAgo(3 * 24 * 60 - 22), end: minutesAgo(14) },
    { state: "down", start: minutesAgo(14), end: minutesAgo(0) },
  ],
  outages: [
    { started_at: minutesAgo(14), ended_at: null, minutes: 14 },
    { started_at: daysAgo(3), ended_at: minutesAgo(3 * 24 * 60 - 192), minutes: 192 },
  ],
};

const TV = {
  ...PRINTER,
  name: "Living room TV",
  watched: false,
  state: "away",
  uptime: null,
  outages: [],
  timeline: [{ state: "away", start: daysAgo(7), end: minutesAgo(0) }],
  addresses: [{ ...PRINTER.addresses[0], is_private: false, maker: "LG", reported_name: "lgwebostv" }],
};

function reply(status: number, body: unknown): Response {
  return new Response(status === 204 ? null : JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function stubDevice(device: unknown = PRINTER) {
  const fetchMock = vi.fn(async (_url: string, init?: RequestInit) => {
    if (init?.method === "DELETE") return reply(204, null);
    if (init?.method === "PATCH") return reply(200, { ...PRINTER, ...JSON.parse(String(init.body)) });
    return reply(200, device);
  });
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

function renderPage() {
  render(
    <MemoryRouter initialEntries={[`/devices/${ID}`]}>
      <Routes>
        <Route path="/devices/:id" element={<Device />} />
        <Route path="/devices" element={<h1>All devices</h1>} />
      </Routes>
    </MemoryRouter>,
  );
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

it("shows Unknown for a missing maker or reported name, and the Private address label", async () => {
  stubDevice();
  renderPage();

  const sees = await screen.findByRole("region", { name: "What the monitor sees" });
  const facts = within(sees).getAllByRole("definition").map((d) => d.textContent);
  expect(facts[2]).toBe("Unknown (from the hardware address)");
  expect(facts[3]).toBe("Unknown");
  expect(within(sees).getByText("Private address")).toBeTruthy();
  expect(sees.textContent).toContain("so this may be a device you already know");
  expect(sees.textContent).toContain("192.168.1.42 since");
});

it("shows uptime for 24 hours, 7 days and 30 days with minutes down, outages and No data", async () => {
  stubDevice();
  renderPage();

  const uptime = await screen.findByRole("region", { name: "Uptime" });
  expect(uptime.textContent).toContain("Last 24 hours99.0%Down 14 minutes in 1 outage, still going.");
  expect(uptime.textContent).toContain(
    "Last 7 days98.0%Down 206 minutes in 2 outages, still going. 22 minutes left out as No data.",
  );
  expect(uptime.textContent).toContain("Last 30 days99.4%");
});

it("draws the 7-day timeline with Up, Down and No data stretches", async () => {
  stubDevice();
  renderPage();

  const bar = await screen.findByRole("list", { name: "7-day timeline" });
  const stretches = within(bar)
    .getAllByRole("listitem")
    .map((item) => item.getAttribute("aria-label")?.split(" from ")[0]);
  expect(stretches).toEqual(["Up", "No data", "Up", "Down"]);
  expect(screen.getAllByText("Last 7 days")).toHaveLength(2);
  expect(screen.getByText("No data", { selector: ".legend span" })).toBeTruthy();
});

it("lists outages with start, end and length", async () => {
  stubDevice();
  renderPage();

  const outages = await screen.findByRole("region", { name: "Outages" });
  const rows = within(outages).getAllByRole("row").slice(1);
  expect(rows[0]?.textContent).toContain("Still down");
  expect(rows[0]?.textContent).toContain("14 minutes so far");
  expect(rows[1]?.textContent).toContain("3 h 12 min");
});

it("says how long a down device has been down", async () => {
  stubDevice();
  renderPage();

  expect(await screen.findByRole("heading", { name: "Office printer" })).toBeTruthy();
  expect(screen.getByText(/Down for 14 minutes, since/)).toBeTruthy();
});

it("shows no uptime for a device that is not watched", async () => {
  stubDevice(TV);
  renderPage();

  const uptime = await screen.findByRole("region", { name: "Uptime" });
  expect(uptime.textContent).toContain("Uptime is shown for watched devices only.");
  expect(uptime.textContent).not.toContain("Last 24 hours");
  expect(screen.getByText("No outages in the last 30 days.")).toBeTruthy();
  expect(screen.getByText("lgwebostv")).toBeTruthy();
});

it("saves only the settings that changed", async () => {
  const fetchMock = stubDevice();
  renderPage();

  fireEvent.change(await screen.findByLabelText("Notes"), { target: { value: "Upstairs office" } });
  fireEvent.change(screen.getByLabelText("Down after (minutes)"), { target: { value: "10" } });
  fireEvent.click(screen.getByRole("button", { name: "Save changes" }));

  expect(await screen.findByText("Saved.")).toBeTruthy();
  const patch = fetchMock.mock.calls.find(([, init]) => init?.method === "PATCH");
  expect(patch?.[0]).toBe(URL);
  expect(JSON.parse(String(patch?.[1]?.body))).toEqual({ notes: "Upstairs office", down_after_minutes: 10 });
});

it("lists the API's reasons when the settings are rejected", async () => {
  vi.stubGlobal(
    "fetch",
    vi.fn(async (_url: string, init?: RequestInit) =>
      init?.method === "PATCH" ? reply(422, { detail: "A kept device needs a name" }) : reply(200, PRINTER),
    ),
  );
  renderPage();

  fireEvent.change(await screen.findByLabelText("Name"), { target: { value: "" } });
  fireEvent.click(screen.getByRole("button", { name: "Save changes" }));

  const alert = await screen.findByRole("alert");
  expect(alert.textContent).toContain("The changes were not saved");
  expect(alert.textContent).toContain("A kept device needs a name");
});

it("removes a device only after it is confirmed", async () => {
  const fetchMock = stubDevice();
  renderPage();

  fireEvent.click(await screen.findByRole("button", { name: "Remove device" }));
  const confirm = screen.getByRole("group", { name: "Confirm removal" });
  expect(confirm.textContent).toContain("If its hardware address appears again, it is treated as New.");
  expect(fetchMock.mock.calls.some(([, init]) => init?.method === "DELETE")).toBe(false);

  fireEvent.click(within(confirm).getByRole("button", { name: "Remove Office printer" }));

  expect(await screen.findByRole("heading", { name: "All devices" })).toBeTruthy();
  const remove = fetchMock.mock.calls.find(([, init]) => init?.method === "DELETE");
  expect(remove?.[0]).toBe(URL);
});

it("keeps the device when removal is cancelled", async () => {
  const fetchMock = stubDevice();
  renderPage();

  fireEvent.click(await screen.findByRole("button", { name: "Remove device" }));
  fireEvent.click(screen.getByRole("button", { name: "Cancel" }));

  expect(screen.queryByRole("group", { name: "Confirm removal" })).toBeNull();
  expect(fetchMock.mock.calls.some(([, init]) => init?.method === "DELETE")).toBe(false);
});

it("mutes alerts for an hour", async () => {
  const fetchMock = stubDevice();
  renderPage();

  fireEvent.click(await screen.findByRole("button", { name: "Mute alerts for 1 hour" }));

  await waitFor(() => {
    const post = fetchMock.mock.calls.find(([url]) => url.endsWith("/mute"));
    expect(JSON.parse(String(post?.[1]?.body))).toEqual({ minutes: 60 });
  });
});

it("shows a loading state until the device arrives", () => {
  vi.stubGlobal("fetch", vi.fn(() => new Promise<Response>(() => {})));
  renderPage();

  expect(screen.getByRole("status").textContent).toBe("Loading…");
});

it("shows an error when the device cannot be loaded", async () => {
  vi.stubGlobal("fetch", vi.fn(async () => reply(404, { detail: "No such device" })));
  renderPage();

  expect((await screen.findByRole("alert")).textContent).toBe("The device could not be loaded: No such device");
});
