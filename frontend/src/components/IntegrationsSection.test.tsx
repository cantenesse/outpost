import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { testIntegration } from "../api";
import { IntegrationsSection } from "./IntegrationsSection";

const BASE = "/api/v1/network/integrations";
const OFF = {
  enabled: false,
  config: null,
  secret_saved_at: null,
  from_environment: false,
  status: "off",
  last_ok_at: null,
  failing_since: null,
  note: null,
};
const DNS = {
  ...OFF,
  enabled: true,
  status: "working",
  last_ok_at: "2026-12-29T12:00:00Z",
  config: {
    server: "192.168.1.53",
    internet_name: "example.com",
    failed_checks: 3,
    page_url: null,
    backup_server: "1.1.1.1",
  },
};
const UNIFI = {
  ...OFF,
  enabled: true,
  status: "failing",
  failing_since: "2026-12-29T12:00:00Z",
  note: "the controller answered 400 to the sign-in",
  secret_saved_at: "2026-12-28T12:00:00Z",
  config: { url: "https://unifi.example", username: "outpost", site: "default", verify_tls: false },
};

type Call = { method: string; url: string; body: unknown };

function stub(answer: (call: Call) => [number, unknown], first: object = { dns: OFF, unifi: OFF }) {
  const calls: Call[] = [];
  vi.stubGlobal("fetch", async (url: string, init?: RequestInit) => {
    const call = { method: init?.method ?? "GET", url, body: init?.body ? JSON.parse(String(init.body)) : undefined };
    if (call.method === "GET" && url === BASE) return new Response(JSON.stringify({ pihole: OFF, influxdb: OFF, wan: OFF, router: OFF, ...first }));
    calls.push(call);
    const [status, body] = answer(call);
    return new Response(JSON.stringify(status === 200 && "dns" in (body as object) ? { pihole: OFF, influxdb: OFF, wan: OFF, router: OFF, ...(body as object) } : body), { status });
  });
  return calls;
}

async function card(name: string) {
  render(<IntegrationsSection />);
  return within(await screen.findByRole("region", { name }));
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

it("shows each integration off, with no settings until it is turned on", async () => {
  const calls = stub(() => [500, {}]);
  const dns = await card("DNS check");
  expect(dns.queryByLabelText("DNS server")).toBeNull();

  fireEvent.click(dns.getByRole("switch"));

  expect(dns.getByLabelText("DNS server")).toBeTruthy();
  expect(calls).toEqual([]);
  expect(screen.queryByText("Discord")).toBeNull();
});

it("saves the DNS check as typed", async () => {
  const calls = stub(() => [200, { dns: { ...DNS, status: "waiting" }, unifi: OFF }]);
  const dns = await card("DNS check");
  fireEvent.click(dns.getByRole("switch"));
  fireEvent.change(dns.getByLabelText("DNS server"), { target: { value: " 192.168.1.53 " } });
  fireEvent.click(dns.getByRole("button", { name: "Save" }));

  expect(await dns.findByText("✓ Saved.")).toBeTruthy();
  expect(calls[0]).toEqual({ method: "PUT", url: `${BASE}/dns`, body: { enabled: true, config: DNS.config } });
  expect(dns.getByText("Waiting for the next check.")).toBeTruthy();
});

it("lists the API's reasons when settings are refused", async () => {
  stub(() => [422, { detail: [{ loc: ["body", "config", "server"], msg: "Value error, Use an IP address" }] }]);
  const dns = await card("DNS check");
  fireEvent.click(dns.getByRole("switch"));
  fireEvent.click(dns.getByRole("button", { name: "Save" }));

  expect(await dns.findByText(/server: Value error, Use an IP address/)).toBeTruthy();
});

it("turns off at once, with the saved settings and not what was typed since", async () => {
  const calls = stub(() => [200, { dns: { ...DNS, enabled: false, status: "off" }, unifi: OFF }], {
    dns: DNS,
    unifi: OFF,
  });
  const dns = await card("DNS check");
  fireEvent.change(dns.getByLabelText("DNS server"), { target: { value: "nonsense" } });
  fireEvent.click(dns.getByRole("switch"));

  expect(await dns.findByText("✓ It is off.")).toBeTruthy();
  expect(calls[0].body).toEqual({ enabled: false, config: DNS.config });
});

it("shows it is still on when turning it off fails", async () => {
  stub(() => [500, { detail: "No database" }], { dns: DNS, unifi: OFF });
  const dns = await card("DNS check");
  fireEvent.click(dns.getByRole("switch"));

  expect(await dns.findByText("✕ No database")).toBeTruthy();
  expect(dns.getByRole<HTMLInputElement>("switch").checked).toBe(true);
});

it("says why UniFi is not working, and sends a password only when one is typed", async () => {
  const calls = stub(() => [200, { dns: OFF, unifi: { ...UNIFI, status: "waiting" } }], { dns: OFF, unifi: UNIFI });
  const unifi = await card("UniFi");
  expect(unifi.getByText(/the controller answered 400 to the sign-in\./)).toBeTruthy();
  const password = unifi.getByLabelText<HTMLInputElement>("Password");
  expect(password.value).toBe("");

  fireEvent.click(unifi.getByRole("button", { name: "Save" }));
  await unifi.findByText("✓ Saved.");
  fireEvent.change(password, { target: { value: "new-one" } });
  fireEvent.click(unifi.getByRole("button", { name: "Save" }));
  await waitFor(() => expect(calls).toHaveLength(2));

  expect(calls[0].body).toEqual({ enabled: true, config: UNIFI.config });
  expect(calls[1].body).toEqual({ enabled: true, config: UNIFI.config, password: "new-one" });
  await waitFor(() => expect(password.value).toBe(""));
});

it("removes an integration after asking", async () => {
  const calls = stub(() => [200, { dns: OFF, unifi: OFF }], { dns: DNS, unifi: OFF });
  vi.stubGlobal("confirm", () => true);
  const dns = await card("DNS check");
  fireEvent.click(dns.getByRole("button", { name: "Remove" }));

  expect(await dns.findByText("✓ Removed.")).toBeTruthy();
  expect(calls[0]).toMatchObject({ method: "DELETE", url: `${BASE}/dns` });
  expect(dns.queryByLabelText("DNS server")).toBeNull();
});

it("waits for the monitor to run a test", async () => {
  const waiting = { id: "t1", finished: false, ok: null, text: null };
  let asked = 0;
  stub(({ method }) => {
    if (method === "POST") return [202, waiting];
    asked += 1;
    return [200, asked < 3 ? waiting : { id: "t1", finished: true, ok: true, text: "It answered." }];
  });

  expect(await testIntegration("dns", { config: {} }, async () => {})).toEqual({ ok: true, text: "It answered." });
  expect(asked).toBe(3);
});

it("gives up on a test when the monitor never answers", async () => {
  stub(({ method }) => [method === "POST" ? 202 : 200, { id: "t1", finished: false, ok: null, text: null }]);

  expect((await testIntegration("dns", { config: {} }, async () => {})).ok).toBe(false);
});

it("saves Pi-hole with its app password, which is not kept on screen", async () => {
  const saved = {
    ...OFF,
    enabled: true,
    status: "waiting",
    secret_saved_at: "2026-12-31T12:00:00Z",
    config: { url: "http://192.168.1.2", verify_tls: true },
  };
  const calls = stub(() => [200, { dns: OFF, unifi: OFF, pihole: saved, influxdb: OFF, wan: OFF, router: OFF }]);
  const pihole = await card("Pi-hole");
  fireEvent.click(pihole.getByRole("switch", { name: /, Pi-hole/ }));
  fireEvent.change(pihole.getByLabelText("Pi-hole address"), { target: { value: "http://192.168.1.2" } });
  fireEvent.change(pihole.getByLabelText("App password"), { target: { value: "not-real" } });
  fireEvent.click(pihole.getByRole("button", { name: "Save" }));
  expect(pihole.getByRole("region", { name: "Device Health" })).toBeTruthy();

  await waitFor(() => expect(pihole.getByText(/Saved\./)).toBeTruthy());
  expect(calls[0]).toEqual({
    method: "PUT",
    url: `${BASE}/pihole`,
    body: { enabled: true, config: { url: "http://192.168.1.2", verify_tls: true }, password: "not-real" },
  });
  expect((pihole.getByLabelText("App password") as HTMLInputElement).value).toBe("");
});

it("saves WAN with its addresses as a list and a blank speed test as none", async () => {
  const calls = stub(() => [200, { dns: OFF, unifi: OFF }]);
  const wan = await card("WAN");
  fireEvent.click(wan.getByRole("switch", { name: /, WAN$/ }));
  fireEvent.change(wan.getByLabelText("Internet addresses to ping"), { target: { value: "1.1.1.1 9.9.9.9" } });
  fireEvent.change(wan.getByLabelText("Speed test every"), { target: { value: "" } });
  fireEvent.click(wan.getByRole("button", { name: "Save" }));

  await waitFor(() => expect(calls).toHaveLength(1));
  expect(calls[0]?.url).toBe(`${BASE}/wan`);
  expect(calls[0]?.body).toEqual({
    enabled: true,
    config: {
      router: null,
      targets: ["1.1.1.1", "9.9.9.9"],
      latency_ms: 100,
      loss_percent: 5,
      poor_minutes: 5,
      speed_hours: null,
    },
  });
});
