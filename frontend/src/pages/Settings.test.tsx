import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import type { NetworkSettings } from "../api";
import { Settings } from "./Settings";

const DEFAULTS: NetworkSettings = {
  network_range: null,
  check_interval_seconds: 60,
  down_after_minutes: 3,
  repeated_outage_limit: 3,
  watch_new_devices: false,
  alert_on_not_recognized_rejoin: true,
  phone_notifications: true,
  ntfy_topic_url: null,
  quiet_hours: null,
  chat_enabled: true,
  retention_months: 12,
  discord_alerts: true,
  discord_mentions: { down: true, new_devices: true, up: false, daily_summary: false },
  discord_show_addresses: true,
  daily_summary_enabled: true,
  daily_summary_time: "08:00:00",
};

const NEVER_CHANGED = Object.fromEntries(Object.keys(DEFAULTS).map((key) => [key, null]));

function reply(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
}

function read(values: Partial<NetworkSettings> = {}) {
  return { values: { ...DEFAULTS, ...values }, changed_at: NEVER_CHANGED };
}

const INTEGRATIONS_URL = "/api/v1/network/integrations";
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

const DISCORD_URL = "/api/v1/network/discord";
const NOT_CONNECTED = {
  status: "not_connected",
  secret_saved_at: null,
  server: null,
  channel: null,
  account: null,
  link_code: null,
  web_url: null,
  connected_at: null,
  last_delivered_at: null,
};

const CONNECTED = {
  ...NOT_CONNECTED,
  status: "connected",
  secret_saved_at: "2026-12-14T12:00:00Z",
  server: { id: "1", name: "Home" },
  channel: { id: "2", name: "network" },
  account: { id: "3", name: "chris" },
  web_url: "http://192.168.1.10:8080",
  connected_at: "2026-12-14T12:00:00Z",
};

type Handler = (url: string, init?: RequestInit) => Promise<Response>;

/** Stub `fetch`: the Discord route reads `discord` (Not connected
 * by default); every other call goes to `handler`. */
function stubFetch(handler: Handler, discord: object = NOT_CONNECTED) {
  const mock = vi.fn((url: string, init?: RequestInit) => {
    if (url === INTEGRATIONS_URL) return Promise.resolve(reply(200, { dns: OFF, unifi: OFF, pihole: OFF, influxdb: OFF, wan: OFF, router: OFF }));
    if (url === "/api/v1/network/device-types") return Promise.resolve(reply(200, { types: [] }));
    if (url === DISCORD_URL) return Promise.resolve(reply(200, discord));
    return handler(url, init);
  });
  vi.stubGlobal("fetch", mock);
  return mock;
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

it("shows a loading state until the settings arrive", () => {
  stubFetch(vi.fn(() => new Promise<Response>(() => {})));
  render(<Settings />);
  expect(screen.getByRole("status").textContent).toBe("Loading settings…");
  expect(screen.queryByRole("button", { name: "Save settings" })).toBeNull();
});

it("shows an error when the settings cannot be loaded", async () => {
  stubFetch(vi.fn(async () => reply(500, { detail: "Internal Server Error" })));
  render(<Settings />);
  const alert = await screen.findByRole("alert");
  expect(alert.textContent).toContain("Settings could not be loaded");
  expect(alert.textContent).toContain("Internal Server Error");
});

it("shows every setting with its value", async () => {
  stubFetch(vi.fn(async () => reply(200, read({ quiet_hours: { start: "23:00:00", end: "07:00:00" } }))));
  render(<Settings />);
  expect(((await screen.findByLabelText("Keep history for")) as HTMLInputElement).value).toBe("12");
  expect((screen.getByLabelText("Check every") as HTMLInputElement).value).toBe("60");
  expect((screen.getByLabelText("Down after") as HTMLInputElement).value).toBe("3");
  expect((screen.getByLabelText("Repeated outages") as HTMLInputElement).value).toBe("3");
  expect((screen.getByLabelText("Network range") as HTMLInputElement).value).toBe("");
  expect((screen.getByLabelText("Watch new devices before I name them") as HTMLInputElement).checked).toBe(false);
  expect(
    (screen.getByLabelText("Alert me each time a device I did not recognize rejoins") as HTMLInputElement).checked,
  ).toBe(true);
  expect((screen.getByLabelText("A notification on my phone, through ntfy") as HTMLInputElement).checked).toBe(true);
  expect((screen.getByLabelText("Chat is on") as HTMLInputElement).checked).toBe(true);
  expect((screen.getByLabelText("Quiet hours") as HTMLInputElement).checked).toBe(true);
  expect((screen.getByLabelText("From") as HTMLInputElement).value).toBe("23:00");
  expect((screen.getByLabelText("to") as HTMLInputElement).value).toBe("07:00");
});

it("saves a change and says it was saved", async () => {
  const fetchMock = vi.fn(async (_url: string, init?: RequestInit) =>
    init?.method === "PUT" ? reply(200, read({ retention_months: 6 })) : reply(200, read()),
  );
  stubFetch(fetchMock);
  render(<Settings />);

  fireEvent.change(await screen.findByLabelText("Keep history for"), { target: { value: "6" } });
  fireEvent.click(screen.getByRole("button", { name: "Save settings" }));

  expect((await screen.findByRole("status")).textContent).toBe("Settings saved.");
  const put = fetchMock.mock.calls.find(([, init]) => init?.method === "PUT");
  expect(put?.[0]).toBe("/api/v1/network/settings");
  const body: unknown = JSON.parse(String(put?.[1]?.body));
  expect(body).toEqual({ ...DEFAULTS, retention_months: 6 });
  expect((screen.getByLabelText("Keep history for") as HTMLInputElement).value).toBe("6");
});

it("lists the API's reasons when a value is rejected", async () => {
  const fetchMock = vi.fn(async (_url: string, init?: RequestInit) =>
    init?.method === "PUT"
      ? reply(422, {
          detail: [
            { loc: ["body", "retention_months"], msg: "Input should be greater than or equal to 1", type: "x" },
          ],
        })
      : reply(200, read()),
  );
  stubFetch(fetchMock);
  render(<Settings />);

  fireEvent.change(await screen.findByLabelText("Keep history for"), { target: { value: "0" } });
  fireEvent.click(screen.getByRole("button", { name: "Save settings" }));

  const alert = await screen.findByRole("alert");
  expect(alert.textContent).toContain("Settings were not saved");
  expect(within(alert).getByText("retention_months: Input should be greater than or equal to 1")).toBeTruthy();
  expect(screen.queryByText("Settings saved.")).toBeNull();
});

it("sends a blank number as typed so the API can name the field", async () => {
  const fetchMock = vi.fn(async (_url: string, init?: RequestInit) =>
    init?.method === "PUT" ? reply(422, { detail: [] }) : reply(200, read()),
  );
  stubFetch(fetchMock);
  render(<Settings />);

  fireEvent.change(await screen.findByLabelText("Down after"), { target: { value: "" } });
  fireEvent.click(screen.getByRole("button", { name: "Save settings" }));

  await screen.findByRole("alert");
  const put = fetchMock.mock.calls.find(([, init]) => init?.method === "PUT");
  const body: unknown = JSON.parse(String(put?.[1]?.body));
  expect(body).toMatchObject({ down_after_minutes: "" });
});

it("changes the password from Settings", async () => {
  const fetchMock = vi.fn(async (url: string, init?: RequestInit) =>
    url === "/api/v1/auth/password" && init?.method === "PUT" ? new Response(null, { status: 204 }) : reply(200, read()),
  );
  stubFetch(fetchMock);
  render(<Settings />);

  const form = await screen.findByRole("form", { name: "Change password" });
  fireEvent.change(within(form).getByLabelText("Current password"), { target: { value: "old password" } });
  fireEvent.change(within(form).getByLabelText("New password"), { target: { value: "new password!" } });
  fireEvent.click(within(form).getByRole("button", { name: "Change password" }));

  expect((await within(form).findByRole("status")).textContent).toContain("Password changed.");
  const put = fetchMock.mock.calls.find(([url]) => url === "/api/v1/auth/password");
  expect(JSON.parse(String(put?.[1]?.body))).toEqual({
    current_password: "old password",
    new_password: "new password!",
  });
});

it("says so when the current password is wrong", async () => {
  stubFetch(
    vi.fn(async (url: string) =>
      url === "/api/v1/auth/password" ? reply(403, { detail: "The current password is wrong" }) : reply(200, read()),
    ),
  );
  render(<Settings />);

  const form = await screen.findByRole("form", { name: "Change password" });
  fireEvent.change(within(form).getByLabelText("Current password"), { target: { value: "nope" } });
  fireEvent.change(within(form).getByLabelText("New password"), { target: { value: "new password!" } });
  fireEvent.click(within(form).getByRole("button", { name: "Change password" }));

  expect((await within(form).findByRole("alert")).textContent).toBe("The current password is not right.");
});

const TEST_URL = "/api/v1/network/alerts/test";
const TEST_ALERT = {
  id: "7b0c1a52-3a4e-4d55-9f0b-6d2a3c1e9f10",
  kind: "test",
  text: "Test alert. Outpost reached chat.",
  changed_at: "2026-12-20T12:00:00Z",
  sent_at: "2026-12-20T12:00:00Z",
  delay_seconds: 0,
  reason_not_sent: null,
  channel_posted_at: "2026-12-20T12:00:00Z",
  channel_note: null,
  combined_count: null,
  false_alarm_at: null,
  results: {
    chat: { outcome: "sent", text: "sent" },
    discord: { outcome: "sent", text: "posted to # network" },
    ntfy: { outcome: "sent", text: "sent" },
  },
};

it("sends a test alert and confirms it was sent", async () => {
  const fetchMock = stubFetch(
    vi.fn(async (url: string) => (url === TEST_URL ? reply(201, TEST_ALERT) : reply(200, read()))),
  );
  render(<Settings />);

  fireEvent.click(await screen.findByRole("button", { name: "Send test" }));

  expect((await screen.findByRole("status")).textContent).toBe(
    "Chat: sent. Discord: posted to # network. ntfy: sent.",
  );
  const post = fetchMock.mock.calls.find(([url]) => url === TEST_URL);
  expect(post?.[1]?.method).toBe("POST");
  // Sending a test does not save the form.
  expect(fetchMock.mock.calls.some(([, init]) => init?.method === "PUT")).toBe(false);
});

it("says why a test alert did not reach the phone", async () => {
  const unposted = {
    ...TEST_ALERT,
    channel_posted_at: null,
    channel_note: "Not posted: no notification channel is set in Settings.",
    results: {
      ...TEST_ALERT.results,
      discord: { outcome: "off", text: "not connected" },
      ntfy: { outcome: "off", text: "no topic URL set" },
    },
  };
  stubFetch(vi.fn(async (url: string) => (url === TEST_URL ? reply(201, unposted) : reply(200, read()))));
  render(<Settings />);

  fireEvent.click(await screen.findByRole("button", { name: "Send test" }));

  expect((await screen.findByRole("status")).textContent).toBe(
    "Chat: sent. Discord: not connected. ntfy: no topic URL set.",
  );
});

it("shows an error when the test alert cannot be sent", async () => {
  stubFetch(
    vi.fn(async (url: string) =>
      url === TEST_URL ? reply(500, { detail: "Internal Server Error" }) : reply(200, read()),
    ),
  );
  render(<Settings />);

  fireEvent.click(await screen.findByRole("button", { name: "Send test" }));

  expect((await screen.findByRole("alert")).textContent).toBe("The test alert was not sent: Internal Server Error");
});

it("shows the Discord card, not connected until the owner connects it", async () => {
  stubFetch(vi.fn(async () => reply(200, read())));
  render(<Settings />);

  const card = await screen.findByRole("region", { name: "Discord" });
  expect(await within(card).findByText("Not connected")).toBeTruthy();
  expect(within(card).getByLabelText("Connection secret")).toBeTruthy();
});

it("lists Discord under Send alerts to, off until Discord is connected", async () => {
  stubFetch(vi.fn(async () => reply(200, read())));
  render(<Settings />);

  const discord = (await screen.findByLabelText("Discord, once it is connected below")) as HTMLInputElement;
  expect(discord.checked).toBe(false);
  expect(discord.disabled).toBe(true);
});

it("names the channel on the Discord switch once connected, and saves turning it off", async () => {
  const fetchMock = vi.fn(async (_url: string, init?: RequestInit) =>
    init?.method === "PUT" ? reply(200, read({ discord_alerts: false })) : reply(200, read()),
  );
  stubFetch(fetchMock, CONNECTED);
  render(<Settings />);

  const discord = (await screen.findByLabelText("Discord, # network")) as HTMLInputElement;
  expect(discord.checked).toBe(true);
  expect(screen.getByText("With ntfy and Discord both on, your phone gets each alert twice.")).toBeTruthy();
  fireEvent.click(discord);
  fireEvent.click(screen.getByRole("button", { name: "Save settings" }));

  expect((await screen.findByRole("status")).textContent).toBe("Settings saved.");
  const put = fetchMock.mock.calls.find(([, init]) => init?.method === "PUT");
  expect(JSON.parse(String(put?.[1]?.body))).toMatchObject({ discord_alerts: false });
});

it("shows Mention me for and the address switch in the In Discord card, and saves them", async () => {
  const fetchMock = vi.fn(async (_url: string, init?: RequestInit) =>
    init?.method === "PUT" ? reply(200, read()) : reply(200, read()),
  );
  stubFetch(fetchMock);
  render(<Settings />);

  const card = await screen.findByRole("region", { name: "In Discord" });
  expect(within(card).getByText("Mention me for")).toBeTruthy();
  const checked = (name: string) => (within(card).getByLabelText(name) as HTMLInputElement).checked;
  expect(checked("Down alerts")).toBe(true);
  expect(checked("New and Not recognized devices")).toBe(true);
  expect(checked("Up alerts")).toBe(false);
  expect(checked("The daily summary")).toBe(false);
  expect(checked("Show IP and hardware addresses in Discord messages")).toBe(true);

  fireEvent.click(within(card).getByLabelText("Up alerts"));
  fireEvent.click(within(card).getByLabelText("Show IP and hardware addresses in Discord messages"));
  fireEvent.click(screen.getByRole("button", { name: "Save settings" }));

  await screen.findByText("Settings saved.");
  const put = fetchMock.mock.calls.find(([, init]) => init?.method === "PUT");
  expect(JSON.parse(String(put?.[1]?.body))).toMatchObject({
    discord_mentions: { down: true, new_devices: true, up: true, daily_summary: false },
    discord_show_addresses: false,
  });
});

it("shows the daily summary switch and time in the In Discord card, and saves them", async () => {
  const fetchMock = vi.fn(async (_url: string, init?: RequestInit) =>
    init?.method === "PUT" ? reply(200, read()) : reply(200, read()),
  );
  stubFetch(fetchMock);
  render(<Settings />);

  const card = await screen.findByRole("region", { name: "In Discord" });
  const on = within(card).getByLabelText("Post a summary of the day before") as HTMLInputElement;
  const time = within(card).getByLabelText("Summary time") as HTMLInputElement;
  expect(on.checked).toBe(true);
  expect(time.value).toBe("08:00");

  fireEvent.change(time, { target: { value: "07:30" } });
  fireEvent.click(on);
  expect(time.disabled).toBe(true);
  fireEvent.click(screen.getByRole("button", { name: "Save settings" }));

  await screen.findByText("Settings saved.");
  const put = fetchMock.mock.calls.find(([, init]) => init?.method === "PUT");
  expect(JSON.parse(String(put?.[1]?.body))).toMatchObject({
    daily_summary_enabled: false,
    daily_summary_time: "07:30:00",
  });
});
