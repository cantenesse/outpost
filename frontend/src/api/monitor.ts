import { isRecord, request } from "./client";

export type MonitorState = "waiting_for_range" | "checking" | "not_checking";

export type MonitorStatus = {
  status: MonitorState;
  rangeFound: string | null;
  networkRange: string | null;
  checkIntervalSeconds: number;
  lastCheckFinishedAt: string | null;
  secondsSinceLastCheck: number | null;
  /** Since when Discord has not been reachable (PRD-0002 R50); null while it is. */
  discordUnreachableSince: string | null;
  /** New devices waiting for review (PRD-0007 R20). */
  newDevices: number;
  /** The WAN module is on (PRD-0007 R2). */
  wan: boolean;
};

const BAD = "Unexpected reply from /api/v1/network/monitor";
const STATES: readonly string[] = ["waiting_for_range", "checking", "not_checking"];

function isState(value: unknown): value is MonitorState {
  return typeof value === "string" && STATES.includes(value);
}

function strOrNull(value: unknown): string | null {
  if (value !== null && typeof value !== "string") throw new Error(BAD);
  return value;
}

function numOrNull(value: unknown): number | null {
  if (value !== null && typeof value !== "number") throw new Error(BAD);
  return value;
}

export function parseMonitorStatus(body: unknown): MonitorStatus {
  if (!isRecord(body) || !isState(body.status) || typeof body.check_interval_seconds !== "number") {
    throw new Error(BAD);
  }
  return {
    status: body.status,
    rangeFound: strOrNull(body.range_found),
    networkRange: strOrNull(body.network_range),
    checkIntervalSeconds: body.check_interval_seconds,
    lastCheckFinishedAt: strOrNull(body.last_check_finished_at),
    secondsSinceLastCheck: numOrNull(body.seconds_since_last_check),
    discordUnreachableSince:
      body.discord_unreachable_since === undefined ? null : strOrNull(body.discord_unreachable_since),
    newDevices: typeof body.new_devices === "number" ? body.new_devices : 0,
    wan: body.wan === true,
  };
}

export async function getMonitorStatus(): Promise<MonitorStatus> {
  return parseMonitorStatus(await request("GET", "/api/v1/network/monitor"));
}

/** Confirm the range the monitor scans at first start (R1). */
export async function confirmRange(networkRange: string): Promise<MonitorStatus> {
  return parseMonitorStatus(
    await request("POST", "/api/v1/network/range/confirm", { network_range: networkRange }),
  );
}
