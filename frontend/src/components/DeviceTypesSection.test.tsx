import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { DeviceTypesSection } from "./DeviceTypesSection";

const BASE = "/api/v1/network/device-types";
const TYPES = { types: [{ id: "a", name: "Media", devices: 2 }] };

function reply(body: unknown): Response {
  return new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
}

function result(applied: boolean) {
  return {
    changes: [
      { device_id: "d", name: "TV", hardware_address: "aa:bb:cc:00:00:02", type_from: "Other", type_to: "Media", new_name: null },
    ],
    new_types: [],
    unmatched: [],
    unreadable: [],
    unchanged: 0,
    applied,
  };
}

function stub() {
  const mock = vi.fn(async (url: string, _init?: RequestInit) => {
    if (url === `${BASE}/import/preview`) return reply(result(false));
    if (url === `${BASE}/import`) return reply(result(true));
    return reply(TYPES);
  });
  vi.stubGlobal("fetch", mock);
  return mock;
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

it("says how many devices become Other before deleting a type", async () => {
  const fetchMock = stub();
  const confirm = vi.fn(() => false);
  vi.stubGlobal("confirm", confirm);
  render(<DeviceTypesSection />);

  fireEvent.click(await screen.findByRole("button", { name: "Delete Media" }));

  expect(confirm).toHaveBeenCalledWith("Delete the type Media? 2 devices will become Other.");
  expect(fetchMock).toHaveBeenCalledTimes(1);
});

it("previews a file and changes nothing until Apply", async () => {
  const fetchMock = stub();
  render(<DeviceTypesSection />);
  const file = new File(["aa:bb:cc:00:00:02|TV|Media"], "host-names.txt", { type: "text/plain" });

  fireEvent.change(await screen.findByLabelText("Fill in from a file"), { target: { files: [file] } });

  expect(await screen.findByText(/Will change 1 device/)).toBeTruthy();
  expect(fetchMock.mock.calls.map((c) => c[0])).not.toContain(`${BASE}/import`);
  fireEvent.click(screen.getByRole("button", { name: "Apply" }));
  expect(await screen.findByText(/Changed 1 device/)).toBeTruthy();
});
