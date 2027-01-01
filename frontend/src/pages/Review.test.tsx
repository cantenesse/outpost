import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, expect, it, vi } from "vitest";
import { Review } from "./Review";

const minutesAgo = (minutes: number) => new Date(Date.now() - minutes * 60_000).toISOString();

function device(overrides: Record<string, unknown>, address: Record<string, unknown>) {
  return {
    id: "00000000-0000-4000-8000-000000000000",
    review_state: "new",
    name: null,
    state: "online",
    on_network_now: true,
    first_seen_at: minutesAgo(30),
    last_seen_at: minutesAgo(0),
    type_id: null,
    marked_not_recognized_at: null,
    times_on_network: [],
    addresses: [
      {
        hardware_address: "a4:cf:12:4f:2a:90",
        is_private: false,
        maker: "Espressif",
        reported_name: "esp-4f2a",
        ssid: null,
        ip_address: "192.168.1.83",
        ...address,
      },
    ],
    ...overrides,
  };
}

const SENSOR = device({ id: "sensor" }, {});
const PHONE = device(
  { id: "phone" },
  { hardware_address: "da:31:7b:02:c4:6e", is_private: true, maker: null, reported_name: null, ssid: null, ip_address: "192.168.1.97" },
);
const STRANGER = device(
  {
    id: "stranger",
    review_state: "not_recognized",
    state: "away",
    on_network_now: false,
    last_seen_at: minutesAgo(90),
    marked_not_recognized_at: minutesAgo(3 * 24 * 60),
    times_on_network: [
      { started_at: minutesAgo(2 * 24 * 60), ended_at: minutesAgo(2 * 24 * 60 - 30) },
      { started_at: minutesAgo(120), ended_at: minutesAgo(90) },
    ],
  },
  { hardware_address: "7c:9e:bd:55:01:3a", maker: null, reported_name: null, ssid: null, ip_address: "192.168.1.112" },
);
const KEPT = [{ id: "printer", name: "Office printer" }];
const REVIEW = { devices: [STRANGER, SENSOR, PHONE], new: 2, not_recognized: 1, first_scan: false, kept_devices: KEPT, types: [{ id: "iot", name: "IoT" }] };
const AFTER = { ...REVIEW, devices: [STRANGER, PHONE], new: 1 };

function reply(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
}

function stubReview(review: unknown = REVIEW, after: unknown = AFTER) {
  const fetchMock = vi.fn(async (_url: string, init?: RequestInit) =>
    init?.method === "POST" ? reply(200, after) : reply(200, review),
  );
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

function posted(fetchMock: ReturnType<typeof stubReview>): [string, unknown] | undefined {
  const call = fetchMock.mock.calls.find(([, init]) => init?.method === "POST");
  if (!call) return undefined;
  const body = call[1]?.body;
  return [call[0], body === undefined ? undefined : JSON.parse(String(body))];
}

function renderPage() {
  render(
    <MemoryRouter>
      <Review />
    </MemoryRouter>,
  );
}

async function card(ip: string): Promise<HTMLElement> {
  return screen.findByRole("article", { name: new RegExp(ip.replaceAll(".", "\\.") + "$") });
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

it("shows what the monitor saw, with Unknown for a missing maker or reported name", async () => {
  stubReview();
  renderPage();

  const phone = await card("192.168.1.97");
  const facts = within(phone).getAllByRole("definition").map((d) => d.textContent);
  expect(facts.slice(0, 4)).toEqual(["Unknown", "Unknown", "192.168.1.97", "da:31:7b:02:c4:6e"]);
  expect(phone.textContent).toContain("On the network now");
  expect(screen.getByText("2 new, 1 not recognized")).toBeTruthy();
});

it("labels a private hardware address and says it may be a device already known", async () => {
  stubReview();
  renderPage();

  const phone = await card("192.168.1.97");
  expect(within(phone).getByText("Private address")).toBeTruthy();
  expect(phone.textContent).toContain("so this may be a device you already know");
  expect(within(await card("192.168.1.83")).queryByText("Private address")).toBeNull();
});

it("keeps a device only with a name, and asks whether to watch it", async () => {
  const fetchMock = stubReview();
  renderPage();

  const sensor = await card("192.168.1.83");
  fireEvent.click(within(sensor).getByRole("button", { name: "Name it and keep it" }));
  fireEvent.click(within(sensor).getByRole("button", { name: "Keep device" }));
  expect(within(sensor).getByRole("alert").textContent).toBe("Give the device a name to keep it.");
  expect(posted(fetchMock)).toBeUndefined();

  fireEvent.change(within(sensor).getByLabelText("Name"), { target: { value: "Garage sensor" } });
  fireEvent.change(within(sensor).getByLabelText("Type"), { target: { value: "iot" } });
  fireEvent.click(within(sensor).getByLabelText("Watch it: tell me when it goes down."));
  fireEvent.click(within(sensor).getByRole("button", { name: "Keep device" }));

  await waitFor(() => expect(screen.queryByRole("article", { name: /192\.168\.1\.83$/ })).toBeNull());
  expect(posted(fetchMock)).toEqual([
    "/api/v1/network/review/keep",
    { devices: [{ id: "sensor", name: "Garage sensor", watched: false, type_id: "iot" }] },
  ]);
});

it("says a device is the same as one already kept", async () => {
  const fetchMock = stubReview();
  renderPage();

  const phone = await card("192.168.1.97");
  fireEvent.click(within(phone).getByRole("button", { name: "Same as a device I already have" }));
  fireEvent.change(within(phone).getByLabelText("Same as"), { target: { value: "printer" } });
  fireEvent.click(within(phone).getByRole("button", { name: "Add to that device" }));

  await waitFor(() =>
    expect(posted(fetchMock)).toEqual(["/api/v1/network/devices/phone/merge", { into_device_id: "printer" }]),
  );
});

it("marks a device Not recognized", async () => {
  const fetchMock = stubReview();
  renderPage();

  const sensor = await card("192.168.1.83");
  fireEvent.click(within(sensor).getByRole("button", { name: "I do not recognize it" }));

  await waitFor(() => expect(posted(fetchMock)?.[0]).toBe("/api/v1/network/devices/sensor/not-recognized"));
});

it("lists each time a Not recognized device was on the network", async () => {
  stubReview();
  renderPage();

  const stranger = await card("192.168.1.112");
  expect(within(stranger).getByText("Not recognized")).toBeTruthy();
  expect(stranger.textContent).toContain("Away since");
  expect(stranger.textContent).toContain("Times on the network");
  expect(stranger.textContent).toMatch(/Times on the network2: .+ from .+ to .+; .+ from .+ to .+/);
  expect(within(stranger).queryByRole("button", { name: "I do not recognize it" })).toBeNull();
});

it("shows the API's reason when a change is refused", async () => {
  vi.stubGlobal(
    "fetch",
    vi.fn(async (_url: string, init?: RequestInit) =>
      init?.method === "POST" ? reply(409, { detail: "Office printer is already kept" }) : reply(200, REVIEW),
    ),
  );
  renderPage();

  const sensor = await card("192.168.1.83");
  fireEvent.click(within(sensor).getByRole("button", { name: "I do not recognize it" }));

  expect((await within(sensor).findByRole("alert")).textContent).toBe("Office printer is already kept");
});

it("after the first scan, keeps the named devices in one step", async () => {
  const firstScan = { ...REVIEW, devices: [SENSOR, PHONE], first_scan: true, kept_devices: [] };
  const fetchMock = stubReview(firstScan, { ...firstScan, devices: [PHONE], first_scan: false });
  renderPage();

  const table = await screen.findByRole("region", { name: "Name the devices you know" });
  expect(within(table).getByText("Private address")).toBeTruthy();
  const keep = within(table).getByRole("button", { name: "Keep 0 named devices" }) as HTMLButtonElement;
  expect(keep.disabled).toBe(true);

  fireEvent.change(within(table).getByLabelText("Name for 192.168.1.83"), { target: { value: "Garage sensor" } });
  fireEvent.change(within(table).getByLabelText("Type for 192.168.1.83"), { target: { value: "iot" } });
  fireEvent.click(within(table).getByLabelText("Watch 192.168.1.83"));
  fireEvent.click(within(table).getByRole("button", { name: "Keep 1 named device" }));

  await waitFor(() =>
    expect(posted(fetchMock)).toEqual([
      "/api/v1/network/review/keep",
      { devices: [{ id: "sensor", name: "Garage sensor", watched: true, type_id: "iot" }] },
    ]),
  );
});

it("after the first scan, states how many devices it found and that none raised an alert", async () => {
  stubReview({ ...REVIEW, devices: [SENSOR, PHONE], first_scan: true, kept_devices: [] });
  renderPage();

  const table = await screen.findByRole("region", { name: "Name the devices you know" });
  expect(within(table).getByText(/The first scan found 2 devices\./).closest("p")?.textContent).toBe(
    "The first scan found 2 devices. None of them raised an alert.",
  );
});

it("says when nothing waits for review", async () => {
  stubReview({ ...REVIEW, devices: [], new: 0, not_recognized: 0 });
  renderPage();

  expect(await screen.findByText(/Nothing to review/)).toBeTruthy();
});

it("shows a loading state until Review arrives", () => {
  vi.stubGlobal("fetch", vi.fn(() => new Promise<Response>(() => {})));
  renderPage();

  expect(screen.getByRole("status").textContent).toBe("Loading…");
});

it("shows an error when Review cannot be loaded", async () => {
  vi.stubGlobal("fetch", vi.fn(async () => reply(500, { detail: "Internal Server Error" })));
  renderPage();

  expect((await screen.findByRole("alert")).textContent).toBe("Review could not be loaded: Internal Server Error");
});
