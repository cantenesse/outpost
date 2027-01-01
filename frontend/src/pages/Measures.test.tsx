import { cleanup, render, screen, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { Measures } from "./Measures";

const URL = "/api/v1/network/measures";

const FIGURES = {
  window_days: 30,
  since: "2026-11-20T12:00:00Z",
  down_alert: { median_seconds: 200, alerts: 16 },
  new_device_alert: { median_seconds: 41, alerts: 1 },
  false_alarms: 1,
  alerts_sent: 17,
  no_data: { minutes: 26, periods: 2 },
  review: { waiting: 2, oldest_since: "2026-12-17T12:00:00Z" },
};

const EMPTY = {
  ...FIGURES,
  down_alert: { median_seconds: null, alerts: 0 },
  new_device_alert: { median_seconds: null, alerts: 0 },
  false_alarms: 0,
  alerts_sent: 0,
  no_data: { minutes: 0, periods: 0 },
  review: { waiting: 0, oldest_since: null },
};

function reply(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
}

function tile(title: string): HTMLElement {
  const heading = screen.getByRole("heading", { name: title });
  const found = heading.parentElement;
  if (found === null) throw new Error(`no tile for ${title}`);
  return found;
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

it("shows a loading state until the figures arrive", () => {
  vi.stubGlobal("fetch", vi.fn(() => new Promise<Response>(() => {})));
  render(<Measures />);

  expect(screen.getByRole("heading", { name: "Outpost performance, last 30 days" })).toBeTruthy();
  expect(screen.getByText("Loading the figures…")).toBeTruthy();
  expect(screen.getByRole("region").getAttribute("aria-busy")).toBe("true");
});

it("shows the figures", async () => {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(new Date("2026-12-20T12:00:00Z"));
  const fetchMock = vi.fn(async (_url: string) => reply(200, FIGURES));
  vi.stubGlobal("fetch", fetchMock);
  render(<Measures />);

  await screen.findByRole("heading", { name: "Time to a Down alert" });

  expect(fetchMock.mock.calls[0]?.[0]).toBe(URL);
  expect(within(tile("Time to a Down alert")).getByText("3 min 20 s")).toBeTruthy();
  expect(
    within(tile("Time to a Down alert")).getByText(
      "Middle value across 16 Down alerts, counted from when the outage started.",
    ),
  ).toBeTruthy();
  expect(within(tile("Time to a new-device alert")).getByText("41 s")).toBeTruthy();
  expect(within(tile("False alarms")).getByText("1 of 17")).toBeTruthy();
  expect(within(tile("Monitor had no data")).getByText("26 min")).toBeTruthy();
  // Devices in the header already says how many wait.
  expect(screen.queryByText("Waiting for review")).toBeNull();
});

it("says when nothing has happened yet", async () => {
  vi.stubGlobal("fetch", vi.fn(async () => reply(200, EMPTY)));
  render(<Measures />);

  await screen.findByRole("heading", { name: "Time to a Down alert" });

  expect(within(tile("Time to a Down alert")).getByText("No Down alerts were sent.")).toBeTruthy();
  expect(within(tile("Time to a new-device alert")).getByText("No new-device alerts were sent.")).toBeTruthy();
  expect(within(tile("False alarms")).getByText("0 of 0")).toBeTruthy();
});

const DISCORD = {
  since: "2026-12-14T12:00:00Z",
  alerts_posted: { median_seconds: 2, alerts: 17 },
  alerts_held: 2,
  catch_ups: 1,
  longest_unreachable: { seconds: 9300, started_at: "2026-12-18T13:05:00Z", ended_at: "2026-12-18T15:40:00Z" },
  alerts_handled: 9,
};

it("shows the four Discord figures once Discord is connected", async () => {
  vi.stubGlobal("fetch", vi.fn(async () => reply(200, { ...FIGURES, discord: DISCORD })));
  render(<Measures />);

  expect(await screen.findByRole("heading", { name: /^Discord, since / })).toBeTruthy();
  expect(within(tile("Alerts posted")).getByText("17")).toBeTruthy();
  expect(
    within(tile("Alerts posted")).getByText("Middle time from the alert being sent to the post: 2 s."),
  ).toBeTruthy();
  expect(within(tile("Held")).getByText("2")).toBeTruthy();
  expect(within(tile("Held")).getByText("Posted late in 1 catch-up message.")).toBeTruthy();
  expect(within(tile("Longest time unreachable")).getByText("2 h 35 min")).toBeTruthy();
  expect(within(tile("Handled in Discord")).getByText("9 of 17")).toBeTruthy();
});

it("says when Discord has had nothing to post yet", async () => {
  const quiet = {
    ...DISCORD,
    alerts_posted: { median_seconds: null, alerts: 0 },
    alerts_held: 0,
    catch_ups: 0,
    longest_unreachable: null,
    alerts_handled: 0,
  };
  vi.stubGlobal("fetch", vi.fn(async () => reply(200, { ...FIGURES, discord: quiet })));
  render(<Measures />);

  await screen.findByRole("heading", { name: "Handled in Discord" });
  expect(within(tile("Alerts posted")).getByText("No alert was posted to Discord yet.")).toBeTruthy();
  expect(within(tile("Longest time unreachable")).getByText("None")).toBeTruthy();
  expect(within(tile("Longest time unreachable")).getByText("Discord could always be reached.")).toBeTruthy();
  expect(within(tile("Handled in Discord")).getByText("0 of 0")).toBeTruthy();
});

it("shows no Discord figures while Discord is not connected", async () => {
  vi.stubGlobal("fetch", vi.fn(async () => reply(200, { ...FIGURES, discord: null })));
  render(<Measures />);

  await screen.findByRole("heading", { name: "Time to a Down alert" });
  expect(screen.queryByRole("heading", { name: "Handled in Discord" })).toBeNull();
});

it("shows an error when the figures cannot be loaded", async () => {
  vi.stubGlobal("fetch", vi.fn(async () => reply(500, { detail: "Internal Server Error" })));
  render(<Measures />);

  expect((await screen.findByRole("alert")).textContent).toBe(
    "The figures could not be loaded: Internal Server Error",
  );
});
