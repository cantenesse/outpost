import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, expect, test, vi } from "vitest";
import { DeviceHealth } from "./DeviceHealth";

const ON = {
  enabled: true,
  machine: "pi",
  interface: "eth0",
  read_at: "2026-10-01T12:00:00Z",
  last_reading_at: "2026-10-01T12:00:00Z",
  failing_since: null,
  note: null,
  status: [
    { name: "Telegraf", state: "working", note: null },
    { name: "InfluxDB", state: "working", note: null },
    { name: "Pi-hole", state: "off", note: null },
  ],
  current: { cpu: 5, memory: 60, disk: 25, uptime: 7200 },
  use: [{ at: "2026-10-01T12:00:00Z", cpu: 5, memory: 60 }],
  net: [{ at: "2026-10-01T12:00:00Z", received: 125000, sent: 125 }],
};

function show(body: unknown) {
  const fetch = vi.fn(async (_url: string) => new Response(JSON.stringify(body), { status: 200 }));
  vi.stubGlobal("fetch", fetch);
  render(
    <MemoryRouter>
      <DeviceHealth />
    </MemoryRouter>,
  );
  return fetch;
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

test("shows the figures, the graphs and a way back", async () => {
  show(ON);

  expect(await screen.findByText("25.0%")).toBeTruthy();
  expect(screen.getByText("2 h")).toBeTruthy();
  expect(screen.getByRole("img", { name: /In: latest 1 Mb\/s, Out: latest 1 kb\/s/ })).toBeTruthy();
  expect(screen.getByRole("link", { name: "Back to Pi-hole" }).getAttribute("href")).toBe("/pihole");
});

test("asks for the chosen range", async () => {
  const fetch = show(ON);
  await screen.findByText("25.0%");

  fireEvent.change(screen.getByLabelText("Time range"), { target: { value: "7d" } });

  expect(fetch.mock.calls.at(-1)?.[0]).toContain("span=7d");
});

test("says why a read failed and that the figures are old", async () => {
  show({ ...ON, failing_since: "2026-10-01T12:05:00Z", note: "InfluxDB could not be reached." });

  expect((await screen.findByText(/InfluxDB could not be reached\./)).textContent).toContain("These figures are old");
});

test("says where to turn it on when it is off", async () => {
  show({ ...ON, enabled: false, status: [], current: null, use: [], net: [] });

  expect(await screen.findByText(/Device Health is off/)).toBeTruthy();
});
