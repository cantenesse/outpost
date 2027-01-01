import { cleanup, render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, expect, it, vi } from "vitest";
import { Header } from "../components/Header";
import { Pihole } from "./Pihole";

const FIGURES = {
  totals: {
    lookups: 198000,
    blocked: 13400,
    percent_blocked: 6.77,
    unique_domains: 80100,
    active_clients: 51,
    blocklist: 86000,
    failed: 5,
  },
  history: [
    { at: "2026-12-31T12:00:00Z", lookups: 100, blocked: 10, cached: 80, forwarded: 10 },
    { at: "2026-12-31T12:10:00Z", lookups: 150, blocked: 20, cached: 100, forwarded: 30 },
  ],
  clients: [
    { ip: "192.168.1.20", lookups: 90, device_id: "abc", name: "Lamp" },
    { ip: "192.168.1.99", lookups: 40, device_id: null, name: null },
  ],
  looked_up: [{ domain: "example.com", count: 4 }],
  blocked: [{ domain: "ads.example", count: 3 }],
};
const ON = { enabled: true, admin_url: "http://pihole.example/admin", device_health: true, read_at: "2026-12-31T12:10:00Z", failing_since: null, note: null, figures: FIGURES };

function stub(body: unknown) {
  vi.stubGlobal("fetch", (url: string) =>
    url === "/api/v1/network/pihole"
      ? Promise.resolve(new Response(JSON.stringify(body)))
      : new Promise<Response>(() => {}),
  );
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const show = (node: React.ReactNode) => render(<MemoryRouter>{node}</MemoryRouter>);

it("shows totals, graphs and the lists, with devices by name", async () => {
  stub(ON);
  show(<Pihole />);

  const devices = within(await screen.findByRole("region", { name: "Busiest devices" }));
  expect(devices.getByRole("link", { name: "Lamp" }).getAttribute("href")).toBe("/devices/abc");
  expect(devices.getByText("192.168.1.99")).toBeTruthy();
  expect(screen.getByText("6.8%")).toBeTruthy();
  const admin = screen.getByRole("link", { name: "Open Pi-hole admin" });
  expect(admin.getAttribute("href")).toBe("http://pihole.example/admin");
  expect(screen.getByRole("link", { name: "Device Health" }).getAttribute("href")).toBe("/pihole/health");
  expect(admin.getAttribute("target")).toBe("_blank");
  expect(screen.getByRole("img", { name: "Lookups over time. Lookups: 250, Blocked: 30." })).toBeTruthy();
  expect(screen.getByRole("img", { name: "Cached and forwarded. Cached: 180, Forwarded: 40." })).toBeTruthy();
  expect(screen.getByText("ads.example")).toBeTruthy();
});

it("says the figures are old when Pi-hole cannot be read", async () => {
  stub({ ...ON, failing_since: "2026-12-31T12:20:00Z", note: "Pi-hole could not be reached" });
  show(<Pihole />);

  expect(await screen.findByText(/Pi-hole could not be reached.*These figures are old/)).toBeTruthy();
});

it("has a top bar entry only while Pi-hole is on", async () => {
  stub(ON);
  show(<Header onSignOut={() => {}} />);
  expect(await screen.findByRole("link", { name: "Pi-hole" })).toBeTruthy();
  cleanup();

  stub({ enabled: false, admin_url: null, device_health: false, read_at: null, failing_since: null, note: null, figures: null });
  show(<Header onSignOut={() => {}} />);
  await Promise.resolve();
  expect(screen.queryByRole("link", { name: "Pi-hole" })).toBeNull();
});
