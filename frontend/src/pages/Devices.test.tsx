import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, expect, it, vi } from "vitest";
import { clock } from "../format";
import { Devices } from "./Devices";

const COUNTS = { all: 4, watched: 2, down: 1, away: 1, new: 1, not_recognized: 0 };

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
    last_seen_at: new Date().toISOString(),
    answered_last_check: true,
    uptime_7d: 100,
    ...overrides,
  };
}

const ROWS = [
  row({ id: "a", name: "Office printer", state: "down", ip_address: "192.168.1.42", maker: "Brother", uptime_7d: 98 }),
  row({
    id: "b",
    state: "online",
    review_state: "new",
    watched: false,
    ip_address: "192.168.1.97",
    maker: null,
    is_private: true,
    uptime_7d: null,
  }),
  row({ id: "c", name: "Thermostat", down_after_minutes: 10, maker: "ecobee", uptime_7d: 99.94 }),
  row({ id: "d", name: "Living room TV", state: "away", watched: false, maker: "LG", uptime_7d: null }),
];

function reply(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
}

function stubList(body: unknown = { devices: ROWS, counts: COUNTS, wifi_read_at: null, types: [], typed: false }) {
  const fetchMock = vi.fn(async (_url: string) => reply(200, body));
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

function renderPage() {
  render(
    <MemoryRouter>
      <Devices />
    </MemoryRouter>,
  );
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

function cells(name: string): string[] {
  const link = screen.getByRole("link", { name });
  const tr = link.closest("tr");
  if (tr === null) throw new Error(`no row for ${name}`);
  return within(tr)
    .getAllByRole("cell")
    .map((cell) => cell.textContent ?? "");
}

it("shows each device's name, state, IP address, maker, watched, last seen and 7-day uptime", async () => {
  stubList();
  renderPage();

  await screen.findByRole("table");
  expect(cells("Office printer")).toEqual(["Office printer", "▼ Down", "192.168.1.42", "74:83:c2:10:00:01", "Brother", "Watched", expect.any(String), "98.0%"]);
  expect(cells("Thermostat")).toEqual([
    "ThermostatDown after 10 minutes",
    "● Up",
    "192.168.1.1",
    "74:83:c2:10:00:01",
    "ecobee",
    "Watched",
    "Now",
    "99.9%",
  ]);
  // Not watched: no uptime (R18). Unknown maker reads "Unknown" (R6).
  expect(cells("Unnamed device")).toEqual([
    "Unnamed devicePrivate address",
    "◆ New",
    "192.168.1.97",
    "74:83:c2:10:00:01",
    "Unknown",
    "Not watched",
    "Now",
    "",
  ]);
  expect(cells("Living room TV")[1]).toBe("□ Away");
});

it("filters by Watched, Down, Away, New and Not recognized", async () => {
  const fetchMock = stubList();
  renderPage();

  const group = await screen.findByRole("group", { name: "Filter devices" });
  const down = within(group).getByRole("button", { name: "Down 1" });
  expect(within(group).getAllByRole("button").map((b) => b.textContent)).toEqual([
    "All 4",
    "Watched 2",
    "Down 1",
    "Away 1",
    "New 1",
    "Not recognized 0",
  ]);
  fireEvent.click(down);

  await waitFor(() => expect(fetchMock).toHaveBeenLastCalledWith("/api/v1/network/devices?filter=down", expect.anything()));
  expect(down.getAttribute("aria-pressed")).toBe("true");

  fireEvent.click(within(group).getByRole("button", { name: "Not recognized 0" }));
  await waitFor(() =>
    expect(fetchMock).toHaveBeenLastCalledWith("/api/v1/network/devices?filter=not_recognized", expect.anything()),
  );
});

it("searches by name, IP or hardware address", async () => {
  const fetchMock = stubList();
  renderPage();

  fireEvent.change(await screen.findByLabelText("Search name, IP, hardware address or WiFi network"), {
    target: { value: "A4:CF" },
  });

  await waitFor(() => expect(fetchMock).toHaveBeenLastCalledWith("/api/v1/network/devices?q=A4%3ACF", expect.anything()));
});

it("says when no device matches", async () => {
  stubList({ devices: [], counts: COUNTS, wifi_read_at: null, types: [], typed: false });
  renderPage();

  expect(await screen.findByText("No device matches.")).toBeTruthy();
});

it("shows a loading state until the list arrives", () => {
  vi.stubGlobal("fetch", vi.fn(() => new Promise<Response>(() => {})));
  renderPage();

  expect(screen.getByRole("status").textContent).toBe("Loading…");
});

it("shows an error when the list cannot be loaded", async () => {
  vi.stubGlobal("fetch", vi.fn(async () => reply(500, { detail: "Internal Server Error" })));
  renderPage();

  expect((await screen.findByRole("alert")).textContent).toBe("The devices could not be loaded: Internal Server Error");
});

it("shows an error when the reply is not a device list", async () => {
  stubList({ devices: "nope" });
  renderPage();

  expect((await screen.findByRole("alert")).textContent).toContain("Unexpected reply");
});

it("says Now only for a device that answered the last check", async () => {
  const seen = new Date(Date.now() - 20 * 60_000).toISOString();
  stubList({
    devices: [
      row({ id: "a", name: "Router" }),
      row({ id: "b", name: "Sonos Connect", last_seen_at: seen, answered_last_check: false }),
    ],
    counts: { ...COUNTS, all: 2 },
    wifi_read_at: null, types: [], typed: false,
  });
  renderPage();

  const table = await screen.findByRole("table");
  const [, router, sonos] = within(table).getAllByRole("row");
  expect(within(router!).getByText("Now")).toBeTruthy();
  expect(within(sonos!).queryByText("Now")).toBeNull();
  expect(within(sonos!).getByText(clock(seen))).toBeTruthy();
});

it("shows the WiFi network once the controller has been read", async () => {
  stubList({
    devices: [row({ id: "a", name: "Lamp", ssid: "IoT" }), row({ id: "b", name: "Switch" })],
    counts: { ...COUNTS, all: 2 },
    wifi_read_at: new Date().toISOString(), types: [], typed: false,
  });
  renderPage();

  const table = await screen.findByRole("table");
  const [head, lamp, wired] = within(table).getAllByRole("row");
  expect(within(head!).getByText("WiFi")).toBeTruthy();
  expect(within(lamp!).getByText("IoT")).toBeTruthy();
  expect(within(wired!).getByText("—")).toBeTruthy();
  expect(screen.queryByText(/last read/)).toBeNull();
});

it("says when the WiFi networks are old", async () => {
  stubList({
    devices: [row({ id: "a", name: "Lamp", ssid: "IoT" })],
    counts: { ...COUNTS, all: 1 },
    wifi_read_at: new Date(Date.now() - 60 * 60_000).toISOString(), types: [], typed: false,
  });
  renderPage();

  expect(await screen.findByText(/WiFi networks were last read at/)).toBeTruthy();
});

it("has no WiFi column when no controller is set up", async () => {
  stubList({ devices: [row({ id: "a", name: "Lamp" })], counts: { ...COUNTS, all: 1 }, wifi_read_at: null, types: [], typed: false });
  renderPage();

  await screen.findByRole("table");
  expect(screen.queryByText("WiFi")).toBeNull();
});

const TYPES = [
  { id: "t-infra", name: "Infrastructure" },
  { id: "t-media", name: "Media" },
];

const TYPED = {
  devices: [
    row({ id: "a", name: "Living room TV", type_id: "t-media", hardware_address: "aa:bb:cc:00:00:02" }),
    row({ id: "b", name: "Lamp" }),
    row({ id: "c", name: "Switch", type_id: "t-infra" }),
  ],
  counts: COUNTS,
  wifi_read_at: null,
  types: TYPES,
  typed: true,
};

function headings(): string[] {
  return Array.from(document.querySelectorAll(".type-row th"), (th) => th.textContent ?? "");
}

it("splits the list into sections by type, with Other last, and shows one type alone", async () => {
  stubList(TYPED);
  renderPage();

  await screen.findByRole("table");
  expect(headings()).toEqual(["Infrastructure 1", "Media 1", "Other 1"]);

  const group = screen.getByRole("group", { name: "Filter by type" });
  fireEvent.click(within(group).getByRole("button", { name: "Media 1" }));
  expect(headings()).toEqual(["Media 1"]);
  expect(screen.queryByRole("link", { name: "Lamp" })).toBeNull();
});

it("copies the devices shown as tab-separated text, over plain http too", async () => {
  let copied = "";
  document.execCommand = vi.fn(() => {
    copied = (document.querySelector("textarea") as HTMLTextAreaElement).value;
    return true;
  });
  stubList(TYPED);
  renderPage();

  await screen.findByRole("table");
  fireEvent.click(within(screen.getByRole("group", { name: "Filter by type" })).getByRole("button", { name: "Media 1" }));
  fireEvent.click(screen.getByRole("button", { name: "Copy list" }));

  expect((await screen.findByText("Copied 1 device.")).getAttribute("role")).toBe("status");
  const [head, first, ...rest] = copied.split("\n");
  expect(head?.split("\t").slice(0, 5)).toEqual(["Device", "Type", "State", "IP address", "MAC address"]);
  expect(first?.split("\t").slice(0, 5)).toEqual(["Living room TV", "Media", "up", "192.168.1.1", "aa:bb:cc:00:00:02"]);
  expect(rest).toEqual([]);
});
