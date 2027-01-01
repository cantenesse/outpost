import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, expect, test, vi } from "vitest";
import { Wan } from "./Wan";

const T = "2026-10-01T12:00:00Z";
const LINE = { values: [125000, 250000], now: 250000, average: 150000, highest: 12_500_000 };
const ON = {
  enabled: true,
  state: "working",
  since: null,
  checked_at: T,
  note: null,
  targets: [
    { address: "192.168.1.1", is_router: true, ms: 1, loss: 0 },
    { address: "1.1.1.1", is_router: false, ms: 8.2, loss: 0 },
  ],
  times: [T, "2026-10-01T12:15:00Z", "2026-10-01T12:30:00Z"],
  pings: [
    { address: "192.168.1.1", is_router: true, ms: [1, 1, 1], loss: [0, 0, 0] },
    { address: "1.1.1.1", is_router: false, ms: [8, null, 9], loss: [0, 100, 0] },
  ],
  speed_hours: 6,
  speed_running: false,
  speed_note: null,
  speeds: [{ at: T, down_mbps: 931.4, up_mbps: 912 }],
  router: {
    port: "eth0",
    read_at: T,
    uptime: 7200,
    errors: 3,
    cpu: 12.5,
    memory: 41,
    times: [T, "2026-10-01T12:15:00Z"],
    received: LINE,
    sent: LINE,
    cpu_line: { values: [10, 12.5], now: 12.5, average: 11, highest: 30 },
    memory_line: { values: [40, 41], now: 41, average: 40, highest: 41 },
    ports: [
      { name: "eth0", received: LINE, sent: LINE },
      { name: "eth4", received: LINE, sent: LINE },
    ],
    failing_since: null,
    note: null,
  },
  events: [{ kind: "internet_down", started_at: T, ended_at: "2026-10-01T12:12:00Z" }],
};

function show(body: unknown) {
  const fetch = vi.fn(async (_url: string, _init?: RequestInit) => new Response(JSON.stringify(body), { status: 200 }));
  vi.stubGlobal("fetch", fetch);
  render(
    <MemoryRouter>
      <Wan />
    </MemoryRouter>,
  );
  return fetch;
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

test("shows the connection, the speed, the router and past events", async () => {
  show(ON);

  expect(await screen.findByText("Internet: working")).toBeTruthy();
  expect(screen.getByText("8.2 ms")).toBeTruthy();
  expect(screen.getByText("931 Mb/s", { selector: "b" })).toBeTruthy();
  expect(screen.getByText("2 h")).toBeTruthy();
  expect(screen.getByText("Errors on eth0 since it started")).toBeTruthy();
  expect(screen.getByText("Internet down").parentElement?.textContent).toMatch(/for 12 minutes$/);
});

test("leaves a gap in the graph where nothing answered", async () => {
  show(ON);
  const chart = await screen.findByRole("img", { name: /^Connection quality, Latency\./ });
  // One line for the router, and one each side of the gap.
  expect(chart.querySelectorAll("polyline")).toHaveLength(3);
});

test("says what is wrong and since when", async () => {
  show({ ...ON, state: "router_unreachable", since: T, targets: [{ ...ON.targets[0], ms: null, loss: 100 }] });
  expect(await screen.findByText("Router: not answering")).toBeTruthy();
  expect(screen.getByText("Silent")).toBeTruthy();
});

test("asks for a speed test, and says why the last one failed", async () => {
  const fetch = show({ ...ON, speed_note: "Cloudflare answered 403" });
  fireEvent.click(await screen.findByRole("button", { name: "Run a speed test" }));
  expect(screen.getByText(/Cloudflare answered 403\./)).toBeTruthy();
  expect(fetch.mock.calls.some(([url, init]) => url.endsWith("/wan/speed-test") && init?.method === "POST")).toBe(true);
});

test("says where to turn it on when it is off, and where the router is set up", async () => {
  show({ ...ON, enabled: false });
  expect(await screen.findByText(/The WAN module is off/)).toBeTruthy();
  cleanup();
  show({ ...ON, router: null });
  expect(await screen.findByText(/turn on Router under WAN/)).toBeTruthy();
});

test("shows the router's CPU, memory and every port, with the highest minute under the graph", async () => {
  show(ON);

  expect(await screen.findByText("12.5%", { selector: "b" })).toBeTruthy();
  // One card: the internet port first, the others when they are picked.
  expect(screen.getByRole("img", { name: /^WAN traffic, eth0 traffic\. Download: latest 2 Mb\/s/ })).toBeTruthy();
  expect(screen.queryByRole("img", { name: /by port/ })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Outgoing traffic by port" }));
  expect(screen.getByRole("img", { name: /^WAN traffic, Outgoing traffic by port\. eth0/ })).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Incoming traffic by port" }));
  const into = screen.getByRole("img", { name: "WAN traffic, Incoming traffic by port. eth0: latest 2 Mb/s, eth4: latest 2 Mb/s." });
  const figures = within(into.closest("figure") as HTMLElement).getAllByRole("row")[2];
  expect(figures?.textContent).toContain("eth4");
  expect(figures?.textContent).toMatch(/2 Mb\/s1\.2 Mb\/s100 Mb\/s$/);
});

test("reads one time at a time with the arrow keys", async () => {
  show(ON);
  const chart = await screen.findByRole("img", { name: /^Connection quality, Latency\./ });
  const row = () => within(chart.closest("figure") as HTMLElement).getAllByRole("row")[2]?.textContent;
  expect(row()).toMatch(/^ 1\.1\.1\.19 ms/);

  fireEvent.keyDown(chart, { key: "ArrowLeft" });
  fireEvent.keyDown(chart, { key: "ArrowLeft" });

  expect(within(chart.closest("figure") as HTMLElement).getByText("Then")).toBeTruthy();
  expect(row()).toMatch(/^ 1\.1\.1\.1None/);
});

test("switches one card between latency and lost pings", async () => {
  show(ON);
  await screen.findByRole("img", { name: /^Connection quality, Latency\./ });
  expect(screen.queryByRole("img", { name: /Lost pings/ })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Lost pings" }));
  expect(screen.getByRole("img", { name: /^Connection quality, Lost pings\. Router 192\.168\.1\.1: latest 0%/ })).toBeTruthy();
  expect(screen.queryByRole("img", { name: /Latency/ })).toBeNull();
});
