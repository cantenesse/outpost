import { cleanup, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { REFRESH_MS, usePoll } from "./usePoll";

let hidden = false;

beforeEach(() => {
  vi.useFakeTimers();
  vi.spyOn(document, "hidden", "get").mockImplementation(() => hidden);
});

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.restoreAllMocks();
  hidden = false;
});

it("loads again every 30 seconds until the page is left", () => {
  const load = vi.fn();
  const { unmount } = renderHook(() => usePoll(load));
  vi.advanceTimersByTime(2 * REFRESH_MS);
  expect(load).toHaveBeenCalledTimes(2);
  unmount();
  vi.advanceTimersByTime(REFRESH_MS);
  expect(load).toHaveBeenCalledTimes(2);
});

it("waits while the tab is hidden and loads at once when it is back", () => {
  const load = vi.fn();
  renderHook(() => usePoll(load));
  hidden = true;
  vi.advanceTimersByTime(3 * REFRESH_MS);
  expect(load).not.toHaveBeenCalled();
  hidden = false;
  document.dispatchEvent(new Event("visibilitychange"));
  expect(load).toHaveBeenCalledTimes(1);
});
