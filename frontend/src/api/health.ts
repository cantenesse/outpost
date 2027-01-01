import { request } from "./client";
import { type Json, bool, list, num, numOrNull, oneOf, rec, str, strOrNull } from "./parse";

/** The Device Health page (PRD-0006): the latest read, never a history of its own. */

export const HEALTH_SPANS = ["1h", "6h", "24h", "7d"] as const;
export type HealthSpan = (typeof HEALTH_SPANS)[number];

export type HealthStatus = {
  name: string;
  state: "working" | "failing" | "waiting" | "off";
  note: string | null;
};

export type DeviceHealth = {
  enabled: boolean;
  machine: string | null;
  interface: string | null;
  readAt: string | null;
  lastReadingAt: string | null;
  failingSince: string | null;
  note: string | null;
  status: HealthStatus[];
  current: { cpu: number | null; memory: number | null; disk: number | null; uptime: number | null } | null;
  use: { at: string; cpu: number; memory: number }[];
  net: { at: string; received: number; sent: number }[];
};

const status = (o: Json): HealthStatus => ({
  name: str(o, "name"),
  state: oneOf(o, "state", ["working", "failing", "waiting", "off"] as const),
  note: strOrNull(o, "note"),
});

function current(value: unknown): DeviceHealth["current"] {
  if (value === null) return null;
  const o = rec(value, "current");
  return {
    cpu: numOrNull(o, "cpu"),
    memory: numOrNull(o, "memory"),
    disk: numOrNull(o, "disk"),
    uptime: numOrNull(o, "uptime"),
  };
}

export function parseDeviceHealth(body: unknown): DeviceHealth {
  const o = rec(body, "device health");
  return {
    enabled: bool(o, "enabled"),
    machine: strOrNull(o, "machine"),
    interface: strOrNull(o, "interface"),
    readAt: strOrNull(o, "read_at"),
    lastReadingAt: strOrNull(o, "last_reading_at"),
    failingSince: strOrNull(o, "failing_since"),
    note: strOrNull(o, "note"),
    status: list(o, "status", status),
    current: current(o.current),
    use: list(o, "use", (s) => ({ at: str(s, "at"), cpu: num(s, "cpu"), memory: num(s, "memory") })),
    net: list(o, "net", (s) => ({ at: str(s, "at"), received: num(s, "received"), sent: num(s, "sent") })),
  };
}

export async function getDeviceHealth(span: HealthSpan): Promise<DeviceHealth> {
  return parseDeviceHealth(await request("GET", `/api/v1/network/device-health?span=${span}`));
}
