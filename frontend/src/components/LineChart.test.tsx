import { expect, it } from "vitest";
import { ticksTo } from "./LineChart";

it("puts round numbers on the scale, up to at least the largest value", () => {
  expect(ticksTo(937)).toEqual([0, 250, 500, 750, 1000]);
  expect(ticksTo(100)).toEqual([0, 25, 50, 75, 100]);
  expect(ticksTo(6.4)).toEqual([0, 2, 4, 6, 8]);
  expect(ticksTo(0.3)).toEqual([0, 0.1, 0.2, 0.3]);
});
